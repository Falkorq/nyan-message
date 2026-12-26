"""Automatic peer history: bounded transactions and explicit partial provenance.

Cross-account message IDs are not identities. Match timestamp/author/content
signatures with multiplicity; preserve opaque legacy aggregates. No bodies or
whole overlapping daily/word totals are copied.
"""
import asyncio
import json
import sqlite3
import time
from . import cache_revision

SEED_CONNECTION_PREFIX = 'seed:'
BATCH_SIZE = 25


def migrate(db):
    db.executescript('''
      DROP INDEX IF EXISTS business_seed_signature;
      CREATE TABLE IF NOT EXISTS business_history_seeds(
        account_id INTEGER NOT NULL,chat_id INTEGER NOT NULL,source_account_id INTEGER NOT NULL,
        seeded_at INTEGER NOT NULL,messages INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(account_id,chat_id));
      CREATE TABLE IF NOT EXISTS business_import_sources(
        account_id INTEGER NOT NULL,chat_id INTEGER NOT NULL,imported_at INTEGER NOT NULL,
        PRIMARY KEY(account_id,chat_id));
      CREATE TABLE IF NOT EXISTS peer_seed_consents(
        owner_id INTEGER PRIMARY KEY,granted_at INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS business_seed_origins(
        account_id INTEGER NOT NULL,chat_id INTEGER NOT NULL,source_account_id INTEGER NOT NULL,
        source_connection TEXT NOT NULL,source_message INTEGER NOT NULL,
        target_connection TEXT,target_message INTEGER,
        PRIMARY KEY(account_id,chat_id,source_account_id,source_connection,source_message));
      CREATE INDEX IF NOT EXISTS business_seed_target
        ON business_seed_origins(account_id,chat_id,target_connection,target_message);
      CREATE INDEX IF NOT EXISTS business_seen_seed_cursor
        ON business_stats_seen(account_id,chat_id)
        WHERE counted=1 AND detailed=1 AND fingerprint IS NOT NULL;
    ''')
    columns={r[1] for r in db.execute('PRAGMA table_info(business_history_seeds)')}
    for name,kind in [('cursor','INTEGER NOT NULL DEFAULT 0'),('state',"TEXT NOT NULL DEFAULT 'legacy'"),
                      ('reason',"TEXT NOT NULL DEFAULT ''"),('words_cursor','INTEGER NOT NULL DEFAULT 0'),
                      ('words_key',"TEXT NOT NULL DEFAULT ''"),
                      ('words_state',"TEXT NOT NULL DEFAULT 'unavailable'"),('words_eligible','INTEGER NOT NULL DEFAULT 0')]:
        if name not in columns:db.execute(f'ALTER TABLE business_history_seeds ADD COLUMN {name} {kind}')
    db.commit()


def grant_consent(db, owner_id, now=None):
    """Explicit opt-in: allow importing users to seed this owner's side of a personal chat."""
    db.execute('CREATE TABLE IF NOT EXISTS peer_seed_consents(owner_id INTEGER PRIMARY KEY,granted_at INTEGER NOT NULL)')
    db.execute('INSERT OR IGNORE INTO peer_seed_consents VALUES(?,?)', (int(owner_id), int(time.time()) if now is None else int(now)))
    db.commit()


def revoke_consent(db, owner_id):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='peer_seed_consents'").fetchone():
        return
    db.execute('DELETE FROM peer_seed_consents WHERE owner_id=?', (int(owner_id),))
    db.commit()


def consented(repository, owner_id):
    try:
        return repository.db.execute('SELECT 1 FROM peer_seed_consents WHERE owner_id=?', (int(owner_id),)).fetchone() is not None
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc).lower():
            return False
        raise


def _source_has_import(repository, source, peer):
    return repository.db.execute(
        'SELECT 1 FROM business_stats_imported WHERE account_id=? AND chat_id=? '
        'UNION ALL SELECT 1 FROM business_import_sources WHERE account_id=? AND chat_id=? LIMIT 1',
        (source,peer,source,peer)).fetchone() is not None


def pairs(repository, owner):
    accounts=repository.check_account(owner)
    if not accounts:return []
    marks=','.join('?' for _ in accounts)
    return repository.db.execute(
        'SELECT account_id,chat_id FROM business_import_sources WHERE chat_id IN ('+marks+') '
        'UNION SELECT account_id,chat_id FROM business_stats_imported WHERE chat_id IN ('+marks+')',
        (*accounts,*accounts)).fetchall()


def seed_for_import(repository, importer_account, peer_id, now=None):
    owner=repository.routes.get(peer_id)
    if owner is None or peer_id==importer_account:return 0
    return seed_chat(repository,owner,peer_id,importer_account,importer_account,now)


def ensure_peer_seed(repository, owner_id, account_id, chat_id, now=None):
    if account_id==chat_id or not _source_has_import(repository,chat_id,account_id):return 0
    return seed_chat(repository,owner_id,account_id,chat_id,chat_id,now)


def ensure_peer_seeds(repository, owner_id, now=None):
    return sum(seed_chat(repository,owner_id,peer,source,source,now)
               for source,peer in pairs(repository,owner_id) if source!=peer)


async def prepare_peer_seeds(repository, owner_id, *, stop=None, live_routes=None):
    """Resume committed batches. Never hold a transaction across an await."""
    db = repository.db
    for source, peer in pairs(repository, owner_id):
        if source == peer:
            continue
        retries = 0
        while not (stop and stop.is_set()):
            try:
                # On the dedicated WAL connection a deferred transaction pins
                # the lifecycle checks and the write to one snapshot. A racing
                # erase or live event invalidates that snapshot; retry afresh.
                with db:
                    if live_routes is not None:
                        db.execute('BEGIN')
                        if live_routes.get(peer) != owner_id or live_routes.get(source) != repository.routes.get(source):
                            break
                    lifecycle = db.execute('SELECT collecting,erased_through FROM account_state WHERE account_id=?', (peer,)).fetchone()
                    if (repository.routes.get(peer) != owner_id or repository.routes.get(source) is None
                            or (lifecycle and (not lifecycle[0] or lifecycle[1]))
                            or not _source_has_import(repository, source, peer)):
                        break
                    seed_chat(repository, owner_id, peer, source, source)
                retries = 0
            except sqlite3.OperationalError as exc:
                if live_routes is None or (getattr(exc, 'sqlite_errorcode', 0) & 255) != sqlite3.SQLITE_BUSY or retries >= 5:
                    raise
                retries += 1
                await asyncio.sleep(.025 * retries)
                continue
            status = db.execute('SELECT state,words_state FROM business_history_seeds WHERE account_id=? AND chat_id=?',
                                (peer,source)).fetchone()
            await asyncio.sleep(.01 if live_routes is not None and status and 'pending' in tuple(status) else 0)
            if not status or 'pending' not in tuple(status):
                break


def seed_chat(repository, owner_id, account_id, chat_id, source_account_id, now=None):
    db=repository.db
    repository.check_account(owner_id,account_id)
    repository.check_chat_owner(owner_id,account_id,chat_id)
    if repository.routes.get(source_account_id) is None or not _source_has_import(repository,source_account_id,account_id):return 0
    # Unverified export JSON from another owner must never inject history into this account
    # unless the owner explicitly opted in to peer-import seeding.
    if repository.routes.get(source_account_id) != owner_id and not consented(repository, owner_id):
        return 0
    lifecycle=db.execute('SELECT collecting,erased_through FROM account_state WHERE account_id=?',(account_id,)).fetchone()
    if lifecycle and (not lifecycle['collecting'] or lifecycle['erased_through']):return 0
    now=int(time.time()) if now is None else int(now)
    with db:
        saved=db.execute('SELECT * FROM business_history_seeds WHERE account_id=? AND chat_id=?',(account_id,chat_id)).fetchone()
        cursor=saved['cursor'] if saved else 0
        reason=saved['reason'] if saved else ''
        target=db.execute('SELECT total_messages FROM business_chat_stats WHERE account_id=? AND chat_id=?',(account_id,chat_id)).fetchone()
        words_eligible=saved['words_eligible'] if saved else int(not target or not target[0])
        if db.execute("SELECT 1 FROM business_stats_seen WHERE account_id=? AND chat_id=? AND counted=1 AND connection_id NOT LIKE 'seed:%' LIMIT 1",
                      (account_id,chat_id)).fetchone():words_eligible=0
        detailed=db.execute('SELECT COUNT(*) FROM business_stats_seen WHERE account_id=? AND chat_id=? AND counted=1 AND detailed=1',
                             (account_id,chat_id)).fetchone()[0]
        if target and target[0]>detailed:
            reason='target_legacy_aggregates'
            db.execute('INSERT INTO business_history_seeds(account_id,chat_id,source_account_id,seeded_at,state,reason) '
                       "VALUES(?,?,?,?,'partial',?) ON CONFLICT(account_id,chat_id) DO UPDATE SET state='partial',reason=excluded.reason,words_state='unavailable'",
                       (account_id,chat_id,source_account_id,now,reason))
            return 0
        # Continue a running pass in rowid order. Recheck the whole pair at
        # the end so late details for earlier rows cannot be skipped.
        def next_rows(after=None):
            cutoff = 'AND s.rowid>?' if after is not None else ''
            args = (source_account_id,account_id) + ((after,) if after is not None else ())
            return db.execute(f'SELECT s.rowid AS source_rowid,s.* FROM business_stats_seen s '
                f"WHERE s.account_id=? AND s.chat_id=? {cutoff} AND counted=1 AND detailed=1 AND fingerprint IS NOT NULL AND connection_id NOT LIKE 'seed:%' "
                'AND NOT EXISTS(SELECT 1 FROM business_seed_origins o WHERE o.account_id=? AND o.chat_id=? '
                'AND o.source_account_id=s.account_id AND o.source_connection=s.connection_id AND o.source_message=s.message_id) '
                'ORDER BY s.rowid LIMIT ?', (*args,account_id,chat_id,BATCH_SIZE+1)).fetchall()

        if saved and saved['state']=='pending' and cursor:
            rows=next_rows(cursor)
            if len(rows)<=BATCH_SIZE:
                rows=next_rows()
        else:
            rows=next_rows()
        inserted=0
        for row in rows[:BATCH_SIZE]:
            cursor=row['source_rowid']
            origin=(account_id,chat_id,source_account_id,row['connection_id'],row['message_id'])
            if not row['detailed'] or not row['sent_at'] or not row['fingerprint']:
                reason='source_missing_details'
                db.execute('INSERT OR IGNORE INTO business_seed_origins VALUES(?,?,?,?,?,NULL,NULL)',origin)
                continue
            if db.execute('SELECT 1 FROM business_seed_origins WHERE account_id=? AND chat_id=? AND source_account_id=? '
                          'AND source_connection=? AND source_message=?',origin).fetchone():continue
            side={'o':'p','p':'o'}.get(row['side'])
            if side is None:
                reason='source_missing_side'
                db.execute('INSERT OR IGNORE INTO business_seed_origins VALUES(?,?,?,?,?,NULL,NULL)',origin)
                continue
            match=db.execute('SELECT connection_id,message_id,chars FROM business_stats_seen t WHERE account_id=? AND chat_id=? '
                'AND sent_at=? AND side=? AND (identity_fingerprint=? OR fingerprint=?) AND kind=? AND detailed=1 AND counted=1 '
                'AND NOT EXISTS(SELECT 1 FROM business_seed_origins o WHERE o.account_id=t.account_id AND o.chat_id=t.chat_id '
                'AND o.target_connection=t.connection_id AND o.target_message=t.message_id) '
                'ORDER BY connection_id,message_id LIMIT 1',
                (account_id,chat_id,row['sent_at'],side,row['identity_fingerprint'],row['fingerprint'],row['kind'])).fetchone()
            if match:
                connection,mid=match[0],match[1]
                if match['chars']!=row['chars']:reason='overlap_metrics_differ'
                if row['kind']!='text':reason='media_identity_not_shared'
            else:
                ambiguous=db.execute('SELECT 1 FROM business_stats_seen WHERE account_id=? AND chat_id=? AND sent_at=? '
                    'AND side=? AND chars=? AND kind=? AND detailed=1 AND counted=1 '
                    'AND (? IS NULL OR identity_fingerprint IS NULL) LIMIT 1',
                    (account_id,chat_id,row['sent_at'],side,row['chars'],row['kind'],row['identity_fingerprint'])).fetchone()
                if ambiguous:
                    reason='ambiguous_legacy_identity'
                    db.execute('INSERT INTO business_seed_origins VALUES(?,?,?,?,?,NULL,NULL)',origin)
                    continue
                connection=f'seed:{source_account_id}:{account_id}'
                mid=min(0,db.execute('SELECT COALESCE(MIN(message_id),0) FROM business_stats_seen WHERE connection_id=? AND chat_id=?',
                                    (connection,chat_id)).fetchone()[0])-1
                db.execute('INSERT INTO business_stats_seen(connection_id,chat_id,message_id,observed_at,account_id,counted,deleted_at,edits) '
                           'VALUES(?,?,?,?,?,0,?,?)',(connection,chat_id,mid,now,account_id,row['deleted_at'],row['edits']))
                record=dict(chat_id=chat_id,sender_id=account_id if side=='o' else chat_id,
                            sent_at=row['sent_at'],type=row['kind'],metadata={'duration':row['duration']},
                            _stats_metrics=dict(chars=row['chars'],words={},fingerprint=row['fingerprint'],identity=row['identity_fingerprint']))
                repository.record_message(connection,account_id,owner_id,mid,record,commit=False)
                db.execute('UPDATE business_chat_stats SET first_observed_at=0 WHERE account_id=? AND chat_id=?',(account_id,chat_id))
                inserted+=1
            db.execute('INSERT INTO business_seed_origins VALUES(?,?,?,?,?,?,?)',(*origin,connection,mid))
        # The source completeness check is needed only when finalizing.
        if len(rows)<=BATCH_SIZE:
            source_total=db.execute('SELECT total_messages FROM business_chat_stats WHERE account_id=? AND chat_id=?',(source_account_id,account_id)).fetchone()
            source_details=db.execute("SELECT COUNT(*) FROM business_stats_seen WHERE account_id=? AND chat_id=? AND counted=1 AND detailed=1 AND fingerprint IS NOT NULL AND sent_at IS NOT NULL AND side IN ('o','p') AND connection_id NOT LIKE 'seed:%'",
                                      (source_account_id,account_id)).fetchone()[0]
            if source_total and source_total[0]>source_details:reason='source_legacy_aggregates'
        status='pending' if len(rows)>BATCH_SIZE else 'partial' if reason else 'complete'
        if not rows and saved and saved['state']==status and saved['reason']==reason and saved['words_state']!='pending':return 0
        words_state=saved['words_state'] if saved else 'waiting' if words_eligible else 'unavailable'
        if words_state=='waiting' and status!='pending':words_state='pending' if words_eligible and status=='complete' else 'unavailable'
        if not words_eligible and words_state=='pending':words_state='partial'
        db.execute('INSERT INTO business_history_seeds(account_id,chat_id,source_account_id,seeded_at,messages,cursor,state,reason,words_eligible,words_state) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(account_id,chat_id) DO UPDATE SET seeded_at=excluded.seeded_at,'
                   'messages=messages+excluded.messages,cursor=excluded.cursor,state=excluded.state,reason=excluded.reason,'
                   'words_eligible=excluded.words_eligible,words_state=excluded.words_state',
                   (account_id,chat_id,source_account_id,now,inserted,cursor,status,reason,words_eligible,words_state))
        if words_state=='pending':_copy_word_batch(db,account_id,chat_id,source_account_id)
        cache_revision.bump(db, owner_id, commit=False)
        return inserted


def _copy_word_batch(db,account,chat,source):
    """Full initial empty-recipient snapshot only; never add overlapping words."""
    words_key=db.execute('SELECT words_key FROM business_history_seeds WHERE account_id=? AND chat_id=?',(account,chat)).fetchone()[0]
    if words_key:
        day,side,word=json.loads(words_key)
        rows=db.execute('SELECT * FROM business_stats_side_words WHERE account_id=? AND chat_id=? AND (day,side,word)>(?,?,?) '
                        'ORDER BY day,side,word LIMIT 101',(source,account,day,side,word)).fetchall()
    else:
        rows=db.execute('SELECT * FROM business_stats_side_words WHERE account_id=? AND chat_id=? '
                        'ORDER BY day,side,word LIMIT 101',(source,account)).fetchall()
    for row in rows[:100]:
        side={'o':'p','p':'o'}[row['side']]
        db.execute('INSERT INTO business_stats_side_words VALUES(?,?,?,?,?,?) ON CONFLICT(account_id,chat_id,day,side,word) '
                   'DO UPDATE SET count=count+excluded.count',(account,chat,row['day'],side,row['word'],row['count']))
        db.execute('INSERT INTO business_stats_words VALUES(?,?,?,?) ON CONFLICT(account_id,chat_id,word) '
                   'DO UPDATE SET count=count+excluded.count',(account,chat,row['word'],row['count']))
    last=rows[min(len(rows),100)-1] if rows else None
    next_key=json.dumps([last['day'],last['side'],last['word']]) if last else words_key
    db.execute('UPDATE business_history_seeds SET words_key=?,words_state=? WHERE account_id=? AND chat_id=?',
               (next_key,'pending' if len(rows)>100 else 'snapshot',account,chat))
