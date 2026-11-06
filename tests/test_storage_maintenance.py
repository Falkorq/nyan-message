import ast
import asyncio
from pathlib import Path
import time
import re
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from growth import Growth
from memberships import Memberships
from referrals import Referrals
from release_support import Harness


class MaintenanceTests(IsolatedAsyncioTestCase):
    def test_retention_audit_covers_every_declared_runtime_table(self):
        root=Path(__file__).resolve().parents[1]
        sources=[*root.glob('*.py'),*(root/'business_tools').glob('*.py'),*(root/'profile_monitor').glob('*.py')]
        tables=set()
        for path in sources:
            tables.update(re.findall(r'CREATE TABLE IF NOT EXISTS\s+(\w+)',path.read_text(encoding='utf-8'),re.I))
        audit=(root/'docs/STORAGE_RETENTION.md').read_text(encoding='utf-8')
        self.assertFalse(sorted(table for table in tables if '`'+table+'`' not in audit))

    async def test_actual_maintenance_prunes_expired_data_and_keeps_bonus_identity(self):
        h=Harness()
        self.addCleanup(h.close)
        memberships=Memberships(h.db)
        growth=Growth(h.db,h.routes,{300})
        Referrals(memberships,growth,h.routes,{300},'149')
        now=int(time.time())
        h.db.execute('INSERT INTO referral_day_grants VALUES(1,99,3,?,?,?)',(now-100*86400,now-100*86400,now-97*86400))
        h.db.execute('INSERT INTO referral_attributions VALUES(99,1,?,?)',(now-100*86400,now-100*86400))
        h.db.execute("INSERT INTO referral_ui_requests VALUES(1,'old','pro',14900,'terms',?,NULL)",(now-2*86400,))
        h.db.execute("INSERT INTO referral_ui_requests VALUES(1,'fresh','pro',14900,'terms',?,NULL)",(now+300,))
        h.db.execute("INSERT INTO business_self_deletions VALUES('c',2,3,?)",(now-2*86400,))
        h.db.execute("INSERT INTO data_confirmations VALUES(1,'old',?)",(now-1,))
        h.db.commit()
        tree=ast.parse(Path('app.py').read_text(encoding='utf-8'))
        function=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='maintain_storage')
        ctx=dict(h.ctx,retention_days=30)
        exec(compile(ast.Module(body=[function],type_ignores=[]),'real-maintenance','exec'),ctx)
        with patch('profile_monitor.retention.cleanup_files'),patch('asyncio.sleep',new=AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):await ctx['maintain_storage']()
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM referral_day_grants').fetchone()[0],0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM referral_attributions').fetchone()[0],1)
        self.assertEqual(h.db.execute('SELECT nonce FROM referral_ui_requests').fetchone()[0],'fresh')
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM data_confirmations').fetchone()[0],0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM business_self_deletions').fetchone()[0],0)
        self.assertIsNotNone(h.db.execute("SELECT value FROM business_stats_progress WHERE name='maintenance_at'").fetchone())
