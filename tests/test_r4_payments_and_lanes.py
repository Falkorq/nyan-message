"""Tests for R4: payment_bot durability, DurableInbox split lanes, DeliveryBudget RAM pacing,
BroadcastService query reduction, and shared aiohttp.ClientSession reuse."""
import asyncio
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer

from admin_broadcast import BroadcastService
from admin_store import AdminStore
from billing import Billing
from growth import Growth
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_bot import PaymentBotApp
from payment_providers import CryptoPay, Platega, PlategaCrypto, XRocket
from release_support import Harness
from reliable import DeliveryBudget, DurableInbox


MERCHANT = '11111111-1111-4111-8111-111111111111'
TRANSACTION = '22222222-2222-4222-8222-222222222222'


class PaymentBotDurabilityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.members = Memberships(self.h.db)
        self.billing = Billing(self.members, self.h.routes, {}, 'https://stats.example.test', amount='149')
        self.pay_app = PaymentBotApp(
            '999:synthetic-pay-token',
            self.h.db,
            self.h.routes,
            self.members,
            self.billing,
            main_bot_username='MainNyanBot',
        )
        self.pay_app.bot.set_my_commands = AsyncMock()
        self.pay_app.bot.send_message = AsyncMock()
        self.pay_app.bot.answer_pre_checkout_query = AsyncMock()
        self.pay_app.bot.answer_callback_query = AsyncMock()
        self.pay_app.bot.create_invoice_link = AsyncMock(return_value='https://t.me/$synthetic_stars_invoice')
        self.addAsyncCleanup(self.pay_app.close)

    def _successful_payment_update(self, update_id, order_id, charge_id='tg-charge-1'):
        now = int(time.time())
        return {
            'update_id': update_id,
            'message': {
                'message_id': update_id,
                'date': now,
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'successful_payment': {
                    'currency': 'XTR',
                    'total_amount': 199,
                    'invoice_payload': order_id,
                    'telegram_payment_charge_id': charge_id,
                    'provider_payment_charge_id': 'prov-1',
                    'is_recurring': True,
                    'subscription_expiration_date': now + PERIOD_SECONDS,
                },
            },
        }

    async def test_sqlite_busy_during_successful_payment_does_not_advance_offset_and_recovers(self):
        order = await self.pay_app.stars.create(100, TERMS_VERSION)
        paid_raw = self._successful_payment_update(101, order['id'])
        ui_raw = {
            'update_id': 102,
            'message': {
                'message_id': 102,
                'date': int(time.time()),
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'text': '/start',
                'entities': [{'offset': 0, 'length': 6, 'type': 'bot_command'}],
            },
        }

        poll_offsets = []
        seen_updates = []
        real_successful = self.pay_app.stars.successful
        attempts = {'paid': 0}

        async def flaky_successful(msg):
            attempts['paid'] += 1
            if attempts['paid'] == 1:
                self.h.db.execute('INSERT OR IGNORE INTO payment_bot_checkpoint(id, offset, updated_at) VALUES(99, 1, 1)')
                raise sqlite3.OperationalError('database is locked')
            return await real_successful(msg)

        real_process = self.pay_app.process_raw_update

        async def tracking_process(raw):
            seen_updates.append(raw['update_id'])
            return await real_process(raw)

        async def fake_get_updates(token, **kwargs):
            poll_offsets.append(kwargs.get('offset'))
            if len(poll_offsets) == 1:
                # Out-of-order batch should be sorted; 101 fails so 102 must NOT run yet.
                return [ui_raw, paid_raw]
            if len(poll_offsets) == 2:
                return [paid_raw, ui_raw]
            raise asyncio.CancelledError()

        with patch.object(self.pay_app.stars, 'successful', side_effect=flaky_successful), \
             patch.object(self.pay_app, 'process_raw_update', side_effect=tracking_process), \
             patch('payment_bot.asyncio_helper.get_updates', side_effect=fake_get_updates), \
             patch('payment_bot.asyncio.sleep', AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await self.pay_app.poll()

        self.assertEqual(poll_offsets, [None, None, 103])
        self.assertEqual(seen_updates, [101, 101, 102])
        self.assertEqual(self.pay_app._offset(), 103)
        self.assertFalse(self.h.db.in_transaction)
        self.assertTrue(self.members.pro(1))

    async def test_bad_ui_update_does_not_block_payment_and_refund_or_sub_failure_halts_offset(self):
        order = await self.pay_app.stars.create(100, TERMS_VERSION)
        bad_ui = {
            'update_id': 10,
            'message': {
                'message_id': 10,
                'date': int(time.time()),
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'text': '/start',
                'entities': [{'offset': 0, 'length': 6, 'type': 'bot_command'}],
            },
        }
        paid = self._successful_payment_update(11, order['id'], charge_id='tg-charge-2')
        refund = {
            'update_id': 12,
            'message': {
                'message_id': 12,
                'date': int(time.time()) + 10,
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'refunded_payment': {
                    'currency': 'XTR',
                    'total_amount': 199,
                    'invoice_payload': order['id'],
                    'telegram_payment_charge_id': 'tg-charge-2',
                    'provider_payment_charge_id': 'prov-2',
                },
            },
        }

        offsets = []
        refund_attempts = {'count': 0}
        real_refunded = self.pay_app.stars.refunded

        def flaky_refunded(msg):
            refund_attempts['count'] += 1
            if refund_attempts['count'] == 1:
                raise RuntimeError('transient refund error')
            return real_refunded(msg)

        async def fake_get_updates(token, **kwargs):
            offsets.append(kwargs.get('offset'))
            if len(offsets) == 1:
                return [bad_ui, paid, refund]
            if len(offsets) == 2:
                return [refund]
            raise asyncio.CancelledError()

        self.pay_app.bot.send_message.side_effect = RuntimeError('telegram send error')
        with patch.object(self.pay_app.stars, 'refunded', side_effect=flaky_refunded), \
             patch('payment_bot.asyncio_helper.get_updates', side_effect=fake_get_updates), \
             patch('payment_bot.asyncio.sleep', AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await self.pay_app.poll()

        # update 10 (UI error) and 11 (paid) advanced offset to 12; update 12 failed once and recovered on retry.
        self.assertEqual(offsets, [None, 12, 13])
        self.assertEqual(self.pay_app._offset(), 13)
        self.assertFalse(self.members.pro(1))

    async def test_pre_checkout_only_batch_advances_offset(self):
        order = await self.pay_app.stars.create(100, TERMS_VERSION)
        pre_checkout = {
            'update_id': 50,
            'pre_checkout_query': {
                'id': 'pcq-1',
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'currency': 'XTR',
                'total_amount': 199,
                'invoice_payload': order['id'],
            },
        }
        offsets = []

        async def fake_get_updates(token, **kwargs):
            offsets.append(kwargs.get('offset'))
            if len(offsets) == 1:
                return [pre_checkout]
            raise asyncio.CancelledError()

        with patch('payment_bot.asyncio_helper.get_updates', side_effect=fake_get_updates):
            with self.assertRaises(asyncio.CancelledError):
                await self.pay_app.poll()

        self.assertEqual(offsets, [None, 51])
        self.assertEqual(self.pay_app._offset(), 51)
        self.pay_app.bot.answer_pre_checkout_query.assert_awaited_once()

    async def test_subscription_update_failure_does_not_advance_offset_and_recovers(self):
        order = await self.pay_app.stars.create(100, TERMS_VERSION)
        now = int(time.time())
        sub_raw = {
            'update_id': 70,
            'subscription': {
                'user': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'invoice_payload': order['id'],
                'state': 'canceled',
            },
        }
        offsets = []
        attempts = {'n': 0}
        real_sub = self.pay_app.stars.subscription_changed

        def flaky_sub(update, uid):
            attempts['n'] += 1
            if attempts['n'] == 1:
                raise sqlite3.OperationalError('database is locked')
            return real_sub(update, uid)

        async def fake_get_updates(token, **kwargs):
            offsets.append(kwargs.get('offset'))
            if len(offsets) == 1:
                return [sub_raw]
            if len(offsets) == 2:
                return [sub_raw]
            raise asyncio.CancelledError()

        with patch.object(self.pay_app.stars, 'subscription_changed', side_effect=flaky_sub), \
             patch('payment_bot.asyncio_helper.get_updates', side_effect=fake_get_updates), \
             patch('payment_bot.asyncio.sleep', AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await self.pay_app.poll()

        self.assertEqual(offsets, [None, None, 71])
        self.assertEqual(self.pay_app._offset(), 71)
        row = self.h.db.execute(
            'SELECT state, last_update_id FROM star_subscriptions WHERE invoice_payload=?',
            (order['id'],),
        ).fetchone()
        self.assertEqual((row['state'], row['last_update_id']), ('canceled', 70))

    async def test_run_standalone_configures_sqlite_pragmas_and_passes_manage_intervals_false(self):
        import os
        import tempfile
        from pathlib import Path
        import payment_bot

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / 'pay.sqlite3'
            seed_db = sqlite3.connect(db_path)
            seed_db.execute(
                'CREATE TABLE connections('
                'connection_id TEXT PRIMARY KEY, account_id INTEGER NOT NULL, '
                'recipient_id INTEGER NOT NULL, enabled INTEGER NOT NULL)'
            )
            seed_db.commit()
            seed_db.close()

            observed = {}
            real_product_state = payment_bot.ProductState

            def spy_product_state(db, routes, **kwargs):
                observed['product_kwargs'] = dict(kwargs)
                observed['pragmas'] = {
                    'synchronous': db.execute('PRAGMA synchronous').fetchone()[0],
                    'cache_size': db.execute('PRAGMA cache_size').fetchone()[0],
                    'busy_timeout': db.execute('PRAGMA busy_timeout').fetchone()[0],
                    'temp_store': db.execute('PRAGMA temp_store').fetchone()[0],
                    'secure_delete': db.execute('PRAGMA secure_delete').fetchone()[0],
                    'journal_mode': db.execute('PRAGMA journal_mode').fetchone()[0],
                }
                return real_product_state(db, routes)

            env = {
                'PAYMENT_BOT_TOKEN': '999:synthetic-token',
                'MY_CHAT_ID': '1',
                'MY_ACCOUNT_IDS': '100',
                'DB_PATH': str(db_path),
                'STARS_PAYMENTS_ENABLED': '0',
            }
            with patch.dict(os.environ, env, clear=True), \
                 patch('payment_bot.load_dotenv'), \
                 patch('payment_bot.tighten_permissions'), \
                 patch('payment_bot.ProductState', side_effect=spy_product_state), \
                 patch.object(payment_bot.PaymentBotApp, 'poll', AsyncMock(side_effect=asyncio.CancelledError())):
                with self.assertRaises(asyncio.CancelledError):
                    await payment_bot.run_standalone()

            self.assertEqual(observed['product_kwargs'], {'manage_intervals': False})
            self.assertEqual(observed['pragmas']['synchronous'], 2)
            self.assertEqual(observed['pragmas']['cache_size'], -65536)
            self.assertGreaterEqual(observed['pragmas']['busy_timeout'], 15000)
            self.assertEqual(observed['pragmas']['temp_store'], 2)
            self.assertEqual(observed['pragmas']['secure_delete'], 1)
            self.assertEqual(str(observed['pragmas']['journal_mode']).lower(), 'wal')


class DurableInboxLaneAndBudgetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)

    def test_message_versions_changed_at_index_and_lane_prefix_filtering(self):
        indexes = {
            row[1]
            for row in self.h.db.execute("PRAGMA index_list('message_versions')").fetchall()
        }
        self.assertIn('message_versions_changed_at', indexes)

        control_raw = {
            'update_id': 1,
            'message': {
                'message_id': 1,
                'date': int(time.time()),
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'text': '/start',
            },
        }
        biz_raw = self.h.message(2, mid=10)
        self.h.inbox.persist([control_raw, biz_raw], self.h.ctx['normalize_update'])

        self.assertEqual(self.h.inbox.next()['update_id'], 1)
        self.assertEqual(self.h.inbox.next('control')['update_id'], 1)
        self.assertEqual(self.h.inbox.next('business')['update_id'], 2)
        with self.assertRaises(ValueError):
            self.h.inbox.next('unknown')

    async def test_business_lane_progresses_while_control_handler_is_blocked(self):
        control_raw = {
            'update_id': 1,
            'message': {
                'message_id': 1,
                'date': int(time.time()),
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'text': '/start',
            },
        }
        biz_1 = self.h.message(2, mid=11)
        biz_2 = self.h.message(3, mid=12)
        self.h.inbox.persist([control_raw, biz_1, biz_2], self.h.ctx['normalize_update'])

        control_entered = asyncio.Event()
        control_release = asyncio.Event()
        business_done = asyncio.Event()
        processed = []

        async def dispatch(uid, payload):
            processed.append((uid, payload['kind']))
            if payload['kind'] == 'control':
                control_entered.set()
                await control_release.wait()
                self.h.inbox.done(uid)
                return
            self.h.inbox.done(uid)
            if uid == 3:
                business_done.set()

        worker = asyncio.create_task(self.h.inbox.work(dispatch))
        try:
            await asyncio.wait_for(control_entered.wait(), timeout=2)
            await asyncio.wait_for(business_done.wait(), timeout=2)
            self.assertIn((2, 'business_message'), processed)
            self.assertIn((3, 'business_message'), processed)
            self.assertIsNone(self.h.inbox.next('business'))
            self.assertIsNotNone(self.h.inbox.next('control'))
            control_release.set()
            await asyncio.sleep(0.05)
            self.assertIsNone(self.h.inbox.next())
        finally:
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker

    async def test_delivery_budget_take_uses_ram_only_and_postpone_persists(self):
        # Insert an active cooldown for recipient 77 and an expired one for recipient 88.
        now = time.time()
        self.h.db.execute('INSERT INTO delivery_cooldowns VALUES(?, ?)', (77, now + 0.25))
        self.h.db.execute('INSERT INTO delivery_cooldowns VALUES(?, ?)', (88, now - 10))
        self.h.db.commit()

        budget = DeliveryBudget(self.h.db, per_second=100, per_recipient=0.1)
        self.assertIn(77, budget._cooldowns)
        self.assertNotIn(88, budget._cooldowns)

        # Trace all SQLite statements executed during normal take() calls.
        queries = []
        self.h.db.set_trace_callback(queries.append)
        try:
            t0 = time.monotonic()
            await budget.take(10)
            await budget.take(20)
            elapsed_other = time.monotonic() - t0
            self.assertLess(elapsed_other, 0.2)
            self.assertEqual(queries, [])

            # Persisted active cooldown for 77 is honored from RAM without SQL queries.
            await budget.take(77)
            self.assertGreaterEqual(time.monotonic() - t0, 0.2)
            self.assertEqual(queries, [])

            # postpone() persists to SQLite delivery_cooldowns.
            budget.postpone(55, 10)
            self.assertTrue(any('delivery_cooldowns' in q for q in queries))
        finally:
            self.h.db.set_trace_callback(None)

        row = self.h.db.execute('SELECT until_at FROM delivery_cooldowns WHERE recipient_id=55').fetchone()
        self.assertIsNotNone(row)
        self.assertGreater(row[0], time.time() + 8)
        self.assertIsNone(self.h.db.execute('SELECT 1 FROM delivery_cooldowns WHERE recipient_id=10').fetchone())


class BroadcastOptimizationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.routes = {10: 1, 2: 2, 3: 3}
        self.members = Memberships(self.db)
        self.growth = Growth(self.db, self.routes, {99}, (), 'SyntheticBot')
        now = 1_800_000_000
        for actor, name in ((10, 'one'), (2, 'two'), (3, 'three')):
            self.growth.start(actor, '', f'start:{actor}', username=name, display_name=name, now=now)
        self.db.execute('UPDATE growth_users SET registered_at=?, legacy=0 WHERE user_id IN (1,2,3)', (now,))
        self.db.commit()
        self.store = AdminStore(self.db)
        self.bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=100)))
        self.service = BroadcastService(self.db, self.routes, self.growth, self.members, self.store, self.bot)

    async def test_delivery_avoids_sqlite_master_get_and_counts_and_retry_updates_job_counters(self):
        now = 1_800_000_000
        job = self.service.create_draft(99, now=now)
        self.service.update_text(job['id'], 'Привет', now=now)
        self.service.set_audience(job['id'], 'all', now=now)
        self.service.start(job['id'], 99, request_id='start-opt', now=now)

        # Fail recipient 1 ambiguously, send recipient 2, fail recipient 3 ambiguously.
        self.bot.send_message.side_effect = [TimeoutError(), SimpleNamespace(message_id=200), TimeoutError()]

        queries = []
        self.db.set_trace_callback(queries.append)
        try:
            with patch.object(self.service, 'get', wraps=self.service.get) as get_spy, \
                 patch.object(self.service, 'counts', wraps=self.service.counts) as counts_spy:
                for i in range(3):
                    self.assertTrue(await self.service.deliver_one(now=now + i))
        finally:
            self.db.set_trace_callback(None)

        get_spy.assert_not_called()
        counts_spy.assert_not_called()
        self.assertFalse(any('sqlite_master' in q for q in queries))

        done_job = self.service.get(job['id'])
        self.assertEqual(done_job['status'], 'done')
        self.assertEqual(done_job['sent'], 1)
        self.assertEqual(done_job['unknown'], 2)
        self.assertEqual(done_job['failed'], 0)

        # Retrying 'unknown' must reset broadcast_jobs.unknown back to 0 via counts(job_id).
        retried_job, count = self.service.retry(job['id'], 'unknown', 99, request_id='retry-opt', now=now + 10)
        self.assertEqual(count, 2)
        self.assertEqual(retried_job['status'], 'running')
        self.assertEqual(retried_job['sent'], 1)
        self.assertEqual(retried_job['unknown'], 0)


class ProviderSessionReuseTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_providers_reuse_session_and_billing_close_closes_them(self):
        hits = []

        async def platega_handler(request):
            hits.append(('platega', request.path))
            return web.json_response({'transactionId': TRANSACTION, 'status': 'PENDING'})

        async def cryptopay_handler(request):
            hits.append(('cryptobot', request.path))
            return web.json_response({'ok': True, 'result': {'items': []}})

        async def xrocket_handler(request):
            hits.append(('xrocket', request.path))
            return web.json_response([{'currency': 'USDT', 'rate': '0.01'}])

        app = web.Application()
        app.router.add_get('/transaction/{id}', platega_handler)
        app.router.add_post('/getInvoices', cryptopay_handler)
        app.router.add_get('/api/v1/rates', xrocket_handler)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        base = str(server.make_url('')).rstrip('/')

        platega = Platega(MERCHANT, 'secret', 'https://example.test/return')
        platega_crypto = PlategaCrypto(MERCHANT, 'secret', 'https://example.test/return')
        cryptobot = CryptoPay('token')
        xrocket = XRocket('token', 'webhook-secret')
        for p in (platega, platega_crypto, cryptobot, xrocket):
            p.base = base

        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        billing = Billing(Memberships(db), {1: 1}, {
            'platega': platega,
            'platega_crypto': platega_crypto,
            'cryptobot': cryptobot,
            'xrocket': xrocket,
        })
        self.addAsyncCleanup(billing.close)

        await platega.request('GET', '/transaction/' + TRANSACTION)
        s_platega = platega._session
        await platega.request('GET', '/transaction/' + TRANSACTION)
        self.assertIs(platega._session, s_platega)
        self.assertEqual(s_platega.timeout.total, 30)

        await platega_crypto.request('GET', '/transaction/' + TRANSACTION)
        s_pc = platega_crypto._session
        await platega_crypto.request('GET', '/transaction/' + TRANSACTION)
        self.assertIs(platega_crypto._session, s_pc)
        self.assertEqual(s_pc.timeout.total, 30)

        await cryptobot.request('getInvoices', invoice_ids='1')
        s_cp = cryptobot._session
        await cryptobot.request('getInvoices', invoice_ids='2')
        self.assertIs(cryptobot._session, s_cp)
        self.assertEqual(s_cp.timeout.total, 10)

        await xrocket.request('GET', '/api/v1/rates', base='RUB', assets='USDT')
        s_xr = xrocket._session
        await xrocket.request('GET', '/api/v1/rates', base='RUB', assets='USDT')
        self.assertIs(xrocket._session, s_xr)
        self.assertEqual(s_xr.timeout.total, 10)

        self.assertEqual(len(hits), 8)
        await billing.close()
        for session in (s_platega, s_pc, s_cp, s_xr):
            self.assertTrue(session.closed)

        # Recreating lazily after close works seamlessly.
        await platega.request('GET', '/transaction/' + TRANSACTION)
        self.assertIsNotNone(platega._session)
        self.assertIsNot(platega._session, s_platega)
        self.assertFalse(platega._session.closed)

    async def test_get_session_recreates_when_event_loop_changes(self):
        provider = CryptoPay('token')
        provider._session = MagicMock(closed=False)
        provider._session_loop = object()
        session = await provider._get_session()
        try:
            self.assertIs(provider._session_loop, asyncio.get_running_loop())
            self.assertFalse(session.closed)
        finally:
            await provider.close()


if __name__ == '__main__':
    unittest.main()
