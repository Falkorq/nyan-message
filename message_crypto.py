"""Authenticated field encryption. Message bodies are opened only for delivery."""
import base64
import hashlib
import hmac
import json
import os
import re
import unicodedata
import zlib
import regex as unicode_regex
from collections import Counter
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import dotenv_values

VERSION = 'aes256gcm-v1'
BLOB_MAGIC = b'NYANDB2'
BLOB_VERSION = 1
BLOB_CODEC_RAW = 0
BLOB_CODEC_ZLIB = 1
BLOB_HEADER_SIZE = len(BLOB_MAGIC) + 3
FIELDS = ('text', 'caption', 'details')
STATS_FIELD = '_encrypted_stats'
ENV_KEY = 'MESSAGE_ENCRYPTION_KEY'


def is_record_blob(value):
    return isinstance(value, (bytes, bytearray, memoryview)) and bytes(value).startswith(BLOB_MAGIC)


class EncryptionError(ValueError):
    """Only generic diagnostics: never include a key, ciphertext or message."""


def protected(value):
    return isinstance(value, dict) and '$encrypted' in value


def content_fingerprint(record):
    fields = {k: record.get(k) for k in ('text','caption','type','file_unique_id','details','metadata')}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def content_identity(record):
    """Common export/Business representation; excludes account-specific media IDs."""
    text=record.get('text') or record.get('caption') or ''
    if not isinstance(text,str):return None
    return hashlib.sha256(json.dumps([record.get('type') or 'unknown',text],ensure_ascii=False).encode()).hexdigest()


def text_metrics(record):
    summary = record.get('_stats_metrics')
    if summary is not None:
        return summary['chars'], Counter(summary['words'])
    text = record.get('text') or record.get('caption') or ''
    if not isinstance(text,str):
        raise EncryptionError('Для статистики зашифрованной записи нужен расчётный снимок.')
    # Letter runs with combining marks preserve words in other alphabets; digits,
    # underscores and numeric Unicode symbols are separators, never words.
    words=unicode_regex.findall(r'\p{L}[\p{L}\p{M}]*',unicodedata.normalize('NFC',text).lower())
    return len(text), Counter(word for word in words if len(word)>=3)


class MessageCipher:
    def __init__(self, key):
        try:
            raw = base64.b64decode(key.encode('ascii'), altchars=b'-_', validate=True)
            if len(raw) != 32:
                raise ValueError()
        except (ValueError, TypeError, AttributeError, UnicodeError):
            raise EncryptionError('MESSAGE_ENCRYPTION_KEY должен содержать base64-ключ длиной 32 байта.') from None
        self.aes = AESGCM(raw)
        self.kid = hashlib.sha256(b'nyan/key-id/v1'+raw).hexdigest()[:32]
        self.compare_key = hmac.digest(raw,b'nyan/message-comparison/v1','sha256')

    @classmethod
    def from_env(cls, path):
        # Deliberately do not accept process environment, interpolation or a default key.
        path=Path(path)
        if not path.is_file():
            raise EncryptionError('Не найден .env с MESSAGE_ENCRYPTION_KEY.')
        value=dotenv_values(path,interpolate=False).get(ENV_KEY)
        if not value:
            raise EncryptionError('Добавьте MESSAGE_ENCRYPTION_KEY в .env перед запуском.')
        return cls(value)

    def _check(self, value):
        if not protected(value) or value.get('$encrypted') != VERSION:
            raise EncryptionError('Неизвестный формат шифрования.')
        if value.get('kid') != self.kid:
            raise EncryptionError('Ключ в .env не соответствует зашифрованным данным.')
        try:
            nonce=base64.b64decode(value['nonce'],altchars=b'-_',validate=True)
            data=base64.b64decode(value['data'],altchars=b'-_',validate=True)
            tag=value['tag']
            if len(nonce)!=12 or len(data)<16 or not re.fullmatch(r'[0-9a-f]{64}',tag):
                raise ValueError()
        except (ValueError,KeyError,TypeError):
            raise EncryptionError('Повреждён формат зашифрованной записи.') from None
        return nonce,data,tag

    def _aad(self, field, tag):
        return f'nyan/{VERSION}/{self.kid}/{field}/{tag}'.encode('ascii')

    def seal(self, text, field):
        if protected(text):
            self._check(text)
            return dict(text)
        if text is None:
            return None
        if not isinstance(text,str):
            raise EncryptionError('Некорректный тип текстового поля.')
        nonce=os.urandom(12)
        tag=hmac.digest(self.compare_key,nonce+field.encode()+text.encode('utf-8'),'sha256').hex()
        data=self.aes.encrypt(nonce,text.encode('utf-8'),self._aad(field,tag))
        return {'$encrypted':VERSION,'kid':self.kid,'nonce':base64.urlsafe_b64encode(nonce).decode(),
                'data':base64.urlsafe_b64encode(data).decode(),'tag':tag}

    def open(self, value, field):
        if value is None or isinstance(value,str):
            return value  # Mixed legacy/new databases remain readable.
        nonce,data,tag=self._check(value)
        try:
            return self.aes.decrypt(nonce,data,self._aad(field,tag)).decode('utf-8')
        except (InvalidTag,UnicodeError,ValueError):
            raise EncryptionError('Не удалось проверить целостность зашифрованной записи.') from None

    def seal_record_blob(self, record):
        """Compress and encrypt one complete message record for storage."""
        if not isinstance(record, dict):
            raise EncryptionError('Запись сообщения должна быть JSON-объектом.')
        payload = json.dumps(record, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        compressed = zlib.compress(payload, 9)
        if len(compressed) < len(payload):
            codec, data = BLOB_CODEC_ZLIB, compressed
        else:
            codec, data = BLOB_CODEC_RAW, payload
        header = BLOB_MAGIC + bytes((BLOB_VERSION, codec, 0))
        nonce = os.urandom(12)
        return header + nonce + self.aes.encrypt(nonce, data, header)

    def open_record_blob(self, blob):
        """Open a storage v2 BLOB; never accepts arbitrary bytes as a record."""
        try:
            raw = bytes(blob)
        except (TypeError, ValueError):
            raise EncryptionError('Повреждённый формат записи.') from None
        if len(raw) < BLOB_HEADER_SIZE + 12 + 16 or not raw.startswith(BLOB_MAGIC):
            raise EncryptionError('Повреждённый формат записи.')
        header = raw[:BLOB_HEADER_SIZE]
        version, codec, flags = header[len(BLOB_MAGIC):]
        if version != BLOB_VERSION or flags != 0 or codec not in (BLOB_CODEC_RAW, BLOB_CODEC_ZLIB):
            raise EncryptionError('Неподдерживаемый формат записи.')
        nonce, ciphertext = raw[BLOB_HEADER_SIZE:BLOB_HEADER_SIZE + 12], raw[BLOB_HEADER_SIZE + 12:]
        try:
            payload = self.aes.decrypt(nonce, ciphertext, header)
            data = zlib.decompress(payload) if codec == BLOB_CODEC_ZLIB else payload
            record = json.loads(data.decode('utf-8'))
            if not isinstance(record, dict):
                raise ValueError()
            return record
        except (InvalidTag, UnicodeError, ValueError, zlib.error):
            raise EncryptionError('Не удалось проверить целостность записи.') from None

    def validate_record(self, record, authenticate=False):
        if not isinstance(record,dict):
            raise EncryptionError('Запись сообщения должна быть JSON-объектом.')
        for field in (*FIELDS,STATS_FIELD):
            value=record.get(field)
            if protected(value):
                if authenticate:
                    self.open(value,field)
                else:
                    self._check(value)
            elif value is not None and not isinstance(value,str):
                raise EncryptionError('Некорректный тип текстового поля.')

    def protect_record(self, record):
        self.validate_record(record)
        result=dict(record)
        if any(protected(record.get(f)) for f in FIELDS) or protected(record.get(STATS_FIELD)):
            if not protected(record.get(STATS_FIELD)):
                raise EncryptionError('У зашифрованной записи отсутствует расчётный снимок.')
        else:
            chars,words=text_metrics(record)
            summary={'chars':chars,'words':dict(words),'fingerprint':content_fingerprint(record),'identity':content_identity(record)}
            result[STATS_FIELD]=self.seal(json.dumps(summary,ensure_ascii=False),STATS_FIELD)
        for field in FIELDS:
            if field in record:
                result[field]=self.seal(record[field],field)
        result.pop('_stats_metrics',None)
        return result

    def stats_record(self, record):
        """Decrypt numerical/token counters, never text/caption/details."""
        if STATS_FIELD not in record:
            return record
        self.validate_record(record)
        try:
            summary=json.loads(self.open(record[STATS_FIELD],STATS_FIELD))
            if (type(summary['chars']) is not int or summary['chars']<0
                    or not isinstance(summary['words'],dict)
                    or any(not isinstance(w,str) or type(n) is not int or n<0 for w,n in summary['words'].items())
                    or not re.fullmatch(r'[0-9a-f]{64}',summary['fingerprint'])):
                raise ValueError()
        except (ValueError,KeyError,TypeError):
            raise EncryptionError('Повреждён расчётный снимок сообщения.') from None
        return dict(record,_stats_metrics=summary)

    def protect_payload(self, payload):
        result=dict(payload)
        for field in ('old','new'):
            if field in result:
                result[field]=self.protect_record(result[field])
        if 'text' in result:
            result['text']=self.seal(result['text'],'notification-text')
        return result

    def open_payload(self, payload):
        """The notification delivery boundary is the sole body-decryption caller."""
        result=dict(payload)
        for name in ('old','new'):
            if name in result:
                record=dict(result[name])
                for field in FIELDS:
                    if field in record:
                        record[field]=self.open(record[field],field)
                record.pop(STATS_FIELD,None);record.pop('_stats_metrics',None)
                result[name]=record
        if 'text' in result:
            result['text']=self.open(result['text'],'notification-text')
        return result

    def records_equal(self, saved, incoming):
        if not saved or not incoming:
            return saved==incoming
        # Preserve original full-record comparison; ignore only storage-only metadata.
        keys=(set(saved)|set(incoming))-{STATS_FIELD,'_stats_metrics'}
        for field in keys:
            old,new=saved.get(field),incoming.get(field)
            if field in FIELDS and protected(old):
                nonce,_,tag=self._check(old)
                if not isinstance(new,str):
                    return False
                candidate=hmac.digest(self.compare_key,nonce+field.encode()+new.encode('utf-8'),'sha256').hex()
                if not hmac.compare_digest(tag,candidate):
                    return False
            elif old!=new or (field in saved)!=(field in incoming):
                return False
        return True

    def validate_database_key(self, db):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='incoming_updates'").fetchone():
            for row in db.execute('SELECT payload FROM incoming_updates WHERE payload IS NOT NULL'):
                try:
                    envelope=json.loads(row[0])
                    self._check(envelope)
                    self.open(envelope, 'incoming')
                except (ValueError, KeyError, TypeError):
                    raise EncryptionError('Проверка ключа входящих событий не пройдена.') from None
        for table in ('messages','outbox','archive_versions'):
            if not db.execute('SELECT 1 FROM sqlite_master WHERE type="table" AND name=?',(table,)).fetchone():
                continue
            for row in db.execute(f'SELECT data FROM {table} WHERE data IS NOT NULL'):
                try:
                    if is_record_blob(row[0]):
                        self.open_record_blob(row[0])
                        continue
                    value=json.loads(row[0])
                    if table in ('messages','archive_versions'):
                        self.validate_record(value)
                    else:
                        for field in ('old','new'):
                            if field in value:self.validate_record(value[field])
                        if protected(value.get('text')):self._check(value['text'])
                except (ValueError,KeyError,TypeError):
                    raise EncryptionError('Проверка формата/ключа сохранённых сообщений не пройдена.') from None
