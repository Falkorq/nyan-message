"""Paid-traffic activation paths without Telegram calls or the working database."""
from mini_app_links import mini_app_url
import ast
from html import escape
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from telebot.asyncio_helper import ApiTelegramException
from memberships import Memberships
from public_ui import PublicUI
from profile_monitor.access import MTProtoAccess
from release_support import Harness
from ui_text import without_custom_emoji


class ActivationUITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.env = patch.dict(os.environ, {'WEBAPP_URL':'https://example.test', 'BOT_USERNAME':'SyntheticBot',
            'PUBLIC_REGISTRATION':'1', 'PRO_BONUS_CHANNEL':'@nyanPJ'}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        h = self.h
        self.memberships = Memberships(h.db)
        h.product.memberships = self.memberships
        self.ui = PublicUI(h.bot, h.db, h.routes, {}, h.product, h.inbox,
            lambda:SimpleNamespace(repo=h.repo), lambda:None, MTProtoAccess(h.routes,{100}))
        self.ui.send = AsyncMock()

    def page(self):
        call = self.ui.send.await_args
        return without_custom_emoji(call.args[1]), call.kwargs['reply_markup'].to_dict()['inline_keyboard']

    async def test_new_start_has_one_cta_and_no_statistics_or_premium_requirement(self):
        self.h.routes[500] = 500
        self.h.product.ensure(500, 500)
        await self.ui.welcome(500, start=True)
        text, rows = self.page()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0]['callback_data'], 'ny:connect')
        self.assertLessEqual(len(text.splitlines()), 10)
        self.assertNotIn('Premium', text)
        self.assertNotIn('web_app', str(rows))
        await self.ui.welcome(500)
        self.assertEqual([b['callback_data'] for row in self.page()[1] for b in row], ['ny:connect', 'ny:help'])

    async def test_waiting_and_events_have_distinct_checks_without_enabling_own_messages(self):
        await self.ui.page(100, 'check')
        text, rows = self.page()
        self.assertIn('Подключение есть, но сообщений пока нет', text)
        self.assertIn('выбери хотя бы один чат', text)
        self.assertIn('Попроси собеседника', text)
        self.assertLessEqual(len(text.splitlines()), 11)
        self.assertIn('ny:check', str(rows))
        self.assertTrue(self.h.ctx['only_others_enabled'](1))
        await self.h.feed(self.h.message())
        await self.ui.page(100, 'check')
        text, _ = self.page()
        self.assertIn('Сообщения поступают', text)
        self.assertNotIn('сообщений пока нет', text)
        self.assertTrue(self.h.ctx['only_others_enabled'](1))

    async def test_missing_section_and_revocation_have_support_without_start_loop(self):
        await self.ui.page(100, 'connect_missing')
        text, rows = self.page()
        self.assertIn('Обнови Telegram', text)
        self.assertIn('официальный клиент', text)
        self.assertIn('https://t.me/nyaaa_moe', str(rows))
        await self.ui.welcome(999)
        text, rows = self.page()
        self.assertIn('Доступ ограничен', text)
        self.assertNotIn('/start', text)
        self.assertIn('https://t.me/nyaaa_moe', str(rows))

    async def test_bad_username_never_sends_another_bot_name(self):
        for username in ('', 'https://t.me/another_bot'):
            with patch.dict(os.environ, {'BOT_USERNAME':username}):
                with self.assertRaises(RuntimeError):
                    await self.ui.page(100, 'connect')
        self.ui.send.assert_not_awaited()

    async def test_plan_menu_and_notification_state_are_explicit(self):
        self.assertEqual(self.ui.plan_label(1), 'Подписка · есть пробник')
        self.memberships.grant_channel_bonus(1, '@nyanPJ')
        self.assertIn('Pro · осталось 7 дн.', self.ui.plan_label(1))
        await self.ui.page(100, 'notifications')
        text, rows = self.page()
        self.assertIn('Правки · вкл',text)
        self.assertIn('Мои сообщения · выкл',text)
        self.assertIn('Выключить правки',str(rows))
        self.assertIn('Включить мои сообщения',str(rows))


class FirstNotificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.rich = AsyncMock()
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'app.py').read_text(encoding='utf-8'))
        nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name in ('send_notification', 'describe')]
        self.ctx = dict(db=self.h.db, message_cipher=self.h.cipher, send_rich_text=self.rich,
            send_media=AsyncMock(), ApiTelegramException=ApiTelegramException)
        exec(compile(ast.Module(body=nodes,type_ignores=[]), 'app.py', 'exec'), self.ctx)

    async def deliver(self, owner=1):
        payload = self.h.cipher.protect_payload(dict(event='delete', account_id=100,
            old=dict(type='text', text='Synthetic deletion')))
        await self.ctx['send_notification'](owner, payload)

    async def test_buttons_only_on_first_success_and_scoped_to_owner(self):
        with patch.dict(os.environ, {'WEBAPP_URL':'https://example.test'}):
            await self.deliver()
        rows = self.rich.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][0]['web_app']['url'], mini_app_url('https://example.test'))
        await self.deliver()
        self.assertIsNone(self.rich.await_args.kwargs['reply_markup'])
        await self.deliver(3)
        self.assertIsNotNone(self.rich.await_args.kwargs['reply_markup'])
        self.h.product.erase(1, self.h.inbox)
        self.assertIsNone(self.h.db.execute('SELECT 1 FROM notification_ui_state WHERE owner_id=1').fetchone())
        self.assertIsNotNone(self.h.db.execute('SELECT 1 FROM notification_ui_state WHERE owner_id=3').fetchone())

    async def test_failed_send_does_not_consume_first_notification(self):
        self.rich.side_effect = RuntimeError('synthetic network failure')
        with self.assertRaises(RuntimeError):
            await self.deliver()
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM notification_ui_state').fetchone()[0], 0)

    async def test_text_precedes_file_and_retry_does_not_repeat_warm_note(self):
        order=[];parts=[]
        async def rich(*args,**kwargs):
            if kwargs['start_part']==0:
                order.append('text');kwargs['mark_part'](1)
        async def file(*args):
            order.append('file')
            if order.count('file')==1:raise TimeoutError('synthetic media retry')
        self.rich.side_effect=rich;self.ctx['send_media'].side_effect=file
        payload=self.h.cipher.protect_payload(dict(event='delete',account_id=100,old=dict(type='photo',caption='caption',file_id='synthetic')))
        with self.assertRaises(TimeoutError):
            await self.ctx['send_notification'](1,payload,mark_text_part=parts.append)
        await self.ctx['send_notification'](1,payload,text_parts_sent=parts[-1],mark_text_part=parts.append)
        self.assertEqual(order,['text','file','file'])
        self.assertFalse(self.rich.await_args.args[4]['_first_delete'])

    async def test_erase_during_await_does_not_recreate_ui_state(self):
        from contextvars import ContextVar
        context=ContextVar('erasure-test',default=None)
        self.ctx['current_delivery']=context
        self.ctx['notification_target']=lambda _:1
        self.h.db.execute("INSERT INTO outbox(recipient_id,data,created_at) VALUES(1,'{}',1)")
        row_id=self.h.db.execute('SELECT id FROM outbox').fetchone()[0]
        context.set((row_id,{}))
        async def erase(*args,**kwargs):self.h.product.erase(1,self.h.inbox)
        self.rich.side_effect=erase
        await self.deliver()
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM notification_ui_state').fetchone()[0],0)
        self.ctx['send_media'].assert_not_awaited()

    async def test_real_rich_sender_keeps_keyboard_on_emoji_fallback(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'app.py').read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='send_rich_text')
        error = ApiTelegramException('synthetic', None, {'error_code':400, 'description':'CUSTOM_EMOJI_NOT_ALLOWED'})
        sender = AsyncMock(side_effect=[error, None])
        async def limited(method, *args, **kwargs):
            return await method(*args, **kwargs)
        ctx = dict(saved_emoji=lambda *args:None, emoji_html=lambda a,b:b,
            DECORATIONS={k:('1','x') for k in ('delete','sender','chat','account','time','body')},
            valid_username=lambda _:None, chat_identity=lambda _:('Chat','Chat'),
            account_labels={}, sent_time=lambda _:'now', escape=escape,
            bot=SimpleNamespace(send_message=sender), limited_send=limited, ApiTelegramException=ApiTelegramException)
        exec(compile(ast.Module(body=[node],type_ignores=[]), 'app.py', 'exec'), ctx)
        marker = object()
        await ctx['send_rich_text'](1, 'delete', 'Deleted', 100, {}, 'Synthetic', reply_markup=marker)
        self.assertEqual(sender.await_count, 2)
        self.assertTrue(all(call.kwargs['reply_markup'] is marker for call in sender.await_args_list))
