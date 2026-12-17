import os
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from growth import Growth
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from profile_monitor.access import MTProtoAccess
from public_ui import PublicUI
from referrals import Referrals
from referral_wallet import WalletError
from release_support import Harness


class ReferralTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.env = patch.dict(os.environ,{'BOT_USERNAME':'SyntheticNyanBot','PUBLIC_REGISTRATION':'1'},clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.now = int(time.time())
        self.m = Memberships(self.h.db)
        self.h.product.memberships = self.m
        self.g = Growth(self.h.db,self.h.routes,{100})
        self.h.product.growth = self.g
        self.ref = Referrals(self.m,self.g,self.h.routes,{100},'149',{9000})
        self.h.ctx['register_public_user'](500)
        self.g.start(500,'','seed-500')
        self.ui = PublicUI(self.h.bot,self.h.db,self.h.routes,{},self.h.product,self.h.inbox,
            lambda:SimpleNamespace(repo=self.h.repo),lambda:None,MTProtoAccess(self.h.routes,{100}))
        self.ui.referrals,self.ui.growth,self.ui.join = self.ref,self.g,self.h.ctx['register_public_user']
        self.ui.send = AsyncMock()
        self.handlers = {}
        def command(**kwargs):
            def register(function): self.handlers['command']=function; return function
            return register
        self.h.bot.message_handler = command
        self.h.bot.callback_query_handler = lambda **kwargs:lambda function:function
        self.ui.register()

    async def start(self, actor, payload='', mid=1, chat_type='private'):
        message = SimpleNamespace(text='/start'+(' '+payload if payload else ''),message_id=mid,
            chat=SimpleNamespace(id=actor,type=chat_type),from_user=SimpleNamespace(id=actor))
        await self.handlers['command'](message)

    def paid(self, key, owner=600, provider='stars', currency='XTR', amount='199'):
        self.h.db.execute('INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version) VALUES(?,?,?,?,?,?,?,?)',
                          (key,owner,provider,amount,currency,PERIOD_SECONDS,self.now,TERMS_VERSION))
        self.h.db.commit()
        self.m.credit(provider,'charge-'+key,key,amount,currency)

    async def test_first_start_grants_both_once_and_welcome_stays_one_cta(self):
        with patch('referrals.time.time',return_value=self.now):
            await self.start(600,'ref_500')
            self.assertEqual(self.m.status(500)['pro_until'],self.now+3*86400)
            self.assertEqual(self.m.status(600)['pro_until'],self.now+3*86400)
            text = self.ui.send.await_args.args[1]
            self.assertIn('добавлены 3 дня Pro',text)
            self.assertLessEqual(len(text.splitlines()),10)
            self.assertEqual(len(self.ui.send.await_args.kwargs['reply_markup'].keyboard),1)
            await self.start(600,'ref_500')
            await self.start(600,'ref_300',mid=2)
            self.assertEqual(self.m.status(500)['pro_until'],self.now+3*86400)
        self.assertEqual(self.h.db.execute('SELECT inviter_owner FROM referral_attributions WHERE invitee_owner=600').fetchone()[0],500)
        self.assertEqual(self.h.db.execute("SELECT COUNT(*) FROM growth_events WHERE kind IN ('ref_start','ref_activate')").fetchone()[0],2)

    async def test_existing_self_alias_test_blocked_and_group_accounts_get_no_bonus(self):
        await self.start(500,'ref_300')
        await self.start(600,'ref_600')
        await self.start(9000,'ref_500')
        self.h.routes[501]=500
        self.h.product.ensure(501,500)
        await self.start(501,'ref_500')
        self.h.ctx['register_public_user'](700)
        self.h.ctx['access'].revoke(700)
        await self.start(700,'ref_500')
        await self.start(800,'ref_500',chat_type='group')
        await self.start(810,'ref_100')
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM referral_attributions').fetchone()[0],0)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM referral_day_grants').fetchone()[0],0)
        self.assertNotIn(700,self.h.routes)
        self.assertNotIn(800,self.h.routes)

    async def test_intent_survives_registration_before_replay_and_service_restart(self):
        key = 'start:600:1'
        self.assertTrue(self.ref.prepare_start(600,'ref_500',key))
        self.h.ctx['register_public_user'](600)
        self.ref = Referrals(self.m,self.g,self.h.routes,{100},'149',{9000})
        self.ui.referrals = self.ref
        await self.start(600,'ref_500')
        self.assertEqual(self.ref.used_days(600),3)
        await self.start(600,'ref_500')
        self.assertEqual(self.ref.used_days(600),3)

    async def test_rolling_limit_is_30_days_and_channel_bonus_stays_separate(self):
        with patch('referrals.time.time',return_value=self.now):
            for actor in range(600,610):
                await self.start(actor,'ref_500')
            self.assertEqual(self.ref.used_days(500),30)
            until = self.m.status(500)['pro_until']
            await self.start(610,'ref_500')
            self.assertEqual(self.m.status(500)['pro_until'],until)
            self.assertTrue(self.m.pro(610))
            self.m.grant_channel_bonus(500,'@nyanPJ')
            self.assertEqual(self.m.status(500)['pro_until'],until+7*86400)
            self.assertEqual(self.ref.used_days(500),30)
        with patch('referrals.time.time',return_value=self.now+30*86400+1):
            await self.start(611,'ref_500')
            self.assertEqual(self.ref.used_days(500),3)
            await self.start(610,'ref_500')
            self.assertEqual(self.ref.used_days(500),3)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM membership_bonuses WHERE owner_id=500').fetchone()[0],1)

    async def test_no_money_before_owner_confirmation_and_every_purchase_uses_actual_net(self):
        await self.start(600,'ref_500')
        self.paid('first')
        self.assertEqual(self.ref.wallet.balance(500),0)
        self.assertEqual(self.ref.summary(500)['pending_purchases'],1)
        with self.assertRaises(PermissionError):
            self.g.settlement(500,'first','100')
        self.g.settlement(100,'first','100')
        self.g.settlement(100,'first','100')
        self.assertEqual(self.ref.wallet.balance(500),4000)
        self.paid('renewal',provider='xrocket',currency='USDT',amount='1.49')
        self.g.settlement(100,'renewal','120')
        self.assertEqual(self.ref.wallet.balance(500),8800)
        self.assertEqual(self.ref.summary(500)['pending_purchases'],0)
        self.assertEqual(self.h.db.execute("SELECT COUNT(*) FROM growth_events WHERE kind='ref_purchase'").fetchone()[0],2)

    async def test_net_correction_is_logged_and_cannot_make_balance_negative(self):
        await self.start(600,'ref_500')
        self.paid('first')
        self.g.settlement(100,'first','1000')
        self.ref.wallet.pay_for_pro(500,'balance-pay-0001',TERMS_VERSION)
        self.assertEqual(self.ref.wallet.balance(500),25100)
        with self.assertRaisesRegex(WalletError,'insufficient_balance'):
            self.g.settlement(100,'first','0')
        self.assertEqual(self.h.db.execute("SELECT net_rub FROM growth_settlements WHERE order_id='first'").fetchone()[0],'1000.00')
        self.assertEqual(self.h.db.execute("SELECT COUNT(*) FROM growth_finance_audit WHERE order_id='first'").fetchone()[0],1)
        self.g.settlement(100,'first','900')
        self.assertEqual(self.ref.wallet.balance(500),21100)
        self.assertEqual(self.h.db.execute("SELECT COUNT(*) FROM referral_wallet_entries WHERE reason='purchase_reward'").fetchone()[0],2)

    async def test_internal_balance_payment_cannot_generate_new_cash_commission(self):
        await self.start(600,'ref_500')
        self.paid('internal',provider='balance',currency='RUB',amount='149')
        with self.assertRaises(ValueError):
            self.g.settlement(100,'internal','149')
        self.g.settlement(100,'internal','0')
        self.assertEqual(self.ref.wallet.balance(500),0)
        from growth_reports import GrowthReport
        report=GrowthReport(self.h.db,{100},self.h.routes,now=int(time.time())+1)
        metrics=report.overview()['payments']
        self.assertEqual(metrics['count'],0)
        self.assertEqual(metrics['gross'],{})
        self.assertEqual(metrics['attempts'],0)
        self.assertEqual(report.user(600)['plan'],'pro')
        self.assertEqual(report.payments()['orders'][0]['provider'],'balance')

    async def test_manual_payment_preserves_referral_days_and_erase_cannot_reset_gift(self):
        with patch('referrals.time.time',return_value=self.now):
            await self.start(600,'ref_500')
            self.paid('manual',provider='platega',currency='RUB',amount='149')
            self.assertEqual(self.m.status(600)['pro_until'],self.now+3*86400+PERIOD_SECONDS)
            self.h.product.erase(600,self.h.inbox)
            await self.start(600,'ref_500',mid=2)
            self.assertEqual(self.ref.used_days(600),3)
            self.assertEqual(self.m.status(600)['pro_until'],self.now+3*86400+PERIOD_SECONDS)
