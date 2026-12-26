"""Account lifecycle and erasure barriers, independent of optional modules."""
import json
import os
from pathlib import Path
import time
from business_tools import cache_revision
from storage_maintenance import delete_batches, delete_batches_sync

ERASE_BATCH_SIZE = 500


class ProductState:
    VOLATILE_OWNER_TABLES = (
        'notification_storm', 'unseen_deletions', 'notification_unseen_stats', 'pro_onboarding_state',
        'profile_watchers', 'profile_changes', 'profile_photos', 'profile_settings',
        'notification_preferences', 'notification_ui_state', 'referral_ui_requests',
        'avatar_refresh_limits', 'web_sessions', 'user_emails', 'email_otp_codes',
        'data_confirmations', 'broadcast_recipients', 'broadcast_optouts', 'subscription_notices',
    )
    VOLATILE_RECIPIENT_TABLES = ('style_emojis', 'settings')

    def __init__(self, db, routes, *, manage_intervals=True):
        self.db, self.routes = db, routes
        self._erasing = set()
        db.executescript('''
          CREATE TABLE IF NOT EXISTS account_state(
            account_id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL,since INTEGER NOT NULL,
            collecting INTEGER NOT NULL DEFAULT 1,cutoff INTEGER NOT NULL DEFAULT 0,
            last_event INTEGER,rights TEXT NOT NULL DEFAULT '{}');
          CREATE TABLE IF NOT EXISTS observation_intervals(
            account_id INTEGER NOT NULL,start_at INTEGER NOT NULL,end_at INTEGER,
            PRIMARY KEY(account_id,start_at));
          CREATE INDEX IF NOT EXISTS observation_intervals_end_at ON observation_intervals(end_at);
          CREATE TABLE IF NOT EXISTS notification_preferences(
            owner_id INTEGER PRIMARY KEY,paused INTEGER NOT NULL DEFAULT 0,
            edits INTEGER NOT NULL DEFAULT 1,deletions INTEGER NOT NULL DEFAULT 1);
          CREATE TABLE IF NOT EXISTS data_confirmations(
            owner_id INTEGER PRIMARY KEY,nonce TEXT NOT NULL,expires_at INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS data_confirmations_expires ON data_confirmations(expires_at);
        ''')
        if 'peers' not in {r[1] for r in db.execute('PRAGMA table_info(notification_preferences)')}:
            db.execute('ALTER TABLE notification_preferences ADD COLUMN peers INTEGER NOT NULL DEFAULT 1')
        if 'erased_through' not in {r[1] for r in db.execute('PRAGMA table_info(account_state)')}:
            db.execute('ALTER TABLE account_state ADD COLUMN erased_through INTEGER NOT NULL DEFAULT 0')
        if manage_intervals:
            heartbeat = db.execute("SELECT name FROM sqlite_master WHERE name='receiver_runtime'").fetchone()
            previous = db.execute('SELECT last_poll FROM receiver_runtime WHERE id=1').fetchone() if heartbeat else None
            db.execute('UPDATE observation_intervals SET end_at=MAX(start_at,?) WHERE end_at IS NULL',
                       (previous[0] if previous else int(time.time()),))
        for account, owner in routes.items():
            self.ensure(account, owner)
            if manage_intervals:
                connection = db.execute('SELECT MAX(enabled) FROM connections WHERE account_id=?',(account,)).fetchone()[0]
                self.observe(account,bool(connection))
        db.commit()

    def ensure(self, account, owner):
        existing=self.db.execute('SELECT owner_id FROM account_state WHERE account_id=?',(account,)).fetchone()
        if existing and existing[0]!=owner:
            raise ValueError('Владелец аккаунта в конфигурации отличается от сохранённого. Требуется явный перенос истории; автоматическая передача запрещена.')
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='business_chat_stats'").fetchone():
            mismatch=self.db.execute('SELECT 1 FROM business_chat_stats WHERE account_id=? AND owner_id<>? LIMIT 1',(account,owner)).fetchone()
            if mismatch:
                raise ValueError('История аккаунта принадлежит другому владельцу. Проверьте маршруты до запуска.')
        self.db.execute('INSERT OR IGNORE INTO account_state(account_id,owner_id,since) VALUES(?,?,?)',
                        (account, owner, int(time.time())))
        self.db.commit()

    def observe(self, account, enabled):
        now=int(time.time())
        changed=False
        if enabled and self.allows(account):
            if not self.db.execute('SELECT 1 FROM observation_intervals WHERE account_id=? AND end_at IS NULL',(account,)).fetchone():
                self.db.execute('INSERT OR REPLACE INTO observation_intervals VALUES(?,?,NULL)',(account,now))
                changed=True
        else:
            changed=bool(self.db.execute('UPDATE observation_intervals SET end_at=? WHERE account_id=? AND end_at IS NULL',(now,account)).rowcount)
        if changed:
            owner=self.routes.get(account)
            if owner is not None:
                cache_revision.bump(self.db, owner, commit=False)
        self.db.commit()

    def allows(self, account, event_at=None):
        """Event and interval timestamps are seconds; cutoff is administrative milliseconds."""
        row = self.db.execute('SELECT * FROM account_state WHERE account_id=?', (account,)).fetchone()
        if not row or not row['collecting'] or account not in self.routes:
            return False
        if event_at is None:
            return True
        return event_at >= row['since'] and bool(self.db.execute(
            'SELECT 1 FROM observation_intervals WHERE account_id=? AND start_at<=? '
            'AND (end_at IS NULL OR ?<end_at) LIMIT 1', (account,event_at,event_at)).fetchone())

    def erasing(self, owner):
        return owner in getattr(self, '_erasing', ())

    def collection(self, owner, enabled):
        if enabled and self.erasing(owner):
            raise RuntimeError('Стирание данных ещё выполняется. Повтори действие через несколько секунд.')
        now = int(time.time())
        tracker=getattr(self,'growth',None)
        if enabled and tracker is not None:
            tracker.resume(owner)
        for account, destination in self.routes.items():
            if destination == owner: self.ensure(account, owner)
        accounts = [r[0] for r in self.db.execute('SELECT account_id FROM account_state WHERE owner_id=?',(owner,))]
        for account in accounts:
            self.db.execute('UPDATE account_state SET collecting=?,cutoff=?,since=CASE WHEN ? AND erased_through>0 AND last_event IS NULL THEN ? ELSE since END WHERE account_id=?',
                            (int(enabled), int(time.time()*1000), int(enabled), now, account))
            self.db.execute('INSERT OR REPLACE INTO business_stats_progress VALUES(?,?)', (f'continuous_{account}', now))
            enabled_connection=self.db.execute('SELECT MAX(enabled) FROM connections WHERE account_id=?',(account,)).fetchone()[0]
            self.observe(account, bool(enabled and enabled_connection))
        cache_revision.bump(self.db, owner, commit=False)
        self.db.commit()

    def notifications(self, owner, event, own=None):
        row = self.db.execute('SELECT * FROM notification_preferences WHERE owner_id=?', (owner,)).fetchone()
        return not row or (not row['paused'] and (own is not False or row['peers']) and (event not in ('edit', 'delete') or row['edits' if event == 'edit' else 'deletions']))

    def _erase_prepare(self, owner, stamp):
        stamp = int(time.time()*1000) if stamp is None else stamp
        guard = getattr(self, 'erasure_guard', None)
        if guard:
            guard.record(owner, stamp)
        tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        accounts = [r[0] for r in self.db.execute('SELECT account_id FROM account_state WHERE owner_id=?',(owner,))]
        account_connections = {
            account: [r[0] for r in self.db.execute('SELECT connection_id FROM connections WHERE account_id=?', (account,))]
            for account in accounts
        } if 'connections' in tables else {}
        photo_paths = ([r[0] for r in self.db.execute('SELECT local_path FROM profile_photos WHERE owner_id=? AND local_path IS NOT NULL',(owner,))]
                       if 'profile_photos' in tables else [])
        now = int(time.time())
        with self.db:
            for account in accounts:
                self.db.execute(
                    'UPDATE account_state SET collecting=0,cutoff=MAX(cutoff,?) WHERE account_id=?',
                    (stamp, account))
                if 'business_stats_progress' in tables:
                    self.db.execute('INSERT OR REPLACE INTO business_stats_progress VALUES(?,?)', (f'continuous_{account}', now))
                self.db.execute('UPDATE observation_intervals SET end_at=? WHERE account_id=? AND end_at IS NULL', (now, account))
            tracker = getattr(self,'growth',None)
            if tracker is not None:
                tracker.erase(owner)
            self._erase_volatile(owner, accounts, tables)
            if photo_paths and 'profile_photo_cleanup' in tables:
                for raw in photo_paths:
                    if not self.db.execute('SELECT 1 FROM profile_photos WHERE local_path=?', (raw,)).fetchone():
                        self.db.execute('INSERT OR IGNORE INTO profile_photo_cleanup(path) VALUES(?)', (raw,))
        return stamp, now, accounts, account_connections, photo_paths, tables

    def _erase_volatile(self, owner, accounts, tables):
        """Small owner-scoped tables are re-cleared in finalize to catch writes racing with yielded batches."""
        for table in self.VOLATILE_OWNER_TABLES:
            if table in tables:
                self.db.execute(f'DELETE FROM {table} WHERE owner_id=?', (owner,))
        if 'outbox' in tables:
            self.db.execute('DELETE FROM outbox WHERE recipient_id=?', (owner,))
        if 'business_stats_ui' in tables:
            self.db.execute('DELETE FROM business_stats_ui WHERE actor_id IN (SELECT account_id FROM account_state WHERE owner_id=?)', (owner,))
        for table in self.VOLATILE_RECIPIENT_TABLES:
            if table in tables:
                self.db.execute(f'DELETE FROM {table} WHERE recipient_id=?', (owner,))

    @staticmethod
    def _erase_targets(owner, accounts, account_connections, tables):
        targets = []
        connection_set = set()
        for account in accounts:
            conns = account_connections.get(account, ())
            connection_set.update(conns)
            for connection in conns:
                for table in ('messages', 'message_versions', 'business_stats_seen', 'business_stats_events', 'business_self_deletions'):
                    if table in tables:
                        targets.append((table, 'connection_id=?', (connection,)))
            if 'business_stats_events' in tables:
                targets.append(('business_stats_events', 'connection_id=?', (f'nyan-export:{account}',)))
            for table in ('business_chat_stats', 'business_stats_days', 'business_stats_words', 'business_stats_daily',
                          'business_stats_chat_metrics', 'business_stats_side_words', 'business_mutes',
                          'business_avatar_cache', 'observation_intervals', 'business_stats_imported', 'business_stats_seen'):
                if table in tables:
                    targets.append((table, 'account_id=?', (account,)))
            for table in ('business_history_seeds', 'business_seed_origins'):
                if table in tables:
                    targets.append((table, 'account_id=? OR source_account_id=?', (account, account)))
            if 'business_import_sources' in tables:
                targets.append(('business_import_sources', 'account_id=?', (account,)))
        if 'archive_messages' in tables:
            if 'archive_versions' in tables:
                targets.append(('archive_versions', 'entry_id IN (SELECT id FROM archive_messages WHERE owner_id=?)', (owner,)))
            targets.append(('archive_messages', 'owner_id=?', (owner,)))
        if 'outbox' in tables:
            targets.append(('outbox', 'recipient_id=?', (owner,)))
        for table in ('broadcast_recipients', 'broadcast_optouts', 'subscription_notices'):
            if table in tables:
                targets.append((table, 'owner_id=?', (owner,)))
        if 'incoming_updates' in tables:
            for account in accounts:
                targets.append(('incoming_updates', 'scope_account=?', (account,)))
            for connection in sorted(connection_set):
                targets.append(('incoming_updates', 'scope_connection=?', (connection,)))
            control_ids = sorted({owner, *accounts})
            placeholders = ','.join('?' for _ in control_ids)
            targets.append((
                'incoming_updates',
                f"scope_account IS NULL AND lane LIKE 'control:%' AND CAST(substr(lane, 9) AS INTEGER) IN ({placeholders})",
                tuple(control_ids),
            ))
        return targets

    def _erase_finalize(self, owner, stamp, now, photo_paths, tables):
        accounts = [r[0] for r in self.db.execute('SELECT account_id FROM account_state WHERE owner_id=?', (owner,))]
        with self.db:
            # Anything written while erase_async yielded between batches must not survive the barrier.
            self._erase_volatile(owner, accounts, tables)
            self.db.execute(
                'UPDATE account_state SET erased_through=MAX(erased_through,?),last_event=NULL,since=? WHERE owner_id=?',
                (stamp, now, owner),
            )
            cache_revision.bump(self.db, owner, commit=False)
        photo_root = Path(os.getenv('PROFILE_DATA_DIR','profile_data')).resolve()
        has_cleanup = 'profile_photo_cleanup' in tables
        for raw in photo_paths:
            path = Path(raw).resolve()
            if path.is_relative_to(photo_root) and not self.db.execute('SELECT 1 FROM profile_photos WHERE local_path=?',(raw,)).fetchone():
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    continue
                if has_cleanup:
                    self.db.execute('DELETE FROM profile_photo_cleanup WHERE path=?', (raw,))
        if has_cleanup and photo_paths:
            self.db.commit()

    def erase(self, owner, inbox, stamp=None):
        """Keep a collection barrier; neither backfill nor queued events can recreate erased data."""
        self._erasing.add(owner)
        try:
            stamp, now, accounts, account_connections, photo_paths, tables = self._erase_prepare(owner, stamp)
            for table, where, args in self._erase_targets(owner, accounts, account_connections, tables):
                delete_batches_sync(self.db, table, where, args, batch_size=ERASE_BATCH_SIZE)
            self._erase_finalize(owner, stamp, now, photo_paths, tables)
        finally:
            self._erasing.discard(owner)

    async def erase_async(self, owner, inbox, stamp=None):
        """Async batched erasure yielding between committed batches."""
        self._erasing.add(owner)
        try:
            # Publish the invalidation before yielding so cached statistics cannot be served mid-erase.
            cache_revision.bump(self.db, owner)
            stamp, now, accounts, account_connections, photo_paths, tables = self._erase_prepare(owner, stamp)
            for table, where, args in self._erase_targets(owner, accounts, account_connections, tables):
                await delete_batches(self.db, table, where, args, batch_size=ERASE_BATCH_SIZE)
            self._erase_finalize(owner, stamp, now, photo_paths, tables)
        finally:
            self._erasing.discard(owner)

    def states(self, owner):
        result = []
        for account, destination in self.routes.items():
            if destination != owner:
                continue
            row = self.db.execute('SELECT * FROM account_state WHERE account_id=?', (account,)).fetchone()
            connection = self.db.execute('SELECT MAX(enabled) FROM connections WHERE account_id=?', (account,)).fetchone()[0]
            result.append(dict(account_id=account, since=row['since'] if row else None,
                last_event=row['last_event'] if row else None,
                state='paused' if row and not row['collecting'] else 'not_connected' if connection is None else
                      'disconnected' if not connection else 'waiting' if not row or not row['last_event'] else 'connected'))
        return result
