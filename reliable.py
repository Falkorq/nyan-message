"""Durable polling and version guards. No plaintext business body enters the inbox."""
import asyncio
from contextlib import contextmanager
import json
import logging
import sqlite3
import time

from message_crypto import is_record_blob

log = logging.getLogger(__name__)
ALLOWED_UPDATES = ['message', 'callback_query', 'business_connection', 'business_message',
                   'edited_business_message', 'deleted_business_messages', 'pre_checkout_query']


class AtomicConnection(sqlite3.Connection):
    """Existing repository commits join a synchronous business-event transaction."""
    _atomic = False

    def commit(self):
        if not self._atomic:
            super().commit()

    def __exit__(self, kind, value, traceback):
        if self._atomic:
            if kind:
                raise value
            return False
        return super().__exit__(kind, value, traceback)

    @contextmanager
    def event_transaction(self):
        self.commit()
        self.execute('BEGIN IMMEDIATE')
        self._atomic = True
        try:
            yield
            super().commit()
        except BaseException:
            if self.in_transaction:
                super().rollback()
            raise
        finally:
            self._atomic = False


def ensure_outbox_indexes(db):
    """Run after legacy columns are added; preserve FIFO for each recipient."""
    db.execute('CREATE INDEX IF NOT EXISTS outbox_recipient_fifo ON outbox(recipient_id,failed,id)')
    db.execute('CREATE INDEX IF NOT EXISTS outbox_ready ON outbox(failed,retry_at,id)')
    db.execute('CREATE INDEX IF NOT EXISTS outbox_created_at ON outbox(created_at)')


class InboxFull(RuntimeError):
    pass


class DurableInbox:
    def __init__(self, db, cipher, max_rows=10000, max_bytes=64*1024*1024, max_attempts=20):
        self.db, self.cipher = db, cipher
        self.max_rows, self.max_bytes = max_rows, max_bytes
        self.max_attempts = max_attempts
        self.last_poll = 0
        db.executescript('''
          CREATE TABLE IF NOT EXISTS incoming_updates(
            update_id INTEGER PRIMARY KEY, payload TEXT, received_at INTEGER NOT NULL,
            done_at INTEGER, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT);
          CREATE INDEX IF NOT EXISTS incoming_pending ON incoming_updates(done_at,update_id);
          CREATE TABLE IF NOT EXISTS polling_checkpoint(id INTEGER PRIMARY KEY CHECK(id=1), offset INTEGER);
          CREATE TABLE IF NOT EXISTS message_versions(
            connection_id TEXT,chat_id INTEGER,message_id INTEGER,version INTEGER NOT NULL,
            update_id INTEGER NOT NULL,deleted INTEGER NOT NULL DEFAULT 0,changed_at INTEGER NOT NULL,
            PRIMARY KEY(connection_id,chat_id,message_id));
          CREATE INDEX IF NOT EXISTS message_versions_changed_at ON message_versions(deleted,changed_at);
          CREATE TABLE IF NOT EXISTS receiver_runtime(id INTEGER PRIMARY KEY,last_poll INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS delivery_cooldowns(recipient_id INTEGER PRIMARY KEY,until_at REAL NOT NULL);
        ''')
        columns={row[1] for row in db.execute('PRAGMA table_info(incoming_updates)')}
        for column, definition in [('lane',"TEXT NOT NULL DEFAULT 'global'"),('retry_at','REAL NOT NULL DEFAULT 0'),('quarantined_at','INTEGER'),
                                   ('scope_account','INTEGER'),('scope_connection','TEXT'),('scope_known','INTEGER NOT NULL DEFAULT 0')]:
            if column not in columns: db.execute(f'ALTER TABLE incoming_updates ADD COLUMN {column} {definition}')
        db.execute('CREATE INDEX IF NOT EXISTS incoming_lane_pending ON incoming_updates(lane,done_at,quarantined_at,update_id)')
        db.execute('CREATE INDEX IF NOT EXISTS incoming_retry ON incoming_updates(done_at,quarantined_at,retry_at)')
        db.execute('CREATE INDEX IF NOT EXISTS incoming_account ON incoming_updates(scope_account)')
        db.execute('CREATE INDEX IF NOT EXISTS incoming_connection ON incoming_updates(scope_connection)')
        db.execute('CREATE INDEX IF NOT EXISTS incoming_done ON incoming_updates(done_at,update_id)')
        db.commit()
        # One-time legacy metadata migration before polling/erasure is enabled.
        # Authentication failure aborts startup: never silently lose erase scope.
        while True:
            rows=db.execute('SELECT * FROM incoming_updates WHERE scope_known=0 LIMIT 50').fetchall()
            if not rows:break
            with db:
                for row in rows:
                    account,connection=self.scope(self.payload(row)) if row['payload'] is not None else (None,None)
                    db.execute('UPDATE incoming_updates SET scope_account=?,scope_connection=?,scope_known=1 WHERE update_id=?',
                               (account,connection,row['update_id']))

    @staticmethod
    def scope(payload):
        event=(payload.get('raw') or {}).get('business_connection') or {}
        return (payload.get('account_id') or (event.get('user') or {}).get('id'),
                payload.get('connection_id') or event.get('id'))

    @property
    def offset(self):
        row = self.db.execute('SELECT offset FROM polling_checkpoint WHERE id=1').fetchone()
        return row[0] if row else None

    @staticmethod
    def _control_lane(raw):
        if not isinstance(raw, dict):
            return 'control'
        for key in ('message', 'edited_message'):
            msg = raw.get(key)
            if isinstance(msg, dict):
                uid = (msg.get('from') or {}).get('id') or (msg.get('chat') or {}).get('id')
                if isinstance(uid, int):
                    return f'control:{uid}'
        for key in ('callback_query', 'pre_checkout_query', 'inline_query'):
            ev = raw.get(key)
            if isinstance(ev, dict):
                uid = (ev.get('from') or {}).get('id')
                if isinstance(uid, int):
                    return f'control:{uid}'
        sub = raw.get('subscription')
        if isinstance(sub, dict):
            uid = (sub.get('user') or {}).get('id')
            if isinstance(uid, int):
                return f'control:{uid}'
        return 'control'

    def persist(self, updates, normalize):
        """All-or-nothing batch: only a committed batch can advance the next getUpdates."""
        if not updates:
            return
        with self.db:
            for raw in updates:
                uid = raw['update_id']
                if self.db.execute('SELECT 1 FROM incoming_updates WHERE update_id=?', (uid,)).fetchone():
                    continue
                try:
                    normalized=normalize(raw)
                except Exception as exc:
                    # Preserve the original update encrypted, without blocking the batch.
                    event=next((raw[k] for k in ('business_message','edited_business_message','deleted_business_messages','business_connection') if isinstance(raw.get(k),dict)),{})
                    connection=event.get('business_connection_id') or (event.get('id') if 'business_connection' in raw else None)
                    account=None
                    if connection and self.db.execute("SELECT 1 FROM sqlite_master WHERE name='connections'").fetchone():
                        known=self.db.execute('SELECT account_id FROM connections WHERE connection_id=?',(connection,)).fetchone()
                        account=known[0] if known else None
                    sealed=json.dumps(self.cipher.seal(json.dumps({'kind':'raw_retry','raw':raw,'connection_id':connection,'account_id':account},ensure_ascii=False),'incoming'))
                    # Keep the real business lane so a manual retry stays ordered with its connection.
                    quarantine_lane='business:'+connection if connection else 'quarantine'
                    self.db.execute('INSERT INTO incoming_updates(update_id,payload,received_at,lane,quarantined_at,last_error) VALUES(?,?,?,?,?,?)',
                                    (uid,sealed,int(time.time()),quarantine_lane,int(time.time()),type(exc).__name__))
                    self.db.execute('UPDATE incoming_updates SET scope_account=?,scope_connection=?,scope_known=1 WHERE update_id=?',
                                    (account,connection,uid))
                    log.error('Incoming update %s quarantined during normalization (%s)',uid,type(exc).__name__)
                    continue
                body = json.dumps(normalized, ensure_ascii=False)
                connection=normalized.get('connection_id') or raw.get('business_connection',{}).get('id')
                lane='business:'+connection if connection else self._control_lane(raw)
                sealed = json.dumps(self.cipher.seal(body, 'incoming'), ensure_ascii=False)
                self.db.execute('INSERT INTO incoming_updates(update_id,payload,received_at,lane) VALUES(?,?,?,?)',
                                (uid, sealed, int(time.time()),lane))
                account,scope_connection=self.scope(normalized)
                self.db.execute('UPDATE incoming_updates SET scope_account=?,scope_connection=?,scope_known=1 WHERE update_id=?',
                                (account,scope_connection,uid))
            size = self.db.execute('SELECT COALESCE(SUM(quarantined_at IS NULL),0),COALESCE(SUM(length(payload)),0) FROM incoming_updates WHERE done_at IS NULL').fetchone()
            if size[0] > self.max_rows or size[1] > self.max_bytes:
                raise InboxFull('incoming_capacity')
            self.db.execute('INSERT OR REPLACE INTO polling_checkpoint VALUES(1,?)',
                            (max(u['update_id'] for u in updates)+1,))

    def next(self, lane_prefix=None):
        lane_filter = ''
        if lane_prefix == 'business':
            lane_filter = "AND i.lane LIKE 'business:%' "
        elif lane_prefix == 'control':
            lane_filter = "AND i.lane NOT LIKE 'business:%' "
        elif lane_prefix is not None:
            raise ValueError(f'Unknown lane_prefix: {lane_prefix!r}')
        return self.db.execute(
            'SELECT i.* FROM incoming_updates i '
            'WHERE i.done_at IS NULL AND i.quarantined_at IS NULL AND i.retry_at<=? '
            + lane_filter +
            'AND NOT EXISTS(SELECT 1 FROM incoming_updates p '
            'WHERE p.done_at IS NULL AND p.quarantined_at IS NULL '
            'AND p.lane=i.lane AND p.update_id<i.update_id) '
            'ORDER BY i.update_id LIMIT 1',
            (time.time(),),
        ).fetchone()

    def retry(self, uid):
        row=self.db.execute('SELECT * FROM incoming_updates WHERE update_id=? AND quarantined_at IS NOT NULL AND payload IS NOT NULL',(uid,)).fetchone()
        if row is None:
            raise ValueError('No quarantined update with this ID')
        payload = self.payload(row)  # Authenticate before making it eligible again.
        lane = row['lane']
        if lane == 'quarantine':
            # Legacy rows quarantined without a lane: restore the real business lane from the raw retry payload.
            connection = payload.get('connection_id') if isinstance(payload, dict) else None
            raw = (payload.get('raw') or {}) if isinstance(payload, dict) and payload.get('kind') == 'raw_retry' else {}
            event = raw.get('business_connection') if isinstance(raw, dict) else None
            if isinstance(event, dict) and event.get('id'):
                connection = connection or event['id']
            for key in ('business_message', 'edited_business_message', 'deleted_business_messages'):
                item = raw.get(key) if isinstance(raw, dict) else None
                if isinstance(item, dict) and item.get('business_connection_id'):
                    connection = connection or item['business_connection_id']
            lane = 'business:' + connection if connection else 'control'
        self.db.execute('UPDATE incoming_updates SET quarantined_at=NULL,attempts=0,retry_at=0,last_error=NULL,lane=? WHERE update_id=?',(lane,uid,))
        self.db.commit()

    def payload(self, row):
        # Business text remains field-encrypted inside this envelope.
        return json.loads(self.cipher.open(json.loads(row['payload']), 'incoming'))

    def done(self, uid):
        self.db.execute('UPDATE incoming_updates SET payload=NULL,done_at=?,last_error=NULL WHERE update_id=?',
                        (int(time.time()), uid))
        self.db.commit()

    def accept_version(self, key, record, uid, deleted=False):
        row = self.db.execute('SELECT * FROM message_versions WHERE connection_id=? AND chat_id=? AND message_id=?', key).fetchone()
        version = int(record.get('edit_at') or record.get('sent_at') or 0)*2 + int(bool(record.get('edit_at')))
        if not row:
            previous = self.db.execute('SELECT data FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?', key).fetchone()
            if previous and not deleted:
                old = (self.cipher.open_record_blob(previous[0]) if is_record_blob(previous[0])
                       else json.loads(previous[0]))
                old_version = int(old.get('edit_at') or old.get('sent_at') or 0)*2+int(bool(old.get('edit_at')))
                if version < old_version:
                    return False
            tombstone = self.db.execute('SELECT deleted_at FROM business_stats_seen WHERE connection_id=? AND chat_id=? AND message_id=?',key).fetchone()
            if tombstone and tombstone[0]:
                self.db.execute('INSERT OR IGNORE INTO message_versions VALUES(?,?,?,?,?,?,?)',(*key,version,uid,1,int(time.time())))
                return False
        if row and (row['deleted'] or (not deleted and (version, uid) <= (row['version'], row['update_id']))):
            return False
        self.db.execute('INSERT OR REPLACE INTO message_versions VALUES(?,?,?,?,?,?,?)',
                        (*key, version, uid, int(deleted), int(time.time())))
        return True

    def prune(self, days=7):
        self.db.execute('DELETE FROM incoming_updates WHERE update_id IN (SELECT update_id FROM incoming_updates WHERE done_at<? LIMIT 250)', (int(time.time())-days*86400,))
        self.db.execute('DELETE FROM incoming_updates WHERE update_id IN (SELECT update_id FROM incoming_updates WHERE done_at IS NOT NULL ORDER BY done_at DESC,update_id DESC LIMIT 250 OFFSET 100000)')
        self.db.commit()

    def health(self):
        row = self.db.execute('SELECT COUNT(*),MIN(received_at),COALESCE(MAX(attempts),0) FROM incoming_updates WHERE done_at IS NULL AND quarantined_at IS NULL').fetchone()
        return dict(pending=row[0], oldest_seconds=max(0,int(time.time())-row[1]) if row[1] else 0,
                    attempts=row[2], quarantined=self.db.execute('SELECT COUNT(*) FROM incoming_updates WHERE quarantined_at IS NOT NULL').fetchone()[0],
                    poll_age=max(0,int(time.time())-self.last_poll) if self.last_poll else None)

    async def poll(self, get_updates, normalize, priority=None):
        while True:
            try:
                stage = 'чтение offset'
                offset = self.offset
                stage = 'getUpdates'
                batch = await get_updates(offset=offset, limit=100, timeout=25,
                                          allowed_updates=ALLOWED_UPDATES, request_timeout=35)
                stage = 'сохранение обновлений'
                self.persist(batch, normalize)
                if priority is not None:
                    stage = 'обработка приоритетных обновлений'
                    await priority(batch)
                stage = 'запись receiver_runtime'
                self.last_poll = int(time.time())
                self.db.execute('INSERT OR REPLACE INTO receiver_runtime VALUES(1,?)',(self.last_poll,))
                self.db.commit()
                stage = 'очистка входящей очереди'
                self.prune()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if getattr(exc, 'error_code', None) == 409:
                    log.error('409 Conflict при getUpdates: другой экземпляр бота уже запущен с этим токеном; пауза 15с')
                    await asyncio.sleep(15)
                    continue
                log.error('Приём приостановлен на этапе «%s» (%s)', stage,
                          getattr(exc, 'sqlite_errorname', type(exc).__name__))
                await asyncio.sleep(5)

    async def _work_lane(self, lane_prefix, dispatch, normalize=None):
        while True:
            try:
                row = self.next(lane_prefix)
                if row is None:
                    await asyncio.sleep(.1)
                    continue
                try:
                    payload=self.payload(row)
                    if payload.get('kind')=='raw_retry':
                        if normalize is None:raise ValueError('Normalizer required for replay')
                        payload=normalize(payload['raw'])
                        if 'received_at' in payload:payload['received_at']=row['received_at']*1000
                    await dispatch(row['update_id'], payload)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if self.db.in_transaction:
                        self.db.rollback()
                    code = getattr(exc, 'error_code', None)
                    if code == 429:
                        delay = max(1, int(((getattr(exc, 'result_json', None) or {}).get('parameters') or {}).get('retry_after', 5)))
                        self.db.execute(
                            'UPDATE incoming_updates SET last_error=?,retry_at=? WHERE update_id=?',
                            ('429', time.time() + delay, row['update_id']))
                        self.db.commit()
                        log.warning('Входящее событие %s отложено на %sс из-за 429', row['update_id'], delay)
                        await asyncio.sleep(.05)
                        continue
                    self.db.execute('UPDATE incoming_updates SET attempts=attempts+1,last_error=?,retry_at=? WHERE update_id=?',
                                    (type(exc).__name__,time.time()+min(60,2**min(row['attempts'],5)),row['update_id']))
                    if row['attempts']+1 >= self.max_attempts:
                        self.db.execute('UPDATE incoming_updates SET quarantined_at=? WHERE update_id=?',(int(time.time()),row['update_id']))
                        log.error('Incoming update %s quarantined after repeated errors (%s)',row['update_id'],type(exc).__name__)
                    self.db.commit()
                    log.error('Входящее событие %s ожидает повторения (%s)', row['update_id'], type(exc).__name__)
                    await asyncio.sleep(.05)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # A sqlite error while reading the next row or writing retry bookkeeping
                # must not kill the lane: polling would keep advancing with no consumer.
                if self.db.in_transaction:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                log.error('Очередь %s приостановлена на время (%s)', lane_prefix,
                          getattr(exc, 'sqlite_errorname', type(exc).__name__))
                await asyncio.sleep(1)

    async def work(self, dispatch, normalize=None):
        tasks = [
            asyncio.create_task(self._work_lane('business', dispatch, normalize), name='inbox-business'),
            asyncio.create_task(self._work_lane('control', dispatch, normalize), name='inbox-control'),
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


class DeliveryBudget:
    """In-memory pacing for media/text API calls; persisted 429 cooldowns survive restart."""
    def __init__(self, db, per_second=20, per_recipient=1.1):
        self.db = db
        self.interval, self.per_recipient = 1/per_second, per_recipient
        self.next_global = 0
        self.lock = asyncio.Lock()
        self._cooldowns = {}
        self._load_cooldowns()

    def _load_cooldowns(self):
        try:
            rows = self.db.execute(
                'SELECT recipient_id, until_at FROM delivery_cooldowns WHERE until_at>?',
                (time.time(),),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if 'no such table' in str(exc).lower():
                return
            raise
        for row in rows:
            self._cooldowns[int(row[0])] = float(row[1])

    def postpone(self, recipient, seconds):
        until = time.time() + seconds
        self._cooldowns[recipient] = max(self._cooldowns.get(recipient, 0), until)
        self.db.execute('INSERT INTO delivery_cooldowns VALUES(?,?) ON CONFLICT(recipient_id) '
                        'DO UPDATE SET until_at=MAX(until_at,excluded.until_at)',
                        (recipient, until))
        self.db.commit()

    async def take(self, recipient):
        while True:
            async with self.lock:
                now = time.time()
                delay = max(
                    self.next_global - now,
                    self._cooldowns.get(0, 0) - now,
                    self._cooldowns.get(recipient, 0) - now,
                )
                if delay <= 0:
                    self.next_global = now + self.interval
                    self._cooldowns[recipient] = now + self.per_recipient
                    if len(self._cooldowns) > 4096:
                        self._cooldowns = {k: v for k, v in self._cooldowns.items() if v > now}
                    return
            await asyncio.sleep(min(delay, 1))
