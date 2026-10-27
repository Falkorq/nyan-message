"""Retire superseded photos transactionally, unlink files only after commit."""
import logging
from pathlib import Path

log = logging.getLogger(__name__)


def retire_photos(db, cutoff):
    db.execute('CREATE TABLE IF NOT EXISTS profile_photo_cleanup(path TEXT PRIMARY KEY)')
    rows=db.execute('''SELECT p.id,p.local_path FROM profile_photos p WHERE p.created_at<?
        AND NOT EXISTS(SELECT 1 FROM profile_watchers w WHERE w.owner_id=p.owner_id
        AND w.user_id=p.user_id AND w.photo_id=p.photo_id) LIMIT 500''',(cutoff,)).fetchall()
    for row in rows:
        db.execute('DELETE FROM profile_photos WHERE id=?',(row[0],))
        if row[1]:db.execute('INSERT OR IGNORE INTO profile_photo_cleanup VALUES(?)',(row[1],))


def cleanup_files(db, root):
    root=Path(root).resolve()
    for row in db.execute('SELECT path FROM profile_photo_cleanup LIMIT 500').fetchall():
        raw=row[0]
        if db.execute('SELECT 1 FROM profile_photos WHERE local_path=?',(raw,)).fetchone():
            db.execute('DELETE FROM profile_photo_cleanup WHERE path=?',(raw,))
            continue
        path=Path(raw).resolve()
        try:
            if path.is_relative_to(root):path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning('Profile file cleanup deferred (%s)',type(exc).__name__)
            continue
        db.execute('DELETE FROM profile_photo_cleanup WHERE path=?',(raw,))
    db.commit()
