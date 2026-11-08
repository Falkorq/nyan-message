"""Native recurring receipts, cancellation and conversion use synthetic Telegram updates."""
from mini_app_links import mini_app_url
import asyncio
import ast
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from billing import Billing
from growth import Growth
from growth_reports import GrowthReport
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_providers import PaymentError
from release_support import Harness
from stars_payments import StarsPayments
from subscription_lifecycle import SubscriptionLifecycle


class RecurringSubscriptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.db = self.h.db
        self.now = int(time.time())
        self.members = Memberships(self.db)
        self.billing = Billing(self.members, self.h.routes)
        self.bot = SimpleNamespace(create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'),
            send_message=AsyncMock(), edit_user_star_subscription=AsyncMock(return_value=True))
        self.stars = StarsPayments(self.bot, self.billing, 199)
        self.growth = Growth(self.db, self.h.routes, {100})
        self.h.product.growth = self.growth

    def receipt(self, order, expiry=None, charge='charge', recurring=True):
        return SimpleNamespace(chat=SimpleNamespace(id=100,type='private'),from_user=SimpleNamespace(id=100),
            successful_payment=SimpleNamespace(invoice_payload=order['id'],currency='XTR',total_amount=199,
                telegram_payment_charge_id=charge,is_recurring=recurring,
                subscription_expiration_date=self.now+PERIOD_SECONDS if expiry is None else expiry))

    async def test_reuses_pending_link_and_uses_saved_price_after_configuration_change(self):
        first = await self.stars.create(100, TERMS_VERSION)
        again = await self.stars.create(100, TERMS_VERSION)
        self.assertEqual(first['id'], again['id'])
        self.bot.create_invoice_link.assert_awaited_once()
        self.stars.amount = 499
        await self.stars.successful(self.receipt(first))
        self.assertEqual(self.billing.order(first['id'])['amount'], '199')

    async def test_each_period_is_credited_once_even_when_charge_id_is_reused(self):
        order = await self.stars.create(100, TERMS_VERSION)
        for period in (1, 1, 2, 2, 1):
            await self.stars.successful(self.receipt(order, expiry=self.now+period*PERIOD_SECONDS))
        self.assertEqual(self.members.status(1)['pro_until'], self.now+2*PERIOD_SECONDS)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM purchase_orders WHERE credited_at IS NOT NULL").fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM growth_events WHERE kind='payment_success'").fetchone()[0], 2)
        self.assertEqual(self.db.execute('SELECT COUNT(DISTINCT invoice_id) FROM purchase_orders').fetchone()[0], 2)
        report = GrowthReport(self.db,now=self.now+1).overview(include_internal=True)
        self.assertEqual(report['payments']['count'],2)
        self.assertEqual(report['payments']['attempts'],1)
        self.assertEqual(report['payments']['renewals'],1)
        self.assertEqual(report['payment_interest']['payment_success'],1)

    async def test_trial_and_later_manual_days_survive_renewal(self):
        with patch('stars_payments.time.time', return_value=self.now):
            self.members.grant_channel_bonus(1, '@nyanPJ', now=self.now)
            order = await self.stars.create(100, TERMS_VERSION)
            await self.stars.successful(self.receipt(order))
            self.assertEqual(self.members.status(1)['pro_until'], self.now+PERIOD_SECONDS+7*86400)
            self.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version) VALUES('sbp',1,'platega','149','RUB',?,?,?)",
                            (PERIOD_SECONDS, self.now, TERMS_VERSION))
            self.db.commit()
            self.members.credit('platega', 'sbp-charge', 'sbp', '149', 'RUB', now=self.now)
            await self.stars.successful(self.receipt(order, expiry=self.now+2*PERIOD_SECONDS, charge='renewal'))
            self.assertEqual(self.members.status(1)['pro_until'], self.now+3*PERIOD_SECONDS+7*86400)

    async def test_delayed_expired_receipt_does_not_start_a_fresh_month(self):
        order = await self.stars.create(100, TERMS_VERSION)
        await self.stars.successful(self.receipt(order, expiry=self.now-100))
        self.assertFalse(self.members.pro(1))
        self.assertEqual(self.members.status(1)['paid_until'], self.now-100)

    async def test_missing_recurring_metadata_never_credits_a_new_subscription(self):
        order = await self.stars.create(100, TERMS_VERSION)
        for message in (self.receipt(order, recurring=False), self.receipt(order, expiry=0)):
            with self.assertRaises(PaymentError):
                await self.stars.successful(message)
        self.assertFalse(self.members.pro(1))

    async def test_telemetry_failure_rolls_back_payment_and_subscription_together(self):
        order = await self.stars.create(100, TERMS_VERSION)
        self.db.execute("CREATE TRIGGER deny_payment_event BEFORE INSERT ON growth_events WHEN NEW.kind='payment_success' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        self.db.commit()
        with self.assertRaises(sqlite3.DatabaseError):
            await self.stars.successful(self.receipt(order))
        self.assertIsNone(self.billing.order(order['id'])['credited_at'])
        self.assertEqual(self.db.execute('SELECT paid_until FROM star_subscriptions').fetchone()[0], 0)
        self.assertFalse(self.members.pro(1))

    async def test_user_cancel_update_is_durable_and_never_shortens_access(self):
        order = await self.stars.create(100, TERMS_VERSION)
        await self.stars.successful(self.receipt(order))
        until = self.members.status(1)['pro_until']
        self.h.ctx['stars_payments'] = self.stars
        raw = dict(update_id=900, subscription=dict(user=dict(id=100,is_bot=False,first_name='Synthetic'),
            invoice_payload=order['id'],state='canceled'))
        await self.h.feed(raw)
        self.assertEqual(self.db.execute('SELECT state FROM star_subscriptions').fetchone()[0], 'canceled')
        self.assertIsNotNone(self.db.execute('SELECT done_at FROM incoming_updates WHERE update_id=900').fetchone()[0])
        self.stars.subscription_changed(SimpleNamespace(invoice_payload=order['id'],user=SimpleNamespace(id=100),state='active'), 899)
        self.assertEqual(self.db.execute('SELECT state FROM star_subscriptions').fetchone()[0], 'canceled')
        self.assertEqual(self.members.status(1)['pro_until'], until)
        self.bot.send_message.reset_mock()
        lifecycle = SubscriptionLifecycle(self.bot, self.billing)
        await lifecycle.cancellation_notices()
        await lifecycle.cancellation_notices()
        self.bot.send_message.assert_awaited_once()

    async def test_bot_cancel_checks_payer_and_requires_telegram_success(self):
        order = await self.stars.create(100, TERMS_VERSION)
        await self.stars.successful(self.receipt(order))
        with self.assertRaises(PaymentError):
            await self.stars.cancel(300, order['id'])
        self.bot.edit_user_star_subscription.return_value = False
        with self.assertRaises(PaymentError):
            await self.stars.cancel(100, order['id'])
        self.assertIsNotNone(self.stars.active(1))
        self.bot.edit_user_star_subscription.return_value = True
        await self.stars.cancel(100, order['id'])
        self.assertIsNone(self.stars.active(1))
        self.assertTrue(self.members.pro(1))
        self.bot.edit_user_star_subscription.assert_awaited_with(100, 'charge', is_canceled=True)

    async def test_poll_adapter_adds_subscription_updates_without_changing_queue_protocol(self):
        tree = ast.parse((Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='durable_polling')
        api = AsyncMock(return_value=[])
        async def work(*args):
            await asyncio.Event().wait()
        async def poll(get_updates, *args, **kwargs):
            await get_updates(allowed_updates=['message', 'pre_checkout_query'])
        ctx = dict(asyncio=asyncio, asyncio_helper=SimpleNamespace(get_updates=api), TOKEN='synthetic',
            inbox=SimpleNamespace(work=work,poll=poll), dispatch_incoming=None, normalize_update=None,
            stars_payments=SimpleNamespace(prioritize=None))
        exec(compile(ast.Module(body=[node],type_ignores=[]), 'app.py', 'exec'), ctx)
        await ctx['durable_polling']()
        self.assertEqual(api.await_args.kwargs['allowed_updates'], ['message','pre_checkout_query','subscription','inline_query'])


class NurtureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.now = int(time.time())
        self.members = Memberships(self.h.db)
        self.growth = Growth(self.h.db,self.h.routes,{100})
        self.h.product.growth = self.growth
        self.bot = SimpleNamespace(send_message=AsyncMock())
        self.lifecycle = SubscriptionLifecycle(self.bot,Billing(self.members,self.h.routes))
        self.h.db.execute('UPDATE growth_users SET legacy=0,registered_at=? WHERE user_id=1',(self.now-5*86400,))
        self.h.db.commit()

    async def test_d5_offers_all_time_wrapped_without_deletion_statistics(self):
        await self.h.feed(self.h.message())
        await self.h.feed(self.h.message(2,'Synthetic change',self.now))
        self.h.ctx['send_notification'] = AsyncMock()
        row = self.h.db.execute('SELECT * FROM outbox').fetchone()
        await self.h.ctx['deliver_row'](row)
        self.assertEqual(self.h.db.execute("SELECT COUNT(*) FROM growth_events WHERE kind='notification_delivered'").fetchone()[0],1)
        with patch.dict('os.environ', {'WEBAPP_URL':'https://example.test'}):
            await self.lifecycle.nurture()
            await self.lifecycle.nurture()
        self.bot.send_message.assert_awaited_once()
        call = self.bot.send_message.await_args
        self.assertIn('Твой Nyan Wrapped',call.args[1])
        self.assertIn('За всё время',call.args[1])
        self.assertIn('1 сообщение в 1 чате',call.args[1])
        self.assertNotIn('удален',call.args[1].lower());self.assertNotIn('правк',call.args[1].lower())
        rows = call.kwargs['reply_markup'].to_dict()['inline_keyboard']
        self.assertEqual(rows[0][0]['web_app']['url'], mini_app_url('https://example.test','cards/all'))
        self.assertEqual(rows[0][0]['text'],'Собрать мой Wrapped')
        self.assertEqual(len(rows),1)

    async def test_wrapped_includes_old_imports_all_owner_accounts_and_retained_totals(self):
        from business_tools.export_import import import_batch
        from lifecycle_metrics import communication_summary
        old=self.now-100*86400
        import_batch(self.h.repo,1,100,[(1,dict(chat_id=200,chat_name='Старый чат',sender_id=100,
            type='text',text='imported',sent_at=old)),(2,dict(chat_id=200,chat_name='Старый чат',sender_id=200,
            type='text',text='reply',sent_at=old+60))])
        self.h.routes[101]=1;self.h.product.ensure(101,1)
        self.h.repo.record_message('second',101,1,1,dict(chat_id=200,chat_name='Тот же собеседник',
            sender_id=200,type='text',text='sample',sent_at=old+120))
        self.h.repo.record_message('d',300,3,1,dict(chat_id=400,chat_name='Чужой чат',sender_id=400,
            type='text',text='private',sent_at=old))
        # Daily rows are not the source of all-time totals.
        self.h.db.execute('DELETE FROM business_stats_daily WHERE account_id IN (100,101)')
        self.h.db.execute('UPDATE business_chat_stats SET owner_messages=owner_messages+7,total_messages=total_messages+7 WHERE account_id=100 AND chat_id=200')
        counts=communication_summary(self.h.db,self.h.routes,1)
        self.assertEqual(counts,dict(messages=10,own=8,peer=2,chats=1))
        await self.lifecycle.nurture()
        text=self.bot.send_message.await_args.args[1]
        self.assertIn('10 сообщений в 1 чате',text)
        self.assertIn('Твои — 8 сообщений, собеседников — 2 сообщения',text)
        self.assertNotIn('Чужой',text)

    async def test_wrapped_respects_notification_pause_and_restart(self):
        await self.h.feed(self.h.message())
        self.h.db.execute('INSERT INTO notification_preferences(owner_id,paused) VALUES(1,1)')
        await self.lifecycle.nurture();self.bot.send_message.assert_not_awaited()
        self.h.db.execute('UPDATE notification_preferences SET paused=0 WHERE owner_id=1')
        await self.lifecycle.nurture();self.bot.send_message.assert_awaited_once()
        self.lifecycle=SubscriptionLifecycle(self.bot,self.lifecycle.billing)
        await self.lifecycle.nurture();self.bot.send_message.assert_awaited_once()

    async def test_no_nurture_without_events_or_while_collection_is_paused(self):
        await self.lifecycle.nurture()
        self.bot.send_message.assert_not_awaited()
        await self.h.feed(self.h.message())
        self.h.product.collection(1,False)
        await self.lifecycle.nurture()
        self.bot.send_message.assert_not_awaited()

    async def test_three_day_and_expiry_notices_are_distinct_and_deduplicated(self):
        expiry = self.now+3*86400
        self.h.db.execute('INSERT INTO memberships VALUES(1,?,0)', (expiry,))
        self.h.db.commit()
        with patch('subscription_lifecycle.time.time',return_value=self.now):
            await self.lifecycle.tick()
            await self.lifecycle.tick()
        self.assertEqual(self.bot.send_message.await_count,1)
        with patch('subscription_lifecycle.time.time',return_value=expiry):
            await self.lifecycle.tick()
            await self.lifecycle.tick()
        self.assertEqual(self.bot.send_message.await_count,2)
