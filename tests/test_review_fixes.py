"""Regression tests for the 2026-12-26 team review findings (R1-R4 + deploy/backup)."""
import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from erasure_guard import ErasureGuard
from growth import Growth
from admin_broadcast import BroadcastService
from admin_store import AdminStore
from business_tools.avatars import AvatarCache
from business_tools.chat_export import ExportError, inspect_export
from business_tools.export_import import EncryptedUpload, import_batch
from business_tools.seed_history import revoke_consent, seed_for_import
from memberships import Memberships
from payment_bot import CRITICAL_UPDATE_MAX_ATTEMPTS, PaymentBotApp, run_standalone
from product_state import ERASE_BATCH_SIZE
from release_support import Harness
from storage_maintenance import delete_batches, delete_batches_sync
from test_chat_export import export, source


class PaymentReviewFixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.members = Memberships(self.h.db)
        from billing import Billing
        self.billing = Billing(self.members, self.h.routes, {}, 'https://stats.example.test', amount='149')
        self.pay_app = PaymentBotApp(
            '999:synthetic-pay-token', self.h.db, self.h.routes, self.members, self.billing,
            main_bot_username='MainNyanBot',
        )
        self.pay_app.bot.set_my_commands = AsyncMock()
        self.addAsyncCleanup(self.pay_app.close)

    async def test_poison_critical_update_is_dead_lettered_and_pre_checkout_waits_in_order(self):
        bad = {'update_id': 1, 'message': {'message_id': 1, 'successful_payment': {'invoice_payload': 'x'}}}
        pre = {'update_id': 2, 'pre_checkout_query': {'id': 'pcq', 'from': {'id': 100, 'is_bot': False}}}
        polls = []
        order = []

        async def fake_get_updates(token, **kwargs):
            polls.append(kwargs.get('offset'))
            if len(polls) <= CRITICAL_UPDATE_MAX_ATTEMPTS:
                return [bad, pre]
            if len(polls) == CRITICAL_UPDATE_MAX_ATTEMPTS + 1:
                return []
            raise asyncio.CancelledError()

        async def fake_process(raw):
            if raw['update_id'] == 1:
                order.append('bad')
                raise ValueError('deterministic payment mismatch')
            order.append('pre')

        with patch.object(self.pay_app, 'process_raw_update', side_effect=fake_process), \
             patch('payment_bot.asyncio_helper.get_updates', side_effect=fake_get_updates), \
             patch('payment_bot.asyncio.sleep', AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await self.pay_app.poll()

        # The pre_checkout query is answered only after the earlier critical update succeeded or was dead-lettered.
        self.assertEqual(order, ['bad'] * CRITICAL_UPDATE_MAX_ATTEMPTS + ['pre'])
        self.assertEqual(self.pay_app._offset(), 3)
        rows = self.h.db.execute('SELECT update_id, error FROM payment_bot_dead_letters').fetchall()
        self.assertEqual([(row[0], row[1].split(':')[0]) for row in rows], [(1, 'ValueError')])

    def test_standalone_refuses_to_run_when_embedded_mode_is_enabled(self):
        with patch('payment_bot.load_dotenv'), \
             patch.dict('os.environ', {'PAYMENT_BOT_EMBEDDED': '1'}, clear=True):
            with self.assertRaises(SystemExit) as caught:
                asyncio.run(run_standalone())
        self.assertIn('PAYMENT_BOT_EMBEDDED', str(caught.exception))

    def test_recurring_refund_uses_charge_id_not_root_payload(self):
        now = int(time.time())
        period = 30 * 86400
        with self.h.db:
            for order_id, charge, credited, status in (
                ('root1', 'charge-root', now - 90, 'paid'),
                ('child1', 'charge-child', now - 20, 'paid'),
            ):
                self.h.db.execute(
                    "INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,"
                    "created_at,terms_version,invoice_id,status,credited_at,subscription_root,telegram_charge_id) "
                    "VALUES(?,?,?,'stars','199','XTR',?,?,?,?,?,?, 'root1', ?)",
                    (order_id, 1, 100, period, now - 100, 'v1', charge, status, credited, charge),
                )
            self.h.db.execute('INSERT OR REPLACE INTO memberships(owner_id,pro_until) VALUES(1,?)', (now + 10 * 86400,))
        self.assertTrue(self.members.refund('stars', telegram_charge_id='charge-child', order_id='root1', now=now))
        states = dict(self.h.db.execute('SELECT id,status FROM purchase_orders'))
        self.assertEqual(states, {'root1': 'paid', 'child1': 'refunded'})
        self.assertFalse(self.members.refund('stars', telegram_charge_id='charge-child', order_id='root1', now=now))
        self.assertTrue(self.members.refund('stars', telegram_charge_id='charge-root', order_id='root1', now=now))
        states = dict(self.h.db.execute('SELECT id,status FROM purchase_orders'))
        self.assertEqual(states['root1'], 'refunded')
        self.assertEqual(self.h.db.execute('SELECT pro_until FROM memberships WHERE owner_id=1').fetchone()[0], 0)


class StorageReviewFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_erase_async_finalize_clears_rows_written_during_yields_and_blocks_resume(self):
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time())
        count = ERASE_BATCH_SIZE + 5
        h.db.executemany("INSERT INTO messages VALUES(?,?,?,?,?)",
                         [('c', 200, i, '{}', now) for i in range(1, count + 1)])
        h.db.commit()
        from product_state import delete_batches as real_delete_batches
        from business_tools import cache_revision
        injected = {'done': False}
        before_revision = cache_revision.current(h.db, 1)

        async def racing_batches(db, table, where, args=(), batch_size=500):
            result = await real_delete_batches(db, table, where, args, batch_size=batch_size)
            if table == 'messages' and not injected['done']:
                injected['done'] = True
                # Invalidation is published before the first yield, not only at finalize.
                assert cache_revision.current(h.db, 1) > before_revision
                with db:
                    db.execute("INSERT INTO outbox(recipient_id,data,created_at,failed) VALUES(1,'{}',?,0)", (now,))
                    db.execute('INSERT OR REPLACE INTO notification_preferences(owner_id,paused) VALUES(1,0)')
                with self.assertRaises(RuntimeError):
                    h.product.collection(1, True)
            return result

        with patch('product_state.delete_batches', side_effect=racing_batches):
            await h.product.erase_async(1, h.inbox)
        self.assertTrue(injected['done'])
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox WHERE recipient_id=1').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM notification_preferences WHERE owner_id=1').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM messages').fetchone()[0], 0)

    def test_erasure_includes_broadcast_subscription_and_control_inbox_rows(self):
        h = Harness()
        self.addCleanup(h.close)
        h.db.executescript('''
            CREATE TABLE IF NOT EXISTS broadcast_recipients(job_id TEXT, owner_id INTEGER, state TEXT);
            CREATE TABLE IF NOT EXISTS broadcast_optouts(owner_id INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS subscription_notices(notice_key TEXT PRIMARY KEY, owner_id INTEGER);
        ''')
        h.db.execute("INSERT INTO broadcast_recipients VALUES('j',1,'pending'),('j',3,'pending')")
        h.db.execute('INSERT INTO broadcast_optouts VALUES(1),(3)')
        h.db.execute("INSERT INTO subscription_notices VALUES('n1',1),('n3',3)")
        h.db.execute("INSERT INTO incoming_updates(update_id,payload,received_at,lane,scope_known) "
                     "VALUES(9001,'{}',1,'control:1',1),(9003,'{}',1,'control:3',1)")
        h.db.commit()
        h.product.erase(1, h.inbox)
        self.assertEqual([r[0] for r in h.db.execute('SELECT owner_id FROM broadcast_recipients')], [3])
        self.assertEqual([r[0] for r in h.db.execute('SELECT owner_id FROM broadcast_optouts')], [3])
        self.assertEqual([r[0] for r in h.db.execute('SELECT notice_key FROM subscription_notices')], ['n3'])
        self.assertEqual([r[0] for r in h.db.execute('SELECT update_id FROM incoming_updates')], [9003])

    def test_restore_quarantine_clears_sessions_broadcasts_and_keeps_live_photos(self):
        import storage_admin
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time())
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        photo = root / 'profile_data' / 'photos' / '1.jpg'
        photo.parent.mkdir(parents=True)
        photo.write_bytes(b'live photo')
        h.db.executescript('''
            CREATE TABLE IF NOT EXISTS web_sessions(token TEXT, owner_id INTEGER);
            CREATE TABLE IF NOT EXISTS admin_sessions(actor_id INTEGER);
            CREATE TABLE IF NOT EXISTS broadcast_jobs(id TEXT PRIMARY KEY, created_by INTEGER, created_at INTEGER,
                updated_at INTEGER, text TEXT, status TEXT, total INTEGER, sent INTEGER, failed INTEGER,
                unknown INTEGER, started_at INTEGER, finished_at INTEGER, last_error TEXT);
            CREATE TABLE IF NOT EXISTS broadcast_recipients(job_id TEXT, owner_id INTEGER, state TEXT, attempts INTEGER,
                retry_at INTEGER, message_id INTEGER, error_code TEXT, updated_at INTEGER);
        ''')
        with h.db:
            h.db.execute("INSERT INTO invited_accounts VALUES(500,'old',?)", (now,))
            h.db.execute('INSERT INTO public_accounts VALUES(501,?)', (now,))
            h.db.execute('INSERT INTO web_sessions VALUES(?,1)', ('old-session',))
            h.db.execute('INSERT INTO admin_sessions VALUES(99)')
            h.db.execute("INSERT INTO broadcast_jobs VALUES('job1',99,?,?,'text','running',1,0,0,0,?,NULL,NULL)", (now, now, now))
            h.db.execute("INSERT INTO broadcast_recipients VALUES('job1',1,'pending',0,0,NULL,NULL,?)", (now,))
            h.db.execute("INSERT INTO outbox(recipient_id,data,created_at,failed) VALUES(1,'{}',?,0)", (now,))
            if 'profile_photos' in {r[0] for r in h.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
                h.db.execute('INSERT OR IGNORE INTO profile_photos(owner_id,user_id,photo_id,local_path,created_at) '
                             'VALUES(1,200,?,?,?)', ('p1', str(photo), now))
        guard = ErasureGuard(root / 'guard.aes', h.cipher)
        guard.record(0, 0)
        guard.record(1, int(time.time() * 1000) + 5000)
        settings = {'MY_CHAT_ID': '1', 'MY_ACCOUNT_IDS': '100'}
        target = root / 'restored.sqlite3'
        storage_admin.quarantine_restored(h.db, settings, h.cipher, guard, target)
        tables = {r[0] for r in h.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM invited_accounts').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM public_accounts').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM web_sessions').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM admin_sessions').fetchone()[0], 0)
        self.assertEqual(h.db.execute("SELECT status FROM broadcast_jobs WHERE id='job1'").fetchone()[0], 'cancelled')
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM broadcast_recipients').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT collecting FROM account_state WHERE account_id=100').fetchone()[0], 0)
        self.assertIsNone(h.db.execute('SELECT 1 FROM account_state WHERE account_id IN (500,501) LIMIT 1').fetchone())
        self.assertEqual(h.db.execute('SELECT erased_through FROM account_state WHERE account_id=100').fetchone()[0] >= guard.read()['1'], True)
        self.assertTrue(photo.exists(), 'live profile photo must not be unlinked by restore quarantine')
        if 'profile_photos' not in tables:
            pass

    async def test_delivery_budget_and_storage_maintenance_validation(self):
        h = Harness()
        self.addCleanup(h.close)
        with self.assertRaises(ValueError):
            await delete_batches(h.db, 'messages', '1=1', batch_size=0)
        with self.assertRaises(ValueError):
            delete_batches_sync(h.db, 'messages', '1=1', batch_size=-5)
        with self.assertRaises(ValueError):
            await delete_batches(h.db, 'messages; DROP TABLE messages', '1=1')


class InboxAndImportReviewFixTests(unittest.IsolatedAsyncioTestCase):
    def test_quarantined_business_update_keeps_and_retries_on_business_lane(self):
        h = Harness()
        self.addCleanup(h.close)

        def broken(raw):
            raise ValueError('shape')

        h.inbox.persist([h.message(1)], broken)
        row = h.db.execute('SELECT lane, quarantined_at FROM incoming_updates WHERE update_id=1').fetchone()
        self.assertEqual(row['lane'], 'business:c')
        self.assertIsNotNone(row['quarantined_at'])
        self.assertIsNone(h.inbox.next('business'))
        self.assertIsNone(h.inbox.next('control'))
        # Legacy rows stored the generic 'quarantine' lane: retry() must restore the real business lane.
        h.db.execute("UPDATE incoming_updates SET lane='quarantine' WHERE update_id=1")
        h.db.commit()
        h.inbox.retry(1)
        self.assertEqual(h.inbox.next('business')['update_id'], 1)
        self.assertIsNone(h.inbox.next('control'))

    async def test_lane_worker_survives_next_sqlite_error(self):
        h = Harness()
        self.addCleanup(h.close)
        calls = {'n': 0}

        def flaky_next(lane_prefix=None):
            calls['n'] += 1
            raise sqlite3.OperationalError('database is locked')

        async def dispatch(uid, payload):
            raise AssertionError('must not dispatch')

        with patch.object(h.inbox, 'next', side_effect=flaky_next):
            task = asyncio.create_task(h.inbox._work_lane('business', dispatch))
            try:
                await asyncio.sleep(0.05)
                self.assertFalse(task.done(), 'lane worker must survive sqlite errors')
                self.assertGreaterEqual(calls['n'], 1)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    def test_encrypted_upload_coalesces_tiny_chunks(self):
        upload = EncryptedUpload()
        self.addCleanup(upload.close)
        payload = bytes(range(256)) * 40  # 10 KiB
        for value in payload:
            upload.write(bytes([value]))
        upload.finish()
        self.assertEqual(upload.index, 1)  # one sealed block, not one record per byte
        reader = upload.reader()
        self.assertEqual(reader.read(len(payload) + 10), payload)
        self.assertEqual(reader.read(1), b'')

    def test_chat_export_rejects_foreign_sender_or_mismatched_peer(self):
        data = export()
        data['messages'][0]['from_id'] = 'user999'
        with self.assertRaises(ExportError):
            inspect_export(source(data), 100)
        data = export()
        data['id'] = 201
        with self.assertRaises(ExportError):
            inspect_export(source(data), 100)
        data = export()
        data['messages'][0]['from_id'] = 'user' + '9' * 30
        with self.assertRaises(ExportError):
            inspect_export(source(data), 100)
        self.assertEqual(inspect_export(source(export()), 100)['chat_id'], 200)

    def test_cross_owner_peer_seed_requires_explicit_consent(self):
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time())
        revoke_consent(h.db, 3)
        import_batch(h.repo, 1, 100, [(1, dict(sender_id=100, sent_at=now - 40 * 86400, text='forged',
                                                type='text', chat_id=300, chat_name='B'))])
        self.assertEqual(seed_for_import(h.repo, 100, 300), 0)
        self.assertIsNone(h.repo.stat(3, 300, 100))
        from business_tools.seed_history import grant_consent
        grant_consent(h.db, 3)
        self.assertEqual(seed_for_import(h.repo, 100, 300), 1)

    async def test_import_setup_failure_does_not_stick_in_importing(self):
        from aiohttp.test_utils import TestClient, TestServer
        from business_tools.service import BusinessToolsService
        from business_tools import webapp
        from test_webapp import TOKEN, signed
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        h = Harness(str(Path(tmp.name) / 'import.sqlite3'))
        self.addCleanup(h.close)
        client = TestClient(TestServer(webapp.create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        headers = {'Authorization': 'tma ' + signed(100)}
        resp = await client.post('/api/import/preview?account=100', data=source(export(3)).read(), headers=headers)
        self.assertEqual(resp.status, 202)
        job = await resp.json()
        current = {}
        for _ in range(200):
            current = await (await client.get('/api/import', headers=headers)).json()
            if current.get('state') == 'preview':
                break
            await asyncio.sleep(0.01)
        self.assertEqual(current.get('state'), 'preview')
        with patch('business_tools.export_web.ImportWorker', side_effect=RuntimeError('setup boom')):
            started = await client.post('/api/import/' + job['id'] + '/start', headers=headers)
            self.assertEqual(started.status, 200)
            for _ in range(200):
                current = await (await client.get('/api/import', headers=headers)).json()
                if current.get('state') != 'importing':
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(current.get('state'), 'error')
        resp2 = await client.post('/api/import/preview?account=100', data=source(export(3)).read(), headers=headers)
        self.assertEqual(resp2.status, 202)


class BroadcastAndAvatarReviewFixTests(unittest.IsolatedAsyncioTestCase):
    def _service(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        routes = {10: 1}
        members = Memberships(db)
        growth = Growth(db, routes, {99}, (), 'SyntheticBot')
        now = 1_800_000_000
        growth.start(10, '', 'start:10', username='one', display_name='one', now=now)
        db.execute('UPDATE growth_users SET registered_at=?, legacy=0 WHERE user_id=1', (now,))
        db.commit()
        store = AdminStore(db)
        bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=100)))
        return BroadcastService(db, routes, growth, members, store, bot), now

    def _start(self, service, now, request_id):
        job = service.create_draft(99, now=now)
        service.update_text(job['id'], 'Привет', now=now)
        service.set_audience(job['id'], 'all', now=now)
        service.start(job['id'], 99, request_id=request_id, now=now)
        return job['id']

    async def test_resume_finishes_job_when_last_inflight_row_completed_while_paused(self):
        service, now = self._service()
        job_id = self._start(service, now, 'r1')
        item = service.claim(now=now)
        self.assertIsNotNone(item)
        service.pause(job_id, 99, request_id='r2', now=now)
        service._set_state(item, 'sent', None, 0, message_id=5, now=now)
        self.assertEqual(service.get(job_id)['status'], 'paused')
        self.assertEqual(service.resume(job_id, 99, request_id='r3', now=now)['status'], 'done')

    async def test_unexpected_post_claim_error_does_not_leave_sending_row(self):
        service, now = self._service()
        self._start(service, now, 'r4')
        with patch.object(service, 'eligibility', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                await service.deliver_one(now=now)
        states = [r[0] for r in service.db.execute("SELECT state FROM broadcast_recipients")]
        self.assertNotIn('sending', states)
        self.assertEqual(states, ['unknown'])

    async def test_avatar_worker_survives_failing_fallback_save(self):
        h = Harness()
        self.addCleanup(h.close)
        cache = AvatarCache(None, h.db, job_interval=0.01, bot_workers=1)
        await cache.queue.put((1, 100, 200, 'user', None))
        cache.pending.add((100, 200))
        real_save = cache._save
        calls = {'save': 0}

        async def boom_load(*args, **kwargs):
            raise RuntimeError('load failed')

        def flaky_save(*args, **kwargs):
            calls['save'] += 1
            if calls['save'] == 1:
                raise RuntimeError('save failed')
            return real_save(*args, **kwargs)

        cache._load = boom_load
        cache._save = flaky_save
        task = asyncio.create_task(cache._worker_loop())
        try:
            await asyncio.sleep(0.06)
            self.assertFalse(task.done(), 'worker loop must survive a failing fallback save')
            self.assertEqual(cache.queue.qsize(), 0)
            self.assertNotIn((100, 200), cache.pending)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


if __name__ == '__main__':
    unittest.main()
