"""Encrypted temporary uploads and bounded atomic statistics import batches."""
import os
from pathlib import Path
import sqlite3
import struct
import tempfile
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .chat_export import ExportError, MAX_BYTES

IMPORT_BATCH_SIZE = 500


class EncryptedUpload:
    """The temporary file contains ciphertext; its random key lives only in RAM.

    Incoming chunks are coalesced into fixed-size blocks before sealing so a client
    streaming tiny chunks cannot turn a 95 MB upload into gigabytes of records.
    """
    BLOCK_SIZE = 65536

    def __init__(self):
        self.file = tempfile.TemporaryFile(prefix='nyan-import-')
        self.aes = AESGCM(AESGCM.generate_key(bit_length=256))
        self.size = self.index = 0
        self._pending = bytearray()

    def _seal(self, data):
        nonce = os.urandom(12)
        encrypted = self.aes.encrypt(nonce, bytes(data), self.index.to_bytes(8,'big'))
        self.file.write(struct.pack('>I',len(encrypted)) + nonce + encrypted)
        self.index += 1

    def write(self, data):
        if not data:
            return
        if len(data) > 262144:
            raise ExportError('Слишком большой блок загрузки.')
        if self.size + len(data) > MAX_BYTES:
            raise ExportError('Максимальный размер экспорта — 95 МБ.')
        self.size += len(data)
        self._pending += data
        while len(self._pending) >= self.BLOCK_SIZE:
            self._seal(self._pending[:self.BLOCK_SIZE])
            del self._pending[:self.BLOCK_SIZE]

    def finish(self):
        if self._pending:
            self._seal(self._pending)
            self._pending.clear()

    def reader(self, cancel_check=None):
        self.finish()
        self.file.flush()
        self.file.seek(0)
        upload = self
        class Reader:
            buffer = b''
            index = 0
            def read(self, size):
                while len(self.buffer) < size:
                    if cancel_check is not None and cancel_check():
                        raise ExportError('Импорт отменён.')
                    header = upload.file.read(4)
                    if not header:
                        break
                    if len(header)!=4:
                        raise ExportError('Повреждён временный файл импорта.')
                    length, = struct.unpack('>I',header)
                    if not 16 <= length <= 262144+16:
                        raise ExportError('Повреждён временный файл импорта.')
                    nonce, encrypted = upload.file.read(12), upload.file.read(length)
                    self.buffer += upload.aes.decrypt(nonce,encrypted,self.index.to_bytes(8,'big'))
                    self.index += 1
                if cancel_check is not None and cancel_check():
                    raise ExportError('Импорт отменён.')
                value, self.buffer = self.buffer[:size], self.buffer[size:]
                return value
        return Reader()

    def close(self):
        self.file.close()
        self.aes = None


def import_batch(repository, owner, account, batch):
    """Return added/skipped counts; never write bodies or emit notifications.

    Imported messages share their statistics identity with subsequent Business
    updates. A repeated/overlapping export cannot increase message totals.
    """
    repository.check_account(owner,account)
    db = repository.db
    outer_transaction = db.in_transaction
    added = skipped = 0
    db.execute('SAVEPOINT export_batch')
    repository._import_metrics = {}
    try:
        for mid, record in batch:
            chat = record['chat_id']
            repository.check_chat_owner(owner,account,chat)
            mapped = db.execute('SELECT 1 FROM business_stats_imported WHERE account_id=? AND chat_id=? AND message_id=?',
                                (account,chat,mid)).fetchone()
            existing = db.execute('SELECT connection_id,counted,detailed FROM business_stats_seen '
                'WHERE account_id=? AND chat_id=? AND message_id=? ORDER BY counted DESC,detailed DESC LIMIT 1',
                (account,chat,mid)).fetchone()
            if mapped or (existing and existing['counted'] and existing['detailed']):
                skipped += 1
                continue
            connection = existing['connection_id'] if existing else f'nyan-export:{account}'
            db.execute('INSERT INTO business_stats_imported VALUES(?,?,?,?,?)',
                       (account,chat,mid,connection,int(time.time())))
            counted = repository.record_message(connection,account,owner,mid,record,commit=False)
            added += int(counted)
            skipped += int(not counted)
        pending = repository._import_metrics
        repository._import_metrics = None
        for (account_id,chat_id,day),values in pending.items():
            repository._daily_add(account_id,chat_id,day,values)
        db.execute('RELEASE SAVEPOINT export_batch')
        if not outer_transaction:
            db.commit()
    except BaseException:
        db.execute('ROLLBACK TO SAVEPOINT export_batch')
        db.execute('RELEASE SAVEPOINT export_batch')
        if not outer_transaction and db.in_transaction:
            db.rollback()
        raise
    finally:
        repository._import_metrics = None
    return added, skipped


def _open_import_db(database_path):
    uri = Path(database_path).as_uri() + '?mode=rw'
    db = sqlite3.connect(uri, uri=True, timeout=15.0)
    db.row_factory = sqlite3.Row
    try:
        from sqlite_pragmas import configure_sqlite
    except ImportError:
        configure_sqlite = None
    if configure_sqlite is not None:
        configure_sqlite(db, read_only=False, wal=True, busy_timeout_ms=15000)
    else:
        db.execute('PRAGMA busy_timeout=15000')
        db.execute('PRAGMA cache_size=-65536')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA secure_delete=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA journal_mode=WAL')
    return db


class ImportWorker:
    """Dedicated RW SQLite connection for running import batches off the event loop."""

    def __init__(self, database_path, routes, message_cipher=None, seed_history=False):
        self.database_path = database_path
        self.routes = dict(routes)
        self.message_cipher = message_cipher
        self.seed_history = seed_history
        self.db = None
        self.repository = None

    def _ensure_repository(self):
        if self.repository is None:
            from .repository import BusinessToolsRepository
            self.db = _open_import_db(self.database_path)
            self.repository = BusinessToolsRepository(
                self.db, self.routes, self.message_cipher, seed_history=self.seed_history
            )
        return self.repository

    COMMIT_CHUNK = 50  # bound how long the worker holds SQLite's single write lock

    def run_batch(self, owner, account, batch, batch_fn=import_batch, barrier=None, routes=None):
        if routes is not None:
            self.routes = dict(routes)
        repo = self._ensure_repository()
        if routes is not None:
            repo.routes = self.routes
        db = repo.db
        added = skipped = 0
        chunk_size = max(1, int(getattr(self, 'COMMIT_CHUNK', 50)))
        # Each chunk is atomic and idempotent (business_stats_imported deduplicates), so the
        # main event-loop connection never waits behind a 500-message write transaction.
        for offset in range(0, len(batch), chunk_size):
            part = batch[offset:offset + chunk_size]
            db.execute('BEGIN IMMEDIATE')
            try:
                if barrier is not None:
                    row = db.execute(
                        'SELECT collecting, erased_through FROM account_state WHERE account_id=?',
                        (account,),
                    ).fetchone()
                    if not row or not row['collecting'] or row['erased_through'] != barrier:
                        raise ExportError(
                            'Импорт остановлен. Уже добавленные сообщения повторно не посчитаются при новой загрузке.'
                        )
                part_added, part_skipped = batch_fn(repo, owner, account, part)
                if db.in_transaction:
                    db.commit()
            except BaseException:
                if db.in_transaction:
                    db.rollback()
                raise
            added += part_added
            skipped += part_skipped
        return added, skipped

    def close(self):
        if self.db is not None:
            try:
                self.db.close()
            finally:
                self.db = None
                self.repository = None


def import_batch_worker(database_path, routes, cipher, owner, account, batch):
    worker = ImportWorker(database_path, routes, cipher)
    try:
        return worker.run_batch(owner, account, batch)
    finally:
        worker.close()
