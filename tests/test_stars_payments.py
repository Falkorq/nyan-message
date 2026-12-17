import asyncio
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telebot import types
from billing import Billing
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_providers import PaymentError
from reliable import ALLOWED_UPDATES
from stars_payments import StarsPayments
from billing_ui import BillingUI
from release_support import Harness


class StarsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db)
        self.billing = Billing(self.members, {100: 1, 200: 2})
        self.expiry = int(time.time()) + PERIOD_SECONDS
        self.bot = SimpleNamespace(create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'), send_invoice=AsyncMock(), edit_user_star_subscription=AsyncMock(return_value=True), send_message=AsyncMock(),
                                   answer_pre_checkout_query=AsyncMock())
        self.stars = StarsPayments(self.bot, self.billing)

    def query(self, order, actor=100, amount=199, currency='XTR', query_id='checkout-1'):
        return SimpleNamespace(id=query_id, invoice_payload=order['id'], from_user=SimpleNamespace(id=actor),
                               currency=currency, total_amount=amount)

    def paid(self, order, actor=100, amount=199, currency='XTR', charge='charge-1', expiry=None):
        return SimpleNamespace(chat=SimpleNamespace(id=actor, type='private'), from_user=SimpleNamespace(id=actor),
            successful_payment=SimpleNamespace(invoice_payload=order['id'], currency=currency,
                                              total_amount=amount, telegram_payment_charge_id=charge, is_recurring=True,
                                              subscription_expiration_date=self.expiry if expiry is None else expiry))

    async def test_native_subscription_199_stars_and_checkout_does_not_grant_pro(self):
        order = await self.stars.create(100, TERMS_VERSION)
        args = self.bot.create_invoice_link.await_args
        self.assertEqual(args.args, ())
        self.assertEqual(args.kwargs['subscription_period'], PERIOD_SECONDS)
        self.assertEqual(args.kwargs['currency'], 'XTR')
        self.assertEqual(args.kwargs['provider_token'], '')
        self.assertEqual(args.kwargs['prices'][0].amount, 199)
        self.assertEqual((order['amount'], order['currency'], order['provider']), ('199', 'XTR', 'stars'))
        await self.stars.pre_checkout(self.query(order))
        self.assertTrue(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])
        self.assertFalse(self.members.pro(1))

    async def test_success_duplicate_receipt_and_cross_provider_renewal(self):
        first = await self.stars.create(100, TERMS_VERSION)
        await self.stars.successful(self.paid(first))
        until = self.members.status(1)['pro_until']
        self.assertTrue(self.members.pro(1))
        self.assertEqual(self.billing.order(first['id'])['telegram_charge_id'], 'charge-1')
        await self.stars.successful(self.paid(first))
        self.assertEqual(self.members.status(1)['pro_until'], until)
        with self.assertRaises(PaymentError):
            await self.stars.create(100, TERMS_VERSION)
        await self.stars.successful(self.paid(first, charge='charge-2', expiry=self.expiry+PERIOD_SECONDS))
        self.assertEqual(self.members.status(1)['pro_until'], until+PERIOD_SECONDS)

    async def test_checkout_rejects_wrong_buyer_amount_currency_expired_and_paid(self):
        order = await self.stars.create(100, TERMS_VERSION)
        for query in [self.query(order, actor=200), self.query(order, amount=148), self.query(order, currency='RUB')]:
            await self.stars.pre_checkout(query)
            self.assertFalse(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])
        self.db.execute('UPDATE purchase_orders SET created_at=? WHERE id=?', (int(time.time())-3601, order['id']))
        self.db.commit()
        await self.stars.pre_checkout(self.query(order))
        self.assertFalse(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])
        # A delayed successful receipt still belongs to a paid buyer and must be honoured.
        await self.stars.successful(self.paid(order))
        await self.stars.pre_checkout(self.query(order))
        self.assertFalse(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])

    async def test_reservation_prevents_two_checkouts_of_same_invoice(self):
        order = await self.stars.create(100, TERMS_VERSION)
        await self.stars.pre_checkout(self.query(order))
        self.assertTrue(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])
        await self.stars.pre_checkout(self.query(order, query_id='other-checkout'))
        self.assertFalse(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])
        await self.stars.pre_checkout(self.query(order))
        self.assertTrue(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])

    async def test_invalid_receipt_never_grants_pro(self):
        order = await self.stars.create(100, TERMS_VERSION)
        for message in [self.paid(order, actor=200), self.paid(order, amount=148), self.paid(order, currency='RUB')]:
            with self.assertRaises(PaymentError):
                await self.stars.successful(message)
        self.assertFalse(self.members.pro(1))

    async def test_send_timeout_keeps_order_for_receipt_and_delivery_timeout_is_retriable(self):
        self.bot.create_invoice_link.side_effect = TimeoutError()
        with self.assertRaises(PaymentError):
            await self.stars.create(100, TERMS_VERSION)
        order = dict(self.db.execute('SELECT * FROM purchase_orders').fetchone())
        self.bot.send_message.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await self.stars.successful(self.paid(order))
        until = self.members.status(1)['pro_until']
        self.bot.send_message.side_effect = None
        await self.stars.successful(self.paid(order))
        self.assertEqual(self.members.status(1)['pro_until'], until)

    async def test_priority_checkout_handles_native_raw_update(self):
        self.assertIn('pre_checkout_query', ALLOWED_UPDATES)
        order = await self.stars.create(100, TERMS_VERSION)
        await self.stars.prioritize([{'update_id': 10, 'pre_checkout_query': dict(id='query',
            **{'from': {'id': 100, 'is_bot': False, 'first_name': 'Synthetic'}},
            currency='XTR', total_amount=199, invoice_payload=order['id'])}])
        self.assertTrue(self.bot.answer_pre_checkout_query.await_args.kwargs['ok'])
        self.assertFalse(self.members.pro(1))

    async def test_subscription_summary_is_compact_and_payment_choices_are_separate(self):
        self.billing.providers = {'cryptobot': SimpleNamespace(name='cryptobot', label='Crypto Bot'),
                                 'xrocket': SimpleNamespace(name='xrocket', label='xRocket')}
        with patch('billing_ui.public_url', side_effect=lambda page: 'https://example.test/'+page):
            ui = BillingUI(self.bot, self.billing, self.stars)
            await ui.screen(100)
            summary = self.bot.send_message.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
            actions = [b.get('callback_data') for row in summary for b in row]
            self.assertIn('bill:pay', actions)
            self.assertFalse(any(a and a.startswith('bill:buy:') for a in actions))
            self.assertLessEqual(len(summary), 3)
            await ui.payment_choices(100)
        text = self.bot.send_message.await_args.args[1]
        self.assertIn('199 Stars', text)
        keyboard = self.bot.send_message.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
        callbacks = [b.get('callback_data') for row in keyboard for b in row]
        self.assertIn('bill:stars:'+TERMS_VERSION, callbacks)
        self.assertIn('bill:buy:cryptobot', callbacks)
        self.assertIn('bill:buy:xrocket', callbacks)
        self.assertLessEqual(len(keyboard), 5)
        self.assertFalse(any('url' in b for row in keyboard for b in row))

    async def test_revoked_access_after_checkout_does_not_discard_paid_receipt(self):
        order = await self.stars.create(100, TERMS_VERSION)
        await self.stars.pre_checkout(self.query(order))
        self.billing.routes.pop(100)
        await self.stars.successful(self.paid(order))
        self.assertIsNotNone(self.billing.order(order['id'])['credited_at'])


class DurableStarsTests(unittest.IsolatedAsyncioTestCase):
    async def test_priority_checkout_runs_after_batch_commit(self):
        h = Harness()
        self.addCleanup(h.close)
        raw = dict(update_id=700, pre_checkout_query=dict(id='query',
            **{'from': {'id': 100, 'is_bot': False, 'first_name': 'Synthetic'}},
            currency='XTR', total_amount=199, invoice_payload='synthetic-order'))
        get_updates = AsyncMock(side_effect=[[raw], asyncio.CancelledError()])
        async def priority(batch):
            self.assertEqual(batch, [raw])
            self.assertEqual(h.inbox.offset, 701)
            self.assertIsNotNone(h.db.execute('SELECT 1 FROM incoming_updates WHERE update_id=700').fetchone())
        with self.assertRaises(asyncio.CancelledError):
            await h.inbox.poll(get_updates, h.ctx['normalize_update'], priority=priority)

    async def test_payment_processing_failure_does_not_acknowledge_incoming_event(self):
        h = Harness()
        self.addCleanup(h.close)
        handler = AsyncMock(side_effect=sqlite3.OperationalError('synthetic'))
        h.ctx['stars_payments'] = SimpleNamespace(successful=handler)
        raw = dict(update_id=500, message=dict(message_id=50, date=int(time.time()),
            chat={'id': 100, 'type': 'private', 'first_name': 'Synthetic'},
            **{'from': {'id': 100, 'is_bot': False, 'first_name': 'Synthetic'}},
            successful_payment=dict(currency='XTR', total_amount=199, invoice_payload='synthetic-order',
                telegram_payment_charge_id='charge', provider_payment_charge_id='')))
        with self.assertRaises(sqlite3.OperationalError):
            await h.feed(raw)
        self.assertEqual(h.db.execute('SELECT done_at FROM incoming_updates WHERE update_id=500').fetchone()[0], None)
        handler.side_effect = None
        await h.ctx['dispatch_incoming'](500, h.ctx['normalize_update'](raw))
        self.assertIsNotNone(h.db.execute('SELECT done_at FROM incoming_updates WHERE update_id=500').fetchone()[0])
