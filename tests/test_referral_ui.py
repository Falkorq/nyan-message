import os
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from growth import Growth
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from profile_monitor.access import MTProtoAccess
from public_ui import PublicUI
from referral_ui import ReferralUI
from referrals import Referrals
from release_support import Harness
from ui_text import telegram_length


class ReferralUITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.env = patch.dict(os.environ,{'BOT_USERNAME':'SyntheticNyanBot','PUBLIC_REGISTRATION':'1','WEBAPP_URL':'https://example.test'},clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.members = Memberships(self.h.db)
        self.growth = Growth(self.h.db,self.h.routes,{100})
        self.ref = Referrals(self.members,self.growth,self.h.routes,{100},'149')
        self.h.ctx['register_public_user'](500)
        self.growth.start(500,'','start500')
        self.ref.prepare_start(600,'ref_500','start600')
        self.h.ctx['register_public_user'](600)
        self.growth.start(600,'ref_500','start600')
        self.ref.activate_start(600,'start600')
        self.renderer = PublicUI(self.h.bot,self.h.db,self.h.routes,{},self.h.product,self.h.inbox,None,None,MTProtoAccess(self.h.routes,{100}))
        self.renderer.send = AsyncMock()
        callbacks, inline = [], []
        self.h.bot.callback_query_handler = lambda **kwargs:lambda f:callbacks.append(f) or f
        self.h.bot.inline_handler = lambda **kwargs:lambda f:inline.append(f) or f
        self.h.bot.answer_callback_query = AsyncMock()
        self.h.bot.answer_inline_query = AsyncMock()
        self.h.bot.get_me = AsyncMock(return_value=SimpleNamespace(supports_inline_queries=True))
        self.ui = ReferralUI(self.h.bot,self.ref,self.renderer)
        self.ui.register()
        self.callback, self.inline = callbacks[0], inline[0]

    def fund(self):
        now = int(time.time())
        self.h.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version) VALUES('fund',600,'platega','2500','RUB',?,?,?)",(PERIOD_SECONDS,now,TERMS_VERSION))
        self.h.db.commit()
        self.members.credit('platega','charge','fund','2500','RUB')
        self.growth.settlement(100,'fund','2500')

    async def call(self, data, actor=500, chat=None):
        await self.callback(SimpleNamespace(id='synthetic',data=data,from_user=SimpleNamespace(id=actor),
            message=SimpleNamespace(chat=SimpleNamespace(id=actor if chat is None else chat,type='private'))))

    def buttons(self):
        return [button for row in self.renderer.send.await_args.kwargs['reply_markup'].keyboard for button in row]

    async def test_share_uses_own_link_and_has_a_working_inline_disabled_fallback(self):
        await self.ui.screen(500)
        self.assertEqual(self.renderer.send.await_args.kwargs['banner'],'referrals')
        buttons = self.buttons()
        self.assertEqual(next(b for b in buttons if b.text=='Поделиться').switch_inline_query,'ref')
        self.assertEqual(next(b for b in buttons if b.text=='Скопировать ссылку').copy_text.text,'https://t.me/SyntheticNyanBot?start=ref_500')
        self.assertLessEqual(telegram_length(self.renderer.send.await_args.args[1],'HTML'),900)
        self.ui.inline_cache = None
        self.h.bot.get_me.return_value = SimpleNamespace(supports_inline_queries=False)
        await self.ui.screen(500)
        self.assertTrue(next(b for b in self.buttons() if b.text=='Поделиться').url.startswith('https://t.me/share/url?'))
        await self.inline(SimpleNamespace(id='inline',from_user=SimpleNamespace(id=500),query='ref_600'))
        result = self.h.bot.answer_inline_query.await_args.args[1][0].to_dict()
        self.assertIn('ref_500',result['input_message_content']['message_text'])
        self.assertNotIn('ref_600',result['input_message_content']['message_text'])
        self.assertTrue(self.h.bot.answer_inline_query.await_args.kwargs['is_personal'])

    async def test_balance_purchase_requires_its_own_confirmation_and_replay_is_safe(self):
        self.fund()
        before = self.members.status(500)['pro_until']
        await self.call('ref:pay')
        confirm = next(b.callback_data for b in self.buttons() if b.callback_data.startswith('ref:pay_confirm:'))
        self.assertEqual(self.ref.wallet.balance(500),100000)
        await self.call(confirm,actor=600)
        self.assertEqual(self.ref.wallet.balance(500),100000)
        await self.call(confirm)
        self.assertEqual(self.ref.wallet.balance(500),85100)
        self.assertEqual(self.members.status(500)['pro_until'],before+PERIOD_SECONDS)
        await self.call(confirm)
        self.assertEqual(self.ref.wallet.balance(500),85100)
        self.assertEqual(self.members.status(500)['pro_until'],before+PERIOD_SECONDS)

    async def test_expired_and_forged_confirmation_never_debits(self):
        self.fund()
        await self.call('ref:pay_confirm:'+'a'*32)
        self.assertEqual(self.ref.wallet.balance(500),100000)
        await self.call('ref:pay')
        action = next(b.callback_data for b in self.buttons() if b.callback_data.startswith('ref:pay_confirm:'))
        self.h.db.execute('UPDATE referral_ui_requests SET expires_at=1')
        self.h.db.commit()
        await self.call(action)
        self.assertEqual(self.ref.wallet.balance(500),100000)

    async def test_withdrawal_and_owner_review_have_confirmations_and_no_extra_debit(self):
        self.fund()
        await self.call('ref:withdraw')
        action = next(b.callback_data for b in self.buttons() if b.callback_data.startswith('ref:withdraw_confirm:'))
        self.assertEqual(self.ref.wallet.balance(500),100000)
        await self.call(action)
        request = dict(self.h.db.execute('SELECT * FROM referral_withdrawals').fetchone())
        self.assertEqual(self.ref.wallet.balance(500),0)
        await self.call('refadmin:review:approved:'+request['id'],actor=100)
        self.assertEqual(self.h.db.execute('SELECT state FROM referral_withdrawals').fetchone()[0],'requested')
        await self.call('refadmin:apply:approved:'+request['id'],actor=600)
        self.assertEqual(self.h.db.execute('SELECT state FROM referral_withdrawals').fetchone()[0],'requested')
        await self.call('refadmin:apply:approved:'+request['id'],actor=100)
        await self.call('refadmin:review:paid:'+request['id'],actor=100)
        self.assertEqual(self.h.db.execute('SELECT state FROM referral_withdrawals').fetchone()[0],'approved')
        await self.call('refadmin:apply:paid:'+request['id'],actor=100)
        await self.call('refadmin:apply:paid:'+request['id'],actor=100)
        self.assertEqual(self.h.db.execute('SELECT state FROM referral_withdrawals').fetchone()[0],'paid')
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM referral_withdrawal_events').fetchone()[0],3)
        self.assertEqual(self.ref.wallet.balance(500),0)

    async def test_group_or_foreign_message_never_reveals_balance(self):
        self.renderer.send.reset_mock()
        await self.call('ref:history',actor=500,chat=600)
        self.renderer.send.assert_not_awaited()
        await self.ui.history(600)
        self.assertNotIn('fund',self.renderer.send.await_args.args[1])
        await self.inline(SimpleNamespace(id='outsider',from_user=SimpleNamespace(id=999999),query='ref'))
        self.assertEqual(self.h.bot.answer_inline_query.await_args.args[1],[])
