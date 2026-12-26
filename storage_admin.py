"""Offline backup/restore utility. Never prints credentials and never overwrites a DB."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time
from dotenv import dotenv_values
from message_crypto import MessageCipher
from encrypted_backup import restore_backup
from business_tools.backup import backup_database
from erasure_guard import ErasureGuard
from reliable import AtomicConnection, DurableInbox
from product_state import ProductState
from access_control import AccessManager
from business_tools.repository import BusinessToolsRepository
from profile_monitor.repository import ProfileRepository
from sqlite_pragmas import configure_sqlite


def quarantine_restored(db, settings, cipher, guard, target, photo_data_dir=None, now_ms=None):
    """Migrate a restored snapshot and quarantine every old permission, session, send and broadcast."""
    configured_routes = {}
    for prefix in ('MY', 'SECOND'):
        destination = settings.get(prefix + '_CHAT_ID')
        for account in (settings.get(prefix + '_ACCOUNT_IDS') or '').split(','):
            if account.strip() and destination:
                configured_routes[int(account.strip())] = int(destination)
    # Ownership map for repository migration, including copies made before lifecycle tables existed.
    routes = dict(configured_routes)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'connections' in tables:
        for row in db.execute('SELECT account_id,recipient_id FROM connections'):
            routes.setdefault(row[0], row[1] or row[0])
    stats_owners = {}
    if 'business_chat_stats' in tables:
        for row in db.execute('SELECT DISTINCT account_id,owner_id FROM business_chat_stats'):
            stats_owners[row[0]] = row[1]
            routes[row[0]] = row[1]
    BusinessToolsRepository(db, routes, message_cipher=cipher).migrate()
    ProfileRepository(db).migrate()
    inbox = DurableInbox(db, cipher)
    # Old permissions, sessions, pending sends and active broadcasts must never come alive from a snapshot.
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    with db:
        for table in ('invited_accounts', 'public_accounts', 'outbox', 'incoming_updates', 'broadcast_recipients'):
            if table in tables:
                db.execute(f'DELETE FROM {table}')
        if 'broadcast_jobs' in tables:
            db.execute("UPDATE broadcast_jobs SET status='cancelled',finished_at=COALESCE(finished_at,?),updated_at=?,"
                       "last_error=COALESCE(last_error,'restore_quarantine') WHERE status IN ('draft','running','paused')",
                       (now_ms, now_ms))
        for table in ('web_sessions', 'web_login_challenges', 'admin_sessions', 'admin_nonces'):
            if table in tables:
                db.execute(f'DELETE FROM {table}')
        if 'account_state' in tables:
            db.execute('UPDATE account_state SET collecting=0,cutoff=?', (now_ms,))
        if 'connections' in tables:
            db.execute('UPDATE connections SET enabled=0,recipient_id=0')
        if 'profile_watchers' in tables:
            db.execute('UPDATE profile_watchers SET enabled=0')
        db.execute('CREATE TABLE IF NOT EXISTS initial_access_seeds(user_id INTEGER PRIMARY KEY)')
        configured = settings.get('MTPROTO_ALLOWED_USER_IDS') or ''
        for value in configured.replace(',', ' ').split():
            db.execute('INSERT OR IGNORE INTO initial_access_seeds VALUES(?)', (int(value),))
    # Build access/product state only from clean configured routes after the quarantine deletes:
    # old invitations stay revoked and never seed account_state rows.
    clean_routes = {account: stats_owners.get(account, destination)
                    for account, destination in configured_routes.items()}
    AccessManager(db, clean_routes, {}, set(clean_routes))
    product = ProductState(db, clean_routes)
    with db:
        # ProductState may have just created account_state rows (legacy snapshot): keep them paused.
        db.execute('UPDATE account_state SET collecting=0,cutoff=MAX(cutoff,?)', (now_ms,))
    # Replaying the erasure ledger must not unlink live profile photos during a restore.
    photo_root = (Path(photo_data_dir).expanduser().resolve() if photo_data_dir
                  else Path(target).with_name(Path(target).name + '.profile-data'))
    previous_profile_dir = os.environ.get('PROFILE_DATA_DIR')
    os.environ['PROFILE_DATA_DIR'] = str(photo_root)
    try:
        guard.apply(product, inbox)
    finally:
        if previous_profile_dir is None:
            os.environ.pop('PROFILE_DATA_DIR', None)
        else:
            os.environ['PROFILE_DATA_DIR'] = previous_profile_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['backup','restore','inbox-list','inbox-retry'])
    parser.add_argument('--update-id', type=int, help='Quarantined update to retry; stop the bot first')
    parser.add_argument('--source', help='Encrypted backup for restore')
    parser.add_argument('--target', help='New, nonexistent SQLite path for restore')
    parser.add_argument('--ledger', help='Newest erasure-guard.aes, stored separately from backups')
    parser.add_argument('--profile-data-dir', help='Isolated PROFILE_DATA_DIR for erasure photo cleanup during restore '
                        '(default: <target>.profile-data next to the restored file, so live photos are never touched)')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    env = root/'.env'
    cipher = MessageCipher.from_env(env)
    settings = dotenv_values(env)
    db_path = Path(settings.get('DB_PATH') or 'messages.sqlite3')
    if not db_path.is_absolute(): db_path = root/db_path
    if args.action in ('inbox-list','inbox-retry'):
        if not db_path.is_file():parser.error('Database does not exist')
        with closing(sqlite3.connect(db_path,factory=AtomicConnection,timeout=15)) as db:
            configure_sqlite(db)
            db.row_factory=sqlite3.Row
            inbox=DurableInbox(db,cipher)
            if args.action=='inbox-retry':
                if args.update_id is None:parser.error('--update-id is required')
                inbox.retry(args.update_id)
                print('Update queued for retry:',args.update_id)
            else:
                for row in db.execute('SELECT update_id,attempts,last_error,quarantined_at FROM incoming_updates WHERE quarantined_at IS NOT NULL ORDER BY update_id LIMIT 100'):
                    print(dict(row))
                print('Health:',inbox.health())
        return
    if args.action == 'backup':
        if not db_path.is_file(): parser.error('Database does not exist')
        guard = ErasureGuard(db_path.with_name('erasure-guard.aes'),cipher)
        with closing(sqlite3.connect(db_path,timeout=15)) as db:
            configure_sqlite(db)
            guard.initialize(db, allow_empty=os.getenv('ALLOW_EMPTY_ERASURE_LEDGER')=='1')
            result = backup_database(db,'regular',cipher=cipher)
        # Only regular snapshots are pruned, never migration copies or arbitrary files.
        for path in result.parent.glob(db_path.stem+'-regular-*.sqlite3.aes'):
            if path.stat().st_mtime < time.time()-7*86400: path.unlink()
        print('Encrypted backup verified:',result)
    else:
        if not args.source or not args.target or not args.ledger:
            parser.error('restore requires --source, --target and --ledger')
        guard = ErasureGuard(args.ledger,cipher)
        if not guard.path.is_file(): parser.error('Newest erasure ledger is required')
        guard.read()  # authenticate before creating anything
        target = Path(args.target).resolve()
        restore_backup(args.source,target,cipher)
        db=None
        try:
            db = sqlite3.connect(target,factory=AtomicConnection,timeout=15)
            configure_sqlite(db)
            db.row_factory=sqlite3.Row
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Restore integrity check failed')
            quarantine_restored(db, settings, cipher, guard, target, photo_data_dir=args.profile_data_dir)
            db.close()
            os.chmod(target,0o600)
        except BaseException:
            if db is not None:db.close()
            target.unlink(missing_ok=True)
            raise
        print('Restore verified and quarantined. Reissue invitations and reconnect accounts explicitly:',target)


if __name__ == '__main__':
    main()
