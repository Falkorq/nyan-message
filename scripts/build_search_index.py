"""Build a full-text search index and chat list for a decrypted Nyan database.

The source database is opened read-only. The index is a separate SQLite file:
one row per current message plus archived messages that are no longer live,
and a lightweight chats table for the chat list.

    python scripts/build_search_index.py --source messages.decrypted.sqlite3 \
        --index messages.search.sqlite3
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

SCHEMA = '''
CREATE TABLE search_messages (
    rowid INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    chat_id INTEGER,
    message_id INTEGER,
    created_at INTEGER,
    sender_id INTEGER,
    name TEXT,
    chat_name TEXT,
    body TEXT NOT NULL
);
CREATE VIRTUAL TABLE search_fts USING fts5(
    body,
    name,
    content='search_messages',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TABLE chats (
    chat_id INTEGER PRIMARY KEY,
    name TEXT,
    message_count INTEGER NOT NULL,
    first_at INTEGER,
    last_at INTEGER,
    last_body TEXT
);
'''


def body_of(record):
    parts = []
    for field in ('text', 'caption', 'details'):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return '\n'.join(parts)


def has_table(db, name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def insert_rows(db, rows):
    if not rows:
        return
    db.executemany(
        'INSERT INTO search_messages '
        '(source, chat_id, message_id, created_at, sender_id, name, chat_name, body) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)', rows)


def build(source, index):
    source = Path(source).resolve()
    index = Path(index).resolve()
    if not source.is_file():
        raise SystemExit(f'База не найдена: {source}')
    if index.exists():
        raise SystemExit(f'Индекс уже существует: {index} (удалите его или укажите другой путь)')

    src = sqlite3.connect(f'{source.as_uri()}?mode=ro', uri=True, timeout=30)
    dst = sqlite3.connect(str(index))
    try:
        dst.execute('PRAGMA journal_mode=OFF')
        dst.execute('PRAGMA synchronous=OFF')
        dst.executescript(SCHEMA)

        live_keys = set()
        chats = {}
        live = 0
        rows = []
        for chat_id, message_id, created_at, raw in src.execute(
                'SELECT chat_id, message_id, created_at, data FROM messages'):
            if isinstance(raw, (bytes, bytearray)):
                raise SystemExit('Индекс строится по расшифрованной копии, а не по BLOB-базе. '
                                 'Сначала выполните scripts/decrypt_database.py.')
            try:
                record = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(record, dict):
                continue
            if chat_id is not None and message_id is not None:
                live_keys.add((chat_id, message_id))
            body = body_of(record)
            name = record.get('name')
            chat_name = record.get('chat_name')
            if not isinstance(chat_name, str) or not chat_name.strip():
                chat_name = name
            sender_id = record.get('sender_id')
            sent_at = record.get('sent_at')
            if not isinstance(sent_at, int):
                sent_at = created_at or 0
            if chat_id is not None:
                info = chats.get(chat_id)
                if info is None:
                    info = {
                        'name': chat_name if isinstance(chat_name, str) else '',
                        'count': 0,
                        'first_at': sent_at,
                        'last_at': -1,
                        'last_body': '',
                    }
                    chats[chat_id] = info
                info['count'] += 1
                if sent_at and sent_at < info['first_at']:
                    info['first_at'] = sent_at
                if sent_at >= info['last_at']:
                    info['last_at'] = sent_at
                    if isinstance(chat_name, str) and chat_name:
                        info['name'] = chat_name
                    info['last_body'] = body[:200]
            if not body:
                continue
            rows.append((
                'live', chat_id, message_id, created_at,
                sender_id, name if isinstance(name, str) else None,
                chat_name if isinstance(chat_name, str) else None, body,
            ))
            live += 1
            if len(rows) >= 2000:
                insert_rows(dst, rows)
                rows.clear()
        insert_rows(dst, rows)
        print(f'  сообщения: {live}')
        dst.executemany(
            'INSERT INTO chats '
            '(chat_id, name, message_count, first_at, last_at, last_body) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            [(chat_id, info['name'], info['count'], info['first_at'],
              info['last_at'], info['last_body'])
             for chat_id, info in chats.items()])
        print(f'  чаты:      {len(chats)}')

        archived = 0
        rows = []
        if has_table(src, 'archive_versions') and has_table(src, 'archive_messages'):
            query = '''
                SELECT am.chat_id, am.message_id, av.observed_at, av.data
                FROM (
                    SELECT id, entry_id, observed_at, data,
                           ROW_NUMBER() OVER (
                               PARTITION BY entry_id
                               ORDER BY observed_at DESC, id DESC
                           ) AS rn
                    FROM archive_versions
                ) av
                LEFT JOIN archive_messages am ON am.id = av.entry_id
                WHERE av.rn = 1
            '''
            for chat_id, message_id, observed_at, raw in src.execute(query):
                if (chat_id, message_id) in live_keys:
                    continue
                try:
                    record = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(record, dict):
                    continue
                body = body_of(record)
                if not body:
                    continue
                name = record.get('name')
                chat_name = record.get('chat_name')
                if not isinstance(chat_name, str) or not chat_name.strip():
                    chat_name = name
                sender_id = record.get('sender_id')
                rows.append((
                    'archive', chat_id, message_id, observed_at,
                    sender_id, name if isinstance(name, str) else None,
                    chat_name if isinstance(chat_name, str) else None, body,
                ))
                archived += 1
                if len(rows) >= 2000:
                    insert_rows(dst, rows)
                    rows.clear()
            insert_rows(dst, rows)
        else:
            print('  архив:     нет таблиц архива, пропущен')
        print(f'  архив:     {archived}')

        dst.commit()
        print('  построение FTS5-индекса...', flush=True)
        dst.execute("INSERT INTO search_fts(search_fts) VALUES('rebuild')")
        dst.commit()
        dst.execute('PRAGMA optimize')
        total = dst.execute('SELECT COUNT(*) FROM search_messages').fetchone()[0]
        print(f'  всего:     {total}')
        print(f'  индекс:    {index} ({index.stat().st_size / (1024 * 1024):.1f} MiB)')
    finally:
        dst.close()
        src.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, help='decrypted messages.sqlite3')
    parser.add_argument('--index', help='new index file (default: <source>.search.sqlite3)')
    args = parser.parse_args()
    source = Path(args.source).resolve()
    index = Path(args.index).resolve() if args.index else source.with_name(
        f'{source.stem}.search{source.suffix}')
    print(f'Источник: {source}')
    print(f'Индекс:   {index}')
    try:
        build(source, index)
    except BaseException:
        index.unlink(missing_ok=True)
        raise
    print('Готово.')


if __name__ == '__main__':
    try:
        main()
    except (sqlite3.Error, OSError) as exc:
        raise SystemExit(str(exc)) from None
