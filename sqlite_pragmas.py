"""Unified SQLite connection pragma configuration.

Durability policy stays conservative (as before R1): synchronous=FULL so
acknowledged commits (payments, inbox checkpoints, outbox) survive power loss,
and secure_delete=ON so erased rows are not left recoverable in free pages/WAL.
"""


def configure_sqlite(db, *, read_only=False, wal=False, busy_timeout_ms=15000):
    db.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
    db.execute("PRAGMA cache_size=-65536")
    db.execute("PRAGMA temp_store=MEMORY")
    if read_only:
        db.execute("PRAGMA query_only=ON")
    else:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA synchronous=FULL")
        if wal:
            db.execute("PRAGMA journal_mode=WAL")
    return db
