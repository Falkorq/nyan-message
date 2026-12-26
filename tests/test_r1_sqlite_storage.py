import asyncio
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from admin_store import AdminStore
from business_tools import cache_revision
from business_tools.analytics import (
    bucket_histogram_key,
    bucket_histogram_seconds,
    histogram_summary,
)
from business_tools.export_import import import_batch
from business_tools.seed_history import BATCH_SIZE, _copy_word_batch, seed_for_import
from growth import Growth
from growth_admin import GrowthAdmin
from memberships import Memberships
from product_state import ERASE_BATCH_SIZE, ProductState
from release_support import Harness
from sqlite_pragmas import configure_sqlite


class SqlitePragmasTests(unittest.TestCase):
    def test_configure_sqlite_rw_and_ro(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / 'test.sqlite3'
            db = sqlite3.connect(db_path)
            try:
                configure_sqlite(db, wal=True)
                self.assertEqual(db.execute('PRAGMA synchronous').fetchone()[0], 2)
                self.assertEqual(db.execute('PRAGMA cache_size').fetchone()[0], -65536)
                self.assertGreaterEqual(db.execute('PRAGMA busy_timeout').fetchone()[0], 15000)
                self.assertEqual(db.execute('PRAGMA temp_store').fetchone()[0], 2)
                self.assertEqual(db.execute('PRAGMA secure_delete').fetchone()[0], 1)
                self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0].lower(), 'wal')
                db.execute('CREATE TABLE t(x INTEGER)')
                db.commit()
            finally:
                db.close()

            ro = sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True)
            try:
                configure_sqlite(ro, read_only=True)
                self.assertEqual(ro.execute('PRAGMA query_only').fetchone()[0], 1)
                self.assertEqual(ro.execute('PRAGMA cache_size').fetchone()[0], -65536)
                self.assertGreaterEqual(ro.execute('PRAGMA busy_timeout').fetchone()[0], 15000)
                self.assertEqual(ro.execute('PRAGMA temp_store').fetchone()[0], 2)
                with self.assertRaises(sqlite3.OperationalError):
                    ro.execute('INSERT INTO t VALUES(1)')
            finally:
                ro.close()

    def test_growth_admin_read_uses_configured_ro_connection(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / 'growth.sqlite3'
            h = Harness(str(db_path))
            try:
                configure_sqlite(h.db, wal=True)
                Memberships(h.db)
                growth = Growth(h.db, h.routes, {1}, set(), 'TestBot')
                admin = GrowthAdmin(growth)
                try:
                    report = asyncio.run(admin.read('overview', 7))
                    self.assertIn('audience', report)
                finally:
                    admin.close()
            finally:
                h.close()


class CacheRevisionIsolationTests(unittest.TestCase):
    def test_legacy_triggers_dropped_and_per_owner_isolated(self):
        h = Harness()
        self.addCleanup(h.close)
        # Simulate legacy global triggers and table
        h.db.execute('CREATE TABLE IF NOT EXISTS web_stats_revision(id INTEGER PRIMARY KEY CHECK(id=1),value INTEGER NOT NULL)')
        h.db.execute('INSERT OR IGNORE INTO web_stats_revision VALUES(1,0)')
        h.db.execute(
            'CREATE TRIGGER web_revision_business_chat_stats_INSERT AFTER INSERT ON business_chat_stats '
            'BEGIN UPDATE web_stats_revision SET value=value+1 WHERE id=1; END'
        )
        h.db.commit()

        cache_revision.install(h.db)
        triggers = h.db.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'web_revision_%'"
        ).fetchall()
        self.assertEqual(triggers, [])

        rev1_before = cache_revision.current(h.db, 1)
        rev3_before = cache_revision.current(h.db, 3)
        now = int(time.time())
        h.repo.record_message(
            'c', 100, 1, 1,
            dict(chat_id=200, sender_id=200, sent_at=now, text='hello', type='text'),
        )
        self.assertGreater(cache_revision.current(h.db, 1), rev1_before)
        self.assertEqual(cache_revision.current(h.db, 3), rev3_before)

        # Admin touch bumps owner_id=0 (invalidates both 1 and 3) AND increments legacy web_stats_revision
        rev1_mid = cache_revision.current(h.db, 1)
        rev3_mid = cache_revision.current(h.db, 3)
        store = AdminStore(h.db)
        with h.db:
            store.touch_web_cache()
        self.assertGreater(cache_revision.current(h.db, 1), rev1_mid)
        self.assertGreater(cache_revision.current(h.db, 3), rev3_mid)
        self.assertEqual(h.db.execute('SELECT value FROM web_stats_revision WHERE id=1').fetchone()[0], 1)

        # ProductState.collection / observe / archive.record isolate by owner
        rev1_c = cache_revision.current(h.db, 1)
        rev3_c = cache_revision.current(h.db, 3)
        h.product.collection(1, False)
        self.assertGreater(cache_revision.current(h.db, 1), rev1_c)
        self.assertEqual(cache_revision.current(h.db, 3), rev3_c)

        rev1_a = cache_revision.current(h.db, 1)
        rev3_a = cache_revision.current(h.db, 3)
        h.repo.archive.record(1, 100, ('c', 200, 1), 'ev:1', 'edit', dict(text='edited', type='text'), now=now)
        h.db.commit()
        self.assertGreater(cache_revision.current(h.db, 1), rev1_a)
        self.assertEqual(cache_revision.current(h.db, 3), rev3_a)


class SeedHistoryIndexAndQueryPlanTests(unittest.TestCase):
    def test_indexes_and_explain_query_plan_without_temp_btree_or_not_indexed(self):
        h = Harness()
        self.addCleanup(h.close)
        seen_indexes = {r[1] for r in h.db.execute('PRAGMA index_list(business_stats_seen)')}
        self.assertIn('business_seen_seed_cursor', seen_indexes)
        self.assertNotIn('business_seed_signature', seen_indexes)
        self.assertNotIn('business_seen_longest', seen_indexes)

        imported_indexes = {r[1] for r in h.db.execute('PRAGMA index_list(business_stats_imported)')}
        self.assertIn('business_stats_imported_at', imported_indexes)
        interval_indexes = {r[1] for r in h.db.execute('PRAGMA index_list(observation_intervals)')}
        self.assertIn('observation_intervals_end_at', interval_indexes)

        for after_clause, args in [('', (100, 300, 300, 100, BATCH_SIZE + 1)),
                                   ('AND s.rowid>?', (100, 300, 10, 300, 100, BATCH_SIZE + 1))]:
            plan = ' | '.join(
                r[3] for r in h.db.execute(
                    f'EXPLAIN QUERY PLAN SELECT s.rowid AS source_rowid,s.* FROM business_stats_seen s '
                    f"WHERE s.account_id=? AND s.chat_id=? {after_clause} AND counted=1 AND detailed=1 "
                    f"AND fingerprint IS NOT NULL AND connection_id NOT LIKE 'seed:%' "
                    f'AND NOT EXISTS(SELECT 1 FROM business_seed_origins o WHERE o.account_id=? AND o.chat_id=? '
                    f'AND o.source_account_id=s.account_id AND o.source_connection=s.connection_id '
                    f'AND o.source_message=s.message_id) ORDER BY s.rowid LIMIT ?',
                    args,
                )
            )
            self.assertIn('business_seen_seed_cursor', plan)
            self.assertNotIn('USE TEMP B-TREE FOR ORDER BY', plan)

        for where_extra, args in [('', (100, 300)),
                                  ('AND (day,side,word)>(?,?,?)', (100, 300, '2026-10-01', 'o', 'alpha'))]:
            plan = ' | '.join(
                r[3] for r in h.db.execute(
                    f'EXPLAIN QUERY PLAN SELECT * FROM business_stats_side_words '
                    f'WHERE account_id=? AND chat_id=? {where_extra} ORDER BY day,side,word LIMIT 101',
                    args,
                )
            )
            self.assertIn('sqlite_autoindex_business_stats_side_words_1', plan)
            self.assertNotIn('USE TEMP B-TREE FOR ORDER BY', plan)

    def test_word_batch_pagination_with_keyset_over_100_words(self):
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time()) - 10 * 86400
        # Create 150 distinct words (letters only, since digits are word separators) across 3 days and both sides
        batch = []
        for idx in range(150):
            sender = 100 if idx % 2 == 0 else 300
            day_offset = (idx // 50) * 86400
            suffix = ''.join(chr(97 + (idx // (26 ** p)) % 26) for p in range(3))
            batch.append((
                idx + 1,
                dict(
                    chat_id=300,
                    sender_id=sender,
                    sent_at=now + day_offset + idx,
                    text=f'word{suffix}',
                    type='text',
                ),
            ))
        import_batch(h.repo, 1, 100, batch)
        # Seed message rows first (in batches of 25), then word batches (100 per call)
        while True:
            seed_for_import(h.repo, 100, 300, now=now + 5 * 86400)
            row = h.db.execute(
                'SELECT state, words_state, words_key FROM business_history_seeds WHERE account_id=300 AND chat_id=100'
            ).fetchone()
            if row and row['state'] == 'complete' and row['words_state'] == 'snapshot':
                break
        total_words = h.db.execute(
            'SELECT COUNT(*) FROM business_stats_words WHERE account_id=300 AND chat_id=100'
        ).fetchone()[0]
        self.assertEqual(total_words, 150)
        self.assertTrue(row['words_key'])
        # Repeating _copy_word_batch after snapshot is idempotent? Calling seed_for_import again does 0 work
        self.assertEqual(seed_for_import(h.repo, 100, 300, now=now + 5 * 86400), 0)
        self.assertEqual(
            h.db.execute('SELECT COUNT(*) FROM business_stats_words WHERE account_id=300 AND chat_id=100').fetchone()[0],
            150,
        )


class HistogramBucketingTests(unittest.TestCase):
    def test_bucket_histogram_seconds_ranges(self):
        self.assertEqual(bucket_histogram_seconds(0), 0)
        self.assertEqual(bucket_histogram_seconds(4), 0)
        self.assertEqual(bucket_histogram_seconds(59), 55)
        self.assertEqual(bucket_histogram_seconds(65), 60)
        self.assertEqual(bucket_histogram_seconds(599), 570)
        self.assertEqual(bucket_histogram_seconds(650), 600)
        self.assertEqual(bucket_histogram_seconds(3700), 3600)
        self.assertEqual(bucket_histogram_seconds(15000), 14400)
        self.assertEqual(bucket_histogram_seconds(90000), 86400)
        self.assertEqual(bucket_histogram_key('reply_o_67'), 'reply_o_60')
        self.assertEqual(bucket_histogram_key('delete_p_13'), 'delete_p_10')
        self.assertEqual(bucket_histogram_key('o_max'), 'o_max')

    def test_chat_metrics_bucketed_while_daily_exact_and_migration_idempotent(self):
        h = Harness()
        self.addCleanup(h.close)
        base = 1_760_000_000
        # Peer then owner replies at 11s and 67s
        h.repo.record_message('c', 100, 1, 1, dict(chat_id=200, sender_id=200, sent_at=base, text='a', type='text'))
        h.repo.record_message('c', 100, 1, 2, dict(chat_id=200, sender_id=100, sent_at=base + 11, text='b', type='text'))
        h.repo.record_message('c', 100, 1, 3, dict(chat_id=200, sender_id=200, sent_at=base + 20, text='c', type='text'))
        h.repo.record_message('c', 100, 1, 4, dict(chat_id=200, sender_id=100, sent_at=base + 87, text='d', type='text'))

        # Daily rows keep exact keys (11 and 67)
        exact = histogram_summary(h.repo.analytics(1, 100, 200)['metrics'], 'reply_o_')
        self.assertEqual(exact['count'], 2)
        self.assertEqual(exact['mean'], 39.0)

        # Chat metrics row uses bucketed keys (10 and 60)
        raw_chat = json.loads(
            h.db.execute(
                'SELECT metrics FROM business_stats_chat_metrics WHERE account_id=100 AND chat_id=200'
            ).fetchone()[0]
        )
        self.assertNotIn('reply_o_11', raw_chat)
        self.assertNotIn('reply_o_67', raw_chat)
        self.assertEqual(raw_chat.get('reply_o_10'), 1)
        self.assertEqual(raw_chat.get('reply_o_60'), 1)

        # Simulate legacy unbucketed chat_metrics row and re-run migration
        h.db.execute(
            'UPDATE business_stats_chat_metrics SET metrics=? WHERE account_id=100 AND chat_id=200',
            (json.dumps({'reply_o_11': 2, 'reply_o_13': 3, 'delete_p_65': 1, 'o_max': 42}),),
        )
        h.db.execute("DELETE FROM business_stats_progress WHERE name='chat_metrics_bucketed_v1'")
        h.db.commit()
        h.repo.migrate_analytics()
        migrated = json.loads(
            h.db.execute(
                'SELECT metrics FROM business_stats_chat_metrics WHERE account_id=100 AND chat_id=200'
            ).fetchone()[0]
        )
        self.assertEqual(migrated, {'reply_o_10': 5, 'delete_p_60': 1, 'o_max': 42})
        self.assertEqual(
            h.db.execute("SELECT value FROM business_stats_progress WHERE name='chat_metrics_bucketed_v1'").fetchone()[0],
            1,
        )
        # Second migration run is idempotent
        h.repo.migrate_analytics()
        self.assertEqual(
            json.loads(
                h.db.execute(
                    'SELECT metrics FROM business_stats_chat_metrics WHERE account_id=100 AND chat_id=200'
                ).fetchone()[0]
            ),
            migrated,
        )


class BatchedProductEraseTests(unittest.IsolatedAsyncioTestCase):
    def test_manage_intervals_false_preserves_open_intervals(self):
        h = Harness()
        self.addCleanup(h.close)
        open_before = h.db.execute(
            'SELECT start_at, end_at FROM observation_intervals WHERE account_id=100 AND end_at IS NULL'
        ).fetchall()
        self.assertEqual(len(open_before), 1)
        ProductState(h.db, h.routes, manage_intervals=False)
        open_after = h.db.execute(
            'SELECT start_at, end_at FROM observation_intervals WHERE account_id=100 AND end_at IS NULL'
        ).fetchall()
        self.assertEqual([tuple(r) for r in open_after], [tuple(r) for r in open_before])

    async def test_erase_crash_safety_and_async_yielding(self):
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time())
        # Populate > ERASE_BATCH_SIZE rows for owner 1 across heavy tables, plus owner 3 rows
        count = ERASE_BATCH_SIZE + 120
        h.db.executemany(
            'INSERT INTO messages VALUES(?,?,?,?,?)',
            [('c', 200, i, '{}', now) for i in range(1, count + 1)],
        )
        h.db.executemany(
            'INSERT INTO message_versions(connection_id,chat_id,message_id,version,update_id,deleted,changed_at) VALUES(?,?,?,?,?,0,?)',
            [('c', 200, i, 1, i, now) for i in range(1, count + 1)],
        )
        h.db.executemany(
            'INSERT INTO business_stats_seen(connection_id,chat_id,message_id,observed_at,account_id) VALUES(?,?,?,?,?)',
            [('c', 200, i, now, 100) for i in range(1, count + 1)],
        )
        h.db.executemany(
            'INSERT INTO archive_messages(owner_id,account_id,chat_id,message_id,created_at) VALUES(1,100,200,?,?)',
            [(i, now) for i in range(1, count + 1)],
        )
        entry_ids = [r[0] for r in h.db.execute('SELECT id FROM archive_messages WHERE owner_id=1')]
        h.db.executemany(
            'INSERT INTO archive_versions(entry_id,event_key,kind,observed_at,data) VALUES(?,?,?,?,NULL)',
            [(eid, f'ev:{eid}', 'edit', now) for eid in entry_ids],
        )
        h.db.execute("INSERT INTO messages VALUES('d',400,1,'{}',?)", (now,))
        h.db.execute('INSERT INTO archive_messages(owner_id,account_id,chat_id,message_id,created_at) VALUES(3,300,400,1,?)', (now,))
        h.db.commit()

        # Simulate crash during Step 2 when reaching archive_messages
        from product_state import delete_batches as real_delete_batches
        calls = 0

        async def crashing_batches(db, table, where, args=(), batch_size=500):
            nonlocal calls
            calls += 1
            if table == 'archive_messages':
                raise RuntimeError('simulated crash mid-step-2')
            return await real_delete_batches(db, table, where, args, batch_size=batch_size)

        stamp = now * 1000 + 500
        with patch('product_state.delete_batches', side_effect=crashing_batches):
            with self.assertRaises(RuntimeError):
                await h.product.erase_async(1, h.inbox, stamp=stamp)

        # Step 1 committed barrier, Step 2 committed earlier tables, Step 3 has NOT run yet!
        state_row = h.db.execute('SELECT collecting, cutoff, erased_through FROM account_state WHERE account_id=100').fetchone()
        self.assertEqual(state_row['collecting'], 0)
        self.assertGreaterEqual(state_row['cutoff'], stamp)
        self.assertEqual(state_row['erased_through'], 0)
        self.assertEqual(h.db.execute("SELECT COUNT(*) FROM messages WHERE connection_id='c'").fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_messages WHERE owner_id=1').fetchone()[0], count)

        # Complete erasure cleanly and verify yielding (other tasks run while DB is NOT in_transaction)
        ticks = []
        done = asyncio.Event()

        async def ticker():
            while not done.is_set():
                ticks.append(h.db.in_transaction)
                await asyncio.sleep(0)

        # Re-add some messages so Step 2 performs multiple batches again
        h.db.executemany(
            'INSERT INTO messages VALUES(?,?,?,?,?)',
            [('c', 200, i, '{}', now) for i in range(1, count + 1)],
        )
        h.db.commit()

        tick_task = asyncio.create_task(ticker())
        try:
            await h.product.erase_async(1, h.inbox, stamp=stamp)
        finally:
            done.set()
            await tick_task

        self.assertGreaterEqual(len(ticks), 3)
        self.assertFalse(any(ticks))
        final_state = h.db.execute('SELECT erased_through FROM account_state WHERE account_id=100').fetchone()
        self.assertGreaterEqual(final_state['erased_through'], stamp)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_messages WHERE owner_id=1').fetchone()[0], 0)
        # Owner 3 data untouched
        self.assertEqual(h.db.execute("SELECT COUNT(*) FROM messages WHERE connection_id='d'").fetchone()[0], 1)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_messages WHERE owner_id=3').fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
