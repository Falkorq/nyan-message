import asyncio
from contextvars import ContextVar
import os
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from billing import Billing
from billing_ui import BillingUI
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_providers import Invoice
from release_support import Harness


class InvoicePollingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.now = int(time.time())
        self.billing = Billing(Memberships(self.h.db),self.h.routes)
        self.h.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,status,invoice_id,pay_url,expires_at,checked_at) VALUES('sbp',1,'platega','149.00','RUB',?, ?,?,'active','invoice','https://example.test/pay',?,?)",
                          (PERIOD_SECONDS,self.now,TERMS_VERSION,self.now+900,self.now-5))
        self.h.db.commit()
        self.order = self.billing.order('sbp')
        self.ui = BillingUI(self.h.bot,self.billing)
        self.addAsyncCleanup(self.ui.close)
        self.message = SimpleNamespace(message_id=12,chat=SimpleNamespace(id=100,type='private'))
        self.renderer = SimpleNamespace(send_revisions={100:1},current_message=ContextVar('invoice-test',default=None))
        async def send(actor,*args,**kwargs):
            self.renderer.send_revisions[actor] += 1
            return self.message
        self.renderer.send = AsyncMock(side_effect=send)
        self.ui.renderer = self.renderer

    async def test_sbp_invoice_rearms_one_watcher_and_has_no_manual_check_initially(self):
        await self.ui.invoice_screen(100,self.order)
        first = self.ui.invoice_tasks[(100,'sbp')]
        await self.ui.invoice_screen(100,self.order)
        second = self.ui.invoice_tasks[(100,'sbp')]
        self.assertIsNot(first,second)
        self.assertTrue(first.cancelled())
        self.assertEqual(len(self.ui.invoice_tasks),1)
        rows = self.renderer.send.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
        self.assertNotIn('bill:check:sbp',str(rows))
        self.assertIn('каждые 5 секунд',self.renderer.send.await_args.args[1])

    async def test_polling_stops_on_paid_receipt_and_updates_current_screen(self):
        paid = dict(self.order,credited_at=self.now,status='paid')
        self.billing.check = AsyncMock(side_effect=[self.order,paid])
        self.ui.activated = AsyncMock()
        with patch('billing_ui.asyncio.sleep',new=AsyncMock()):
            await self.ui.poll_invoice(100,1,'sbp',self.message,1)
        self.assertEqual(self.billing.check.await_count,2)
        self.ui.activated.assert_awaited_once_with(100)

    async def test_navigating_away_never_overwrites_the_new_screen(self):
        self.renderer.send_revisions[100] = 2
        self.billing.check = AsyncMock()
        with patch('billing_ui.asyncio.sleep',new=AsyncMock()):
            await self.ui.poll_invoice(100,1,'sbp',self.message,1)
        self.billing.check.assert_not_awaited()
        self.renderer.send.assert_not_awaited()

    async def test_two_minute_limit_returns_a_manual_action(self):
        self.billing.check = AsyncMock(return_value=self.order)
        self.ui.invoice_screen = AsyncMock()
        with patch('billing_ui.asyncio.sleep',new=AsyncMock()) as sleep:
            await self.ui.poll_invoice(100,1,'sbp',self.message,1)
        self.assertEqual(sleep.await_count,24)
        self.assertTrue(all(c.args==(5,) for c in sleep.await_args_list))
        self.assertEqual(self.billing.check.await_count,24)
        self.assertFalse(self.ui.invoice_screen.await_args.kwargs['auto'])

    async def test_provider_checks_use_five_seconds_and_preserve_error_backoff(self):
        get = AsyncMock(return_value=Invoice('invoice','sbp','149.00','RUB','active'))
        self.billing.providers['platega'] = SimpleNamespace(get=get)
        with patch('billing.time.time',return_value=self.now):
            await self.billing.check('sbp',1,poll=True)
            await self.billing.check('sbp',1,poll=True)
        get.assert_awaited_once()
        with patch('billing.time.time',return_value=self.now+5):
            await self.billing.check('sbp',1,poll=True)
        self.assertEqual(get.await_count,2)
        self.h.db.execute("UPDATE purchase_orders SET next_check_at=? WHERE id='sbp'",(self.now+100,))
        self.h.db.commit()
        with patch('billing.time.time',return_value=self.now+10):
            await self.billing.check('sbp',1,poll=True)
        self.assertEqual(get.await_count,2)


class PaymentReturnTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_free_gate_has_a_subscription_button_instead_of_an_alert(self):
        from business_tools.ui import BusinessToolsUI
        h = Harness()
        self.addCleanup(h.close)
        h.bot.answer_callback_query = AsyncMock()
        ui = BusinessToolsUI(h.bot,h.ctx['business_tools'].service,h.repo,h.routes,Path(__file__).resolve().parents[1]/'banner.jpg')
        ui.memberships = Memberships(h.db)
        call = SimpleNamespace(id='gate',from_user=SimpleNamespace(id=100),message=SimpleNamespace(chat=SimpleNamespace(id=100,type='private')))
        self.assertFalse(await ui.authorized_callback(call))
        h.bot.answer_callback_query.assert_awaited_once_with('gate')
        self.assertIn('Что откроет Pro',h.bot.send_message.await_args.args[1])
        self.assertIn('bill:menu',str(h.bot.send_message.await_args.kwargs['reply_markup'].to_dict()))

    async def test_return_page_is_public_never_credits_and_links_to_the_configured_bot(self):
        h = Harness()
        self.addCleanup(h.close)
        billing = Billing(Memberships(h.db),h.routes)
        app = create_app('synthetic',h.repo,BusinessToolsService(h.bot,h.repo,None,{}),h.routes,billing=billing)
        with patch.dict(os.environ,{'BOT_USERNAME':'SyntheticNyanBot'}):
            async with TestClient(TestServer(app)) as client:
                response = await client.get('/payments/return?order=untrusted-value')
                html = await response.text()
                self.assertEqual(response.status,200)
                self.assertEqual(response.headers['Cache-Control'],'no-store')
                self.assertIn('Оплата обрабатывается',html)
                self.assertIn('https://t.me/SyntheticNyanBot?start=menu',html)
                self.assertNotIn('untrusted-value',html)
                self.assertEqual(h.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0],0)
