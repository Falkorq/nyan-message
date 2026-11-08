import unittest

from message_crypto import BLOB_MAGIC
from release_support import Harness


class BlobMessageStorageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)

    async def test_new_message_is_blob_and_loads_as_plaintext(self):
        h = self.h
        await h.feed(h.message(1, text='секретный текст сообщения'))
        row = h.db.execute('SELECT typeof(data), data FROM messages').fetchone()
        self.assertEqual(row[0], 'blob')
        self.assertTrue(bytes(row[1]).startswith(BLOB_MAGIC))
        self.assertNotIn('секретный текст'.encode('utf-8'), bytes(row[1]))
        loaded = h.ctx['load_message'](('c', 200, 1))
        self.assertEqual(loaded['text'], 'секретный текст сообщения')

    async def test_edit_and_delete_use_plaintext_records_on_the_delivery_boundary(self):
        h = self.h
        await h.feed(h.message(1, text='старое'))
        await h.feed(h.message(2, 'новое', edit=1700000000))
        await h.feed(h.delete(3))
        rows = h.db.execute('SELECT typeof(data) FROM messages').fetchall()
        self.assertEqual(rows, [])
        outbox = h.db.execute('SELECT data FROM outbox ORDER BY id').fetchall()
        self.assertTrue(outbox)
        for row in outbox:
            payload = h.cipher.open_payload(__import__('json').loads(row[0]))
            self.assertIn(payload['event'], ('edit', 'delete'))
            self.assertIn('text', payload['old'])
