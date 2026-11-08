"""Invalidate statistics for data changes, independently of avatar cache writes."""


def install(db):
    db.execute('CREATE TABLE IF NOT EXISTS web_stats_revision(id INTEGER PRIMARY KEY CHECK(id=1),value INTEGER NOT NULL)')
    db.execute('INSERT OR IGNORE INTO web_stats_revision VALUES(1,0)')
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for table in tables:
        if not (table.startswith('business_stats_') or table in ('business_history_seeds','business_import_sources','archive_messages','archive_versions','business_chat_stats','business_mutes','account_state','observation_intervals','connections')):
            continue
        # Table names originate only from SQLite's schema and are quoted as identifiers.
        name = table.replace('"', '""')
        for event in ('INSERT','UPDATE','DELETE'):
            trigger = f'web_revision_{table}_{event}'.replace('"', '""')
            db.execute(f'CREATE TRIGGER IF NOT EXISTS "{trigger}" AFTER {event} ON "{name}" BEGIN UPDATE web_stats_revision SET value=value+1 WHERE id=1; END')
    db.commit()


def current(db):
    return db.execute('SELECT value FROM web_stats_revision WHERE id=1').fetchone()[0]
