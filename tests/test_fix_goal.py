"""Synthetic regressions for the selected November 8 fixes."""
import asyncio
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from release_support import Harness
from test_webapp import signed, TOKEN
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from business_tools.export_import import import_batch
from business_tools.seed_history import seed_for_import, prepare_peer_seeds
from profile_monitor.models import ProfileSnapshot
from profile_monitor.repository import ProfileRepository
from profile_monitor.service import ProfileMonitorService
from reliable import DurableInbox
from runtime_version import require_python
from storage_maintenance import delete_batches


class SeedFixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.now=int(time.time())-86400

    def rows(self,n=3):
        return [(i,dict(chat_id=300,sender_id=100 if i%2 else 300,sent_at=self.now+i,
                        text='synthetic '+str(i),type='text')) for i in range(1,n+1)]

    async def test_partial_day_different_ids_overlap_and_reimport(self):
        h=self.h;batch=self.rows()
        import_batch(h.repo,1,100,batch)
        h.repo.record_message('d',300,3,999,dict(batch[0][1],chat_id=100))
        self.assertEqual(seed_for_import(h.repo,100,300),2)
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],3)
        self.assertEqual(seed_for_import(h.repo,100,300),0)
        # Late import adds new messages without rewriting or doubling the copy.
        import_batch(h.repo,1,100,self.rows(4))
        self.assertEqual(seed_for_import(h.repo,100,300),1)
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],4)

    async def test_colliding_cross_account_id_does_not_hide_distinct_message(self):
        h=self.h;import_batch(h.repo,1,100,self.rows(1))
        h.repo.record_message('d',300,3,1,dict(chat_id=100,sender_id=300,sent_at=self.now+1,text='different',type='text'))
        self.assertEqual(seed_for_import(h.repo,100,300),1)
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],2)

    async def test_equal_signature_multiplicity_and_live_adoption(self):
        h=self.h;record=self.rows(1)[0][1]
        import_batch(h.repo,1,100,[(1,record),(2,record)])
        h.repo.record_message('d',300,3,500,dict(record,chat_id=100))
        self.assertEqual(seed_for_import(h.repo,100,300),1)
        self.assertFalse(h.repo.record_message('d',300,3,501,dict(record,chat_id=100)))
        self.assertFalse(h.repo.record_message('d',300,3,501,dict(record,chat_id=100)))
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],2)

    async def test_legacy_target_and_source_are_explicitly_partial(self):
        h=self.h;import_batch(h.repo,1,100,self.rows())
        h.db.execute('INSERT INTO business_chat_stats(owner_id,account_id,chat_id,total_messages) VALUES(3,300,100,5)');h.db.commit()
        self.assertEqual(seed_for_import(h.repo,100,300),0)
        status=h.db.execute('SELECT state,reason FROM business_history_seeds').fetchone()
        self.assertEqual(tuple(status),('partial','target_legacy_aggregates'))
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],5)
        h.db.execute('DELETE FROM business_chat_stats WHERE account_id=300')
        h.db.execute('DELETE FROM business_history_seeds')
        h.db.execute('UPDATE business_chat_stats SET total_messages=10 WHERE account_id=100');h.db.commit()
        self.assertEqual(seed_for_import(h.repo,100,300),3)
        self.assertEqual(h.db.execute('SELECT state FROM business_history_seeds').fetchone()[0],'partial')

    async def test_cancelled_seed_resumes_and_ingress_can_interleave(self):
        h=self.h;import_batch(h.repo,1,100,self.rows(80));h.db.commit()
        task=asyncio.create_task(prepare_peer_seeds(h.repo,3))
        await asyncio.sleep(0)
        self.assertFalse(h.db.in_transaction)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(h.db.execute('SELECT state FROM business_history_seeds').fetchone()[0],'pending')
        h.repo.record_message('d',300,3,888,dict(self.rows()[0][1],chat_id=100))
        await asyncio.gather(prepare_peer_seeds(h.repo,3),prepare_peer_seeds(h.repo,3))
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],80)
        self.assertEqual(h.db.execute('SELECT state FROM business_history_seeds').fetchone()[0],'complete')
        await prepare_peer_seeds(h.repo,3)
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],80)

    async def test_seed_storage_failure_rolls_back_and_retries(self):
        h=self.h;import_batch(h.repo,1,100,self.rows());h.db.commit()
        original=h.repo.record_message
        with patch.object(h.repo,'record_message',side_effect=sqlite3.OperationalError('synthetic')):
            with self.assertRaises(sqlite3.OperationalError):seed_for_import(h.repo,100,300)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM business_seed_origins').fetchone()[0],0)
        self.assertFalse(h.db.in_transaction)
        self.assertEqual(seed_for_import(h.repo,100,300),3)

    async def test_empty_recipient_word_snapshot_is_preserved_and_repeat_is_safe(self):
        h=self.h
        batch=[(1,dict(self.rows(1)[0][1],text='synthetic vocabulary'))]
        import_batch(h.repo,1,100,batch)
        await prepare_peer_seeds(h.repo,3)
        words=lambda:[tuple(r) for r in h.db.execute('SELECT word,count FROM business_stats_words WHERE account_id=300 ORDER BY word')]
        self.assertEqual(words(),[('synthetic',1),('vocabulary',1)])
        await prepare_peer_seeds(h.repo,3);self.assertEqual(words(),[('synthetic',1),('vocabulary',1)])
        self.assertEqual(h.db.execute('SELECT words_state FROM business_history_seeds').fetchone()[0],'snapshot')

    async def test_overlapping_words_are_not_summed_as_whole_days(self):
        h=self.h;batch=self.rows()
        import_batch(h.repo,1,100,batch)
        h.repo.record_message('d',300,3,999,dict(batch[0][1],chat_id=100))
        await prepare_peer_seeds(h.repo,3)
        self.assertEqual(h.db.execute("SELECT count FROM business_stats_words WHERE account_id=300 AND word='synthetic'").fetchone()[0],1)
        self.assertEqual(h.db.execute('SELECT words_state FROM business_history_seeds').fetchone()[0],'unavailable')

    async def test_real_business_and_desktop_metadata_deduplicate_in_both_orders(self):
        for live_first in (True,False):
            h=Harness();self.addCleanup(h.close)
            raw=h.message(text='same actual text');raw['business_message']['chat']['id']=300
            raw['business_message']['from']['id']=300
            record=dict(chat_id=100,sender_id=300,sent_at=raw['business_message']['date'],text='same actual text',type='text',metadata={})
            if live_first:await h.feed(raw)
            import_batch(h.repo,3,300,[(900,record)])
            self.assertEqual(seed_for_import(h.repo,300,100),0 if live_first else 1)
            if not live_first:await h.feed(raw)
            self.assertEqual(h.repo.stat(1,100,300)[0]['total_messages'],1)

    async def test_old_incompatible_fingerprints_are_partial_instead_of_doubled(self):
        h=self.h;record=self.rows(1)[0][1]
        import_batch(h.repo,1,100,[(1,dict(record,metadata={}))])
        h.repo.record_message('d',300,3,900,dict(record,chat_id=100,metadata={'duration':None}))
        h.db.execute('UPDATE business_stats_seen SET identity_fingerprint=NULL');h.db.commit()
        self.assertEqual(seed_for_import(h.repo,100,300),0)
        status=h.db.execute('SELECT state,reason FROM business_history_seeds').fetchone()
        self.assertEqual(tuple(status),('partial','ambiguous_legacy_identity'))
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],1)

    async def test_edited_overlap_keeps_one_message_and_original_metrics(self):
        h=self.h;original=self.rows(1)[0][1]
        h.repo.record_message('d',300,3,900,dict(original,chat_id=100))
        updated=dict(original,text='edited and significantly longer synthetic content',metadata={})
        h.repo.record_event(3,300,'d',100,900,'edit',dict(updated,chat_id=100,edit_at=self.now+10))
        import_batch(h.repo,1,100,[(1,updated)])
        self.assertEqual(seed_for_import(h.repo,100,300),0)
        self.assertEqual(h.repo.stat(3,300,100)[0]['total_messages'],1)
        self.assertEqual(h.db.execute('SELECT state FROM business_history_seeds').fetchone()[0],'partial')


class ProfileFixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.repo=ProfileRepository(self.h.db)
        self.old=ProfileSnapshot(10,'old','Synthetic',None,None,None)
        self.new=ProfileSnapshot(10,'new','Synthetic',None,None,None)
        self.repo.add(1,self.old);self.notify=AsyncMock()

    async def test_concurrent_checks_use_fresh_baseline_once(self):
        async def fetch(*args,**kwargs):
            await asyncio.sleep(0)
            return self.new,SimpleNamespace(access_hash=1)
        service=ProfileMonitorService(self.repo,SimpleNamespace(fetch=fetch),self.notify)
        row=self.repo.get(1,10)
        await asyncio.gather(service.check_row(row),service.check_row(row))
        self.assertEqual(len(self.repo.history(1)),1);self.assertEqual(self.notify.await_count,1)

    async def test_disable_reenable_delete_and_revoked_access_during_fetch(self):
        for operation in ('disable','reenable','delete','revoke'):
            with self.subTest(operation=operation):
                self.repo.add(1,self.old);allowed=True
                async def fetch(*args,**kwargs):
                    nonlocal allowed
                    if operation=='revoke':allowed=False
                    elif operation=='delete':
                        self.h.db.execute('DELETE FROM profile_watchers WHERE owner_id=1');self.h.db.commit()
                    else:
                        self.repo.disable(1,10)
                        if operation=='reenable':self.repo.add(1,self.old)
                    return self.new,SimpleNamespace(access_hash=1)
                service=ProfileMonitorService(self.repo,SimpleNamespace(fetch=fetch),self.notify,lambda owner:allowed)
                if operation=='revoke':
                    with self.assertRaises(PermissionError):await service.check_row(self.repo.get(1,10))
                else:self.assertEqual(await service.check_row(self.repo.get(1,10)),[])
        self.assertEqual(self.notify.await_count,0);self.assertEqual(self.repo.history(1),[])

    async def test_download_cancel_queues_unreferenced_photo_and_retry_after_error(self):
        new=ProfileSnapshot(10,'new','Synthetic',None,None,'photo')
        async def download(*args):
            self.repo.disable(1,10);return 'profile_data/10/photo.jpg'
        telegram=SimpleNamespace(fetch=AsyncMock(return_value=(new,SimpleNamespace(access_hash=1))),download_photo=download)
        service=ProfileMonitorService(self.repo,telegram,self.notify)
        self.assertEqual(await service.check_row(self.repo.get(1,10)),[])
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM profile_photo_cleanup').fetchone()[0],1)
        self.repo.add(1,self.old)
        telegram.fetch.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):await service.check_row(self.repo.get(1,10))
        telegram.fetch.side_effect=None;telegram.fetch.return_value=(self.new,SimpleNamespace(access_hash=1))
        await service.check_row(self.repo.get(1,10))
        self.assertEqual(self.notify.await_count,1)
        self.repo.add(1,self.old);allowed=True
        async def revoke_download(*args):
            nonlocal allowed
            allowed=False
            return 'profile_data/10/revoked.jpg'
        telegram.fetch.return_value=(new,SimpleNamespace(access_hash=1));telegram.download_photo=revoke_download
        revoked=ProfileMonitorService(self.repo,telegram,self.notify,lambda owner:allowed)
        with self.assertRaises(PermissionError):await revoked.check_row(self.repo.get(1,10))
        self.assertIsNotNone(self.h.db.execute("SELECT path FROM profile_photo_cleanup WHERE path='profile_data/10/revoked.jpg'").fetchone())

    async def test_different_watchers_do_not_wait_for_each_other(self):
        gate=asyncio.Event();entered=asyncio.Event()
        self.repo.add(1,ProfileSnapshot(20,'second','Synthetic',None,None,None))
        async def fetch(target,**kwargs):
            if target==10:entered.set();await gate.wait()
            return ProfileSnapshot(target,'changed','Synthetic',None,None,None),SimpleNamespace(access_hash=1)
        service=ProfileMonitorService(self.repo,SimpleNamespace(fetch=fetch),self.notify)
        first=asyncio.create_task(service.check_row(self.repo.get(1,10)));await entered.wait()
        await asyncio.wait_for(service.check_row(self.repo.get(1,20)),1)
        gate.set();await first
        self.assertEqual(self.notify.await_count,2)


class ArchiveFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_201_chats_two_accounts_boundaries_search_and_owner_isolation(self):
        h=Harness();self.addCleanup(h.close)
        h.routes[101]=1;h.product.ensure(101,1)
        for account in (100,101,300):
            for chat in range(1000,1201):
                h.repo.archive.record(h.routes[account],account,('synthetic',chat,1),f'{account}:{chat}',
                                      'edit',dict(text='synthetic needle',type='text'),now=100)
        for i in range(2,90):
            h.repo.archive.record(1,100,('synthetic',1000,i),f'many:{i}',
                                  'delete' if i%2 else 'edit',dict(text='needle '+str(i),type='text'),now=101)
        h.db.commit()
        client=TestClient(TestServer(create_app(TOKEN,h.repo,BusinessToolsService(None,h.repo,None,{}),h.routes,product=h.product)))
        await client.start_server();self.addAsyncCleanup(client.close)
        headers={'Authorization':'tma '+signed(100)}
        chats=[];cursor=''
        while True:
            response=await client.get('/api/archive',params={'account':'all','cursor':cursor},headers=headers)
            self.assertEqual(response.status,200);data=await response.json();chats+=data['chats']
            if not data['has_more']:break
            cursor=data['cursor']
        self.assertEqual(len(chats),402);self.assertEqual(len({(c['account_id'],c['chat_id']) for c in chats}),402)
        exported=[];cursor='0'
        while True:
            response=await client.get('/api/archive',params=dict(account='all',events='1',cursor=cursor),headers=headers)
            self.assertEqual(response.status,200);data=await response.json();exported+=data['items']
            if not data['has_more']:break
            cursor=str(data['cursor'])
        self.assertEqual(len(exported),490)
        self.assertEqual(len({(i['account_id'],i['chat_id']) for i in exported}),402)
        for mode in ('all','deleted','edited'):
            items=[];cursor='0'
            while True:
                response=await client.get('/api/archive',params=dict(account='100',chat='1000',mode=mode,q='needle',cursor=cursor),headers=headers)
                self.assertEqual(response.status,200);data=await response.json();items+=data['items']
                if not data['has_more']:break
                cursor=str(data['cursor'])
            self.assertEqual(len(items),89 if mode=='all' else 44 if mode=='deleted' else 45)
            self.assertEqual(len({i['version_id'] for i in items}),len(items))
            self.assertEqual({i['account_id'] for i in items},{100})
        self.assertEqual((await client.get('/api/archive?account=300',headers=headers)).status,400)


class StorageFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_retention_yields_commits_and_preserves_totals(self):
        h=Harness();self.addCleanup(h.close)
        h.db.executemany("INSERT INTO business_self_deletions VALUES('c',1,?,1)",((i,) for i in range(751)));h.db.commit()
        witnessed=[]
        async def observer():
            while h.db.execute('SELECT COUNT(*) FROM business_self_deletions').fetchone()[0]:
                witnessed.append(h.db.in_transaction);await asyncio.sleep(0)
        await asyncio.gather(delete_batches(h.db,'business_self_deletions','created_at<2'),observer())
        self.assertGreaterEqual(len(witnessed),2);self.assertFalse(any(witnessed))
        h.repo.migrate();h.repo.migrate()
        for table,column in [('business_stats_seen','observed_at'),('archive_versions','observed_at'),('business_self_deletions','created_at')]:
            plan=' '.join(r[3] for r in h.db.execute(f'EXPLAIN QUERY PLAN SELECT rowid FROM {table} WHERE {column}<2 LIMIT 250'))
            self.assertIn('INDEX',plan)

    async def test_erase_does_not_decrypt_foreign_payloads_and_migrates_legacy(self):
        h=Harness();self.addCleanup(h.close)
        h.inbox.persist([dict(update_id=1),dict(update_id=2)],lambda raw:dict(account_id=300 if raw['update_id']==1 else 100,connection_id='d' if raw['update_id']==1 else 'c'))
        # Simulate a previous release, then restart the inbox migration.
        h.db.execute('UPDATE incoming_updates SET scope_known=0,scope_account=NULL,scope_connection=NULL');h.db.commit()
        restarted=DurableInbox(h.db,h.cipher)
        with patch.object(restarted,'payload',side_effect=AssertionError('must not decrypt during erase')):
            h.product.erase(1,restarted);h.product.erase(1,restarted)
        self.assertEqual([r[0] for r in h.db.execute('SELECT update_id FROM incoming_updates')],[1])

    async def test_backfill_database_error_rolls_back_checkpoint_and_retries(self):
        h=Harness();self.addCleanup(h.close)
        await h.feed(h.message())
        h.db.execute('DELETE FROM business_stats_seen');h.db.execute('DELETE FROM business_chat_stats');h.db.commit()
        with patch.object(h.repo,'record_message',side_effect=sqlite3.OperationalError('synthetic')):
            with self.assertRaises(sqlite3.OperationalError):h.repo.backfill(batch_size=1,max_batches=1)
        self.assertIsNone(h.db.execute("SELECT value FROM business_stats_progress WHERE name='backfill_rowid'").fetchone())
        self.assertEqual(h.repo.backfill(),1);self.assertEqual(h.repo.backfill(),0)

    def test_minimum_python_guard(self):
        with self.assertRaisesRegex(SystemExit,'3.11'):require_python((3,10,99))
        require_python((3,11,0))


class BillingFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_survives_storage_fault_and_credits_remaining_order_once(self):
        from billing import Billing
        from memberships import Memberships,TERMS_VERSION
        from payment_providers import Invoice
        h=Harness();self.addCleanup(h.close)
        members=Memberships(h.db)
        provider=SimpleNamespace(create=AsyncMock(side_effect=lambda order,url:Invoice(order['id'],order['id'],order['amount'],order['currency'],'active','https://t.me/synthetic')))
        billing=Billing(members,h.routes,{'synthetic':provider})
        orders=[await billing.create(owner,'synthetic',TERMS_VERSION) for owner in (1,3)]
        async def get(order):return Invoice(order['id'],order['id'],order['amount'],order['currency'],'paid')
        provider.get=AsyncMock(side_effect=get)
        original=billing.check;failed=False;done=asyncio.Event()
        async def checked(oid,*args,**kwargs):
            nonlocal failed
            if oid==orders[0]['id'] and not failed:
                failed=True
                h.db.execute('UPDATE purchase_orders SET check_failures=999 WHERE id=?',(oid,))
                raise sqlite3.OperationalError('synthetic')
            result=await original(oid,*args,**kwargs)
            if all(billing.order(o['id'])['credited_at'] is not None for o in orders):done.set()
            return result
        clock=int(time.time())+100
        original_sleep=asyncio.sleep
        async def paced(delay):
            nonlocal clock
            if delay>=30:clock+=70
            await original_sleep(0)
        with patch.object(billing,'check',side_effect=checked),patch('billing.time.time',side_effect=lambda:clock),patch('billing.asyncio.sleep',new=paced):
            task=asyncio.create_task(billing.reconcile())
            try:await asyncio.wait_for(done.wait(),2)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
        self.assertTrue(failed)
        self.assertNotEqual(billing.order(orders[0]['id'])['check_failures'],999)
        for order in orders:
            until=members.status(order['owner_id'])['pro_until']
            await original(order['id'],force=True)
            self.assertEqual(members.status(order['owner_id'])['pro_until'],until)

    async def test_supervisor_restarts_unexpected_exit_and_propagates_cancel(self):
        from billing import Billing
        from memberships import Memberships
        h=Harness();self.addCleanup(h.close);billing=Billing(Memberships(h.db),h.routes)
        reached=asyncio.Event();calls=0
        async def sweep():
            nonlocal calls
            calls+=1
            if calls==1:raise sqlite3.OperationalError('synthetic')
            if calls==2:return
            reached.set();await asyncio.Event().wait()
        original_sleep=asyncio.sleep
        async def fast(delay):await original_sleep(0)
        with patch.object(billing,'_reconcile_loop',side_effect=sweep),patch('billing.asyncio.sleep',new=fast):
            task=asyncio.create_task(billing.reconcile())
            try:await asyncio.wait_for(reached.wait(),1)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(calls,3)


class TimeoutFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_avatar_worker_cancellation_wins_over_simultaneous_result(self):
        from business_tools.avatars import AvatarCache
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;self.addCleanup(db.close)
        cache=AvatarCache(None,db,job_interval=0)
        async def photo(chat):
            cache.worker.cancel()
            return b'\xff\xd8\xffsynthetic'
        cache._bot_photo=photo
        await cache.start()
        self.addAsyncCleanup(cache.close)
        cache.request(1,100,200,'')
        with self.assertRaises(asyncio.CancelledError):await asyncio.wait_for(cache.worker,.5)

    async def test_import_upload_timeout_is_readable_and_releases_job(self):
        from business_tools.export_web import register_import
        h=Harness();self.addCleanup(h.close)
        app=web.Application();register_import(app,h.repo,h.routes,h.product,lambda:None)
        preview=next(route.handler for route in app.router.routes() if route.method=='POST' and route.resource.canonical=='/api/import/preview')
        class Content:
            async def iter_chunked(self,size):
                yield b'{';await asyncio.sleep(1)
        from business_tools.web_keys import ACTOR_KEY, OWNER_KEY
        class Request(dict):
            query={'account':'100'};content_length=None;content=Content()
        request=Request({OWNER_KEY:1,ACTOR_KEY:100})
        original=asyncio.timeout
        with patch('business_tools.export_web.asyncio.timeout',side_effect=lambda seconds:original(.001)):
            with self.assertRaises(web.HTTPBadRequest) as failure:
                await preview(request)
            self.assertIn('Загрузка заняла слишком долго',failure.exception.text)
        # A second attempt reaches the upload timeout, rather than a stale job.
        with patch('business_tools.export_web.asyncio.timeout',side_effect=lambda seconds:original(.001)):
            with self.assertRaises(web.HTTPBadRequest) as failure:
                await preview(request)
            self.assertIn('Загрузка заняла слишком долго',failure.exception.text)

    async def test_archive_emoji_timeout_is_bounded(self):
        from business_tools.web_archive import register_archive
        h=Harness();self.addCleanup(h.close);app=web.Application()
        async def stalled(ids):await asyncio.sleep(1)
        bot=SimpleNamespace(get_custom_emoji_stickers=stalled)
        register_archive(app,h.repo,None,bot)
        handler=next(route.handler for route in app.router.routes() if route.method=='GET' and route.resource.canonical=='/api/archive/emoji/{emoji}')
        request=SimpleNamespace(match_info={'emoji':'123'},query={})
        original=asyncio.timeout
        with patch('business_tools.web_archive.asyncio.timeout',side_effect=lambda seconds:original(.001)):
            with self.assertRaises(web.HTTPNotFound):await handler(request)
