import sqlite3
import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp import web
from aiohttp.test_utils import TestServer
from billing import Billing
from memberships import Memberships, TERMS_VERSION
from payment_providers import XRocket, Invoice, PaymentError, payment_error_text


class InvoiceRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db)
        self.provider = XRocket('synthetic', 'synthetic-secret')
        self.provider.quote = AsyncMock(return_value=('1.490000', 'USDT'))
        self.provider.create = AsyncMock(side_effect=lambda order, _: Invoice('10', order['id'], order['amount'],
            order['currency'], 'active', 'https://t.me/xRocket?start=test'))
        self.billing = Billing(self.members, {100:100}, {'xrocket':self.provider}, 'https://example.test')

    async def test_quote_is_frozen_and_receipt_uses_usdt(self):
        order = await self.billing.create(100, 'xrocket', TERMS_VERSION)
        self.assertEqual((order['amount'], order['currency']), ('1.490000', 'USDT'))
        self.provider.quote.return_value = ('9.000000', 'USDT')
        again = await self.billing.create(100, 'xrocket', TERMS_VERSION)
        self.assertEqual(again['amount'], '1.490000')
        self.provider.quote.assert_awaited_once()
        self.assertTrue(self.billing.accept('xrocket', Invoice('10', order['id'], '1.49', 'USDT', 'paid')))
        self.assertTrue(self.members.pro(100))

    async def test_definite_rejection_does_not_block_next_attempt_for_an_hour(self):
        self.provider.create.side_effect = PaymentError('asset_not_found', http_status=404, definitive=True)
        with self.assertRaises(PaymentError):
            await self.billing.create(100, 'xrocket', TERMS_VERSION)
        self.assertEqual(self.db.execute('SELECT status FROM purchase_orders').fetchone()[0], 'failed')
        self.provider.create.side_effect = lambda o, _: Invoice('11', o['id'], o['amount'], o['currency'], 'active', 'https://t.me/xRocket')
        new = await self.billing.create(100, 'xrocket', TERMS_VERSION)
        self.assertEqual(new['status'], 'active')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0], 2)

    async def test_old_uncreated_rub_invoice_recovers_to_new_usdt_order(self):
        self.db.execute('INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version) '
            "VALUES('old',100,'xrocket','149','RUB',2592000,?,?)", (int(time.time()), TERMS_VERSION))
        self.db.commit()
        self.provider.get = AsyncMock(side_effect=PaymentError('invoice_not_found', http_status=404, definitive=True))
        order = await self.billing.create(100, 'xrocket', TERMS_VERSION)
        self.assertNotEqual(order['id'], 'old')
        self.assertEqual(order['currency'], 'USDT')
        self.assertEqual(self.billing.order('old')['status'], 'failed')

    async def test_uncertain_create_is_recovered_by_client_id_without_second_post(self):
        self.provider.create.side_effect = PaymentError('provider_unavailable')
        with self.assertRaises(PaymentError):
            await self.billing.create(100, 'xrocket', TERMS_VERSION)
        old = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
        self.provider.get = AsyncMock(return_value=Invoice('11', old['id'], old['amount'], 'USDT', 'active', 'https://t.me/xRocket'))
        recovered = await self.billing.create(100, 'xrocket', TERMS_VERSION)
        self.assertEqual(recovered['id'], old['id'])
        self.provider.create.assert_awaited_once()

    async def test_missing_invoice_backoff_survives_restart_and_keeps_order(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.provider.get=AsyncMock(side_effect=PaymentError('invoice_not_found',http_status=404,definitive=True))
        now=int(time.time())
        with patch('billing.time.time',return_value=now):
            with self.assertRaises(PaymentError):await self.billing.check(order['id'])
        saved=self.billing.order(order['id'])
        self.assertEqual(saved['next_check_at'],now+900)
        self.assertEqual(saved['check_failures'],1)
        self.assertEqual((saved['status'],saved['invoice_id'],saved['pay_url']),('active',order['invoice_id'],order['pay_url']))
        self.assertFalse(self.members.pro(100))
        restarted=Billing(Memberships(self.db),{100:100},{'xrocket':self.provider},'https://example.test')
        with patch('billing.time.time',return_value=now+61):
            await restarted.check(order['id'])
        self.provider.get.assert_awaited_once()
        with patch('billing.time.time',return_value=now+900):
            with self.assertRaises(PaymentError):await restarted.check(order['id'])
        self.assertEqual(restarted.order(order['id'])['next_check_at'],now+900+1800)

    async def test_missing_invoice_still_accepts_late_verified_receipt_once(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.provider.get=AsyncMock(side_effect=PaymentError('invoice_not_found',http_status=404))
        with self.assertRaises(PaymentError):await self.billing.check(order['id'])
        paid=Invoice('10',order['id'],order['amount'],order['currency'],'paid')
        self.assertTrue(self.billing.accept('xrocket',paid))
        until=self.members.status(100)['pro_until']
        self.assertFalse(self.billing.accept('xrocket',paid))
        self.assertEqual(self.members.status(100)['pro_until'],until)
        await self.billing.check(order['id'])
        self.provider.get.assert_awaited_once()

    async def test_manual_check_bypasses_background_delay_and_resets_on_success(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.provider.get=AsyncMock(side_effect=PaymentError('invoice_not_found',http_status=404))
        now=int(time.time())
        with patch('billing.time.time',return_value=now):
            with self.assertRaises(PaymentError):await self.billing.check(order['id'])
        self.provider.get.side_effect=None
        self.provider.get.return_value=Invoice('10',order['id'],order['amount'],order['currency'],'active',order['pay_url'])
        with patch('billing.time.time',return_value=now+10):
            result=await self.billing.check(order['id'],force=True)
        self.assertEqual((result['check_failures'],result['next_check_at'],result['failure_code']),(0,0,None))
        self.assertIsNone(result['credited_at'])

    async def test_long_missing_backoff_is_capped_at_six_hours(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.provider.get=AsyncMock(side_effect=PaymentError('invoice_not_found',http_status=404))
        self.db.execute('UPDATE purchase_orders SET check_failures=100 WHERE id=?',(order['id'],));self.db.commit()
        now=int(time.time())
        with patch('billing.time.time',return_value=now):
            with self.assertRaises(PaymentError):await self.billing.check(order['id'])
        self.assertEqual(self.billing.order(order['id'])['next_check_at'],now+21600)

    async def test_paid_webhook_during_failed_lookup_is_not_overwritten(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        async def lookup(_):
            self.billing.accept('xrocket',Invoice('10',order['id'],order['amount'],order['currency'],'paid'))
            raise PaymentError('invoice_not_found',http_status=404)
        self.provider.get=AsyncMock(side_effect=lookup)
        result=await self.billing.check(order['id'])
        self.assertEqual(result['status'],'paid')
        self.assertEqual(result['check_failures'],0)
        self.assertTrue(self.members.pro(100))

    async def test_transient_failure_backs_off_but_bad_receipt_never_credits(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.provider.get=AsyncMock(side_effect=PaymentError('provider_unavailable'))
        now=int(time.time())
        with patch('billing.time.time',return_value=now):
            with self.assertRaises(PaymentError):await self.billing.check(order['id'])
        self.assertEqual(self.billing.order(order['id'])['next_check_at'],now+60)
        self.provider.get.side_effect=None
        self.provider.get.return_value=Invoice('10',order['id'],'999',order['currency'],'paid')
        with patch('billing.time.time',return_value=now+60):
            with self.assertRaises(PaymentError):await self.billing.check(order['id'])
        self.assertFalse(self.members.pro(100))
        self.assertEqual(self.billing.order(order['id'])['failure_code'],'invoice_mismatch')

    async def test_background_worker_skips_invoice_during_saved_backoff(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.db.execute('UPDATE purchase_orders SET next_check_at=?,checked_at=0 WHERE id=?',
                        (int(time.time())+900,order['id']));self.db.commit()
        self.provider.get=AsyncMock(side_effect=PaymentError('invoice_not_found',http_status=404))
        with self.assertNoLogs('billing',level='WARNING'):
            with patch('billing.asyncio.sleep',side_effect=asyncio.CancelledError):
                with self.assertRaises(asyncio.CancelledError):await self.billing.reconcile()
        self.provider.get.assert_not_awaited()

    async def test_existing_orders_survive_new_schedule_columns_migration(self):
        order=await self.billing.create(100,'xrocket',TERMS_VERSION)
        self.db.execute('ALTER TABLE purchase_orders DROP COLUMN check_failures')
        self.db.execute('ALTER TABLE purchase_orders DROP COLUMN next_check_at');self.db.commit()
        Memberships(self.db)
        saved=self.billing.order(order['id'])
        for field in ('id','owner_id','amount','currency','terms_version','invoice_id','status'):
            self.assertEqual(saved[field],order[field])
        self.assertEqual((saved['check_failures'],saved['next_check_at']),(0,0))


class ProviderErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_unauthorized_error_is_actionable_and_response_detail_is_not_exposed(self):
        async def reject(request):
            return web.json_response({'detail':'Bearer secret-must-not-be-logged'}, status=401)
        app = web.Application()
        app.router.add_get('/api/v1/app-info', reject)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        provider = XRocket('fake', 'secret')
        provider.base = str(server.make_url('')).rstrip('/')
        with self.assertRaises(PaymentError) as caught:
            await provider.request('GET', '/api/v1/app-info')
        self.assertEqual(caught.exception.code, 'unauthorized')
        self.assertTrue(caught.exception.definitive)
        self.assertNotIn('secret', str(caught.exception))
        self.assertIn('временно недоступен', payment_error_text(caught.exception))
        self.assertNotIn('токен', payment_error_text(caught.exception))

    async def test_provider_retry_after_is_respected(self):
        calls = []
        async def limited(request):
            calls.append(1)
            return web.json_response({'type':'/api/problems/rate_limit_exceeded'}, status=429, headers={'Retry-After':'120'})
        app = web.Application()
        app.router.add_get('/api/v1/rates', limited)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        provider = XRocket('fake', 'secret')
        provider.base = str(server.make_url('')).rstrip('/')
        for _ in range(2):
            with self.assertRaises(PaymentError) as caught:
                await provider.quote('149', 'RUB')
            self.assertEqual(caught.exception.code, 'rate_limit')
        self.assertEqual(len(calls), 1)
