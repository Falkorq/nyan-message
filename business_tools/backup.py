"""Consistent SQLite snapshots, including committed WAL pages."""
import sqlite3
import os
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from sqlite_pragmas import configure_sqlite


def backup_database(db, tag="statistics-v2", cipher=None, directory=None):
    path = next((row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main"), "")
    if not path:
        return None
    db.commit()
    source = Path(path)
    directory = Path(directory) if directory is not None else source.parent / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final_name = f"{source.stem}-{tag}-{stamp}.sqlite3"
    if cipher is not None:
        from encrypted_backup import encrypt_backup
        encrypted = directory / (final_name + ".aes")
        with tempfile.TemporaryDirectory(prefix=".nyan-backup-", dir=str(directory)) as stage:
            if os.name != "nt":
                try:
                    os.chmod(stage, 0o700)
                except OSError:
                    pass
            staged = Path(stage) / final_name
            fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            try:
                with closing(sqlite3.connect(staged)) as copy:
                    configure_sqlite(copy)
                    db.backup(copy, pages=256)
                    if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise RuntimeError("SQLite backup verification failed")
                encrypt_backup(staged, encrypted, cipher)
            finally:
                staged.unlink(missing_ok=True)
        return encrypted
    target = directory / final_name
    try:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(target)) as copy:
            configure_sqlite(copy)
            db.backup(copy, pages=256)
            if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("SQLite backup verification failed")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target
