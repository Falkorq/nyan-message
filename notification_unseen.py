"""Passive counter for deletions of messages whose original body was never saved.

These deletions are not delivered: they are usually old-history cleanup that
happened before the account was connected.  The owner can still see the total
in /status, without a push notification.
"""
import time


def _ensure(db):
    db.execute('CREATE TABLE IF NOT EXISTS notification_unseen_stats('
               'owner_id INTEGER PRIMARY KEY,count INTEGER NOT NULL DEFAULT 0,updated_at INTEGER NOT NULL)')


def record_unseen(db, owner, count=1, event_at=None):
    if not owner or count <= 0:
        return
    _ensure(db)
    now = int(time.time()) if event_at is None else int(event_at)
    db.execute('INSERT INTO notification_unseen_stats(owner_id,count,updated_at) VALUES(?,?,?) '
               'ON CONFLICT(owner_id) DO UPDATE SET count=count+excluded.count,updated_at=excluded.updated_at',
               (owner, int(count), now))
    db.commit()


def unseen_total(db, owner):
    _ensure(db)
    row = db.execute('SELECT count FROM notification_unseen_stats WHERE owner_id=?', (owner,)).fetchone()
    return int(row[0]) if row else 0
