"""Small encrypted erasure ledger. Keep its newest copy separately from DB backups."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


class ErasureGuard:
    def __init__(self, path, cipher):
        self.path, self.cipher = Path(path), cipher
        self.initialized = False
        self._seq = 0
        self._db = None

    @staticmethod
    def _digest(entries):
        return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()

    def _read_envelope(self):
        raw = json.loads(self.cipher.open(json.loads(self.path.read_text(encoding='utf-8')), 'erasure_ledger'))
        if isinstance(raw, dict) and raw.get('v') == 2 and isinstance(raw.get('entries'), dict):
            seq = raw.get('seq')
            entries = raw['entries']
            if type(seq) is not int or seq < 0:
                raise ValueError('Некорректный erasure ledger')
        elif isinstance(raw, dict):
            seq = 0
            entries = raw
        else:
            raise ValueError('Некорректный erasure ledger')
        if any(not isinstance(k, str) or not k.isdecimal() or type(v) is not int or v < 0 for k, v in entries.items()):
            raise ValueError('Некорректный erasure ledger')
        return seq, entries

    def initialize(self, db, allow_empty=False):
        """Authenticate before startup mutates accounts; absence on an existing DB fails closed."""
        self._db = db
        db.execute('CREATE TABLE IF NOT EXISTS storage_meta(key TEXT PRIMARY KEY,value TEXT)')
        marked = db.execute("SELECT 1 FROM storage_meta WHERE key='erasure_ledger_initialized'").fetchone()
        if not self.path.exists():
            tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name<>'storage_meta'")]
            populated = any(db.execute('SELECT 1 FROM "'+name.replace('"','""')+'" LIMIT 1').fetchone() for name in tables)
            if (marked or populated) and not allow_empty:
                raise RuntimeError('Отсутствует журнал удаления: восстановите erasure-guard.aes из резервной копии. '
                                   'Явный сброс: ALLOW_EMPTY_ERASURE_LEDGER=1.')
            self.initialized = False
            self.record(0, 0)
        seq, entries = self._read_envelope()
        stored_seq_row = db.execute("SELECT value FROM storage_meta WHERE key='erasure_ledger_seq'").fetchone()
        stored_seq = int(stored_seq_row[0]) if stored_seq_row and str(stored_seq_row[0]).isdigit() else 0
        if stored_seq > 0 and seq < stored_seq and not allow_empty:
            raise RuntimeError('Обнаружен откат журнала удаления (erasure-guard.aes устарел относительно БД). '
                               'Восстановите свежий erasure-guard.aes.')
        self._seq = max(seq, stored_seq)
        self.initialized = True
        db.execute("INSERT OR REPLACE INTO storage_meta VALUES('erasure_ledger_initialized','1')")
        db.execute("INSERT OR REPLACE INTO storage_meta VALUES('erasure_ledger_seq',?)", (str(self._seq),))
        db.execute("INSERT OR REPLACE INTO storage_meta VALUES('erasure_ledger_sha256',?)", (self._digest(entries),))
        db.commit()

    def read(self):
        seq, entries = self._read_envelope()
        self._seq = max(self._seq, seq)
        self.initialized = True
        return entries

    def record(self, owner, stamp):
        # An explicit first write may create a standalone ledger; initialized guards never replace a lost file.
        if self.path.exists() or self.initialized:
            seq, ledger = self._read_envelope()
        else:
            seq, ledger = 0, {}
        ledger[str(owner)] = max(stamp, ledger.get(str(owner), 0))
        next_seq = max(self._seq, seq) + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix='.erasure-guard-', suffix='.tmp', dir=str(self.path.parent))
        temporary = Path(temp_name)
        try:
            if os.name != 'nt':
                try:
                    os.chmod(temporary, 0o600)
                except OSError:
                    pass
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                envelope = {'v': 2, 'seq': next_seq, 'entries': ledger}
                json.dump(self.cipher.seal(json.dumps(envelope, sort_keys=True), 'erasure_ledger'), stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        self._seq = next_seq
        self.initialized = True
        if self._db is not None:
            try:
                if self._db.execute("SELECT 1 FROM sqlite_master WHERE name='storage_meta'").fetchone():
                    self._db.execute("INSERT OR REPLACE INTO storage_meta VALUES('erasure_ledger_seq',?)", (str(next_seq),))
                    self._db.execute("INSERT OR REPLACE INTO storage_meta VALUES('erasure_ledger_sha256',?)", (self._digest(ledger),))
                    if not self._db.in_transaction:
                        self._db.commit()
            except Exception:
                pass
        if os.name != 'nt':
            dfd = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)

    def apply(self, product, inbox):
        for owner, stamp in self.read().items():
            rows = product.db.execute('SELECT erased_through FROM account_state WHERE owner_id=?',(int(owner),)).fetchall()
            if any(row[0] < stamp for row in rows):
                product.erase(int(owner), inbox, stamp)
