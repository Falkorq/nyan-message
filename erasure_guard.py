"""Small encrypted erasure ledger. Keep its newest copy separately from DB backups."""
import json
import os
from pathlib import Path


class ErasureGuard:
    def __init__(self, path, cipher):
        self.path, self.cipher = Path(path), cipher
        self.initialized = False

    def initialize(self, db, allow_empty=False):
        """Authenticate before startup mutates accounts; absence on an existing DB fails closed."""
        db.execute('CREATE TABLE IF NOT EXISTS storage_meta(key TEXT PRIMARY KEY,value TEXT)')
        marked = db.execute("SELECT 1 FROM storage_meta WHERE key='erasure_ledger_initialized'").fetchone()
        if not self.path.exists():
            tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name<>'storage_meta'")]
            populated = any(db.execute('SELECT 1 FROM "'+name.replace('"','""')+'" LIMIT 1').fetchone() for name in tables)
            if (marked or populated) and not allow_empty:
                raise RuntimeError('Отсутствует журнал удаления: восстановите erasure-guard.aes из резервной копии. '
                                   'Явный сброс: ALLOW_EMPTY_ERASURE_LEDGER=1.')
            self.initialized = False
            self.record(0,0)
        self.read()
        db.execute("INSERT OR REPLACE INTO storage_meta VALUES('erasure_ledger_initialized','1')")
        db.commit()

    def read(self):
        ledger = json.loads(self.cipher.open(json.loads(self.path.read_text(encoding='utf-8')), 'erasure_ledger'))
        if not isinstance(ledger,dict) or any(not isinstance(k,str) or not k.isdecimal() or
                type(v) is not int or v<0 for k,v in ledger.items()):
            raise ValueError('Некорректный erasure ledger')
        self.initialized = True
        return ledger

    def record(self, owner, stamp):
        # An explicit first write may create a standalone ledger; initialized guards never replace a lost file.
        ledger = self.read() if self.path.exists() or self.initialized else {}
        ledger[str(owner)] = max(stamp, ledger.get(str(owner), 0))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(self.cipher.seal(json.dumps(ledger), 'erasure_ledger'), stream)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, self.path)
        self.initialized = True
        if os.name != 'nt':
            fd = os.open(self.path.parent, os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)

    def apply(self, product, inbox):
        for owner, stamp in self.read().items():
            rows = product.db.execute('SELECT erased_through FROM account_state WHERE owner_id=?',(int(owner),)).fetchall()
            if any(row[0] < stamp for row in rows):
                product.erase(int(owner), inbox, stamp)
