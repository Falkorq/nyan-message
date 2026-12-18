"""Regressions found while checking the Nov 8 product flows."""
import asyncio
import sqlite3
import threading
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import AsyncMock, patch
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

    async def test_slow_seed_does_not_block_other_users_or_occupy_readers(self):
        from business_tools import seed_history
        original = seed_history.seed_chat
        started, release = threading.Event(), threading.Event()
        calls = []

        def hold_first_batch(*args, **kwargs):
            calls.append(threading.get_ident())
            started.set()
            if not release.wait(3):
                raise TimeoutError('history held up the event loop')
            return original(*args, **kwargs)

        with patch.object(seed_history, 'seed_chat', side_effect=hold_first_batch):
            try:
                pending = asyncio.create_task(self.get('/api/overview?period=all'))
                self.assertTrue(await asyncio.to_thread(started.wait, 1))
                self.assertNotIn(threading.get_ident(), calls)
                other = {'Authorization': 'tma '+signed(100)}
                responses = await asyncio.wait_for(asyncio.gather(
                    pending, self.get('/api/overview?period=7'),
                    self.client.get('/api/overview?period=30', headers=other),
                    self.client.get('/api/preferences', headers=other)), 2)
                self.assertEqual([r.status for r in responses], [200]*4)
                self.assertEqual(len(calls), 1)
            finally:
                release.set()
                await pending
            for _ in range(150):
                if self.h.db.execute('SELECT COUNT(*) FROM business_seed_origins').fetchone()[0] == 2:
                    break
                await asyncio.sleep(.02)
            data=await (await self.get('/api/overview?period=all')).json()
            self.assertEqual(data['summary']['messages'],2)

    async def test_large_import_finishes_once_and_concurrent_reads_succeed(self):
        now = int(time.time())-3600
        import_batch(self.h.repo,1,100,[(i,dict(chat_id=300,sender_id=100,
            type='text',text='synthetic',sent_at=now+i)) for i in range(3, 403)])
        first = await self.get('/api/overview?period=all')
        self.assertEqual(first.status,200)
        for _ in range(200):
            marker = self.h.db.execute('SELECT state,words_state FROM business_history_seeds WHERE account_id=300').fetchone()
            if marker and 'pending' not in tuple(marker):
                break
            await asyncio.sleep(.025)
        self.assertIsNotNone(marker)
        self.assertNotIn('pending',tuple(marker))
        data = await (await self.get('/api/overview?period=all')).json()
        self.assertEqual(data['summary']['messages'],402)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM business_seed_origins').fetchone()[0],402)

    async def test_background_seed_stops_at_revocation_and_resumes_without_duplicates(self):
        from business_tools import seed_history
        now = int(time.time())-3600
        import_batch(self.h.repo,1,100,[(i,dict(chat_id=300,sender_id=100,
            type='text',text='synthetic',sent_at=now+i)) for i in range(3, 65)])
        original = seed_history.seed_chat
        live = dict(self.h.routes)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory=sqlite3.Row
            repo=BusinessToolsRepository(db,dict(live),self.h.cipher,seed_history=False)
            def revoke_after_one(*args, **kwargs):
                count = original(*args, **kwargs)
                live.pop(300)
                return count
            with patch.object(seed_history,'seed_chat',side_effect=revoke_after_one):
                await seed_history.prepare_peer_seeds(repo,3,live_routes=live)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('SELECT count(*) FROM business_seed_origins').fetchone()[0],25)
            live[300]=3
            await seed_history.prepare_peer_seeds(repo,3,live_routes=live)
            self.assertEqual(db.execute('SELECT count(*) FROM business_seed_origins').fetchone()[0],64)

    async def test_erase_between_worker_read_and_write_does_not_restore_history(self):
        from business_tools import seed_history
        original = seed_history.seed_chat
        def erase_before_write(*args, **kwargs):
            self.h.product.erase(3,self.h.inbox)
            return original(*args, **kwargs)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory=sqlite3.Row
            repo=BusinessToolsRepository(db,dict(self.h.routes),self.h.cipher,seed_history=False)
            with patch.object(seed_history,'seed_chat',side_effect=erase_before_write):
                await seed_history.prepare_peer_seeds(repo,3,live_routes=self.h.routes)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('SELECT count(*) FROM business_seed_origins').fetchone()[0],0)
            self.assertIsNone(self.h.repo.stat(3,300,100))
