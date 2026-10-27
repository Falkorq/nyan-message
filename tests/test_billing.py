import hashlib
import hmac
import json
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from access_control import AccessManager
from billing import Billing
from billing_web import register_billing
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_providers import CryptoPay, XRocket, Invoice, PaymentError


class PurchaseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db, [1])
        self.provider = CryptoPay('synthetic-token')
        self.billing = Billing(self.members, {1: 1, 2: 2}, {'cryptobot': self.provider}, 'https://example.test')

        async def create(order, callback):
            return Invoice('100', order['id'], order['amount'], 'RUB', 'active', 'https://t.me/CryptoBot?start=synthetic')
        self.provider.create = AsyncMock(side_effect=create)

    async def test_complimentary_free_paid_expiry_and_duplicate_receipt(self):
        self.assertTrue(self.members.pro(1))
        self.assertFalse(self.members.pro(2))
        order = await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        self.assertTrue(self.members.credit('cryptobot', '100', order['id'], '149.00', 'RUB', now=1000))
        self.assertFalse(self.members.credit('cryptobot', '100', order['id'], '149', 'RUB', now=2000))
        self.assertEqual(self.members.status(2, now=1001)['pro_until'], 1000+PERIOD_SECONDS)
        self.assertEqual(self.members.status(2, now=1000+PERIOD_SECONDS)['plan'], 'free')
        restarted = Memberships(self.db)
        self.assertFalse(restarted.credit('cryptobot', '100', order['id'], '149', 'RUB'))

    async def test_renewal_keeps_remaining_time(self):
        first = await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        self.members.credit('cryptobot', '100', first['id'], '149', 'RUB', now=1000)
        self.provider.create.side_effect = lambda o, _: Invoice('101', o['id'], o['amount'], 'RUB', 'active', 'https://t.me/x')
        second = await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        self.members.credit('cryptobot', '101', second['id'], '149', 'RUB', now=1100)
        self.assertEqual(self.members.status(2)['pro_until'], 1000+2*PERIOD_SECONDS)

    async def test_wrong_price_currency_id_and_terms_do_not_grant_access(self):
        with self.assertRaises(PaymentError):
            await self.billing.create(2, 'cryptobot', 'old-terms')
        self.provider.create.assert_not_awaited()
        order = await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        for amount, currency, invoice_id in [('1', 'RUB', '100'), ('149', 'USD', '100'), ('149', 'RUB', '999'), ('NaN', 'RUB', '100')]:
            with self.assertRaises(ValueError):
                self.members.credit('cryptobot', invoice_id, order['id'], amount, currency)
        self.assertFalse(self.members.pro(2))
        self.assertFalse(self.members.credit('xrocket', '100', order['id'], '149', 'RUB'))

    async def test_pending_reuse_and_foreign_status_check(self):
        first, second = await __import__('asyncio').gather(*[self.billing.create(2, 'cryptobot', TERMS_VERSION) for _ in range(2)])
        self.assertEqual(first['id'], second['id'])
        self.provider.create.assert_awaited_once()
        with self.assertRaises(PaymentError):
            await self.billing.check(first['id'], 1)
        paid = Invoice('100', first['id'], '149', 'RUB', 'paid')
        self.provider.get = AsyncMock(return_value=paid)
        await self.billing.check(first['id'], 2, force=True)
        self.assertTrue(self.members.pro(2))
        before = self.members.status(2)['pro_until']
        self.billing.accept('cryptobot', paid)
        self.assertEqual(self.members.status(2)['pro_until'], before)

    async def test_ambiguous_create_is_not_blindly_repeated(self):
        self.provider.create.side_effect = PaymentError('provider_unavailable')
        with self.assertRaises(PaymentError):
            await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        with self.assertRaises(PaymentError):
            await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        self.provider.create.assert_awaited_once()

    async def test_credit_rollback_keeps_receipt_retriable(self):
        order = await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        self.db.execute("CREATE TRIGGER reject_entitlement BEFORE INSERT ON memberships BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.members.credit('cryptobot', '100', order['id'], '149', 'RUB')
        self.assertIsNone(self.billing.order(order['id'])['credited_at'])
        self.db.execute('DROP TRIGGER reject_entitlement')
        self.assertTrue(self.members.credit('cryptobot', '100', order['id'], '149', 'RUB'))

    async def test_late_webhook_can_recover_ambiguous_create(self):
        self.provider.create.side_effect = PaymentError('provider_unavailable')
        with self.assertRaises(PaymentError):
            await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        order_id = self.db.execute('SELECT id FROM purchase_orders').fetchone()[0]
        self.assertTrue(self.billing.accept('cryptobot', Invoice('100', order_id, '149', 'RUB', 'paid')))
        self.assertEqual(self.billing.order(order_id)['invoice_id'], '100')
        self.assertTrue(self.members.pro(2))

    async def test_public_join_persists_without_invitation_and_revoke_blocks_rejoin(self):
        routes = {1: 1}
        access = AccessManager(self.db, routes, {}, {1})
        self.assertTrue(access.join(2))
        self.assertEqual(access.list(), [])
        self.assertFalse(self.members.pro(2))
        self.assertEqual(AccessManager(self.db, {1: 1}, {}, {1}).routes[2], 2)
        self.assertTrue(access.revoke(2))
        self.assertFalse(access.join(2))
        access.grant(2)
        self.assertTrue(access.join(2))


class SignatureTests(unittest.TestCase):
    def test_crypto_signature_uses_exact_raw_body(self):
        provider = CryptoPay('synthetic-token')
        raw = b'{"update_type": "invoice_paid"}'
        sig = hmac.new(hashlib.sha256(provider.token.encode()).digest(), raw, hashlib.sha256).hexdigest()
        self.assertTrue(provider.verify(raw, {'crypto-pay-api-signature': sig}))
        self.assertFalse(provider.verify(raw+b' ', {'crypto-pay-api-signature': sig}))
        self.assertFalse(provider.verify(raw, {}))

    def test_xrocket_requires_webhook_secret_current_version_and_fresh_timestamp(self):
        provider = XRocket('api-token', 'webhook-secret')
        raw = b'{"type":"invoice"}'
        timestamp = str(int(time.time()*1000))
        sig = hmac.new(b'webhook-secret', timestamp.encode()+b'.'+raw, hashlib.sha256).hexdigest()
        headers = {'Signature': sig, 'Signature-Timestamp': timestamp, 'Signature-Version': 'v1'}
        self.assertTrue(provider.verify(raw, headers))
        self.assertFalse(provider.verify(raw, dict(headers, **{'Signature-Version': 'v2'})))
        self.assertFalse(provider.verify(raw, dict(headers, **{'Signature-Timestamp': '1'})))
        self.assertFalse(provider.verify(raw+b' ', headers))
        self.assertIsNone(provider.event({'type': 'future'}))


class ProviderHttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_current_xrocket_contract_auth_payload_and_201_response(self):
        async def create(request):
            self.assertEqual(request.headers['Authorization'], 'Bearer synthetic')
            data = await request.json()
            self.assertEqual(data['priceAmount'], '1.490000')
            self.assertEqual(data['priceCurrency'], 'USDT')
            self.assertNotIn('payoutCurrency', data)
            self.assertEqual(data['numPayments'], 1)
            self.assertEqual(data['expiresIn'], 3600000)
            return web.json_response(dict(id='11', clientInvoiceId=data['clientInvoiceId'], priceAmount='1.490000',
                priceCurrency='USDT', status='active', links={'telegramBotLink': 'https://t.me/xRocket?start=inv_test'}), status=201)
        async def rates(request):
            self.assertEqual(request.query['base'], 'RUB')
            self.assertEqual(request.query['assets'], 'USDT')
            return web.json_response([{'currency': 'USDT', 'rate': '100'}])
        app = web.Application()
        app.router.add_post('/api/v1/invoices', create)
        app.router.add_get('/api/v1/rates', rates)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        provider = XRocket('synthetic', 'secret')
        provider.base = str(server.make_url('')).rstrip('/')
        amount, currency = await provider.quote('149.00', 'RUB')
        result = await provider.create(dict(id='order', amount=amount, currency=currency), 'https://example.test/webhook')
        self.assertEqual(result.id, '11')
        self.assertEqual(result.order_id, 'order')

    async def test_crypto_contract(self):
        async def create(request):
            self.assertEqual(request.headers['Crypto-Pay-API-Token'], 'synthetic')
            data = await request.json()
            self.assertEqual((data['currency_type'], data['fiat'], data['amount']), ('fiat', 'RUB', '149.00'))
            return web.json_response({'ok': True, 'result': dict(invoice_id=11, payload=data['payload'],
                currency_type='fiat', fiat='RUB', amount='149.00', status='active', bot_invoice_url='https://t.me/CryptoBot')})
        app = web.Application()
        app.router.add_post('/createInvoice', create)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        provider = CryptoPay('synthetic')
        provider.base = str(server.make_url('')).rstrip('/')
        result = await provider.create(dict(id='order', amount='149.00', currency='RUB'), '')
        self.assertEqual(result.id, '11')


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    setUp = PurchaseTests.setUp
    async def test_signed_callback_duplicate_and_tampered_body(self):
        order = await self.billing.create(2, 'cryptobot', TERMS_VERSION)
        app = web.Application()
        register_billing(app, self.billing)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        raw = json.dumps(dict(update_type='invoice_paid', payload=dict(invoice_id=100, payload=order['id'],
            currency_type='fiat', fiat='RUB', amount='149', status='paid'))).encode()
        signature = hmac.new(hashlib.sha256(self.provider.token.encode()).digest(), raw, hashlib.sha256).hexdigest()
        url = '/payments/webhooks/cryptobot'
        self.assertEqual((await client.post(url, data=raw)).status, 401)
        self.assertFalse(self.members.pro(2))
        headers = {'crypto-pay-api-signature': signature}
        self.assertEqual((await client.post(url, data=raw, headers=headers)).status, 200)
        until = self.members.status(2)['pro_until']
        self.assertEqual((await client.post(url, data=raw, headers=headers)).status, 200)
        self.assertEqual(self.members.status(2)['pro_until'], until)
        self.assertEqual((await client.post(url, data=raw+b' ', headers=headers)).status, 401)
