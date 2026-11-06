"""Read-only report: what occupies space in a messages.sqlite3 database.

Run on the server next to the live database (works while the bot is running):

    python3 scripts/db_size_report.py /path/to/messages.sqlite3

The script never writes, never decrypts messages and never prints their text.
"""
import argparse
import os
import sqlite3
import sys


def human(value):
    value = float(value)
    for unit in ('B', 'KiB', 'MiB', 'GiB'):
        if value < 1024 or unit == 'GiB':
            return f'{value:.1f} {unit}'
        value /= 1024


def table_payload(cur, table):
    columns = [row[1] for row in cur.execute(f'PRAGMA table_info("{table}")')]
    if not columns:
        return 0, 0
    expr = '+'.join(f'COALESCE(LENGTH(CAST("{column}" AS BLOB)),0)' for column in columns)
    rows, payload = cur.execute(
        f'SELECT COUNT(*), COALESCE(SUM({expr}),0) FROM "{table}"').fetchone()
    return rows, payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database')
    args = parser.parse_args()
    path = os.path.abspath(args.database)
    if not os.path.isfile(path):
        sys.exit(f'No such database: {path}')

    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    cur = con.cursor()
    page_size = cur.execute('PRAGMA page_size').fetchone()[0]
    page_count = cur.execute('PRAGMA page_count').fetchone()[0]
    freelist = cur.execute('PRAGMA freelist_count').fetchone()[0]
    journal = cur.execute('PRAGMA journal_mode').fetchone()[0]
    auto_vacuum = cur.execute('PRAGMA auto_vacuum').fetchone()[0]

    print(f'Database:    {path}')
    print(f'File size:   {human(os.path.getsize(path))}')
    for suffix in ('-wal', '-shm'):
        side = path + suffix
        if os.path.exists(side):
            print(f'{suffix:5s} file:  {human(os.path.getsize(side))}')
    print(f'Pages:       {page_count} x {human(page_size)}')
    print(f'Free pages:  {freelist} ({human(freelist * page_size)} reusable)')
    print(f'Journal:     {journal}, auto_vacuum={auto_vacuum}')
    print()

    tables = [row[0] for row in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    sizes = []
    for table in tables:
        try:
            rows, payload = table_payload(cur, table)
        except sqlite3.DatabaseError as exc:
            print(f'{table}: error {exc}')
            continue
        sizes.append((payload, rows, table))
    sizes.sort(reverse=True)

    print(f'{"table":45s} {"rows":>10s} {"payload":>12s}')
    print('-' * 70)
    for payload, rows, table in sizes:
        print(f'{table:45s} {rows:>10d} {human(payload):>12s}')
    print()

    # Exact page usage per table/index when SQLite was built with dbstat.
    try:
        rows = cur.execute(
            'SELECT name, SUM(pgsize) AS size FROM dbstat '
            'GROUP BY name ORDER BY size DESC LIMIT 20').fetchall()
        print('Exact page usage (dbstat):')
        for name, size in rows:
            print(f'  {name:50s} {human(size):>12s}')
        print()
    except sqlite3.DatabaseError:
        print('dbstat is unavailable in this Python build; using payload estimates.')
        print()

    def show(label, sql, params=()):
        try:
            row = cur.execute(sql, params).fetchone()
        except sqlite3.DatabaseError as exc:
            print(f'{label}: {exc}')
            return
        print(f'{label}: {tuple(row)}')

    if any(t == 'messages' for t in tables):
        show('messages rows / payload', 
             'SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(data AS BLOB))),0) FROM messages')
        show('messages oldest/newest created_at',
             'SELECT MIN(created_at), MAX(created_at) FROM messages')
    if any(t == 'archive_versions' for t in tables):
        show('archive_versions rows / payload', 
             'SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(data AS BLOB))),0) FROM archive_versions')
        show('archive_versions by kind',
             'SELECT kind, COUNT(*), COALESCE(SUM(LENGTH(CAST(data AS BLOB))),0) '
             'FROM archive_versions GROUP BY kind ORDER BY 3 DESC')
        show('archive_versions oldest/newest', 
             'SELECT MIN(observed_at), MAX(observed_at) FROM archive_versions')
    if any(t == 'incoming_updates' for t in tables):
        show('incoming_updates pending/quarantined/done',
             'SELECT SUM(done_at IS NULL AND quarantined_at IS NULL), '
             'SUM(quarantined_at IS NOT NULL), SUM(done_at IS NOT NULL) FROM incoming_updates')
        show('incoming_updates payload bytes by state',
             'SELECT SUM(CASE WHEN quarantined_at IS NOT NULL THEN LENGTH(payload) ELSE 0 END), '
             'SUM(CASE WHEN done_at IS NULL AND quarantined_at IS NULL THEN LENGTH(payload) ELSE 0 END) '
             'FROM incoming_updates')
        show('incoming_updates top errors',
             'SELECT last_error, COUNT(*) FROM incoming_updates '
             'WHERE quarantined_at IS NOT NULL GROUP BY last_error ORDER BY 2 DESC LIMIT 5')
    if any(t == 'outbox' for t in tables):
        show('outbox rows / failed / payload',
             'SELECT COUNT(*), SUM(failed), COALESCE(SUM(LENGTH(CAST(data AS BLOB))),0) FROM outbox')
        show('outbox oldest/newest created_at',
             'SELECT MIN(created_at), MAX(created_at), MIN(retry_at), MAX(retry_at) FROM outbox')
    if any(t == 'business_avatar_cache' for t in tables):
        show('avatar cache rows / images / image bytes',
             'SELECT COUNT(*), SUM(image IS NOT NULL), COALESCE(SUM(LENGTH(image)),0) '
             'FROM business_avatar_cache')
    if any(t == 'message_versions' for t in tables):
        show('message_versions rows', 'SELECT COUNT(*) FROM message_versions')
    if any(t == 'business_stats_seen' for t in tables):
        show('business_stats_seen rows / oldest / newest',
             'SELECT COUNT(*), MIN(observed_at), MAX(observed_at) FROM business_stats_seen')

    indexes = cur.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='index'").fetchone()[0]
    print(f'Indexes: {indexes}')
    con.close()

    free = freelist * page_size
    total = max(1, os.path.getsize(path))
    print()
    print('Interpretation:')
    if free > total * 0.15:
        print(f'  * {human(free)} is reusable free space: VACUUM can shrink the file.')
    else:
        print('  * Free space is small; the file size is real live data.')
    if any(t == 'archive_versions' for t in tables):
        print('  * archive_versions keeps a second encrypted copy of every message.')
    if any(t == 'business_avatar_cache' for t in tables):
        print('  * business_avatar_cache stores avatar images as BLOBs inside the DB.')


if __name__ == '__main__':
    main()
