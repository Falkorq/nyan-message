import base64
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from message_crypto import MessageCipher, EncryptionError, is_record_blob
from scripts.migrate_storage_v2 import migrate, migrate_erasure_guard


class StorageV2MigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.source = Path(self.folder.name) / 'old.sqlite3'
        self.output = Path(self.folder.name) / 'new.sqlite3'
        self.old_key = base64.b64encode(b'x' * 32).decode()
        self.new_key = base64.b64encode(b'y' * 32).decode()
        self.cipher = MessageCipher(self.old_key)
        db = sqlite3.connect(self.source)
        db.executescript('''
          CREATE TABLE messages(connection_id TEXT,chat_id INTEGER,message_id INTEGER,data TEXT,created_at INTEGER,
            PRIMARY KEY(connection_id,chat_id,message_id));
          CREATE TABLE archive_messages(id INTEGER PRIMARY KEY,owner_id INTEGER,account_id INTEGER,chat_id INTEGER,
            message_id INTEGER,created_at INTEGER,deleted_at INTEGER,UNIQUE(account_id,chat_id,message_id));
          CREATE TABLE archive_versions(id INTEGER PRIMARY KEY,entry_id INTEGER,event_key TEXT UNIQUE,
            kind TEXT,observed_at INTEGER,data TEXT);
        ''')
        original = dict(type='text', text='старый секрет', name='Аня', sender_id=2, chat_id=200, sent_at=1)
        edited = dict(original, text='новая версия', edit_at=2)
        db.execute('INSERT INTO messages VALUES(?,?,?,?,?)',
                   ('c', 200, 1, json.dumps(self.cipher.protect_record(edited)), 1))
        db.execute('INSERT INTO archive_messages VALUES(?,?,?,?,?,?,?)', (1, 1, 100, 200, 1, 1, None))
        db.execute('INSERT INTO archive_messages VALUES(?,?,?,?,?,?,?)', (2, 1, 100, 200, 2, 1, None))
        db.execute('INSERT INTO archive_versions VALUES(?,?,?,?,?,?)',
                   (1, 1, 'old:1', 'message', 1, json.dumps(self.cipher.protect_record(original))))
        db.execute('INSERT INTO archive_versions VALUES(?,?,?,?,?,?)',
                   (2, 1, 'old:2', 'edit', 2, json.dumps(self.cipher.protect_record(original))))
        db.execute('INSERT INTO archive_versions VALUES(?,?,?,?,?,?)',
                   (3, 2, 'old:3', 'message', 1, json.dumps(self.cipher.protect_record(original))))
        db.commit(); db.close()

    def tearDown(self):
        self.folder.cleanup()

    def test_migrates_old_json_to_blob_and_drops_duplicate_bodies(self):
        result = migrate(self.source, self.output, new_key=self.new_key, old_key=self.old_key)
        self.assertEqual(result['messages'], 1)
        db = sqlite3.connect(self.output)
        self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0], 'ok')
        row = db.execute('SELECT typeof(data),data FROM messages').fetchone()
        self.assertEqual(row[0], 'blob')
        self.assertTrue(is_record_blob(row[1]))
        self.assertEqual(MessageCipher(self.new_key).open_record_blob(row[1])['text'], 'новая версия')
        kinds = [r[0] for r in db.execute('SELECT kind FROM archive_versions ORDER BY id')]
        self.assertEqual(kinds, ['edit', 'message'])
        self.assertEqual(db.execute('SELECT COUNT(*) FROM archive_messages').fetchone()[0], 2)
        db.close()

    def test_pending_outbox_blocks_migration(self):
        db = sqlite3.connect(self.source)
        db.execute('CREATE TABLE outbox(id INTEGER PRIMARY KEY,recipient_id INTEGER,data TEXT,created_at INTEGER)')
        db.execute('INSERT INTO outbox VALUES(1,1,?,1)', (json.dumps(self.cipher.protect_payload({'event':'delete'})),))
        db.commit(); db.close()
        with self.assertRaises(ValueError):
            migrate(self.source, self.output, new_key=self.new_key, old_key=self.old_key)

    def test_erasure_guard_is_reencrypted_with_the_new_key(self):
        source = Path(self.folder.name) / 'old-guard.aes'
        target = Path(self.folder.name) / 'new-guard.aes'
        source.write_text(json.dumps(self.cipher.seal('{"ledger":1}', 'erasure_ledger')), encoding='utf-8')
        migrate_erasure_guard(source, target, self.cipher, MessageCipher(self.new_key))
        new = MessageCipher(self.new_key)
        envelope = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(new.open(envelope, 'erasure_ledger'), '{"ledger":1}')
        with self.assertRaises(EncryptionError):
            self.cipher.open(envelope, 'erasure_ledger')
