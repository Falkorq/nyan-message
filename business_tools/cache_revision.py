"""Per-owner statistics cache revisions, independent of avatar cache writes."""
import sqlite3


def install(db):
    db.execute(
        'CREATE TABLE IF NOT EXISTS web_owner_cache_revisions('
        'owner_id INTEGER PRIMARY KEY,'
        'revision INTEGER NOT NULL DEFAULT 0)'
    )
    triggers = [
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'web_revision_%'"
        )
    ]
    for trigger in triggers:
        name = trigger.replace('"', '""')
        db.execute(f'DROP TRIGGER IF EXISTS "{name}"')
    db.commit()


def bump(db, owner_id=0, *, commit=None):
    was_in_tx = db.in_transaction
    try:
        db.execute(
            'INSERT INTO web_owner_cache_revisions(owner_id, revision) VALUES(?, 1) '
            'ON CONFLICT(owner_id) DO UPDATE SET revision=revision+1',
            (int(owner_id or 0),),
        )
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc).lower():
            return
        raise
    if commit is True or (commit is None and not was_in_tx):
        db.commit()


def current(db, owner_id=None):
    try:
        if owner_id is not None:
            row = db.execute(
                'SELECT COALESCE(SUM(revision), 0) FROM web_owner_cache_revisions '
                'WHERE owner_id IN (0, ?)',
                (int(owner_id),),
            ).fetchone()
        else:
            row = db.execute(
                'SELECT COALESCE(SUM(revision), 0) FROM web_owner_cache_revisions'
            ).fetchone()
        return int(row[0] or 0) if row else 0
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc).lower():
            return 0
        raise
