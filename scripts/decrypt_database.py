"""Create a readable copy of a Nyan messages database.

The source database is opened read-only and never modified. The output is a
consistent SQLite snapshot (WAL included) with the sealed text fields opened.

The key is read from MESSAGE_ENCRYPTION_KEY or from --env-file:

    python scripts/decrypt_database.py /path/to/messages.sqlite3
    python scripts/decrypt_database.py --env-file .env --output readable.sqlite3 source.sqlite3

Store the decrypted copy securely: it contains message texts in plain text.
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from message_crypto import (  # noqa: E402
    ENV_KEY, FIELDS, STATS_FIELD, EncryptionError, MessageCipher, is_record_blob, protected,
)

TABLES = ('messages', 'archive_versions')
SEALED_FIELDS = {
    **{field: field for field in (*FIELDS, STATS_FIELD)},
    '_notification_metadata': 'notification-metadata',
}


def load_key(env_file):
    value = os.environ.get(ENV_KEY)
    if value:
        return value
    if env_file:
        value = dotenv_values(env_file, interpolate=False).get(ENV_KEY)
    if not value:
        raise EncryptionError(f'{ENV_KEY} не задан в окружении и не найден в .env.')
    return value


def decrypt_record(record, cipher):
    result = dict(record)
    for field, aad_name in SEALED_FIELDS.items():
        value = result.get(field)
        if protected(value):
            result[field] = cipher.open(value, aad_name)
    return result


def check_sample(db, cipher):
    row = db.execute('SELECT data FROM messages LIMIT 1').fetchone()
    if not row:
        return
    if is_record_blob(row[0]):
        cipher.open_record_blob(row[0])
        return
    if row[0].startswith('{'):
        decrypt_record(json.loads(row[0]), cipher)


def snapshot(source, target):
    src = sqlite3.connect(f'{Path(source).as_uri()}?mode=ro', uri=True, timeout=30)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
            dst.execute('PRAGMA quick_check').fetchone()
        finally:
            dst.close()
    finally:
        src.close()


def decrypt_table(db, table, cipher, batch_size):
    total = 0
    last_rowid = -1
    while True:
        rows = db.execute(
            f'SELECT rowid, data FROM "{table}" WHERE rowid > ? '
            'ORDER BY rowid LIMIT ?', (last_rowid, batch_size)).fetchall()
        if not rows:
            break
        updates = []
        for rowid, raw in rows:
            last_rowid = rowid
            if raw is None:
                continue
            if is_record_blob(raw):
                from notification_content import open_metadata
                record = open_metadata(cipher.open_record_blob(raw), cipher)
                updates.append((
                    json.dumps(record, ensure_ascii=False, separators=(',', ':')),
                    rowid,
                ))
                continue
            record = json.loads(raw)
            if not isinstance(record, dict):
                continue
            if not any(protected(record.get(field)) for field in SEALED_FIELDS):
                continue
            record = decrypt_record(record, cipher)
            updates.append((
                json.dumps(record, ensure_ascii=False, separators=(',', ':')),
                rowid,
            ))
        if updates:
            db.executemany(f'UPDATE "{table}" SET data = ? WHERE rowid = ?', updates)
            total += len(updates)
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', help='source messages.sqlite3 (opened read-only)')
    parser.add_argument('--output', help='new decrypted file; must not exist')
    parser.add_argument('--env-file', help='read MESSAGE_ENCRYPTION_KEY from this file')
    parser.add_argument('--batch-size', type=int, default=1000)
    parser.add_argument('--no-vacuum', action='store_true')
    args = parser.parse_args()

    source = Path(args.database).resolve()
    if not source.is_file():
        raise SystemExit(f'База не найдена: {source}')
    output = Path(args.output).resolve() if args.output else source.with_name(
        f'{source.stem}.decrypted{source.suffix}')
    if output == source or output.exists():
        raise SystemExit(f'Выходной файл уже существует: {output}')

    cipher = MessageCipher(load_key(args.env_file))
    print(f'Ключ: {cipher.kid}')
    print(f'Источник: {source}')
    print(f'Копия:    {output}')

    snapshot(source, output)
    try:
        db = sqlite3.connect(str(output))
        try:
            db.execute('PRAGMA journal_mode=OFF')
            db.execute('PRAGMA synchronous=OFF')
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA cache_size=-262144')
            check_sample(db, cipher)

            counts = {}
            for table in TABLES:
                if not db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)).fetchone():
                    continue
                counts[table] = decrypt_table(db, table, cipher, args.batch_size)
                print(f'  {table}: расшифровано {counts[table]}', flush=True)
            db.commit()

            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise EncryptionError('Проверка SQLite после расшифровки не пройдена.')

            remaining = 0
            for table in TABLES:
                if db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)).fetchone():
                    remaining += db.execute(
                        f"SELECT COUNT(*) FROM \"{table}\" WHERE data LIKE '%$encrypted%'"
                    ).fetchone()[0]
            if remaining:
                raise EncryptionError(f'Остались зашифрованные записи: {remaining}.')

            if not args.no_vacuum:
                print('  VACUUM...', flush=True)
                db.execute('VACUUM')
            db.execute('PRAGMA optimize')
            print(f'  quick_check: ok')
            print(f'  размер копии: {output.stat().st_size / (1024 * 1024):.1f} MiB')
        finally:
            db.close()
    except BaseException:
        output.unlink(missing_ok=True)
        raise

    print('Готово. Оригинальная база не изменялась.')


if __name__ == '__main__':
    try:
        main()
    except (EncryptionError, sqlite3.Error, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
