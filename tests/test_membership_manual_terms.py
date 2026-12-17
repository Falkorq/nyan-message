"""Isolated tests for manual Pro terms and their interaction with payments."""
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


from admin_store import AdminStore
from billing import Billing
from growth import Growth
from growth_reports import GrowthReport
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from stars_payments import StarsPayments
from subscription_lifecycle import SubscriptionLifecycle

NOW = 1_800_000_000
DAY = 86400


class ManualTermTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db)
        self.store = AdminStore(self.db)

    def paid(self, owner=1, until=NOW + 100 * DAY):
        self.db.execute('INSERT OR REPLACE INTO memberships(owner_id,pro_until,complimentary) VALUES(?,?,0)',
                        (owner, until))
        self.db.commit()

    def order(self, order_id='o1', owner=1, provider='synthetic', amount='149', currency='RUB'):
        self.db.execute(
            'INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,'
            'created_at,terms_version) VALUES(?,?,?,?,?,?,?,?)',
            (order_id, owner, provider, amount, currency, PERIOD_SECONDS, NOW, 'test'),
        )
        self.db.commit()

    def test_floor_does_not_hide_paid_and_exact_can_cap_or_revoke(self):
        self.paid(until=NOW + 100 * DAY)
        self.store.set_manual_term(1, 'floor', NOW + 10 * DAY, 99, 'pro_grant', now=NOW)
        status = self.members.status(1, now=NOW)
        self.assertEqual(status['pro_until'], NOW + 100 * DAY)
        self.assertEqual(status['manual_mode'], 'floor')
        self.assertEqual(status['plan'], 'pro')

        self.store.set_manual_term(1, 'exact', NOW + 5 * DAY, 99, 'pro_set_until', now=NOW)
        status = self.members.status(1, now=NOW)
        self.assertEqual(status['pro_until'], NOW + 5 * DAY)
        self.assertEqual(status['paid_until'], NOW + 100 * DAY)
        self.assertEqual(status['plan'], 'pro')

        self.store.set_manual_term(1, 'exact', 0, 99, 'pro_revoke', now=NOW)
        status = self.members.status(1, now=NOW)
        self.assertEqual(status['plan'], 'free')
        self.assertEqual(status['pro_until'], 0)
        self.assertEqual(status['paid_until'], NOW + 100 * DAY)

    def test_exact_date_overrides_lifetime_invitation_but_keeps_it(self):
        self.db.execute('INSERT INTO memberships(owner_id,pro_until,complimentary) VALUES(1,0,1)')
        self.db.commit()
        self.store.set_manual_term(1, 'exact', NOW + 2 * DAY, 99, 'pro_set_until', now=NOW)
        self.assertEqual(self.members.status(1, now=NOW)['plan'], 'pro')
        self.assertFalse(self.members.status(1, now=NOW)['complimentary'])
        self.assertTrue(self.members.status(1, now=NOW)['gift'])
        self.store.set_manual_term(1, 'exact', 0, 99, 'pro_revoke', now=NOW)
        self.assertEqual(self.members.status(1, now=NOW)['plan'], 'free')
        self.assertFalse(self.members.status(1, now=NOW)['complimentary'])
        self.assertTrue(self.members.status(1, now=NOW)['gift'])
        self.store.clear_manual_term(1, 99, 'pro_restore', now=NOW)
        self.assertEqual(self.members.status(1, now=NOW)['plan'], 'pro')

    def test_payment_supersedes_exact_but_keeps_floor(self):
        self.paid(until=NOW + 100 * DAY)
        self.store.set_manual_term(1, 'exact', NOW + 10 * DAY, 99, 'pro_set_until', now=NOW)
        self.order()
        self.assertTrue(self.members.credit('synthetic', 'invoice', 'o1', '149', 'RUB', now=NOW))
        status = self.members.status(1, now=NOW)
        self.assertIsNone(self.members.manual(1))
        self.assertEqual(status['pro_until'], NOW + 10 * DAY + PERIOD_SECONDS)

        self.db.execute('DELETE FROM memberships')
        self.db.execute('DELETE FROM membership_manual_terms')
        self.db.commit()
        self.paid(until=NOW + 10 * DAY)
        self.store.set_manual_term(1, 'floor', NOW + 40 * DAY, 99, 'pro_grant', now=NOW)
        self.order('o2')
        self.assertTrue(self.members.credit('synthetic', 'invoice2', 'o2', '149', 'RUB', now=NOW))
        self.assertEqual(self.members.status(1, now=NOW)['pro_until'], NOW + 70 * DAY)

    def test_recurring_entitlement_replaces_exact_override(self):
        self.paid(until=NOW + 100 * DAY)
        self.order('stars1', amount='199', currency='XTR')
        self.store.set_manual_term(1, 'exact', NOW + 50 * DAY, 99, 'pro_set_until', now=NOW)
        self.assertTrue(self.members.credit('synthetic', 'stars-receipt', 'stars1', '199', 'XTR',
                                            now=NOW, entitlement_until=NOW + 60 * DAY))
        status = self.members.status(1, now=NOW)
        self.assertIsNone(self.members.manual(1))
        self.assertEqual(status['pro_until'], NOW + 60 * DAY)

    def test_payment_after_exact_with_gift_clears_cap_and_keeps_gift(self):
        self.db.execute('INSERT INTO memberships(owner_id,pro_until,complimentary) VALUES(1,0,1)')
        self.db.commit()
        self.store.set_manual_term(1, 'exact', NOW + 10 * DAY, 99, 'pro_set_until', now=NOW)
        self.order('gift-pay')
        self.assertTrue(self.members.credit('synthetic', 'gift-invoice', 'gift-pay',
                                            '149', 'RUB', now=NOW))
        status = self.members.status(1, now=NOW)
        self.assertIsNone(self.members.manual(1))
        self.assertTrue(status['gift'])
        self.assertTrue(status['complimentary'])
        self.assertEqual(status['pro_until'], NOW + 10 * DAY + PERIOD_SECONDS)

    def test_payment_after_exact_reveals_longer_bonus(self):
        self.db.execute("INSERT INTO membership_bonuses VALUES(1,'channel',?,?,?)",
                        (NOW, NOW, NOW + 100 * DAY))
        self.db.commit()
        self.store.set_manual_term(1, 'exact', NOW + 10 * DAY, 99, 'pro_set_until', now=NOW)
        self.order('bonus-pay')
        self.assertTrue(self.members.credit('synthetic', 'bonus-invoice', 'bonus-pay',
                                            '149', 'RUB', now=NOW))
        status = self.members.status(1, now=NOW)
        self.assertIsNone(self.members.manual(1))
        self.assertEqual(status['pro_until'], NOW + 100 * DAY)

    def test_channel_bonus_starts_after_manual_term(self):
        self.store.set_manual_term(1, 'floor', NOW + 10 * DAY, 99, 'pro_grant', now=NOW)
        self.assertTrue(self.members.grant_channel_bonus(1, '@channel', now=NOW))
        row = self.db.execute('SELECT starts_at,pro_until FROM membership_bonuses WHERE owner_id=1').fetchone()
        self.assertEqual(tuple(row), (NOW + 10 * DAY, NOW + 17 * DAY))
        self.assertEqual(self.members.status(1, now=NOW)['pro_until'], NOW + 17 * DAY)

    def test_growth_report_and_web_cache_see_manual_term(self):
        self.db.execute('CREATE TABLE web_stats_revision(id INTEGER PRIMARY KEY,value INTEGER)')
        self.db.execute('INSERT INTO web_stats_revision VALUES(1,0)')
        self.db.commit()
        growth = Growth(self.db, {1: 1}, {99}, (), 'SyntheticBot')
        growth.start(1, '', 'start:1', now=NOW)
        self.db.execute('UPDATE growth_users SET registered_at=?,legacy=0 WHERE user_id=1', (NOW,))
        self.db.commit()
        self.store.set_manual_term(1, 'exact', NOW + 5 * DAY, 99, 'pro_set_until', now=NOW)
        report = GrowthReport(self.db, growth.internal_ids, {1: 1}, now=NOW)
        user = report.user(1)
        self.assertEqual(user['pro_until'], NOW + 5 * DAY)
        self.assertEqual(user['manual_mode'], 'exact')
        self.assertEqual(user['plan'], 'pro')
        self.assertEqual(self.db.execute('SELECT value FROM web_stats_revision').fetchone()[0], 1)


class StarsManualFloorTests(unittest.IsolatedAsyncioTestCase):
    async def test_recurring_charge_preserves_manual_floor(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        members = Memberships(db)
        billing = Billing(members, {1: 1})
        bot = SimpleNamespace(
            create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'),
            send_message=AsyncMock(),
            edit_user_star_subscription=AsyncMock(return_value=True),
        )
        stars = StarsPayments(bot, billing, 199)
        now = int(__import__('time').time())
        store = AdminStore(db)
        store.set_manual_term(1, 'floor', now + 10 * DAY, 99, 'pro_grant', now=now)
        order = await stars.create(1, TERMS_VERSION)
        payment = SimpleNamespace(
            chat=SimpleNamespace(id=1, type='private'), from_user=SimpleNamespace(id=1),
            successful_payment=SimpleNamespace(
                invoice_payload=order['id'], currency='XTR', total_amount=199,
                telegram_payment_charge_id='charge', is_recurring=True,
                subscription_expiration_date=now + PERIOD_SECONDS,
            ),
        )
        await stars.successful(payment)
        self.assertGreaterEqual(members.status(1, now=now)['pro_until'],
                                now + PERIOD_SECONDS + 10 * DAY - 5)


class StarsExactWithGiftTests(unittest.IsolatedAsyncioTestCase):
    async def test_stars_renewal_after_exact_with_long_bonus(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        members = Memberships(db)
        billing = Billing(members, {1: 1})
        bot = SimpleNamespace(
            create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'),
            send_message=AsyncMock(),
            edit_user_star_subscription=AsyncMock(return_value=True),
        )
        stars = StarsPayments(bot, billing, 199)
        now = int(__import__('time').time())
        db.execute("INSERT INTO membership_bonuses VALUES(1,'channel',?,?,?)",
                   (now, now, now + 100 * DAY))
        db.commit()
        store = AdminStore(db)
        store.set_manual_term(1, 'exact', now + 50 * DAY, 99, 'pro_set_until', now=now)
        order = await stars.create(1, TERMS_VERSION)
        payment = SimpleNamespace(
            chat=SimpleNamespace(id=1, type='private'), from_user=SimpleNamespace(id=1),
            successful_payment=SimpleNamespace(
                invoice_payload=order['id'], currency='XTR', total_amount=199,
                telegram_payment_charge_id='charge', is_recurring=True,
                subscription_expiration_date=now + PERIOD_SECONDS,
            ),
        )
        await stars.successful(payment)
        status = members.status(1, now=now)
        self.assertIsNone(members.manual(1))
        self.assertGreaterEqual(status['pro_until'], now + 130 * DAY - 5)
        self.assertEqual(status['bonus_until'], now + 100 * DAY)

    async def test_stars_renewal_clears_exact_but_keeps_gift(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        members = Memberships(db)
        billing = Billing(members, {1: 1})
        bot = SimpleNamespace(
            create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'),
            send_message=AsyncMock(),
            edit_user_star_subscription=AsyncMock(return_value=True),
        )
        stars = StarsPayments(bot, billing, 199)
        now = int(__import__('time').time())
        db.execute('INSERT INTO memberships(owner_id,pro_until,complimentary) VALUES(1,0,1)')
        db.commit()
        store = AdminStore(db)
        store.set_manual_term(1, 'exact', now + 50 * DAY, 99, 'pro_set_until', now=now)
        order = await stars.create(1, TERMS_VERSION)
        payment = SimpleNamespace(
            chat=SimpleNamespace(id=1, type='private'), from_user=SimpleNamespace(id=1),
            successful_payment=SimpleNamespace(
                invoice_payload=order['id'], currency='XTR', total_amount=199,
                telegram_payment_charge_id='charge', is_recurring=True,
                subscription_expiration_date=now + PERIOD_SECONDS,
            ),
        )
        await stars.successful(payment)
        status = members.status(1, now=now)
        self.assertIsNone(members.manual(1))
        self.assertTrue(status['gift'])
        self.assertTrue(status['complimentary'])
        self.assertEqual(status['pro_until'], now + PERIOD_SECONDS)


class LifecycleManualTermTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db)
        self.billing = Billing(self.members, {1: 1})
        self.store = AdminStore(self.db)
        self.bot = SimpleNamespace(send_message=AsyncMock())
        self.lifecycle = SubscriptionLifecycle(self.bot, self.billing)

    async def test_manual_floor_is_in_expiry_notice_union(self):
        now = int(__import__('time').time())
        self.store.set_manual_term(1, 'floor', now + 2 * DAY, 99, 'pro_grant', now=now)
        await self.lifecycle.tick()
        self.assertEqual(self.bot.send_message.await_count, 1)

    async def test_manual_revoke_is_silent(self):
        now = int(__import__('time').time())
        self.store.set_manual_term(1, 'exact', 0, 99, 'pro_revoke', now=now)
        await self.lifecycle.tick()
        self.bot.send_message.assert_not_awaited()
