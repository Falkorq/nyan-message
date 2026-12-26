"""Durable, restart-aware Telegram broadcast queue.

Telegram does not provide an idempotency key for ``sendMessage``.  A request
that times out after the server accepted it can therefore be delivered while
the bot has no message id.  Such rows are marked ``unknown`` and are never
retried automatically; an operator may retry them explicitly with a duplicate
warning.
"""
import asyncio
import hashlib
import logging
import secrets
import time

from telebot.asyncio_helper import ApiTelegramException

log = logging.getLogger(__name__)

AUDIENCES = ('all', 'pro', 'free', 'active7', 'inactive30', 'buyers')
MAX_TEXT = 3500


class BroadcastService:
    def __init__(self, db, routes, growth, memberships, store, bot, now=None):
        self.db, self.routes, self.growth = db, routes, growth
        self.memberships, self.store, self.bot = memberships, store, bot
        self.retry_after = 0
        self._now = now
        self._cached_tables = None

    def now(self):
        return int(time.time()) if self._now is None else int(self._now)

    # -- audience ---------------------------------------------------------
    def _tables(self, refresh=False):
        if self._cached_tables is None or refresh:
            self._cached_tables = {row[0] for row in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        return self._cached_tables

    def _route_owners(self):
        return set(self.routes.values())

    def candidates(self, audience='all', now=None):
        if audience not in AUDIENCES:
            raise ValueError('Неизвестная аудитория.')
        now = self.now() if now is None else int(now)
        tables = self._tables(refresh=True)
        if 'growth_users' not in tables:
            return []
        route_owners = self._route_owners()
        excluded = set(getattr(self.growth, 'internal_ids', set())) | set(
            getattr(self.growth, 'operators', set())
        )
        blocked = ({row[0] for row in self.db.execute('SELECT user_id FROM blocked_accounts')}
                   if 'blocked_accounts' in tables else set())
        optouts = ({row[0] for row in self.db.execute('SELECT owner_id FROM broadcast_optouts')}
                   if 'broadcast_optouts' in tables else set())
        buyers = ({row[0] for row in self.db.execute(
            "SELECT DISTINCT owner_id FROM purchase_orders WHERE credited_at IS NOT NULL "
            "AND provider<>'balance'")}
            if 'purchase_orders' in tables else set())
        rows = self.db.execute(
            'SELECT user_id,last_ui,last_business,registered_at FROM growth_users '
            'WHERE erased_at IS NULL AND (registered_at IS NOT NULL OR last_ui IS NOT NULL '
            'OR last_business IS NOT NULL) ORDER BY user_id'
        ).fetchall()
        result = []
        for row in rows:
            owner = row['user_id']
            if owner not in route_owners or owner in excluded or owner in blocked or owner in optouts:
                continue
            if audience == 'pro' and (self.memberships is None or not self.memberships.pro(owner)):
                continue
            if audience == 'free' and (self.memberships is None or self.memberships.pro(owner)):
                continue
            if audience == 'active7' and max(row['last_ui'] or 0, row['last_business'] or 0) < now - 7 * 86400:
                continue
            if audience == 'inactive30' and (not row['last_ui'] or row['last_ui'] >= now - 30 * 86400):
                continue
            if audience == 'buyers' and owner not in buyers:
                continue
            result.append(dict(row))
        return result

    def count(self, audience='all', now=None):
        return len(self.candidates(audience, now))

    def eligibility(self, owner):
        """Re-check the recipient immediately before a network call."""
        if owner not in self._route_owners():
            return False, 'access_revoked'
        if owner in set(getattr(self.growth, 'internal_ids', set())) | set(
                getattr(self.growth, 'operators', set())):
            return False, 'internal'
        tables = self._tables()
        if ('blocked_accounts' in tables and 'broadcast_optouts' in tables
                and 'growth_users' in tables):
            row = self.db.execute(
                'SELECT '
                '(SELECT 1 FROM blocked_accounts WHERE user_id=?) AS blocked, '
                '(SELECT 1 FROM broadcast_optouts WHERE owner_id=?) AS optout, '
                '(SELECT erased_at FROM growth_users WHERE user_id=?) AS erased_at, '
                '(SELECT 1 FROM growth_users WHERE user_id=?) AS has_user',
                (owner, owner, owner, owner),
            ).fetchone()
            if row['blocked']:
                return False, 'blocked'
            if row['optout']:
                return False, 'optout'
            if not row['has_user'] or row['erased_at'] is not None:
                return False, 'erased'
            return True, None
        if 'blocked_accounts' in tables and self.db.execute(
                'SELECT 1 FROM blocked_accounts WHERE user_id=?', (owner,)).fetchone():
            return False, 'blocked'
        if 'broadcast_optouts' in tables and self.db.execute(
                'SELECT 1 FROM broadcast_optouts WHERE owner_id=?', (owner,)).fetchone():
            return False, 'optout'
        if 'growth_users' in tables:
            row = self.db.execute(
                'SELECT erased_at FROM growth_users WHERE user_id=?', (owner,)
            ).fetchone()
            if row is None or row['erased_at'] is not None:
                return False, 'erased'
        return True, None

    # -- drafts -----------------------------------------------------------
    def create_draft(self, actor, now=None):
        now = self.now() if now is None else int(now)
        for _ in range(5):
            job_id = secrets.token_hex(4)
            if not self.db.execute('SELECT 1 FROM broadcast_jobs WHERE id=?', (job_id,)).fetchone():
                self.db.execute(
                    'INSERT INTO broadcast_jobs(id,created_by,created_at,updated_at,status) '
                    "VALUES(?,?,?,?,'draft')", (job_id, actor, now, now)
                )
                self.db.commit()
                return self.get(job_id)
        raise RuntimeError('Не удалось создать черновик рассылки.')

    def get(self, job_id):
        row = self.db.execute('SELECT * FROM broadcast_jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError('Рассылка не найдена.')
        return dict(row)

    def draft_for(self, actor):
        row = self.db.execute(
            "SELECT * FROM broadcast_jobs WHERE created_by=? AND status='draft' "
            'ORDER BY updated_at DESC,id DESC LIMIT 1', (actor,)
        ).fetchone()
        return dict(row) if row else None

    def update_text(self, job_id, text, now=None):
        now = self.now() if now is None else int(now)
        text = str(text or '')
        if not text.strip():
            raise ValueError('Текст рассылки пуст.')
        # Telegram counts UTF-16 code units, not Python code points. Reserve
        # headroom below the 4096 limit for emoji and markup-free text.
        if len(text.encode('utf-16-le')) // 2 > MAX_TEXT:
            raise ValueError(f'Текст длиннее {MAX_TEXT} символов Telegram.')
        job = self.get(job_id)
        if job['status'] != 'draft':
            raise ValueError('Менять можно только черновик.')
        self.db.execute('UPDATE broadcast_jobs SET text=?,updated_at=? WHERE id=?',
                        (text, now, job_id))
        self.db.commit()
        return self.get(job_id)

    def set_audience(self, job_id, audience, now=None):
        if audience not in AUDIENCES:
            raise ValueError('Неизвестная аудитория.')
        now = self.now() if now is None else int(now)
        job = self.get(job_id)
        if job['status'] != 'draft':
            raise ValueError('Менять можно только черновик.')
        self.db.execute('UPDATE broadcast_jobs SET audience=?,updated_at=? WHERE id=?',
                        (audience, now, job_id))
        self.db.commit()
        return self.get(job_id)

    def preview(self, job_id):
        job = self.get(job_id)
        return dict(job=job, recipients=self.count(job['audience']))

    @staticmethod
    def version_of(job):
        raw = (str(job.get('text') or '') + '\x00' + str(job.get('audience') or '')).encode('utf-8')
        return hashlib.sha256(raw).hexdigest()

    def draft_version(self, job_id):
        return self.version_of(self.get(job_id))

    def delete_draft(self, job_id, expected_version=None):
        job = self.get(job_id)
        if job['status'] != 'draft':
            raise ValueError('Удалить можно только черновик.')
        if expected_version is not None and self.version_of(job) != expected_version:
            raise ValueError('Черновик изменился. Открой его заново.')
        with self.db:
            current = self.db.execute('SELECT * FROM broadcast_jobs WHERE id=?', (job_id,)).fetchone()
            current = dict(current) if current else None
            if (current is None or current['status'] != 'draft'
                    or (expected_version is not None and self.version_of(current) != expected_version)):
                raise ValueError('Черновик изменился. Открой его заново.')
            self.db.execute('DELETE FROM broadcast_recipients WHERE job_id=?', (job_id,))
            self.db.execute('DELETE FROM broadcast_jobs WHERE id=? AND status=\'draft\'', (job_id,))

    # -- start and progress ----------------------------------------------
    def start(self, job_id, actor, request_id=None, expected_version=None, now=None):
        now = self.now() if now is None else int(now)
        job = self.get(job_id)
        if job['status'] != 'draft':
            raise ValueError('Рассылка уже запущена или отменена.')
        if not str(job['text'] or '').strip():
            raise ValueError('Сначала добавь текст.')
        if expected_version is not None and self.version_of(job) != expected_version:
            raise ValueError('Черновик изменился. Открой подтверждение заново.')
        recipients = self.candidates(job['audience'], now)
        if not recipients:
            raise ValueError('В этой аудитории нет получателей.')
        with self.db:
            # Re-read inside the write transaction. The confirmation is only
            # valid for the exact job content that was shown to the operator.
            current = self.db.execute('SELECT * FROM broadcast_jobs WHERE id=?', (job_id,)).fetchone()
            current = dict(current) if current else None
            if current is None or current['status'] != 'draft':
                raise ValueError('Рассылка уже запущена или отменена.')
            if expected_version is not None and self.version_of(current) != expected_version:
                raise ValueError('Черновик изменился. Открой подтверждение заново.')
            self.db.execute('DELETE FROM broadcast_recipients WHERE job_id=?', (job_id,))
            self.db.executemany(
                'INSERT OR IGNORE INTO broadcast_recipients(job_id,owner_id,state,updated_at) '
                "VALUES(?,?,'pending',?)",
                [(job_id, row['user_id'], now) for row in recipients],
            )
            total = self.db.execute(
                'SELECT COUNT(*) FROM broadcast_recipients WHERE job_id=?', (job_id,)
            ).fetchone()[0]
            changed = self.db.execute(
                "UPDATE broadcast_jobs SET status='running',total=?,sent=0,failed=0,unknown=0,"
                "started_at=?,finished_at=NULL,updated_at=?,last_error=NULL "
                "WHERE id=? AND status='draft'",
                (total, now, now, job_id),
            ).rowcount
            if not changed:
                raise ValueError('Рассылка уже запущена или отменена.')
            self.store.audit(actor, 'broadcast_start', target_owner=None,
                             before={'status': job['status']},
                             after={'job': job_id, 'audience': job['audience'], 'total': total},
                             request_id=request_id, now=now)
        return self.get(job_id)

    def counts(self, job_id):
        result = dict(pending=0, sending=0, sent=0, retry=0, failed=0,
                      unknown=0, skipped=0, total=0)
        for row in self.db.execute(
            'SELECT state,COUNT(*) FROM broadcast_recipients WHERE job_id=? GROUP BY state',
            (job_id,),
        ):
            result[row[0]] = row[1]
        result['total'] = sum(v for k, v in result.items() if k != 'total')
        return result

    def progress(self, job_id):
        job = self.get(job_id)
        return dict(job=job, counts=self.counts(job_id))

    def _finish_if_done(self, job_id, now):
        self.db.execute(
            "UPDATE broadcast_jobs SET status='done',finished_at=?,updated_at=? "
            "WHERE id=? AND status='running' AND NOT EXISTS("
            "SELECT 1 FROM broadcast_recipients r WHERE r.job_id=broadcast_jobs.id "
            "AND r.state IN ('pending','retry','sending'))",
            (now, now, job_id),
        )

    def _set_state(self, item, state, error_code=None, retry_at=0,
                   message_id=None, now=None):
        now = self.now() if now is None else int(now)
        job_id = item['job_id']
        with self.db:
            prev = self.db.execute(
                'SELECT state FROM broadcast_recipients WHERE job_id=? AND owner_id=?',
                (job_id, item['owner_id']),
            ).fetchone()
            old_state = prev[0] if prev else None
            self.db.execute(
                'UPDATE broadcast_recipients SET state=?,error_code=?,retry_at=?,'
                'message_id=COALESCE(?,message_id),updated_at=? WHERE job_id=? AND owner_id=?',
                (state, error_code, retry_at, message_id, now, job_id, item['owner_id']),
            )
            d_sent = int(state == 'sent') - int(old_state == 'sent')
            d_failed = int(state == 'failed') - int(old_state == 'failed')
            d_unknown = int(state == 'unknown') - int(old_state == 'unknown')
            self.db.execute(
                'UPDATE broadcast_jobs SET '
                'sent=sent+?,failed=failed+?,unknown=unknown+?,'
                'updated_at=?,last_error=?,'
                "status=CASE WHEN status='running' AND NOT EXISTS("
                "SELECT 1 FROM broadcast_recipients r WHERE r.job_id=broadcast_jobs.id "
                "AND r.state IN ('pending','retry','sending')) THEN 'done' ELSE status END,"
                "finished_at=CASE WHEN status='running' AND NOT EXISTS("
                "SELECT 1 FROM broadcast_recipients r WHERE r.job_id=broadcast_jobs.id "
                "AND r.state IN ('pending','retry','sending')) THEN ? ELSE finished_at END "
                'WHERE id=?',
                (d_sent, d_failed, d_unknown, now, error_code, now, job_id),
            )

    def claim(self, now=None):
        now = self.now() if now is None else int(now)
        if now < self.retry_after:
            return None
        with self.db:
            row = self.db.execute(
                'SELECT r.*,j.text,j.audience,j.status AS job_status FROM broadcast_recipients r '
                'JOIN broadcast_jobs j ON j.id=r.job_id '
                "WHERE j.status='running' AND r.state IN ('pending','retry') AND r.retry_at<=? "
                'ORDER BY r.job_id,r.rowid LIMIT 1', (now,)
            ).fetchone()
            if row is None:
                return None
            changed = self.db.execute(
                "UPDATE broadcast_recipients SET state='sending',attempts=attempts+1,updated_at=? "
                "WHERE job_id=? AND owner_id=? AND state IN ('pending','retry')",
                (now, row['job_id'], row['owner_id']),
            ).rowcount
            if not changed:
                return None
        return dict(row, attempts=row['attempts'] + 1)

    def _release_claimed(self, item, now, exc):
        """After an unexpected post-claim error a row must not stay 'sending' until restart."""
        try:
            if self.db.in_transaction:
                self.db.rollback()
            self._set_state(item, 'unknown', 'internal:' + type(exc).__name__, now=now)
        except Exception:
            try:
                if self.db.in_transaction:
                    self.db.rollback()
                with self.db:
                    self.db.execute(
                        "UPDATE broadcast_recipients SET state='retry',error_code=?,retry_at=?,updated_at=? "
                        "WHERE job_id=? AND owner_id=? AND state='sending'",
                        ('internal:' + type(exc).__name__, now, now, item['job_id'], item['owner_id']),
                    )
            except Exception:
                log.exception('Broadcast claim cleanup failed job=%s owner=%s',
                              item.get('job_id'), item.get('owner_id'))

    async def deliver_one(self, now=None):
        now = self.now() if now is None else int(now)
        item = self.claim(now)
        if item is None:
            return False
        try:
            return await self._deliver_claimed(item, now)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._release_claimed(item, now, exc)
            raise

    async def _deliver_claimed(self, item, now):
        job_status = item.get('job_status') or self.get(item['job_id'])['status']
        if job_status != 'running':
            # Pause/cancel can race with an already claimed row. Never send
            # after the operator stopped the job.
            ok, reason = self.eligibility(item['owner_id'])
            if job_status == 'paused' and ok:
                self._set_state(item, 'pending', None, 0, now=now)
            else:
                self._set_state(item, 'skipped',
                                reason or ('cancelled' if job_status == 'cancelled' else job_status),
                                now=now)
            return True
        ok, reason = self.eligibility(item['owner_id'])
        if not ok:
            self._set_state(item, 'skipped', reason, now=now)
            return True
        try:
            message = await self.bot.send_message(item['owner_id'], item['text'])
        except ApiTelegramException as exc:
            code = getattr(exc, 'error_code', 0)
            if code == 429:
                delay = max(1, int((getattr(exc, 'result_json', {}) or {}).get(
                    'parameters', {}).get('retry_after', 60)))
                self.retry_after = max(self.retry_after, now + delay)
                self._save_global_retry(self.retry_after)
                self._set_state(item, 'retry', '429', now + delay, now=now)
            elif code in (400, 401, 403, 404):
                self._set_state(item, 'failed', str(code), now=now)
            else:
                if item['attempts'] >= 5:
                    self._set_state(item, 'failed', str(code or 'telegram'), now=now)
                else:
                    delay = min(3600, 30 * 2 ** (item['attempts'] - 1))
                    self._set_state(item, 'retry', str(code or 'telegram'), now + delay, now=now)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Timeout or a connection reset after the request was sent is
            # ambiguous. Do not retry automatically and never promise
            # exactly-once delivery.
            log.warning('Broadcast delivery ambiguous job=%s owner=%s error=%s',
                        item['job_id'], item['owner_id'], type(exc).__name__)
            self._set_state(item, 'unknown', 'ambiguous:' + type(exc).__name__, now=now)
        else:
            message_id = getattr(message, 'message_id', None)
            self._set_state(item, 'sent', None, 0,
                            message_id if type(message_id) is int else None, now=now)
        return True

    async def run(self):
        while True:
            try:
                delivered = await self.deliver_one()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception('Broadcast worker deferred')
                delivered = False
            await asyncio.sleep(.05 if delivered else 1)

    def _global_retry(self):
        tables = self._tables()
        if 'broadcast_runtime' not in tables:
            return 0
        row = self.db.execute(
            'SELECT retry_after FROM broadcast_runtime WHERE id=1'
        ).fetchone()
        return int(row[0] or 0) if row else 0

    def _save_global_retry(self, value):
        self.db.execute(
            'INSERT INTO broadcast_runtime(id,retry_after) VALUES(1,?) '
            'ON CONFLICT(id) DO UPDATE SET retry_after=MAX(broadcast_runtime.retry_after,excluded.retry_after)',
            (int(value),),
        )
        self.db.commit()

    def recover(self, now=None):
        now = self.now() if now is None else int(now)
        with self.db:
            affected = [r[0] for r in self.db.execute(
                "SELECT DISTINCT job_id FROM broadcast_recipients WHERE state='sending'"
            ).fetchall()]
            self.db.execute(
                "UPDATE broadcast_recipients SET state='unknown',error_code='restart_during_send',"
                'updated_at=? WHERE state=\'sending\'', (now,),
            )
            for job_id in affected:
                counts = self.counts(job_id)
                self.db.execute(
                    'UPDATE broadcast_jobs SET sent=?,failed=?,unknown=?,updated_at=? WHERE id=?',
                    (counts['sent'], counts['failed'], counts['unknown'], now, job_id),
                )
            self.db.execute(
                "UPDATE broadcast_jobs SET status='done',finished_at=?,updated_at=? "
                "WHERE status='running' AND NOT EXISTS(SELECT 1 FROM broadcast_recipients r "
                "WHERE r.job_id=broadcast_jobs.id AND r.state IN ('pending','retry','sending'))",
                (now, now),
            )
        # Only an explicit Telegram 429 cooldown is global. Ordinary per-row
        # retry_at values must not pause every other recipient after restart.
        self.retry_after = self._global_retry()

    # -- operator controls ------------------------------------------------
    def pause(self, job_id, actor, request_id=None, now=None):
        now = self.now() if now is None else int(now)
        with self.db:
            changed = self.db.execute(
                "UPDATE broadcast_jobs SET status='paused',updated_at=? WHERE id=? AND status='running'",
                (now, job_id),
            ).rowcount
            if not changed:
                raise ValueError('Остановить можно только запущенную рассылку.')
            self.store.audit(actor, 'broadcast_pause', target_owner=None,
                             after={'job': job_id}, request_id=request_id, now=now)
        return self.get(job_id)

    def resume(self, job_id, actor, request_id=None, now=None):
        now = self.now() if now is None else int(now)
        with self.db:
            changed = self.db.execute(
                "UPDATE broadcast_jobs SET status='running',updated_at=?,finished_at=NULL "
                "WHERE id=? AND status='paused'", (now, job_id),
            ).rowcount
            if not changed:
                raise ValueError('Продолжить можно только приостановленную рассылку.')
            # All rows may have finished while the job was paused (e.g. the last in-flight row):
            # resuming must finish the job instead of leaving it 'running' with nothing to claim.
            self._finish_if_done(job_id, now)
            self.store.audit(actor, 'broadcast_resume', target_owner=None,
                             after={'job': job_id}, request_id=request_id, now=now)
        return self.get(job_id)

    def cancel(self, job_id, actor, request_id=None, now=None):
        now = self.now() if now is None else int(now)
        with self.db:
            job = self.get(job_id)
            if job['status'] not in ('running', 'paused'):
                raise ValueError('Отменить можно только активную рассылку.')
            self.db.execute(
                "UPDATE broadcast_recipients SET state='skipped',updated_at=? "
                "WHERE job_id=? AND state IN ('pending','retry')", (now, job_id),
            )
            self.db.execute(
                "UPDATE broadcast_jobs SET status='cancelled',finished_at=?,updated_at=?,"
                'last_error=? WHERE id=?', (now, now, 'cancelled_by_operator', job_id),
            )
            self.store.audit(actor, 'broadcast_cancel', target_owner=None,
                             after={'job': job_id}, request_id=request_id, now=now)
        return self.get(job_id)

    def retry(self, job_id, kind, actor, request_id=None, now=None):
        now = self.now() if now is None else int(now)
        if kind not in ('unknown', 'failed', 'retry'):
            raise ValueError('Неизвестный тип повтора.')
        with self.db:
            job = self.get(job_id)
            if job['status'] not in ('done', 'cancelled', 'paused', 'running'):
                raise ValueError('Эту рассылку нельзя повторить.')
            changed = self.db.execute(
                'UPDATE broadcast_recipients SET state=\'pending\',attempts=0,retry_at=0,'
                'error_code=NULL,updated_at=? WHERE job_id=? AND state=?',
                (now, job_id, kind),
            ).rowcount
            if not changed:
                raise ValueError('Нет получателей для повтора.')
            counts = self.counts(job_id)
            self.db.execute(
                "UPDATE broadcast_jobs SET status='running',sent=?,failed=?,unknown=?,"
                'finished_at=NULL,updated_at=?,last_error=NULL WHERE id=?',
                (counts['sent'], counts['failed'], counts['unknown'], now, job_id),
            )
            self.store.audit(actor, 'broadcast_retry', target_owner=None,
                             after={'job': job_id, 'kind': kind, 'count': changed},
                             request_id=request_id, now=now)
        return self.get(job_id), changed

    def list_jobs(self, actor=None, limit=10):
        if actor is None:
            rows = self.db.execute(
                'SELECT * FROM broadcast_jobs ORDER BY updated_at DESC,id DESC LIMIT ?', (limit,)
            ).fetchall()
        else:
            rows = self.db.execute(
                'SELECT * FROM broadcast_jobs WHERE created_by=? ORDER BY updated_at DESC,id DESC LIMIT ?',
                (actor, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def active_count(self):
        return self.db.execute(
            "SELECT COUNT(*) FROM broadcast_jobs WHERE status IN ('running','paused')"
        ).fetchone()[0]

    # -- opt-outs ---------------------------------------------------------
    def add_optout(self, owner, reason=''):
        self.db.execute(
            'INSERT INTO broadcast_optouts(owner_id,reason,created_at) VALUES(?,?,?) '
            'ON CONFLICT(owner_id) DO UPDATE SET reason=excluded.reason',
            (owner, reason, self.now()),
        )
        self.db.commit()

    def remove_optout(self, owner):
        self.db.execute('DELETE FROM broadcast_optouts WHERE owner_id=?', (owner,))
        self.db.commit()
