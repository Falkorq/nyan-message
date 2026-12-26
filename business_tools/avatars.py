"""Small, private avatar cache with one bounded background download queue."""
import asyncio
import logging
import time
from collections import deque
from io import BytesIO

from PIL import Image

log = logging.getLogger(__name__)


MAX_IMAGE_BYTES = 48 * 1024
STALE_PHOTO_SECONDS = 7 * 86400


def image_type(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_IMAGE_BYTES:
        return None
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'image/webp'
    return None


def retry_seconds(error):
    value = getattr(error, 'seconds', None)
    if value is None:
        result = getattr(error, 'result_json', {}) or {}
        value = result.get('parameters', {}).get('retry_after')
    try:
        return max(0, int(value or 0))
    except (ValueError, TypeError):
        return 0


class AvatarCache:
    def __init__(self, bot, db, profile_module=None, *, job_interval=0.05, mt_interval=10,
                 mt_hour_limit=30, queue_size=64, max_entries=500, bot_workers=4, clock=time.time):
        self.bot, self.db, self.profile_module = bot, db, profile_module
        self.clock = clock
        self.job_interval, self.mt_interval = job_interval, mt_interval
        self.mt_hour_limit, self.max_entries = mt_hour_limit, max_entries
        self.bot_workers = max(1, int(bot_workers))
        self.queue = asyncio.Queue(maxsize=queue_size)
        self.pending = set()
        self.mt_attempts = deque()
        self.bot_until = self.mt_until = 0
        self.worker = None
        self._mt_lock = asyncio.Lock()
        self.touches = {}
        self.db.execute('''CREATE TABLE IF NOT EXISTS business_avatar_cache (
            account_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            image BLOB, mime TEXT, expires_at REAL NOT NULL, last_used REAL NOT NULL,
            access_hash INTEGER, source TEXT NOT NULL DEFAULT 'unknown',
            status TEXT NOT NULL DEFAULT 'none', PRIMARY KEY(account_id,chat_id))''')
        self.db.execute('CREATE INDEX IF NOT EXISTS business_avatar_expires ON business_avatar_cache(expires_at)')
        if 'source' not in {row[1] for row in self.db.execute('PRAGMA table_info(business_avatar_cache)')}:
            self.db.execute("ALTER TABLE business_avatar_cache ADD COLUMN source TEXT NOT NULL DEFAULT 'unknown'")
        if 'status' not in {row[1] for row in self.db.execute('PRAGMA table_info(business_avatar_cache)')}:
            # Older negative entries mix missing photos and failed downloads.
            self.db.execute("ALTER TABLE business_avatar_cache ADD COLUMN status TEXT NOT NULL DEFAULT 'retry'")
            self.db.execute('UPDATE business_avatar_cache SET expires_at=0 WHERE image IS NULL')
        if 'last_good_at' not in {row[1] for row in self.db.execute('PRAGMA table_info(business_avatar_cache)')}:
            self.db.execute('ALTER TABLE business_avatar_cache ADD COLUMN last_good_at REAL NOT NULL DEFAULT 0')
            self.db.execute('UPDATE business_avatar_cache SET last_good_at=MAX(0,expires_at-86400) WHERE image IS NOT NULL')
        # Old cache entries cannot prove their source. Refresh them through current permissions.
        self.db.execute("DELETE FROM business_avatar_cache WHERE source='unknown'")
        self.db.commit()

    def refresh(self, owner, account=None):
        """Expire only this owner's known contacts; retain last good photos.

        The HTTP caller checks account access. Cooldown survives page reloads and
        restarts; Telegram rate/backoff budgets are never reset here.
        """
        self.db.execute('CREATE TABLE IF NOT EXISTS avatar_refresh_limits(owner_id INTEGER PRIMARY KEY, refreshed_at REAL NOT NULL)')
        now=self.clock()
        row=self.db.execute('SELECT refreshed_at FROM avatar_refresh_limits WHERE owner_id=?',(owner,)).fetchone()
        if row and now-row[0]<60:
            return max(1, int(60-(now-row[0])+0.999))
        self.db.execute('INSERT OR REPLACE INTO avatar_refresh_limits VALUES(?,?)',(owner,now))
        self.db.execute('''UPDATE business_avatar_cache SET expires_at=0 WHERE (account_id,chat_id) IN
            (SELECT account_id,chat_id FROM business_chat_stats WHERE owner_id=? AND (? IS NULL OR account_id=?))''', (owner,account,account))
        self.db.commit()
        return 0

    def _worker_alive(self):
        worker = self.worker
        if worker is None:
            return False
        done = getattr(worker, 'done', None)
        return not done() if callable(done) else True

    def state(self, account, chat):
        if (account,chat) in self.pending:return 'pending'
        row=self.db.execute('SELECT status,image FROM business_avatar_cache WHERE account_id=? AND chat_id=?',(account,chat)).fetchone()
        if row:
            return 'ready' if row['image'] and row['status'] not in ('retry','forbidden') else row['status']
        # No row and no queued job is not "still loading".  A missing cache row can
        # happen after a failed write or during startup; report a retryable state
        # instead of keeping the client on a 202 loop forever.
        return 'retry' if self._worker_alive() else 'busy'

    def _mt_allowed(self, owner):
        check = getattr(self.profile_module, 'can_access_owner', None)
        return bool(check and check(owner))

    async def start(self):
        self.worker = asyncio.create_task(self._run(), name='web-avatars')

    async def close(self):
        self._flush_touches()
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None
        self.pending.clear()
        while not self.queue.empty():
            self.queue.get_nowait()
            self.queue.task_done()

    def request(self, owner, account, chat, username):
        """Caller must verify ownership before lookup or queueing. Never waits on Telegram."""
        now, key = self.clock(), (account, chat)
        if not self._collection_allowed(account):
            return 'forbidden', None, None
        row = self.db.execute('SELECT * FROM business_avatar_cache WHERE account_id=? AND chat_id=?', key).fetchone()
        if row and row['source'] == 'mtproto' and not self._mt_allowed(owner):
            self.db.execute('DELETE FROM business_avatar_cache WHERE account_id=? AND chat_id=?', key)
            self.db.commit()
            row = None
        if row and row['expires_at'] > now:
            self.touches[key]=now
            if len(self.touches)>=100:self._flush_touches()
            return ('ready', bytes(row['image']), row['mime']) if row['image'] else (row['status'], None, None)
        worker_alive = self._worker_alive()
        if key not in self.pending:
            if self.queue.full() or not worker_alive:
                if row and row['image'] and row['last_good_at']>=now-STALE_PHOTO_SECONDS:
                    return 'ready',bytes(row['image']),row['mime']
                return 'busy', None, None
            self.pending.add(key)
            self.queue.put_nowait((owner, account, chat, username, row['access_hash'] if row else None))
        if row and row['image'] and row['last_good_at']>=now-STALE_PHOTO_SECONDS:
            self.touches[key]=now
            return 'ready',bytes(row['image']),row['mime']
        return 'pending', None, None

    def request_any(self, owner, account, chat, username, alternates=()):
        """Resolve one contact through any owned account that knows the chat.

        Telegram user/chat IDs are global, so the same chat row under another
        account is the same person or group.  The caller must already have
        verified ownership.  A ready cached photo wins even when the preferred
        account is still queued, which is what makes a combined ranking row show
        its photo on the first paint instead of waiting for the latest account.
        """
        primary = self.request(owner, account, chat, username)
        if primary[0] == 'ready':
            return (*primary, self.state(account, chat))
        results = [(account, primary)]
        for alternate in dict.fromkeys(alternates or ()):
            if alternate == account:
                continue
            known = self.db.execute(
                'SELECT username FROM business_chat_stats '
                'WHERE owner_id=? AND account_id=? AND chat_id=?',
                (owner, alternate, chat)).fetchone()
            if not known:
                continue
            result = self.request(owner, alternate, chat, known['username'])
            results.append((alternate, result))
            if result[0] == 'ready':
                return (*result, self.state(alternate, chat))
        for state in ('pending', 'busy', 'retry', 'none', 'forbidden'):
            for source, result in results:
                if result[0] == state:
                    return (*result, state)
        return (*primary, self.state(account, chat))

    async def collect(self, owner, contacts, timeout=15):
        """Resolve every photo in a card through the same bounded cache queue.

        A pending/failed download is never reported as a missing profile photo.
        The caller must authorize the supplied contacts, as with request().
        """
        remaining = {(r['avatar_account_id'], r['chat_id']): r for r in contacts}
        photos, missing, failed = {}, 0, 0
        loop = asyncio.get_running_loop()
        deadline = loop.time()+timeout
        while remaining:
            for (account, chat), contact in list(remaining.items()):
                photo_account=account
                state, data, _ = self.request(owner, account, chat, contact.get('username'))
                if state!='ready':
                    for alternate in contact.get('account_ids',[]):
                        if alternate==account:continue
                        # Alternatives come from merged chats, but still prove ownership.
                        known=self.db.execute('SELECT 1 FROM business_chat_stats WHERE owner_id=? AND account_id=? AND chat_id=?',(owner,alternate,chat)).fetchone()
                        if not known:continue
                        cached=self.db.execute('SELECT image FROM business_avatar_cache WHERE account_id=? AND chat_id=?',(alternate,chat)).fetchone()
                        if not cached or not cached['image']:continue
                        alternative,photo,_=self.request(owner,alternate,chat,contact.get('username'))
                        if alternative=='ready':
                            state,data='ready',photo
                            photo_account=alternate
                            break
                if state == 'ready':
                    try:
                        with Image.open(BytesIO(data)) as photo:
                            if photo.width*photo.height > 4_000_000:
                                raise ValueError('avatar dimensions')
                            photo.load()
                        photos[account, chat] = data
                    except (OSError, ValueError, Image.DecompressionBombError):
                        # Invalid bytes must not survive the transient-error fallback.
                        self.db.execute('UPDATE business_avatar_cache SET image=NULL,mime=NULL,last_good_at=0 WHERE account_id=? AND chat_id=?',(photo_account,chat))
                        self.db.commit()
                        self._save((photo_account, chat), None, 30, status='retry')
                        failed += 1
                elif state in ('none','forbidden'):
                    missing += 1
                elif state == 'retry':
                    failed += 1
                else:
                    continue
                del remaining[account, chat]
            if not remaining or loop.time() >= deadline:
                break
            await asyncio.sleep(min(.1, max(0, deadline-loop.time())))
        return photos, len(remaining), missing, failed

    def _collection_allowed(self, account):
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='account_state'").fetchone():
            return True
        row = self.db.execute('SELECT collecting FROM account_state WHERE account_id=?',(account,)).fetchone()
        return bool(row and row[0])

    def _flush_touches(self):
        if not self.touches:return
        self.db.executemany('UPDATE business_avatar_cache SET last_used=? WHERE account_id=? AND chat_id=?',
                            [(stamp,*key) for key,stamp in self.touches.items()])
        self.db.commit()
        self.touches.clear()

    def _save(self, key, data, ttl, access_hash=None, source='bot', status='none'):
        if not self._collection_allowed(key[0]):
            return
        self._flush_touches()
        mime = image_type(data)
        now = self.clock()
        expires=now+ttl
        last_good=now if mime else 0
        if not mime and status=='retry':
            previous=self.db.execute('SELECT * FROM business_avatar_cache WHERE account_id=? AND chat_id=?',key).fetchone()
            if previous and previous['image'] and previous['last_good_at']>=now-STALE_PHOTO_SECONDS:
                data,mime,source=bytes(previous['image']),previous['mime'],previous['source']
                last_good=previous['last_good_at']
                expires=min(expires,last_good+STALE_PHOTO_SECONDS)
        self.db.execute('''INSERT INTO business_avatar_cache
            (account_id,chat_id,image,mime,expires_at,last_used,access_hash,source,status,last_good_at) VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(account_id,chat_id) DO UPDATE SET image=excluded.image,
            mime=excluded.mime, expires_at=excluded.expires_at,last_used=excluded.last_used,
            access_hash=COALESCE(excluded.access_hash,business_avatar_cache.access_hash),source=excluded.source,status=excluded.status,last_good_at=excluded.last_good_at''',
            (*key, data if mime else None, mime, expires, now, access_hash, source, 'ready' if mime and status!='retry' else status,last_good))
        # Bound disk use, including negative entries. At most 500 small pictures.
        self.db.execute('''DELETE FROM business_avatar_cache WHERE rowid IN (
            SELECT rowid FROM business_avatar_cache ORDER BY last_used DESC LIMIT -1 OFFSET ?)''', (self.max_entries,))
        self.db.commit()

    async def _bot_photo(self, chat):
        if not self.bot or chat <= 0 or self.clock() < self.bot_until:
            return None
        photos = await self.bot.get_user_profile_photos(chat, limit=1)
        if not photos.photos:
            return None
        photo = min(photos.photos[0], key=lambda p: p.width * p.height)
        if (getattr(photo, 'file_size', None) or 0) > MAX_IMAGE_BYTES:
            raise ValueError('avatar exceeds size limit')
        file = await self.bot.get_file(photo.file_id)
        if (getattr(file, 'file_size', None) or 0) > MAX_IMAGE_BYTES:
            raise ValueError('avatar exceeds size limit')
        return await self.bot.download_file(file.file_path)

    async def _load(self, owner, account, chat, username, access_hash):
        key = account, chat
        transient = self.clock() < self.bot_until
        forbidden = False
        try:
            # Native timeout preserves external cancellation even when a fast
            # lookup completes in the same loop turn (also on Python 3.11).
            async with asyncio.timeout(8):
                data = await self._bot_photo(chat)
            if image_type(data):
                self._save(key, data, 86400)
                return
            transient = transient or data is not None or self.clock() < self.bot_until
        except Exception as error:
            forbidden = getattr(error, 'error_code', None) == 403
            transient = not forbidden
            retry = retry_seconds(error)
            if retry:
                self.bot_until = max(self.bot_until, self.clock() + retry + 1)

        module = self.profile_module
        allowed = self._mt_allowed(owner)
        if allowed and module and module.enabled and not module.telegram.client.is_connected():
            transient = True
        if allowed and module and module.enabled and module.telegram.client.is_connected() and chat > 0:
            async with self._mt_lock:
                now = self.clock()
                if not module.telegram.client.is_connected():
                    transient = True
                while self.mt_attempts and self.mt_attempts[0] <= now - 3600:
                    self.mt_attempts.popleft()
                if module.telegram.client.is_connected():
                    if now < self.mt_until or len(self.mt_attempts) >= self.mt_hour_limit:
                        self._save(key, None, max(900, self.mt_until - now), access_hash, status='retry')
                        return
                    # Budget accounts for lookup + download as one avatar attempt, at most 30/hour.
                    wait = self.mt_interval - (now - self.mt_attempts[-1]) if self.mt_attempts else 0
                    if wait > 0:
                        await asyncio.sleep(wait)
                    if not self._mt_allowed(owner):
                        self._save(key, None, 900)
                        return
                    self.mt_attempts.append(self.clock())
                    known = module.repo.get(owner, chat)
                    if known:
                        access_hash = known['access_hash'] or access_hash
                    try:
                        async with asyncio.timeout(10):
                            data, access_hash = await module.telegram.avatar(
                                chat, username=username, access_hash=access_hash)
                        if image_type(data):
                            if not self._mt_allowed(owner):
                                self._save(key, None, 900)
                                return
                            self._save(key, data, 86400, access_hash, source='mtproto')
                            return
                        transient = transient or data is not None
                    except Exception as error:
                        transient = True
                        # A timeout can include Telethon's internal short FloodWait sleep.
                        retry = retry_seconds(error)
                        if retry or isinstance(error, TimeoutError):
                            self.mt_until = max(self.mt_until, self.clock() + max(300, retry + 1))
        self._save(key, None, max(30, self.bot_until-self.clock(), self.mt_until-self.clock()) if transient else 21600,
                   access_hash, status='retry' if transient else 'forbidden' if forbidden else 'none')

    async def _worker_loop(self):
        while True:
            job = await self.queue.get()
            key = job[1], job[2]
            try:
                await self._load(*job)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Avatar failure must never stop statistics or leak Telegram credentials,
                # and a failing fallback save must not kill the whole worker pool.
                try:
                    self.db.rollback()
                except Exception:
                    pass
                try:
                    self._save(key, None, 30, status='retry')
                except Exception:
                    log.warning('Avatar retry state could not be saved for chat=%s', key[1])
            finally:
                self.pending.discard(key)
                self.queue.task_done()
            await asyncio.sleep(self.job_interval)

    async def _run(self):
        workers = [
            asyncio.create_task(self._worker_loop(), name=f'web-avatars-{index}')
            for index in range(self.bot_workers)
        ]
        try:
            await asyncio.gather(*workers)
        finally:
            for task in workers:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
