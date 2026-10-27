import asyncio
import base64
import io
import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from telethon.errors import FloodWaitError
from business_tools.avatars import AvatarCache
from business_tools import cache_revision, webapp
from business_tools.service import BusinessToolsService
from message_crypto import MessageCipher, EncryptionError
from product_state import ProductState
from profile_monitor.models import ProfileSnapshot
from profile_monitor.repository import ProfileRepository
from profile_monitor.retention import retire_photos, cleanup_files
from profile_monitor.scheduler import ProfileScheduler
from reliable import DurableInbox
from release_support import Harness
from safe_logging import install
from test_webapp import TOKEN, signed


class PipelineReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness()

    async def asyncTearDown(self):
        self.h.close()

    async def test_full_outbox_drops_only_notification_and_commits_archive(self):
        h=self.h
        h.db.executemany("INSERT INTO outbox(recipient_id,data,created_at,failed) VALUES(1,'{}',?,0)",[(int(time.time()),)]*2000)
        h.db.commit()
        await h.feed(h.message())
        await h.feed(h.message(2,'new version',int(time.time())))
        self.assertIsNone(h.inbox.next())
        self.assertEqual(h.cipher.open_payload({'old':h.ctx['load_message'](('c',200,1))})['old']['text'],'new version')
        self.assertEqual(h.db.execute('SELECT count FROM notification_drops WHERE recipient_id=1').fetchone()[0],1)
        self.assertEqual(h.repo.analytics(1,100,200)['metrics']['p_edits'],1)

    async def test_failed_notifications_do_not_consume_active_capacity(self):
        h=self.h
        h.db.executemany("INSERT INTO outbox(recipient_id,data,created_at,failed) VALUES(1,'{}',1,1)",[()]*2000)
        h.db.commit()
        await h.feed(h.message());await h.feed(h.message(2,'edit',int(time.time())))
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox WHERE failed=0').fetchone()[0],1)
        self.assertIsNone(h.inbox.next())

    async def test_poison_update_is_preserved_and_lane_continues_then_can_retry(self):
        h=self.h;h.inbox.max_attempts=1
        h.inbox.persist([h.message(1),h.message(2,mid=2)],h.ctx['normalize_update'])
        done=asyncio.Event()
        async def dispatch(uid,payload):
            if uid==1:raise RuntimeError('synthetic poison')
            await h.ctx['dispatch_incoming'](uid,payload);done.set()
        worker=asyncio.create_task(h.inbox.work(dispatch))
        try:await asyncio.wait_for(done.wait(),2)
        finally:worker.cancel();await asyncio.gather(worker,return_exceptions=True)
        self.assertEqual(h.inbox.health()['quarantined'],1)
        row=h.db.execute('SELECT * FROM incoming_updates WHERE update_id=1').fetchone()
        self.assertIsNotNone(row['payload'])
        h.inbox.retry(1)
        row=h.inbox.next();await h.ctx['dispatch_incoming'](1,h.inbox.payload(row))
        self.assertEqual(h.inbox.health()['quarantined'],0)

    async def test_normalization_error_does_not_rollback_other_updates_or_checkpoint(self):
        h=self.h
        def normalize(raw):
            if raw['update_id']==1:raise ValueError('shape')
            return h.ctx['normalize_update'](raw)
        h.inbox.persist([h.message(1),h.message(2,mid=2)],normalize)
        self.assertEqual(h.inbox.offset,3)
        self.assertEqual(h.inbox.next()['update_id'],2)
        self.assertNotIn('исходное синтетическое сообщение','\n'.join(h.db.iterdump()))
        h.inbox.retry(1)
        done=asyncio.Event()
        async def dispatch(uid,payload):
            await h.ctx['dispatch_incoming'](uid,payload)
            if uid==2:done.set()
        worker=asyncio.create_task(h.inbox.work(dispatch,h.ctx['normalize_update']))
        try:await asyncio.wait_for(done.wait(),2)
        finally:worker.cancel();await asyncio.gather(worker,return_exceptions=True)
        self.assertIsNone(h.inbox.next())

    async def test_startup_validates_pending_inbox_key_and_refuses_silent_owner_transfer(self):
        h=self.h;h.inbox.persist([h.message()],h.ctx['normalize_update'])
        wrong=MessageCipher(base64.b64encode(b'z'*32).decode())
        with self.assertRaises(EncryptionError):wrong.validate_database_key(h.db)
        with self.assertRaises(ValueError):ProductState(h.db,{100:3})
        self.assertEqual(h.db.execute('SELECT owner_id FROM account_state WHERE account_id=100').fetchone()[0],1)

    async def test_erasure_includes_quarantined_raw_updates_but_not_other_owner(self):
        h=self.h;other=h.message(2);other['business_message']['business_connection_id']='d'
        def broken(raw):raise ValueError('synthetic shape')
        h.inbox.persist([h.message(1),other],broken)
        h.product.erase(1,h.inbox)
        self.assertEqual([r[0] for r in h.db.execute('SELECT update_id FROM incoming_updates')],[2])

    async def test_floodwait_is_not_reported_as_successful_check(self):
        h=self.h;repo=ProfileRepository(h.db)
        repo.add(1,ProfileSnapshot(12,'synthetic','Test',None,None,None))
        repo.add(1,ProfileSnapshot(13,'synthetic_other','Other',None,None,None))
        h.db.execute('UPDATE profile_watchers SET last_checked_at=1');h.db.commit()
        service=type('Service',(),{'check_row':AsyncMock(side_effect=FloodWaitError(request=None,capture=120))})()
        await ProfileScheduler(repo,service).run_cycle(pause_between=False)
        row=repo.get(1,12)
        self.assertEqual(row['last_error'],'FloodWait 120s')
        self.assertEqual(row['last_checked_at'],1)
        self.assertGreater(row['last_attempt_at'],1)
        self.assertEqual(service.check_row.await_count,1)


class CacheReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_avatar_hits_and_304_reuse_statistics_but_messages_invalidate(self):
        h=Harness();self.addCleanup(h.close)
        await h.feed(h.message())
        avatars=AvatarCache(None,h.db)
        avatars._save((100,200),b'\x89PNG\r\n\x1a\nsynthetic',300)
        client=TestClient(TestServer(webapp.create_app(TOKEN,h.repo,BusinessToolsService(None,h.repo,None,{}),h.routes,avatars=avatars)))
        await client.start_server()
        headers={'Authorization':'tma '+signed()}
        try:
            with patch.object(webapp,'web_chats',wraps=webapp.web_chats) as calls:
                self.assertEqual((await client.get('/api/overview',headers=headers)).status,200)
                count=calls.call_count;revision=cache_revision.current(h.db)
                photo=await client.get('/api/avatars/200?account=100',headers=headers)
                self.assertEqual(photo.status,200)
                self.assertEqual((await client.get('/api/avatars/200?account=100',headers={**headers,'If-None-Match':photo.headers['ETag']})).status,304)
                await client.get('/api/overview',headers=headers)
                self.assertEqual(calls.call_count,count)
                self.assertEqual(cache_revision.current(h.db),revision)
                await h.feed(h.message(2,mid=2))
                await client.get('/api/overview',headers=headers)
                self.assertGreater(calls.call_count,count)
            for path in ('/api/chats/'+('9'*30)+'?account=100','/api/avatars/'+('9'*30)+'?account=100'):
                self.assertEqual((await client.get(path,headers=headers)).status,400)
            for method,path,status in [('get','/api/unknown',404),('post','/api/overview',405)]:
                response=await getattr(client,method)(path,headers=headers)
                self.assertEqual(response.status,status)
                self.assertEqual(response.content_type,'application/json')
                self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
        finally:await client.close()


class StorageAndLoggingReviewTests(unittest.TestCase):
    def test_log_message_traceback_and_file_url_redact_synthetic_token(self):
        install();token='123456789:abcdefghijklmnopqrstuvwxyz_12345'
        stream=io.StringIO();handler=logging.StreamHandler(stream)
        logger=logging.getLogger('token-regression');logger.addHandler(handler);logger.setLevel(logging.INFO)
        try:
            try:raise RuntimeError('https://api.telegram.org/bot'+token+'/sendMessage')
            except RuntimeError:logger.exception('Failed request %s','https://api.telegram.org/file/bot'+token+'/file')
            self.assertNotIn(token,stream.getvalue())
            self.assertIn('RuntimeError',stream.getvalue())
        finally:logger.removeHandler(handler)

    def test_current_photo_survives_and_superseded_file_is_unlinked_only_after_commit(self):
        h=Harness();self.addCleanup(h.close);repo=ProfileRepository(h.db)
        with tempfile.TemporaryDirectory() as folder:
            current=Path(folder)/'current.jpg';old=Path(folder)/'old.jpg'
            current.write_bytes(b'current');old.write_bytes(b'old')
            repo.add(1,ProfileSnapshot(12,'synthetic','Test',None,None,'current'),str(current))
            repo.add_photo(1,12,'old',str(old),1)
            h.db.execute('UPDATE profile_photos SET created_at=1');h.db.commit()
            with h.db:retire_photos(h.db,100)
            self.assertTrue(old.exists());self.assertTrue(current.exists())
            cleanup_files(h.db,folder)
            self.assertFalse(old.exists());self.assertTrue(current.exists())
            self.assertEqual(h.db.execute('SELECT photo_id FROM profile_photos').fetchone()[0],'current')
