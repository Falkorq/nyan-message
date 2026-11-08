import time
import unittest

from business_tools.export_import import import_batch
from business_tools.seed_history import ensure_peer_seed, ensure_peer_seeds, seed_for_import
from release_support import Harness


class SeedHistoryTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.now = int(time.time())

    def record(self, mid, sender, text, chat=300, offset=0):
        return mid, dict(sender_id=sender, sent_at=self.now - 40 * 86400 + offset + mid * 60,
                         text=text, type='text', chat_id=chat, chat_name='История')

    def import_chat(self, records):
        return import_batch(self.h.repo, 1, 100, records)

    def test_copy_inverts_sides_is_one_snapshot_and_never_stores_bodies(self):
        h = self.h
        batch = [self.record(1, 100, 'уникальная секретная фраза'), self.record(2, 300, 'ответ'),
                 self.record(3, 100, 'ещё'), self.record(4, 300, 'ещё ответ')]
        self.assertEqual(self.import_chat(batch), (4, 0))
        self.assertEqual(seed_for_import(h.repo, 100, 300), 4)

        row = h.repo.stat(3, 300, 100)[0]
        self.assertEqual(row['total_messages'], 4)
        self.assertEqual(row['owner_messages'], 2)  # B's own messages came from sender 300
        self.assertEqual(row['peer_messages'], 2)
        self.assertEqual(row['first_observed_at'], 0)
        metrics = h.repo.analytics(3, 300, 100)['metrics']
        self.assertEqual((metrics['o_n'], metrics['p_n']), (2, 2))
        self.assertGreaterEqual(len(h.repo.analytics(3, 300, 100)['days']), 1)

        # The copy is stable: a second request neither duplicates nor overwrites.
        self.assertEqual(seed_for_import(h.repo, 100, 300), 0)
        self.assertEqual(h.repo.stat(3, 300, 100)[0]['total_messages'], 4)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 0)
        self.assertNotIn('уникальная секретная фраза', '\n'.join(h.db.iterdump()))

    def test_live_message_reuses_the_seeded_row_instead_of_double_counting(self):
        h = self.h
        self.import_chat([self.record(1, 300, 'моё сообщение'), self.record(2, 100, 'ответ')])
        self.assertEqual(seed_for_import(h.repo, 100, 300), 2)
        before = h.repo.stat(3, 300, 100)[0]['total_messages']
        added = h.repo.record_message('d', 300, 3, 1, dict(
            sender_id=300, sent_at=self.h.repo.stat(3, 300, 100)[0]['first_at'],
            text='моё сообщение', type='text', chat_id=100, chat_name='A'))
        self.assertFalse(added)
        self.assertEqual(h.repo.stat(3, 300, 100)[0]['total_messages'], before)

    def test_completed_import_marks_source_even_if_every_message_was_already_live(self):
        h = self.h
        h.repo.record_message('c', 100, 1, 7, dict(
            sender_id=100, sent_at=self.now - 30 * 86400, text='живая история',
            type='text', chat_id=300, chat_name='B'))
        h.db.execute('INSERT INTO business_import_sources VALUES(100,300,?)', (self.now,))
        h.db.commit()
        self.assertTrue(h.repo.analytics(3, 300, 100) is not None)
        self.assertEqual(h.repo.stat(3, 300, 100)[0]['peer_messages'], 1)

    def test_lazy_open_seeds_all_registered_peer_pairs(self):
        h = self.h
        self.import_chat([self.record(1, 300, 'ответ'), self.record(2, 100, 'вопрос')])
        # The recipient opens statistics without an explicit seed call.
        data = h.repo.analytics(3, 300, 100)
        self.assertIsNotNone(data)
        self.assertEqual(h.repo.stat(3, 300, 100)[0]['total_messages'], 2)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM business_history_seeds').fetchone()[0], 1)
        # The overview/list path also sees the chat.
        self.assertTrue(any(row['chat_id'] == 100 for row in h.repo.filtered_chats(3)))
        self.assertEqual(ensure_peer_seeds(h.repo, 3), 0)

    def test_no_import_or_own_import_does_not_seed(self):
        h = self.h
        self.assertEqual(ensure_peer_seed(h.repo, 3, 300, 100), 0)
        self.assertIsNone(h.repo.stat(3, 300, 100))
        self.import_chat([self.record(1, 100, 'вопрос'), self.record(2, 300, 'ответ')])
        import_batch(h.repo, 3, 300, [(mid, dict(record, chat_id=100)) for mid,record in
                    [self.record(1, 100, 'вопрос'), self.record(2, 300, 'ответ')]])
        h.db.commit()
        self.assertEqual(seed_for_import(h.repo, 100, 300), 0)
        self.assertEqual(h.repo.stat(3, 300, 100)[0]['total_messages'], 2)

    def test_partial_day_adds_distinct_messages_without_dropping_the_rest(self):
        h = self.h
        # B already has a live message on the later day.
        live_at = self.now - 10 * 86400
        h.repo.record_message('d', 300, 3, 99, dict(
            sender_id=300, sent_at=live_at, text='живое', type='text', chat_id=100, chat_name='A'))
        old = self.now - 20 * 86400
        batch = [
            (1, dict(sender_id=100, sent_at=old, text='старое', type='text', chat_id=300, chat_name='B')),
            (2, dict(sender_id=300, sent_at=old + 60, text='старый ответ', type='text', chat_id=300, chat_name='B')),
            (3, dict(sender_id=100, sent_at=live_at, text='дубль дня', type='text', chat_id=300, chat_name='B')),
            (4, dict(sender_id=300, sent_at=live_at + 60, text='дубль дня 2', type='text', chat_id=300, chat_name='B')),
        ]
        self.import_chat(batch)
        self.assertEqual(seed_for_import(h.repo, 100, 300), 4)
        row = h.repo.stat(3, 300, 100)[0]
        self.assertEqual(row['total_messages'], 5)  # one live + four distinct historical
        self.assertEqual(h.repo.analytics(3, 300, 100)['metrics']['p_n'], 2)
        self.assertEqual(h.repo.analytics(3, 300, 100)['metrics']['o_n'], 3)

    def test_paused_collection_is_not_filled_behind_the_users_back(self):
        h = self.h
        self.import_chat([self.record(1, 100, 'a')])
        h.db.execute('UPDATE account_state SET collecting=0 WHERE account_id=300')
        h.db.commit()
        self.assertEqual(seed_for_import(h.repo, 100, 300), 0)
        self.assertIsNone(h.repo.stat(3, 300, 100))

    def test_erasure_barrier_prevents_resurrecting_history(self):
        h = self.h
        self.import_chat([self.record(1, 100, 'a'), self.record(2, 300, 'b')])
        h.db.execute('UPDATE account_state SET erased_through=? WHERE account_id=300', (self.now,))
        h.db.commit()
        self.assertEqual(seed_for_import(h.repo, 100, 300), 0)
        self.assertIsNone(h.repo.stat(3, 300, 100))
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM business_history_seeds').fetchone()[0], 0)

    def test_seed_writes_no_push_notifications(self):
        h = self.h
        self.import_chat([self.record(1, 100, 'a')])
        seed_for_import(h.repo, 100, 300)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
