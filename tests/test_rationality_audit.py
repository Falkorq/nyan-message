"""Regressions found while checking the Nov 8 product flows."""
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import AsyncMock
from pathlib import Path
from aiohttp.test_utils import TestClient, TestServer
from business_tools.export_import import import_batch
from business_tools.repository import BusinessToolsRepository
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from release_support import Harness
from test_webapp import TOKEN, signed


class ProductPromisesTests(unittest.IsolatedAsyncioTestCase):
    async def test_trial_does_not_promise_unlimited_or_reconstructed_history(self):
        from billing import Billing
        from billing_ui import BillingUI
        from memberships import Memberships
        from subscription_lifecycle import SubscriptionLifecycle
        from product_copy import PRO_ACTIVATED
        h=Harness();self.addCleanup(h.close)
        billing=Billing(Memberships(h.db),{1:1})
        ui=BillingUI(h.bot,billing)
        ui.lifecycle=SubscriptionLifecycle(h.bot,billing)
        ui.send=AsyncMock()
        await ui.screen(1)
        text=ui.send.await_args.args[1]
        self.assertIn('сохранённую и импортированную историю',text)
        self.assertIn('После пробника статистика сохранится',text)
        self.assertNotIn('полную историю',text)
        self.assertNotIn('навсегда',text)
        self.assertNotIn('без лимитов',text+PRO_ACTIVATED)


class FileBackedPeerHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'synthetic.sqlite3'
        self.h=Harness(str(self.path))
        self.h.db.execute('PRAGMA journal_mode=WAL')
        old=int(time.time())-40*86400
        import_batch(self.h.repo,1,100,[(1,dict(chat_id=300,chat_name='Собеседник',sender_id=100,
            type='text',text='question',sent_at=old)),(2,dict(chat_id=300,chat_name='Собеседник',sender_id=300,
            type='text',text='reply',sent_at=old+60))])
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,
            BusinessToolsService(None,self.h.repo,None,{}),self.h.routes,product=self.h.product)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close();self.h.close();self.temp.cleanup()

    async def get(self,path):
        return await self.client.get(path,headers={'Authorization':'tma '+signed(300)})

    async def test_late_peer_import_appears_in_real_file_backed_api(self):
        self.assertIsNone(self.h.repo.stat(3,300,100))
        response=await self.get('/api/overview?period=all')
        self.assertEqual(response.status,200)
        data=await response.json()
        self.assertEqual(data['summary']['messages'],2)
        detail=await self.get('/api/chats/100?period=all&account=300')
        self.assertEqual(detail.status,200)
        data=await detail.json()
        self.assertEqual((data['own'],data['peer']),(1,1))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],0)

    async def test_readonly_statistics_never_migrate_or_commit_the_snapshot(self):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            traces=[];db.set_trace_callback(traces.append)
            repo=BusinessToolsRepository(db,dict(self.h.routes),seed_history=False)
            repo.filtered_chats(3,300,'all')
            self.assertTrue(db.in_transaction)
            self.assertFalse(any(sql.split()[0].upper() in ('CREATE','INSERT','UPDATE','DELETE','COMMIT') for sql in traces))

    async def test_file_backed_seeding_does_not_override_pause_or_erasure(self):
        self.h.db.execute('UPDATE account_state SET collecting=0 WHERE account_id=300');self.h.db.commit()
        data=await (await self.get('/api/overview?period=all')).json()
        self.assertEqual(data['summary']['messages'],0)
        self.h.db.execute('UPDATE account_state SET collecting=1,erased_through=? WHERE account_id=300',(int(time.time()*1000),));self.h.db.commit()
        data=await (await self.get('/api/overview?period=all')).json()
        self.assertEqual(data['summary']['messages'],0)
