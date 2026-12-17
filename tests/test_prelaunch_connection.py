"""Regression checks for private registration and the first notification test."""
import os
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from profile_monitor.access import MTProtoAccess
from public_ui import PublicUI
from release_support import Harness


class ConnectionOnboardingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.env = patch.dict(os.environ, {'PUBLIC_REGISTRATION':'1', 'BOT_USERNAME':'nya_app'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.ui = PublicUI(self.h.bot, self.h.db, self.h.routes, {}, self.h.product, self.h.inbox,
                           lambda:SimpleNamespace(repo=self.h.repo), lambda:None, MTProtoAccess(self.h.routes,{100}))
        original=self.ui.send
        async def capture(actor,text,**kwargs):
            result=await original(actor,text,**kwargs)
            self.latest=(text,kwargs['reply_markup'].to_dict()['inline_keyboard'])
            return result
        self.ui.send=capture
        self.handlers = {}
        def capture(name):
            def register(**kwargs):
                def decorate(fn):
                    self.handlers[name] = fn
                    return fn
                return decorate
            return register
        self.h.bot.message_handler = capture('command')
        self.h.bot.callback_query_handler = capture('callback')
        self.h.bot.answer_callback_query = AsyncMock()
        self.ui.join = self.h.ctx['register_public_user']
        self.ui.register()

    async def connect(self, actor=500, enabled=True):
        await self.h.ctx['store_connection'](SimpleNamespace(id='early',user=SimpleNamespace(id=actor),is_enabled=enabled))

    async def start(self, actor=500):
        await self.handlers['command'](SimpleNamespace(text='/start',message_id=1,
            chat=SimpleNamespace(id=actor,type='private'),from_user=SimpleNamespace(id=actor)))

    def page(self):
        return self.latest

    async def test_connect_before_start_restores_route_coverage_and_test_actions(self):
        await self.connect()
        self.assertNotIn(500,self.h.routes)
        self.assertEqual(self.h.db.execute("SELECT recipient_id FROM connections WHERE connection_id='early'").fetchone()[0],0)
        await self.start()
        self.assertEqual(self.h.routes[500],500)
        self.assertEqual(self.h.db.execute("SELECT recipient_id FROM connections WHERE connection_id='early'").fetchone()[0],500)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM observation_intervals WHERE account_id=500 AND end_at IS NULL').fetchone()[0],1)
        text,rows = self.page()
        self.assertIn('Nyan message',text)
        self.assertIn('ny:check',str(rows))
        self.assertNotIn('ny:connect',str(rows))
        await self.ui.page(500,'status')
        self.assertIn('ny:check',str(self.page()[1]))
        await self.start()
        await self.connect()
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM observation_intervals WHERE account_id=500 AND end_at IS NULL').fetchone()[0],1)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM outbox WHERE recipient_id=500').fetchone()[0],0)

    async def test_registration_never_resumes_collection_or_clears_erasure_barrier(self):
        self.h.routes[500] = 500
        self.h.product.ensure(500,500)
        self.h.product.collection(500,False)
        before = tuple(self.h.db.execute('SELECT collecting,cutoff FROM account_state WHERE account_id=500').fetchone())
        await self.connect()
        self.assertTrue(self.ui.join(500))
        self.assertEqual(tuple(self.h.db.execute('SELECT collecting,cutoff FROM account_state WHERE account_id=500').fetchone()),before)
        self.assertFalse(self.h.product.allows(500))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM observation_intervals WHERE account_id=500 AND end_at IS NULL').fetchone()[0],0)

    async def test_disabled_connection_public_off_and_revocation_stay_disabled(self):
        await self.connect(enabled=False)
        await self.start()
        self.assertEqual(self.h.product.states(500)[0]['state'],'disconnected')
        with patch.dict(os.environ,{'PUBLIC_REGISTRATION':'0'}):
            self.assertFalse(self.ui.join(600))
        self.assertNotIn(600,self.h.routes)
        self.h.ctx['access'].revoke(500)
        await self.connect()
        await self.start()
        self.assertNotIn(500,self.h.routes)

    async def test_copy_settings_and_explicit_own_preference_are_safe_to_repeat(self):
        await self.ui.page(100,'connect')
        text,rows = self.page()
        self.assertIn({'text':'@nya_app'},[b['copy_text'] for row in rows for b in row if 'copy_text' in b])
        self.assertIn('tg://settings/edit_profile',[b['url'] for row in rows for b in row if 'url' in b])
        self.assertIn('ny:connect_missing',str(rows))
        self.h.product.collection(1,False)
        for _ in range(2):
            await self.handlers['callback'](SimpleNamespace(id='test',data='ny:set:own:1',
                from_user=SimpleNamespace(id=100),message=SimpleNamespace(chat=SimpleNamespace(id=100,type='private'))))
        self.assertEqual(self.h.db.execute('SELECT only_others FROM settings WHERE recipient_id=1').fetchone()[0],0)
        self.assertFalse(self.h.product.allows(100))
        self.assertIsNone(self.h.db.execute('SELECT only_others FROM settings WHERE recipient_id=3').fetchone())

    async def test_new_connection_notice_is_conditional_and_not_repeated(self):
        connection=SimpleNamespace(id='new',user=SimpleNamespace(id=100),is_enabled=True)
        await self.h.ctx['store_connection'](connection)
        await self.h.ctx['store_connection'](connection)
        rows=self.h.db.execute('SELECT data FROM outbox WHERE recipient_id=1').fetchall()
        self.assertEqual(len(rows),1)
        payload=self.h.cipher.open_payload(json.loads(rows[0][0]))
        self.assertIn('Аккаунт подключён',payload['text'])
        self.assertNotIn('/check',payload['text'])
        self.assertIn('ny:check',str(payload['keyboard']))
        self.assertIn('Открыть статистику',str(payload['keyboard']))

    async def test_first_test_button_allows_real_pipeline_own_edits_and_deletions(self):
        await self.handlers['callback'](SimpleNamespace(id='test',data='ny:set:own:1',
            from_user=SimpleNamespace(id=100),message=SimpleNamespace(chat=SimpleNamespace(id=100,type='private'))))
        raw=self.h.message()
        raw['business_message']['from']['id']=100
        await self.h.feed(raw)
        edited=self.h.message(uid=2,text='changed',edit=int(time.time()))
        edited['edited_business_message']['from']['id']=100
        await self.h.feed(edited)
        await self.h.feed(self.h.delete())
        rows=self.h.db.execute('SELECT data FROM outbox WHERE recipient_id=1').fetchall()
        payloads=[json.loads(row[0]) for row in rows]
        self.assertEqual([p['event'] for p in payloads],['edit','delete'])
        self.assertEqual([self.h.ctx['notification_target'](p) for p in payloads],[1,1])
