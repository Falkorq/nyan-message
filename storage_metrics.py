"""Read-only disk accounting; never checkpoint or vacuum during a UI request."""
from pathlib import Path
import shutil

WARNING_BYTES = 6 * 1024 ** 3


def database_storage(db):
    allocated = db.execute('PRAGMA page_count').fetchone()[0] * db.execute('PRAGMA page_size').fetchone()[0]
    free_pages = db.execute('PRAGMA freelist_count').fetchone()[0]
    page_size = db.execute('PRAGMA page_size').fetchone()[0]
    path = next((r[2] for r in db.execute('PRAGMA database_list') if r[1] == 'main'), '')
    files = {'database': allocated, 'wal': 0, 'shm': 0}
    free_disk = None
    if path:
        for kind, suffix in [('database', ''), ('wal', '-wal'), ('shm', '-shm')]:
            try:
                files[kind] = Path(path + suffix).stat().st_size
            except FileNotFoundError:
                files[kind] = 0
        free_disk = shutil.disk_usage(Path(path).parent).free
    total = sum(files.values())
    return dict(database_bytes=allocated, database_file_bytes=files['database'],
                wal_bytes=files['wal'], shm_bytes=files['shm'], storage_total_bytes=total,
                reusable_bytes=free_pages * page_size, disk_free_bytes=free_disk,
                storage_warning=total > WARNING_BYTES, storage_warning_bytes=WARNING_BYTES)
