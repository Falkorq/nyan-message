"""Activation and renewal regressions, without live services or the working DB."""
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from aiohttp.test_utils import TestClient,TestServer
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from growth import Growth
from growth_reports import GrowthReport
from memberships import Memberships
from profile_monitor.access import MTProtoAccess
from public_pages import render_public_page
from public_ui import PublicUI
from release_support import Harness
from test_webapp import TOKEN,signed
from ui_text import telegram_length


class ActivationJourneyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.env=patch.dict(os.environ,{'WEBAPP_URL':'https://synthetic.example.test','BOT_USERNAME':'SyntheticNyanBot'},clear=True)
        self.env.start();self.addCleanup(self.env.stop)
        self.ui=PublicUI(self.h.bot,self.h.db,self.h.routes,{},self.h.product,self.h.inbox,
            lambda:SimpleNamespace(repo=self.h.repo),lambda:None,MTProtoAccess(self.h.routes,{100}))
        self.ui.send=AsyncMock()
        callbacks=[]
        self.h.bot.callback_query_handler=lambda **_:lambda f:callbacks.append(f) or f
        self.h.bot.message_handler=lambda **_:lambda f:f
        self.h.bot.answer_callback_query=AsyncMock();self.ui.register();self.callback=callbacks[0]

    def call(self,actor=100):
        return SimpleNamespace(id='synthetic',data='ny:test:own',from_user=SimpleNamespace(id=actor),
            message=SimpleNamespace(chat=SimpleNamespace(id=actor,type='private')))

    async def test_menu_primary_follows_real_state_and_does_not_resume_collection(self):
        h=self.h;h.routes[500]=500;h.product.ensure(500,500)
        await self.ui.welcome(500)
        first=self.ui.send.call_args.kwargs['reply_markup'].keyboard[0][0]
        self.assertEqual(first.callback_data,'ny:connect')
        # Harness account 100 is connected and awaiting its first event.
        await self.ui.welcome(100)
        self.assertEqual(self.ui.send.call_args.kwargs['reply_markup'].keyboard[0][0].callback_data,'ny:check')
        await h.feed(h.message());await self.ui.welcome(100)
        self.assertIsNotNone(self.ui.send.call_args.kwargs['reply_markup'].keyboard[0][0].web_app)
        h.product.collection(1,False);await self.ui.welcome(100)
        self.assertEqual(self.ui.send.call_args.kwargs['reply_markup'].keyboard[0][0].callback_data,'ny:data')
        self.assertFalse(h.product.allows(100))

    async def test_test_opt_in_keeps_context_and_other_filters_and_is_repeatable(self):
        h=self.h;h.db.execute('INSERT OR REPLACE INTO notification_preferences(owner_id,paused,edits,deletions,peers) VALUES(1,1,0,1,0)');h.db.commit()
        before=tuple(h.db.execute('SELECT paused,edits,deletions,peers FROM notification_preferences WHERE owner_id=1').fetchone())
        for _ in range(2):await self.callback(self.call())
        text=self.ui.send.call_args.args[1]
        self.assertIn('Проверка подключения',text)
        self.assertIn('Уведомления о своих сообщениях включены',text)
        self.assertIn('ny:check',str(self.ui.send.call_args.kwargs['reply_markup'].to_dict()))
        self.assertEqual(h.db.execute('SELECT only_others FROM settings WHERE recipient_id=1').fetchone()[0],0)
        self.assertEqual(tuple(h.db.execute('SELECT paused,edits,deletions,peers FROM notification_preferences WHERE owner_id=1').fetchone()),before)
        self.assertIsNone(h.db.execute('SELECT * FROM settings WHERE recipient_id=3').fetchone())
        self.assertLessEqual(telegram_length(text,'HTML'),900)

    async def test_first_event_confirmation_is_truthful_and_paused_state_stays_paused(self):
        await self.ui.page(100,'check');self.assertIn('Ждём первое сообщение',self.ui.send.call_args.args[1])
        await self.h.feed(self.h.message())
        await self.ui.page(100,'check')
        text=self.ui.send.call_args.args[1];self.assertIn('Сообщение получено',text)
        self.assertIn('доставку уведомления проверяйте отдельно',text)
        self.assertNotIn('Уведомление доставлено',text)
        self.assertLessEqual(telegram_length(text,'HTML'),900)
        self.h.product.collection(1,False);await self.callback(self.call())
        self.assertFalse(self.h.product.allows(100));self.assertIn('Сохранение приостановлено',self.ui.send.call_args.args[1])
        await self.callback(self.call(999))
        self.assertIsNone(self.h.db.execute('SELECT * FROM settings WHERE recipient_id=999').fetchone())

    def test_help_matches_visible_routes_and_distinguishes_plans(self):
        html=render_public_page('help')
        self.assertIn('Настройки → Данные → Импорт переписки',html)
        self.assertNotIn('Ещё → Импорт старой переписки',html)
        self.assertIn('На Free',html);self.assertIn('В Pro',html)

    async def test_other_accounts_old_events_do_not_complete_current_accounts_test(self):
        await self.h.feed(self.h.message())
        self.h.routes[500]=1;self.h.product.ensure(500,1)
        self.h.db.execute("INSERT INTO connections VALUES('second-account',500,1,1)");self.h.db.commit()
        await self.ui.welcome(500)
        self.assertEqual(self.ui.send.call_args.kwargs['reply_markup'].keyboard[0][0].callback_data,'ny:check')
        await self.ui.page(500,'check')
        text=self.ui.send.call_args.args[1]
        self.assertIn('Ждём первое сообщение',text);self.assertNotIn('Сообщение получено',text)


class EngagementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness();self.members=Memberships(self.h.db)
        self.growth=Growth(self.h.db,self.h.routes,{100},set(),'SyntheticBot');self.h.product.growth=self.growth
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,BusinessToolsService(None,self.h.repo,None,{}),self.h.routes,
            product=self.h.product,memberships=self.members)))
        await self.client.start_server();self.headers={'Authorization':'tma '+signed(100)}

    async def asyncTearDown(self):
        await self.client.close();self.h.close()

    async def test_free_intents_are_scoped_deduplicated_and_do_not_unlock_pro(self):
        now=int(time.time())
        with patch('business_tools.web_engagement.time.time',return_value=now):
            for _ in range(2):
                response=await self.client.post('/api/engagement',json={'event':'pro_example_view'},headers=self.headers)
                self.assertEqual(response.status,204)
            response=await self.client.post('/api/engagement',json={'event':'pro_subscription_click'},headers=self.headers)
            self.assertEqual(response.status,204)
        rows=self.h.db.execute('SELECT user_id,kind FROM growth_events').fetchall()
        self.assertEqual({(r[0],r[1]) for r in rows},{(1,'pro_example_view'),(1,'pro_subscription_click')})
        self.assertEqual(len(rows),2)
        interest=GrowthReport(self.h.db,self.growth.internal_ids,self.h.routes,now=now+1).overview(include_internal=True)['payment_interest']
        self.assertEqual((interest['pro_example_view'],interest['pro_subscription_click']),(1,1))
        self.assertFalse(self.members.pro(1))
        denied=await self.client.get('/api/archive',headers=self.headers);self.assertEqual(denied.status,403)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0],0)

    async def test_auth_and_payload_allowlist_and_erasure_are_preserved(self):
        self.assertEqual((await self.client.post('/api/engagement',json={'event':'pro_example_view'})).status,401)
        for payload in [{'event':'paid'},{'event':'pro_example_view','owner_id':3},{'event':[]},['pro_example_view']]:
            self.assertEqual((await self.client.post('/api/engagement',json=payload,headers=self.headers)).status,400)
        self.assertEqual((await self.client.post('/api/engagement',data=b'x'*129,headers=self.headers)).status,400)
        self.growth.erase(1)
        self.assertEqual((await self.client.post('/api/engagement',json={'event':'pro_example_view'},headers=self.headers)).status,204)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_events WHERE user_id=1').fetchone()[0],0)

    async def test_subscription_deep_link_is_counted_without_storing_command_text(self):
        now=int(time.time())
        raw={'update_id':900,'message':{'message_id':1,'date':now,'chat':{'id':100,'type':'private'},
            'from':{'id':100,'is_bot':False,'first_name':'Synthetic'},'text':'/start subscription'}}
        await self.h.feed(raw);await self.h.feed(raw)
        rows=self.h.db.execute("SELECT user_id,kind FROM growth_events WHERE kind='subscription_view'").fetchall()
        self.assertEqual([(r[0],r[1]) for r in rows],[(1,'subscription_view')])


if __name__=='__main__':unittest.main()
