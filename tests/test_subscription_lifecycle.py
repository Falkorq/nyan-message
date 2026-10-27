import asyncio
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from billing import Billing
from memberships import Memberships, PERIOD_SECONDS
from subscription_lifecycle import SubscriptionLifecycle
from telebot.asyncio_helper import ApiTelegramException


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        self.members=Memberships(self.db)
        self.billing=Billing(self.members,{10:10,20:20})
        self.bot=SimpleNamespace(send_message=AsyncMock(),get_me=AsyncMock(return_value=SimpleNamespace(id=999)),
            get_chat_member=AsyncMock(side_effect=lambda channel,actor:SimpleNamespace(status='administrator' if actor==999 else 'member')))
        self.lifecycle=SubscriptionLifecycle(self.bot,self.billing)

    def expiry(self,until):
        self.db.execute('INSERT OR REPLACE INTO memberships VALUES(10,?,0)',(until,));self.db.commit()

    async def test_bonus_is_once_separate_from_paid_and_does_not_consume_remaining_time(self):
        now=int(time.time());self.expiry(now+PERIOD_SECONDS)
        result=await self.lifecycle.claim(10)
        self.assertIn('добавлены 7 дней',result)
        status=self.members.status(10)
        self.assertEqual(status['paid_until'],now+PERIOD_SECONDS)
        self.assertEqual(status['pro_until'],now+PERIOD_SECONDS+7*86400)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0],0)
        await self.lifecycle.claim(10)
        self.assertEqual(self.members.status(10)['pro_until'],status['pro_until'])
        self.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version) VALUES('p',10,'synthetic','149','RUB',?,?, 'saved')",(PERIOD_SECONDS,now))
        self.db.commit()
        self.members.credit('synthetic','paid','p','149','RUB')
        self.assertEqual(self.members.status(10)['pro_until'],status['pro_until']+PERIOD_SECONDS)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM membership_bonuses').fetchone()[0],1)

    async def test_membership_check_does_not_grant_for_left_user_or_non_admin_bot(self):
        self.bot.get_chat_member.side_effect=lambda channel,actor:SimpleNamespace(status='administrator' if actor==999 else 'left')
        self.assertIn('Подпишитесь',await self.lifecycle.claim(10))
        self.assertFalse(self.members.pro(10))
        self.lifecycle.checks.clear();self.bot.get_chat_member.side_effect=lambda *_:SimpleNamespace(status='member')
        self.assertIn('недоступна',await self.lifecycle.claim(10))
        self.assertFalse(self.members.pro(10))
        self.lifecycle.checks.clear();self.bot.get_chat_member.side_effect=RuntimeError('synthetic')
        self.assertIn('Не удалось',await self.lifecycle.claim(10))
        self.assertFalse(self.members.pro(10))

    async def test_two_bonus_checks_cannot_grant_twice_and_revocation_during_check_is_respected(self):
        await asyncio.gather(self.lifecycle.claim(10),self.lifecycle.claim(10))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM membership_bonuses').fetchone()[0],1)
        async def member(_,actor):
            if actor==20:self.billing.routes.pop(20)
            return SimpleNamespace(status='administrator' if actor==999 else 'member')
        self.bot.get_chat_member.side_effect=member
        with self.assertRaises(ValueError):await self.lifecycle.claim(20)
        self.assertFalse(self.members.pro(20))

    async def test_soon_and_expired_once_per_term_across_restart_then_renewal(self):
        now=int(time.time());self.expiry(now+60)
        await self.lifecycle.tick();await self.lifecycle.tick()
        self.assertEqual(self.bot.send_message.await_count,1)
        restarted=SubscriptionLifecycle(self.bot,self.billing)
        await restarted.tick();self.assertEqual(self.bot.send_message.await_count,1)
        with patch('subscription_lifecycle.time.time',return_value=now+61):
            await restarted.tick();await restarted.tick()
        self.assertEqual(self.bot.send_message.await_count,2)
        self.expiry(now+PERIOD_SECONDS)
        with patch('subscription_lifecycle.time.time',return_value=now+62):await restarted.tick()
        self.assertEqual(self.bot.send_message.await_count,2)
        with patch('subscription_lifecycle.time.time',return_value=now+PERIOD_SECONDS-30):await restarted.tick()
        self.assertEqual(self.bot.send_message.await_count,3)

    async def test_gifts_and_test_overrides_never_get_expiry_spam(self):
        self.expiry(int(time.time())+60);self.members.complimentary(10,True)
        await self.lifecycle.tick();self.bot.send_message.assert_not_awaited()
        self.members.complimentary(10,False)
        self.db.execute("INSERT INTO membership_test_overrides VALUES(10,'free',0,10,0)");self.db.commit()
        await self.lifecycle.tick();self.bot.send_message.assert_not_awaited()

    async def test_ambiguous_send_is_not_repeated_after_restart(self):
        self.expiry(int(time.time())+60)
        self.bot.send_message.side_effect=TimeoutError()
        await self.lifecycle.tick()
        self.bot.send_message.side_effect=None
        await SubscriptionLifecycle(self.bot,self.billing).tick()
        self.assertEqual(self.bot.send_message.await_count,1)

    async def test_explicit_rate_limit_can_retry_after_saved_deadline(self):
        now=int(time.time());self.expiry(now+600)
        self.bot.send_message.side_effect=ApiTelegramException('sendMessage',None,{'error_code':429,'description':'synthetic','parameters':{'retry_after':120}})
        await self.lifecycle.tick();self.bot.send_message.side_effect=None
        restarted=SubscriptionLifecycle(self.bot,self.billing)
        with patch('subscription_lifecycle.time.time',return_value=now+60):await restarted.tick()
        self.assertEqual(self.bot.send_message.await_count,1)
        with patch('subscription_lifecycle.time.time',return_value=now+121):await restarted.tick()
        self.assertEqual(self.bot.send_message.await_count,2)

    async def test_paid_confirmation_has_statistics_and_is_not_repeated_on_restart(self):
        now=int(time.time())
        self.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version) VALUES('crypto-paid',10,'cryptobot','149','RUB',?,?, 'saved')",(PERIOD_SECONDS,now))
        self.db.commit();self.members.credit('cryptobot','receipt','crypto-paid','149','RUB')
        await self.lifecycle.tick()
        self.assertEqual(self.bot.send_message.await_count,1)
        rows=self.bot.send_message.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
        self.assertIn('Открыть статистику',str(rows))
        await SubscriptionLifecycle(self.bot,self.billing).tick()
        self.assertEqual(self.bot.send_message.await_count,1)

    async def test_updated_term_invalidates_old_retry(self):
        now=int(time.time());self.expiry(now+600)
        self.bot.send_message.side_effect=ApiTelegramException('sendMessage',None,{'error_code':429,'description':'synthetic','parameters':{'retry_after':120}})
        await self.lifecycle.tick()
        self.expiry(now+PERIOD_SECONDS);self.bot.send_message.side_effect=None
        with patch('subscription_lifecycle.time.time',return_value=now+121):
            await SubscriptionLifecycle(self.bot,self.billing).tick()
        self.assertEqual(self.bot.send_message.await_count,1)
