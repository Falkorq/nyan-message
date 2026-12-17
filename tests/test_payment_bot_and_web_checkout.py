"""Tests for dedicated PaymentBotApp, main bot payment delegation, and Website Checkout API."""
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer

from billing import Billing
from billing_ui import BillingUI
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_bot import PaymentBotApp, payment_bot_url
from payment_providers import CryptoPay, Invoice
from release_support import Harness
from test_webapp import TOKEN
from test_web_auth import sign_widget
from web_auth import WebAuth


class DedicatedPaymentBotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.members = Memberships(self.h.db)
        self.provider = CryptoPay('synthetic-token')
        self.provider.create = AsyncMock(
            side_effect=lambda order, cb: Invoice('inv-1', order['id'], order['amount'], 'RUB', 'active', 'https://t.me/CryptoBot?start=pay1')
        )
        self.billing = Billing(self.members, self.h.routes, {'cryptobot': self.provider}, 'https://stats.example.test', amount='149')
        self.pay_app = PaymentBotApp(
            '999:synthetic-pay-token',
            self.h.db,
            self.h.routes,
            self.members,
            self.billing,
            main_bot_username='MainNyanBot',
        )
        self.pay_app.bot.send_message = AsyncMock()
        self.pay_app.bot.answer_pre_checkout_query = AsyncMock()
        self.pay_app.bot.answer_callback_query = AsyncMock()

    async def test_payment_bot_start_pay_order_and_stars_checkout_plus_refund(self):
        # /start pay opens payment choices directly inside the payment bot (not delegating again).
        raw_pay = {
            'update_id': 10,
            'message': {
                'message_id': 1,
                'date': int(time.time()),
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'text': '/start pay',
                'entities': [{'offset': 0, 'length': 6, 'type': 'bot_command'}],
            },
        }
        with patch('billing_ui.public_url', return_value='https://stats.example.test/terms'), \
             patch.dict(os.environ, {'PAYMENT_BOT_USERNAME': 'NyanPayBot'}):
            await self.pay_app.process_raw_update(raw_pay)
        self.assertTrue(self.pay_app.bot.send_message.await_count >= 1)
        sent_text = self.pay_app.bot.send_message.call_args.args[1]
        self.assertIn('149', sent_text)

        # Stars successful_payment via payment bot grants Pro in shared DB; refunded_payment revokes it.
        self.pay_app.bot.create_invoice_link = AsyncMock(return_value='https://t.me/$synthetic_stars_invoice')
        order = await self.pay_app.stars.create(100, TERMS_VERSION)
        now = int(time.time())
        raw_paid = {
            'update_id': 11,
            'message': {
                'message_id': 2,
                'date': now,
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'successful_payment': {
                    'currency': 'XTR',
                    'total_amount': 199,
                    'invoice_payload': order['id'],
                    'telegram_payment_charge_id': 'tg-charge-1',
                    'provider_payment_charge_id': 'prov-1',
                    'is_recurring': True,
                    'subscription_expiration_date': now + PERIOD_SECONDS,
                },
            },
        }
        await self.pay_app.process_raw_update(raw_paid)
        self.assertTrue(self.members.pro(1))

        raw_refund = {
            'update_id': 12,
            'message': {
                'message_id': 3,
                'date': now + 20,
                'chat': {'id': 100, 'type': 'private'},
                'from': {'id': 100, 'is_bot': False, 'first_name': 'Alice'},
                'refunded_payment': {
                    'currency': 'XTR',
                    'total_amount': 199,
                    'invoice_payload': order['id'],
                    'telegram_payment_charge_id': 'tg-charge-1',
                    'provider_payment_charge_id': 'prov-1',
                },
            },
        }
        await self.pay_app.process_raw_update(raw_refund)
        self.assertFalse(self.members.pro(1))

    async def test_main_bot_delegates_payment_choices_to_payment_bot_and_site(self):
        ui = BillingUI(self.h.bot, self.billing)
        ui.send = AsyncMock()
        with patch.dict(os.environ, {'PAYMENT_BOT_USERNAME': 'NyanPayBot', 'WEBAPP_URL': 'https://stats.example.test'}):
            self.assertEqual(payment_bot_url('pay'), 'https://t.me/NyanPayBot?start=pay')
            await ui.payment_choices(100)
        text, kb = ui.send.call_args.args[1:]
        urls = [btn.url for row in kb.keyboard for btn in row if getattr(btn, 'url', None)]
        self.assertIn('https://t.me/NyanPayBot?start=pay', urls)
        self.assertIn('https://stats.example.test/pay', urls)
        self.assertIn('отдельного платёжного бота', text)


class WebsiteCheckoutApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.members = Memberships(self.h.db)
        self.provider = CryptoPay('synthetic-token')
        self.provider.create = AsyncMock(
            side_effect=lambda order, cb: Invoice('inv-web-1', order['id'], order['amount'], 'RUB', 'active', 'https://t.me/CryptoBot?start=web1')
        )
        self.billing = Billing(self.members, self.h.routes, {'cryptobot': self.provider}, 'https://stats.example.test', amount='149')
        self.web_auth = WebAuth(self.h.db, self.h.routes, TOKEN, secret='checkout-secret')
        service = BusinessToolsService(None, self.h.repo, None, {100: 'Личный'})
        self.app = create_app(
            TOKEN,
            self.h.repo,
            service,
            self.h.routes,
            product=self.h.product,
            memberships=self.members,
            billing=self.billing,
            web_auth=self.web_auth,
        )
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_free_browser_user_can_create_and_verify_pro_order_on_site(self):
        # Log in as browser user (currently Free).
        login = await self.client.post('/api/auth/telegram/widget', json=sign_widget(100))
        self.assertEqual(login.status, 200)
        csrf = (await login.json())['csrf_token']

        # Status endpoint is allowed even on Free plan.
        st = await self.client.get('/api/billing/status')
        self.assertEqual(st.status, 200)
        st_data = await st.json()
        self.assertEqual(st_data['membership']['plan'], 'free')
        self.assertEqual(st_data['price_rub'], '149.00')
        self.assertEqual([p['id'] for p in st_data['providers']], ['cryptobot'])

        # Creating order requires CSRF + valid terms version.
        bad_terms = await self.client.post(
            '/api/billing/orders',
            json={'provider': 'cryptobot', 'terms_version': 'old'},
            headers={'X-CSRF-Token': csrf},
        )
        self.assertEqual(bad_terms.status, 400)

        created = await self.client.post(
            '/api/billing/orders',
            json={'provider': 'cryptobot', 'terms_version': TERMS_VERSION},
            headers={'X-CSRF-Token': csrf},
        )
        self.assertEqual(created.status, 200)
        order = (await created.json())['order']
        self.assertEqual(order['status'], 'active')
        self.assertEqual(order['pay_url'], 'https://t.me/CryptoBot?start=web1')

        # Polling provider confirms payment and unlocks Pro immediately.
        self.provider.get = AsyncMock(return_value=Invoice('inv-web-1', order['id'], '149', 'RUB', 'paid'))
        checked = await self.client.post(
            f'/api/billing/orders/{order["id"]}/check',
            headers={'X-CSRF-Token': csrf},
        )
        self.assertEqual(checked.status, 200)
        payload = await checked.json()
        self.assertEqual(payload['order']['status'], 'paid')
        self.assertEqual(payload['membership']['plan'], 'pro')
        self.assertGreater(payload['membership']['pro_until'], int(time.time()) + PERIOD_SECONDS - 60)


if __name__ == '__main__':
    unittest.main()
