import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from storage_metrics import database_storage, WARNING_BYTES


class StorageMetricsTests(unittest.TestCase):
    def test_memory_database_and_exact_warning_boundary(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE sample(value)')
            self.assertFalse(database_storage(db)['storage_warning'])
            self.assertIsNone(database_storage(db)['disk_free_bytes'])
            with patch('storage_metrics.WARNING_BYTES',database_storage(db)['storage_total_bytes']):
                self.assertFalse(database_storage(db)['storage_warning'])
            with patch('storage_metrics.WARNING_BYTES',0):
                self.assertTrue(database_storage(db)['storage_warning'])
        self.assertEqual(WARNING_BYTES,6*1024**3)

    def test_real_wal_files_included_without_modifying_database(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'synthetic.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('CREATE TABLE sample(value)')
                db.execute('INSERT INTO sample VALUES(?)',('x'*10000,))
                db.commit()
                before=db.total_changes
                metrics=database_storage(db)
                expected=sum(Path(str(path)+suffix).stat().st_size for suffix in ('','-wal','-shm'))
                self.assertEqual(metrics['storage_total_bytes'],expected)
                self.assertGreater(metrics['wal_bytes'],0)
                self.assertEqual(db.total_changes,before)
                self.assertGreater(metrics['disk_free_bytes'],0)
