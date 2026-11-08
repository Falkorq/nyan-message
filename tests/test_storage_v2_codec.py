import base64
import unittest
from types import SimpleNamespace

from message_crypto import (
    BLOB_MAGIC, EncryptionError, MessageCipher, is_record_blob,
)
from notification_content import capture_metadata, entity_fingerprint


class BlobCodecTests(unittest.TestCase):
    def setUp(self):
        self.cipher = MessageCipher(base64.b64encode(b'a' * 32).decode())
        self.other = MessageCipher(base64.b64encode(b'b' * 32).decode())

    def test_roundtrip_text_entities_reply_and_long_body(self):
        record = {
            'type': 'text',
            'text': 'Привет 😀 ' * 200,
            'name': 'Аня',
            'chat_id': 1,
            'sender_id': 2,
            'sent_at': 100,
            'entities': [{'type': 'bold', 'offset': 0, 'length': 6}],
            'reply': 'контекст',
            '_notification_metadata': '{"entities":[{"type":"bold","offset":0,"length":6}]}',
        }
        blob = self.cipher.seal_record_blob(record)
        self.assertIsInstance(blob, bytes)
        self.assertTrue(blob.startswith(BLOB_MAGIC))
        self.assertTrue(is_record_blob(blob))
        self.assertNotIn('Привет'.encode('utf-8'), blob)
        self.assertEqual(self.cipher.open_record_blob(blob), record)

    def test_small_record_roundtrip_and_raw_codec_flag(self):
        record = {'type': 'text', 'text': 'x'}
        blob = self.cipher.seal_record_blob(record)
        self.assertEqual(self.cipher.open_record_blob(blob), record)

    def test_wrong_key_and_corruption_are_rejected(self):
        blob = self.cipher.seal_record_blob({'type': 'text', 'text': 'secret'})
        with self.assertRaises(EncryptionError):
            self.other.open_record_blob(blob)
        for damaged in (blob[:-1], blob[:20] + b'bad' + blob[23:], b'NYANDB2' + b'x' * 20):
            with self.subTest(damaged=len(damaged)):
                with self.assertRaises(EncryptionError):
                    self.cipher.open_record_blob(damaged)

    def test_non_blob_values_are_not_mistaken_for_new_format(self):
        self.assertFalse(is_record_blob('{"text":"old json"}'))
        self.assertFalse(is_record_blob(b'{"text":"old json"}'))
        with self.assertRaises(EncryptionError):
            self.cipher.open_record_blob(b'{"text":"old json"}')


class MetadataCompactionTests(unittest.TestCase):
    def setUp(self):
        self.cipher = MessageCipher(base64.b64encode(b'a' * 32).decode())

    def test_empty_metadata_is_not_created(self):
        msg = SimpleNamespace(entities=[], reply_to_message=None)
        self.assertIsNone(capture_metadata(msg, self.cipher))
        self.assertIsNone(entity_fingerprint(msg))

    def test_entities_or_reply_are_preserved(self):
        msg = SimpleNamespace(entities=[SimpleNamespace(to_dict=lambda: {'type': 'bold', 'offset': 0, 'length': 1})],
                              reply_to_message=None)
        sealed = capture_metadata(msg, self.cipher)
        self.assertIsNotNone(sealed)
        self.assertEqual(entity_fingerprint(msg), entity_fingerprint(msg))
