"""Legacy storm buffering kept only to drain rows from older builds.

New deletions/edits are never buffered or collapsed into digests: every event
is enqueued and delivered individually by app.enqueue/outbox_worker.
"""
import json

STORM_WINDOW = 180
STORM_THRESHOLD = 5
STORM_QUIET = 30
STORM_LIMIT = 15
STORM_MAX_WAIT = 120


def migrate(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS notification_storm(
        outbox_id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL,account_id INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,at INTEGER NOT NULL,buffered INTEGER NOT NULL);
      CREATE INDEX IF NOT EXISTS storm_chat ON notification_storm(owner_id,account_id,chat_id,at);
      CREATE TABLE IF NOT EXISTS unseen_deletions(
        owner_id INTEGER NOT NULL,account_id INTEGER NOT NULL,chat_id INTEGER NOT NULL,
        last_at INTEGER NOT NULL,PRIMARY KEY(owner_id,account_id,chat_id));
    ''')


def observe(db, row_id, owner, payload, now):
    if payload.get('event') not in ('edit', 'delete') or payload.get('digest') or payload.get('unseen_count'):
        return
    record = payload.get('old') or {}
    if record.get('chat_id') is None:
        return
    # Tables are initialized at startup; never executescript inside the inbox transaction.
    scope = (owner, payload['account_id'], record['chat_id'])
    db.execute('DELETE FROM notification_storm WHERE at<? AND buffered=0', (now-STORM_WINDOW,))
    count = db.execute('SELECT COUNT(*) FROM notification_storm WHERE owner_id=? AND account_id=? AND chat_id=? AND at>=?', (*scope, now-STORM_WINDOW)).fetchone()[0]
    buffered = count + 1 >= STORM_THRESHOLD
    db.execute('INSERT INTO notification_storm VALUES(?,?,?,?,?,?)', (row_id, *scope, now, int(buffered)))
    if buffered:
        # Only pending members delay; the first four events remain immediately eligible.
        rows = db.execute('SELECT outbox_id,at FROM notification_storm WHERE owner_id=? AND account_id=? AND chat_id=? AND buffered=1 ORDER BY at,outbox_id', scope).fetchall()
        deadline = now if len(rows)>=STORM_LIMIT else min(now+STORM_QUIET, rows[0]['at']+STORM_MAX_WAIT)
        db.executemany('UPDATE outbox SET retry_at=?,deferred=1 WHERE id=?', [(deadline,r['outbox_id']) for r in rows])
        if len(rows)>=STORM_LIMIT:
            flush_due(db, now)


def flush_due(db, now):
    groups = db.execute('SELECT s.owner_id,s.account_id,s.chat_id FROM notification_storm s JOIN outbox o ON o.id=s.outbox_id WHERE s.buffered=1 AND o.failed=0 GROUP BY s.owner_id,s.account_id,s.chat_id HAVING MIN(o.retry_at)<=?', (now,)).fetchall()
    for scope in groups:
        with db:
            rows = db.execute('SELECT o.* FROM outbox o JOIN notification_storm s ON s.outbox_id=o.id WHERE s.owner_id=? AND s.account_id=? AND s.chat_id=? AND s.buffered=1 ORDER BY o.id', tuple(scope)).fetchall()
            try:
                items = [json.loads(r['data']) for r in rows]
                # Each digest shares one preference/author rule. A later toggle
                # cannot accidentally authorize a disabled event via another item.
                buckets={}
                for row,item in zip(rows,items):
                    rule=(item['event'],(item.get('old') or {}).get('sender_id')==item.get('account_id'))
                    buckets.setdefault(rule,[]).append((row,item))
                for bucket in buckets.values():
                    first=bucket[0][0]
                    payload = dict(bucket[0][1], digest=[p for _,p in bucket], digest_started=first['created_at'],
                        digest_rows=[{'id':r['id'],'created_at':r['created_at']} for r,_ in bucket])
                    db.execute('UPDATE outbox SET data=?,retry_at=0,deferred=0 WHERE id=?', (json.dumps(payload,ensure_ascii=False), first['id']))
                    db.executemany('DELETE FROM outbox WHERE id=?', [(r['id'],) for r,_ in bucket[1:]])
            except (ValueError, TypeError, KeyError, IndexError):
                db.executemany('UPDATE outbox SET retry_at=0,deferred=0 WHERE id=?', [(r['id'],) for r in rows])
            db.execute('DELETE FROM notification_storm WHERE owner_id=? AND account_id=? AND chat_id=?', tuple(scope))
    db.execute('DELETE FROM notification_storm WHERE buffered=1 AND NOT EXISTS(SELECT 1 FROM outbox o WHERE o.id=outbox_id)')


