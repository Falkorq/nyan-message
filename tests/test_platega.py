"""Platega contracts and payment recovery, using synthetic credentials and local HTTP."""
import json
import os
import sqlite3
import time
import unittest
from decimal import Decimal
from uuid import uuid4
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from billing import Billing
from billing_web import register_billing
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_providers import Platega, PlategaCrypto, PaymentError

MERCHANT = '11111111-1111-4111-8111-111111111111'
TRANSACTION = '22222222-2222-4222-8222-222222222222'
OTHER = '33333333-3333-4333-8333-333333333333'


class PlategaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db)
        self.provider = Platega(MERCHANT, 'synthetic-secret', 'https://example.test/help')
        self.billing = Billing(self.members, {2: 2}, {'platega': self.provider}, 'https://example.test')

    async def server(self, app):
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        self.provider.base = str(server.make_url('')).rstrip('/')
        return server

    async def create(self):
        self.provider.request = AsyncMock(return_value={
            'transactionId': TRANSACTION, 'redirect': 'https://pay.platega.io/test',
            'status': 'PENDING', 'expiresIn': '00:15:00'})
        return await self.billing.create(2, 'platega', TERMS_VERSION)

    def event(self, order, **changes):
        return dict(id=TRANSACTION, payload=order['id'], amount=149, currency='RUB',
                    status='CONFIRMED', paymentMethod=2, **changes)

    async def client(self):
        app = web.Application()
        register_billing(app, self.billing)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    def headers(self):
        return {'X-MerchantId': MERCHANT, 'X-Secret': 'synthetic-secret'}

    async def test_real_http_create_get_contract_and_extension_once(self):
        state = {}

        async def create(request):
            self.assertEqual(request.headers['X-MerchantId'], MERCHANT)
            self.assertEqual(request.headers['X-Secret'], 'synthetic-secret')
            body = await request.json()
            self.assertEqual(body['paymentMethod'], 2)
            self.assertEqual(body['paymentDetails'], {'amount': 149, 'currency': 'RUB'})
            self.assertEqual(body['metadata'], {'userId': '2', 'user_email': '2@telegram.org'})
            self.assertEqual(body['return'], 'https://example.test/help')
            self.assertEqual(body['failedUrl'], body['return'])
            self.assertNotIn('id', body)
            self.assertNotIn('callbackUrl', body)
            state.update(body)
            return web.json_response(dict(transactionId=TRANSACTION,
                redirect='https://pay.platega.io/test', status='PENDING', expiresIn='00:15:00'))

        async def get(request):
            self.assertEqual(request.match_info['id'], TRANSACTION)
            self.assertEqual(request.headers['X-Secret'], 'synthetic-secret')
            return web.json_response(dict(id=TRANSACTION, payload=state['payload'],
                paymentDetails=state['paymentDetails'], status='CONFIRMED'))

        app = web.Application()
        app.router.add_post('/transaction/process', create)
        app.router.add_get('/transaction/{id}', get)
        await self.server(app)
        self.db.execute('INSERT INTO memberships VALUES(2,?,0)', (int(time.time())+86400,))
        self.db.commit()
        before = self.members.status(2)['pro_until']
        order = await self.billing.create(2, 'platega', TERMS_VERSION)
        self.assertAlmostEqual(order['expires_at']-int(time.time()), 900, delta=2)
        self.assertIsNone(order['credited_at'])
        await self.billing.check(order['id'], 2, force=True)
        self.assertEqual(self.members.status(2)['pro_until'], before+PERIOD_SECONDS)

        # Restart and replay cannot grant another month.
        restarted = Billing(Memberships(self.db), {2: 2}, {'platega': self.provider})
        self.assertFalse(restarted.accept('platega', self.provider.event(self.event(order))))
        self.assertEqual(self.members.status(2)['pro_until'], before+PERIOD_SECONDS)

    async def test_crypto_http_method_13_shared_callback_and_exact_buyer_fee(self):
        self.provider = PlategaCrypto(MERCHANT, 'synthetic-secret', 'https://example.test/help', buyer_fee_percent='5')
        self.billing.providers['platega_crypto'] = self.provider
        state = {}

        async def create(request):
            body = await request.json()
            self.assertEqual(body['paymentMethod'], 13)
            self.assertEqual(body['paymentDetails'], {'amount': 149, 'currency': 'RUB'})
            self.assertEqual(body['metadata']['user_email'], '2@telegram.org')
            state.update(body)
            return web.json_response(dict(transactionId=TRANSACTION, redirect='https://pay.platega.io/crypto',
                status='PENDING', expiresIn='00:15:00.1234567'))

        async def get(request):
            return web.json_response(dict(id=TRANSACTION, payload=state['payload'], status='CONFIRMED',
                paymentDetails={'amount': 156.45, 'currency': 'RUB'}))

        app = web.Application()
        app.router.add_post('/transaction/process', create)
        app.router.add_get('/transaction/{id}', get)
        await self.server(app)
        order = await self.billing.create(2, 'platega_crypto', TERMS_VERSION)
        self.assertEqual(order['platega_buyer_fee_percent'], '5')
        self.assertEqual(order['provider'], 'platega_crypto')
        self.assertEqual(order['pay_url'], 'https://pay.platega.io/crypto')
        client = await self.client()
        body = dict(self.event(order), paymentMethod=13, amount=156.45)
        path = '/payments/webhooks/platega'
        for change in ({'amount': 156.44}, {'amount': 156.46}, {'currency': 'USDT'}, {'id': OTHER}, {'paymentMethod': 2}):
            self.assertEqual((await client.post(path, json=dict(body, **change), headers=self.headers())).status, 400)
            self.assertFalse(self.members.pro(2))
        self.assertEqual((await client.post(path, json=body, headers={})).status, 401)
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        until = self.members.status(2)['pro_until']
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        self.assertEqual(self.members.status(2)['pro_until'], until)
        self.assertEqual(self.billing.order(order['id'])['status'], 'paid')
        self.assertFalse(self.billing.accept('platega_crypto', await self.provider.get(order)))
        self.assertEqual(self.members.status(2)['pro_until'], until)

    async def test_crypto_only_shared_callback_accepts_cancel_and_late_confirmation(self):
        self.provider = PlategaCrypto(MERCHANT, 'synthetic-secret', 'https://example.test/help', buyer_fee_percent='5')
        self.billing.providers = {'platega_crypto': self.provider}
        self.provider.request = AsyncMock(return_value=dict(transactionId=TRANSACTION,
            redirect='https://pay.platega.io/crypto', status='PENDING'))
        order = await self.billing.create(2, 'platega_crypto', TERMS_VERSION)
        client = await self.client()
        body = dict(self.event(order), paymentMethod=13, amount=156.45, status='CANCELED')
        path = '/payments/webhooks/platega'
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        self.assertEqual(self.billing.order(order['id'])['status'], 'cancelled')
        self.assertFalse(self.members.pro(2))
        body['status'] = 'CONFIRMED'
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        self.assertTrue(self.members.pro(2))

    def test_crypto_configuration_independent_of_sbp_and_other_crypto(self):
        with patch.dict(os.environ, {'PLATEGA_CRYPTO_PAYMENTS_ENABLED': '1', 'PLATEGA_MERCHANT_ID': MERCHANT,
                'PLATEGA_SECRET': 'synthetic', 'WEBAPP_URL': 'https://example.test',
                'PLATEGA_CRYPTO_BUYER_FEE_PERCENT': '5', 'CRYPTO_PAYMENTS_ENABLED': '0'}, clear=True):
            billing = Billing.from_env(self.members, {2: 2})
            self.assertEqual(list(billing.providers), ['platega_crypto'])
            self.assertEqual(billing.providers['platega_crypto'].payment_method, 13)
            self.assertEqual(billing.providers['platega_crypto'].buyer_amount({'amount': '149.00'}), '156.45')
    async def test_webhook_requires_both_headers_and_exact_order_amount_currency_id(self):
        order = await self.create()
        client = await self.client()
        path = '/payments/webhooks/platega'
        body = self.event(order)
        for headers in ({}, {'X-MerchantId': MERCHANT}, dict(self.headers(), **{'X-Secret': 'wrong'}),
                        dict(self.headers(), **{'X-MerchantId': OTHER})):
            self.assertEqual((await client.post(path, json=body, headers=headers)).status, 401)
        for change in ({'amount': 1}, {'currency': 'USD'}, {'id': OTHER}, {'amount': 'NaN'}):
            self.assertEqual((await client.post(path, json=dict(body, **change), headers=self.headers())).status, 400)
            self.assertFalse(self.members.pro(2))
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        until = self.members.status(2)['pro_until']
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        self.assertEqual(self.members.status(2)['pro_until'], until)

    async def test_cancelled_duplicate_and_late_confirmation(self):
        order = await self.create()
        client = await self.client()
        path = '/payments/webhooks/platega'
        body = self.event(order)
        cancelled = dict(body, status='CANCELED')
        for _ in range(2):
            self.assertEqual((await client.post(path, json=cancelled, headers=self.headers())).status, 200)
        self.assertEqual(self.billing.order(order['id'])['status'], 'cancelled')
        self.assertFalse(self.members.pro(2))
        self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        until = self.members.status(2)['pro_until']
        await client.post(path, json=cancelled, headers=self.headers())
        self.assertEqual(self.billing.order(order['id'])['status'], 'paid')
        self.assertEqual(self.members.status(2)['pro_until'], until)

    async def test_ambiguous_creation_not_repeated_and_webhook_recovers(self):
        self.provider.request = AsyncMock(side_effect=PaymentError('provider_unavailable'))
        for _ in range(2):
            with self.assertRaises(PaymentError):
                await self.billing.create(2, 'platega', TERMS_VERSION)
        self.provider.request.assert_awaited_once()
        order = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
        self.assertTrue(self.billing.accept('platega', self.provider.event(self.event(order))))
        self.assertTrue(self.members.pro(2))

    async def test_incomplete_creation_preserves_id_for_status_recovery(self):
        self.provider.request = AsyncMock(return_value={
            'transactionId': TRANSACTION, 'expiresIn': '00:15:00'})
        with self.assertRaises(PaymentError):
            await self.billing.create(2, 'platega', TERMS_VERSION)
        order = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
        self.assertEqual(order['invoice_id'], TRANSACTION)
        self.assertEqual(order['failure_code'], 'invalid_invoice_response')
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'],
            paymentDetails={'amount': 149, 'currency': 'RUB'}, status='CONFIRMED')
        checked = await self.billing.check(order['id'], 2, force=True)
        self.assertIsNotNone(checked['credited_at'])
        self.assertEqual(self.provider.request.await_args.args, ('GET', '/transaction/'+TRANSACTION))

    async def test_url_response_variant_keeps_payable_link(self):
        self.provider.request = AsyncMock(return_value=dict(transactionId=TRANSACTION,
            url='https://pay.platega.io/test', expiresIn='00:15:00'))
        order = await self.billing.create(2, 'platega', TERMS_VERSION)
        self.assertEqual(order['pay_url'], 'https://pay.platega.io/test')

    async def test_fractional_and_optional_expiry_keep_created_payment_link(self):
        for expires in ('00:15:00.1234567', '0.00:15:00', '00:15:00', 900, None, '', 'PT15M'):
            with self.subTest(expires=expires):
                invoice_id = str(uuid4())
                self.provider.request = AsyncMock(return_value=dict(transactionId=invoice_id,
                    redirect='https://pay.platega.io/test', expiresIn=expires, status='PENDING'))
                order = dict(id='synthetic', owner_id=2, amount='149.00', currency='RUB', created_at=int(time.time()))
                invoice = await self.provider.create(order, '')
                self.assertEqual(invoice.url, 'https://pay.platega.io/test')
                self.assertEqual(invoice.id, invoice_id)
                self.assertAlmostEqual(invoice.expires_at-int(time.time()), 900, delta=2)
                self.provider.request.assert_awaited_once()
                self.assertEqual(self.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0], 0)

    async def test_status_check_recovers_unissued_link_and_zero_fee_snapshot(self):
        self.provider.request = AsyncMock(return_value={'transactionId': TRANSACTION})
        with self.assertRaises(PaymentError):
            await self.billing.create(2, 'platega', TERMS_VERSION)
        order = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
        self.assertEqual(order['platega_buyer_fee_percent'], '0')
        self.provider.buyer_fee_percent = Decimal('4.5')
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'], status='PENDING',
            paymentDetails={'amount': 155.71, 'currency': 'RUB'}, expiresIn='00:14:59.1234567',
            redirect='https://pay.platega.io/test')
        checked = await self.billing.check(order['id'], 2, force=True)
        self.assertEqual(checked['platega_buyer_fee_percent'], '4.5')
        self.assertEqual(checked['pay_url'], 'https://pay.platega.io/test')
        self.assertEqual(checked['status'], 'active')
        self.assertIsNotNone(checked['issued_at'])
        self.assertIsNone(checked['failure_code'])
        self.assertAlmostEqual(checked['expires_at']-int(time.time()), 899, delta=2)
        self.assertFalse(self.members.pro(2))
        self.assertEqual(self.provider.request.await_args.args, ('GET', '/transaction/'+TRANSACTION))

    async def test_issued_zero_fee_snapshot_is_not_rewritten_by_later_config(self):
        order = await self.create()
        self.provider.buyer_fee_percent = Decimal('4.5')
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'], status='CONFIRMED',
            paymentDetails={'amount': 155.71, 'currency': 'RUB'})
        with self.assertRaises(PaymentError):
            await self.billing.check(order['id'], 2, force=True)
        self.assertEqual(self.billing.order(order['id'])['platega_buyer_fee_percent'], '0')
        self.assertFalse(self.members.pro(2))

    async def test_no_requisites_is_definitive_and_allows_new_attempt(self):
        async def reject(request):
            return web.json_response({'message': 'No available requisites'}, status=400)
        app = web.Application()
        app.router.add_post('/transaction/process', reject)
        await self.server(app)
        for _ in range(2):
            with self.assertRaises(PaymentError) as error:
                await self.billing.create(2, 'platega', TERMS_VERSION)
            self.assertEqual(error.exception.code, 'no_requisites')
            self.assertTrue(error.exception.definitive)
        rows = self.db.execute('SELECT status,failure_code FROM purchase_orders').fetchall()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(tuple(row) == ('failed','no_requisites') for row in rows))

    async def test_expired_link_can_be_replaced_and_late_payment_still_credits(self):
        old = await self.create()
        self.db.execute('UPDATE purchase_orders SET expires_at=? WHERE id=?', (int(time.time())-1, old['id']))
        self.db.commit()
        self.provider.request.return_value['transactionId'] = OTHER
        new = await self.billing.create(2, 'platega', TERMS_VERSION)
        self.assertNotEqual(old['id'], new['id'])
        self.assertEqual(self.billing.order(old['id'])['status'], 'expired')
        self.assertTrue(self.billing.accept('platega', self.provider.event(self.event(old))))

    async def test_malformed_payload_does_not_credit_or_fail_with_500(self):
        client = await self.client()
        for body in ([], None, {}, {'status': 'CONFIRMED'}, {'status': ['CONFIRMED']}):
            response = await client.post('/payments/webhooks/platega', data=json.dumps(body), headers=self.headers())
            self.assertIn(response.status, (200, 400))
            self.assertFalse(self.members.pro(2))

    async def test_http_errors_and_redirect_do_not_leak_secret_or_retry_create(self):
        for status in (400, 401, 403, 408, 429, 500, 302):
            with self.subTest(status=status):
                async def fail(request):
                    return web.Response(status=status, text='secret provider details')
                app = web.Application()
                app.router.add_post('/transaction/process', fail)
                await self.server(app)
                with self.assertRaises(PaymentError) as caught:
                    await self.provider.request('POST', '/transaction/process')
                self.assertEqual(caught.exception.definitive, 400 <= status < 500 and status != 408)
                self.assertNotIn('secret', str(caught.exception))

    async def test_status_response_mismatch_does_not_credit(self):
        order = await self.create()
        self.provider.request.return_value = dict(id=OTHER, payload=order['id'], status='CONFIRMED',
            paymentDetails={'amount': 149, 'currency': 'RUB'})
        with self.assertRaises(PaymentError):
            await self.billing.check(order['id'], 2, force=True)
        self.assertFalse(self.members.pro(2))

    async def test_amount_mismatch_logs_both_amounts_without_crediting(self):
        order = await self.create()
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'], status='CONFIRMED',
            paymentDetails={'amount': 155.71, 'currency': 'RUB'})
        with self.assertLogs('billing', level='WARNING') as captured:
            with self.assertRaises(PaymentError) as caught:
                await self.billing.check(order['id'], 2, force=True)
        self.assertEqual(caught.exception.code, 'invoice_mismatch')
        self.assertIn('expected_amount=149.00 received_amount=155.71', captured.output[0])
        self.assertFalse(self.members.pro(2))

    async def test_amount_diagnostic_does_not_log_arbitrary_provider_text(self):
        order = await self.create()
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'], status='CONFIRMED',
            paymentDetails={'amount': 'private-provider-text', 'currency': 'RUB'})
        with self.assertLogs('billing', level='WARNING') as captured:
            with self.assertRaises(PaymentError):
                await self.billing.check(order['id'], 2, force=True)
        self.assertIn('received_amount=<invalid>', captured.output[0])
        self.assertNotIn('private-provider-text', ''.join(captured.output))

    async def test_buyer_fee_status_get_credits_base_order_once(self):
        self.provider.buyer_fee_percent = Decimal('4.5')
        order = await self.create()
        self.assertEqual(order['amount'], '149.00')
        self.assertEqual(order['platega_buyer_fee_percent'], '4.5')
        self.assertEqual(self.provider.buyer_amount(order), '155.71')
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'], status='CONFIRMED',
            paymentDetails={'amount': 155.71, 'currency': 'RUB'})
        checked = await self.billing.check(order['id'], 2, force=True)
        self.assertEqual(checked['status'], 'paid')
        until = self.members.status(2)['pro_until']
        await self.billing.check(order['id'], 2, force=True)
        self.assertEqual(self.members.status(2)['pro_until'], until)

    async def test_buyer_fee_callback_exact_total_and_snapshot_after_restart(self):
        self.provider.buyer_fee_percent = Decimal('4.5')
        order = await self.create()
        # A later configuration change must not change this invoice's total.
        self.provider = Platega(MERCHANT, 'synthetic-secret', 'https://example.test/help', buyer_fee_percent='8.5')
        self.billing = Billing(Memberships(self.db), {2: 2}, {'platega': self.provider})
        client = await self.client()
        body = dict(self.event(order), amount=155.71)
        path = '/payments/webhooks/platega'
        for changes in ({'amount': 155.70}, {'amount': 155.72}, {'amount': 1},
                        {'amount': 'NaN'}, {'currency': 'USD'}, {'id': OTHER}):
            response = await client.post(path, json=dict(body, **changes), headers=self.headers())
            self.assertEqual(response.status, 400)
            self.assertFalse(self.members.pro(2))
        for _ in range(2):
            self.assertEqual((await client.post(path, json=body, headers=self.headers())).status, 200)
        self.assertEqual(self.billing.order(order['id'])['status'], 'paid')
        until = self.members.status(2)['pro_until']
        await client.post(path, json=body, headers=self.headers())
        self.assertEqual(self.members.status(2)['pro_until'], until)

    async def test_legacy_order_with_buyer_fee_accepts_cancellation_then_late_payment(self):
        order = await self.create()
        self.db.execute('UPDATE purchase_orders SET platega_buyer_fee_percent=NULL WHERE id=?', (order['id'],))
        self.db.commit()
        self.provider.buyer_fee_percent = Decimal('4.5')
        cancelled = self.provider.event(dict(self.event(order), amount=155.71, status='CANCELED'))
        self.assertFalse(self.billing.accept('platega', cancelled))
        self.assertEqual(self.billing.order(order['id'])['status'], 'cancelled')
        self.assertFalse(self.members.pro(2))
        confirmed = self.provider.event(dict(self.event(order), amount=155.71))
        self.assertTrue(self.billing.accept('platega', confirmed))
        self.assertFalse(self.billing.accept('platega', confirmed))

    async def test_reuse_incomplete_cancelled_invoice_records_terminal_status_without_url(self):
        order = await self.create()
        self.db.execute('UPDATE purchase_orders SET pay_url=NULL WHERE id=?', (order['id'],))
        self.db.commit()
        self.provider.request.return_value = dict(id=TRANSACTION, payload=order['id'], status='CANCELED',
            paymentDetails={'amount': 149, 'currency': 'RUB'})
        recovered = await self.billing.create(2, 'platega', TERMS_VERSION)
        self.assertEqual(recovered['status'], 'cancelled')
        self.assertFalse(self.members.pro(2))

    def test_buyer_fee_configuration_validation(self):
        for value in ('NaN', 'Infinity', '-1', '101', 'invalid'):
            with self.assertRaises(ValueError):
                Platega(MERCHANT, 'synthetic-secret', 'https://example.test', buyer_fee_percent=value)

    async def test_callback_during_creation_is_credited_once(self):
        async def create(method, path, **params):
            order = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
            self.billing.accept('platega', self.provider.event(self.event(order)))
            return dict(transactionId=TRANSACTION, redirect='https://pay.platega.io/test',
                        expiresIn='00:15:00', status='PENDING')
        self.provider.request = create
        order = await self.billing.create(2, 'platega', TERMS_VERSION)
        self.assertEqual(order['status'], 'paid')
        self.assertTrue(self.members.pro(2))

    async def test_cancellation_during_creation_is_not_overwritten(self):
        async def create(method, path, **params):
            order = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
            self.billing.accept('platega', self.provider.event(dict(self.event(order), status='CANCELED')))
            return dict(transactionId=TRANSACTION, redirect='https://pay.platega.io/test',
                        expiresIn='00:15:00', status='PENDING')
        self.provider.request = create
        order = await self.billing.create(2, 'platega', TERMS_VERSION)
        self.assertEqual(order['status'], 'cancelled')
        self.assertFalse(self.members.pro(2))

    def test_opt_in_configuration_independent_of_crypto(self):
        with patch.dict(os.environ, {'PLATEGA_PAYMENTS_ENABLED': '1', 'PLATEGA_MERCHANT_ID': MERCHANT,
                'PLATEGA_SECRET': 'synthetic', 'WEBAPP_URL': 'https://example.test',
                'PLATEGA_BUYER_FEE_PERCENT': '4.5',
                'CRYPTO_PAYMENTS_ENABLED': '0'}, clear=True):
            billing = Billing.from_env(self.members, {2: 2})
            self.assertEqual(list(billing.providers), ['platega'])
            self.assertEqual(billing.providers['platega'].return_url, 'https://example.test/payments/return')
            self.assertEqual(billing.providers['platega'].buyer_amount({'amount': '149.00'}), '155.71')
            os.environ['PLATEGA_PAYMENTS_ENABLED'] = '0'
            self.assertEqual(Billing.from_env(self.members, {2: 2}).providers, {})

    def test_migration_preserves_existing_order(self):
        self.db.execute('ALTER TABLE purchase_orders DROP COLUMN expires_at')
        self.db.execute("INSERT INTO purchase_orders(id, owner_id, provider, amount, currency, period_seconds, created_at, terms_version) VALUES('old',2,'stars','149','XTR',1,1,'saved')")
        self.db.commit()
        Memberships(self.db)
        self.assertEqual(self.billing.order('old')['terms_version'], 'saved')
        self.assertIsNone(self.billing.order('old')['expires_at'])
