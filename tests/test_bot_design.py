"""Pack provenance, readable navigation and non-destructive premium fallbacks."""
import ast
import io
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from telebot import types
from telebot.asyncio_helper import ApiTelegramException
from bot_design import PACK,PACK_IDS,ICONS,premium_button,command_menu,menu_keyboard
from profile_monitor.style import TEXT_EMOJI_IDS,BUTTON_ICON_IDS
from billing_icons import ICONS as PAYMENT_ICONS
from ui_messages import call_ui,with_icon_keyboard
from ui_text import screen,without_custom_emoji
from notification_content import render_notification
from release_support import Harness
from public_ui import PublicUI
from profile_monitor.access import MTProtoAccess


def error(code=400):
    return ApiTelegramException('synthetic',None,{'error_code':code,'description':'CUSTOM_EMOJI_NOT_ALLOWED' if code==400 else 'Too Many Requests'})


class OutsideEmoji(HTMLParser):
    def __init__(self):super().__init__();self.depth=0;self.bare=''
    def handle_starttag(self,tag,attrs):
        if tag=='tg-emoji':self.depth+=1
    def handle_endtag(self,tag):
        if tag=='tg-emoji':self.depth-=1
    def handle_data(self,text):
        if not self.depth:self.bare+=text


class DesignContractTests(unittest.TestCase):
    def test_all_decorations_belong_to_requested_pack(self):
        self.assertEqual(PACK['name'],'TgAndroidIcons')
        ids=set(ICONS.values())|set(PAYMENT_ICONS.values())|set(BUTTON_ICON_IDS.values())|{v[0] for v in TEXT_EMOJI_IDS.values()}
        self.assertLessEqual(ids,PACK_IDS)
        self.assertEqual(len(PACK_IDS),515)

    def test_button_variants_use_custom_icons_and_clean_labels(self):
        examples=[('Главное меню',dict(callback_data='ny:menu')),('Настройки',dict(callback_data='pm:nav:settings')),
            ('Поделиться',dict(switch_inline_query='ref')),('Копировать',dict(copy_text=types.CopyTextButton('synthetic'))),
            ('⭐ Оплатить 199 ⭐',dict(callback_data='bill:stars:current')),('▶',dict(callback_data='page:2')),
            ('Выключить',dict(callback_data='custom:unknown')),('30 дней ✓',dict(callback_data='bt:filter:period:30')),
            ('Поддержка',dict(url='https://example.test')),('Статистика',dict(web_app=types.WebAppInfo('https://example.test')))]
        for text,options in examples:
            value=premium_button(text,**options).to_dict()
            self.assertIn(value['icon_custom_emoji_id'],PACK_IDS)
            self.assertNotRegex(value['text'],'[\U0001f000-\U0001faff\u2600-\u27bf]')
            self.assertNotIn('<b>',value['text'])
        self.assertEqual(premium_button('Имя 😀',callback_data='pm:user:1',preserve_user_label=True).text,'Имя 😀')
        from business_tools.ui import button as statistics_button
        from profile_monitor.ui import button as profile_button
        self.assertEqual(statistics_button('◀','bt:screen:page:0').text,'Назад')
        self.assertEqual(profile_button('▶','pm:recent:1:main').text,'Далее')

    def test_root_navigation_is_idempotent_and_does_not_mutate_keyboard(self):
        kb=types.InlineKeyboardMarkup();kb.row(premium_button('Назад',callback_data='ref:menu'))
        original=kb.to_dict();result=menu_keyboard(kb)
        self.assertEqual(kb.to_dict(),original)
        self.assertEqual(result.keyboard[-1][0].callback_data,'ny:menu')
        self.assertEqual(menu_keyboard(result).to_dict(),result.to_dict())

    def test_command_menu_starts_with_menu_and_uses_native_plain_descriptions(self):
        commands=command_menu()
        self.assertEqual(commands[0].command,'menu')
        self.assertEqual(len(commands),8)
        self.assertIn('help',[x.command for x in commands])
        for command in commands:
            self.assertNotRegex(command.description,'[<>\U0001f000-\U0001faff\u2600-\u27bf]')

    def test_headings_have_hierarchy_and_fallback_has_no_decorative_stock_emoji(self):
        rich=screen('Мои данные','Баланс: 149 ₽\nСохранение на паузе.\n<script>','saved')
        self.assertIn('<b>Мои данные</b>',rich)
        self.assertIn('<b>Баланс:</b>',rich)
        self.assertIn('<b>Сохранение на паузе.</b>',rich)
        self.assertIn('&lt;script&gt;',rich)
        plain=without_custom_emoji(rich)
        self.assertNotIn('tg-emoji',plain)
        self.assertNotIn('📁',plain)
        self.assertIn('<b>Мои данные</b>',plain)

    def test_original_message_emoji_remain_while_notification_chrome_uses_pack(self):
        rich,plain=render_notification('delete',dict(name='Анна',chat_name='Чат',chat_id=1,sender_id=1,type='text'),'Привет 😀')
        self.assertIn('Привет 😀',rich);self.assertIn('Привет 😀',plain)
        self.assertNotRegex(plain.split('\n\n')[0],'[\U0001f000-\U0001faff\u2600-\u27bf]')
        ids=re.findall(r'emoji-id="(\d+)"',rich)
        self.assertTrue(ids);self.assertLessEqual(set(ids),PACK_IDS)


class UITransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_ui_denial_retries_without_stock_emoji_and_keeps_formatting(self):
        bot=SimpleNamespace();send=AsyncMock(side_effect=[error(),'ok','later'])
        kb=menu_keyboard(None);text=screen('Помощь','Открой меню.','question')
        await call_ui(bot,100,send,100,text,parse_mode='HTML',reply_markup=kb)
        self.assertIn('<b>Помощь</b>',send.await_args.args[1])
        self.assertNotIn('❓',send.await_args.args[1])
        self.assertNotIn('tg-emoji',send.await_args.args[1])
        self.assertTrue(all(not b.get('icon_custom_emoji_id') for row in send.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard'] for b in row))
        await call_ui(bot,100,send,100,text,parse_mode='HTML',reply_markup=kb)
        self.assertEqual(send.await_count,3)
        self.assertTrue(kb.keyboard[0][0].icon_custom_emoji_id)

    async def test_keyboard_retry_preserves_original_content_and_stream(self):
        stream=io.BytesIO(b'synthetic image');original='<tg-emoji emoji-id="123">😀</tg-emoji> user text'
        calls=[]
        async def send(actor,image,**kwargs):
            calls.append((image.read(),kwargs))
            if len(calls)==1:raise error()
            return 'ok'
        kb=menu_keyboard(None)
        await with_icon_keyboard(send,100,stream,caption=original,reply_markup=kb)
        self.assertEqual([c[0] for c in calls],[b'synthetic image']*2)
        self.assertEqual(calls[1][1]['caption'],original)
        self.assertTrue(kb.keyboard[0][0].icon_custom_emoji_id)

    async def test_rate_limit_never_becomes_a_plain_retry(self):
        send=AsyncMock(side_effect=error(429))
        with self.assertRaises(ApiTelegramException):await call_ui(SimpleNamespace(),100,send,100,'Text',reply_markup=menu_keyboard(None))
        self.assertEqual(send.await_count,1)

    async def test_status_command_routes_to_the_public_screen(self):
        source=Path(__file__).resolve().parents[1]/'app.py';tree=ast.parse(source.read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='on_control')
        ui=SimpleNamespace(page=AsyncMock())
        bot=SimpleNamespace(message_handler=lambda **kwargs:lambda f:f)
        context=dict(bot=bot,public_ui=ui,routes={100:1})
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),context)
        msg=SimpleNamespace(text='/status',chat=SimpleNamespace(type='private',id=100),from_user=SimpleNamespace(id=100))
        await context['on_control'](msg)
        ui.page.assert_awaited_once_with(100,'status')

    async def test_public_sections_have_bold_titles_pack_icons_and_menu(self):
        env=patch.dict('os.environ',{'BOT_USERNAME':'SyntheticNyanBot','WEBAPP_URL':'https://example.test'},clear=True)
        env.start();self.addCleanup(env.stop)
        h=Harness();self.addCleanup(h.close)
        ui=PublicUI(h.bot,h.db,h.routes,{},h.product,h.inbox,lambda:SimpleNamespace(repo=h.repo),lambda:None,MTProtoAccess(h.routes,{100}))
        original=ui.send;captured=[]
        async def capture(actor,text,**kwargs):
            result=await original(actor,text,**kwargs);captured.append((text,kwargs));return result
        ui.send=capture
        for page in ('connect','check','status','notifications','data','privacy','help'):
            await ui.page(100,page)
            text,options=captured[-1];self.assertIn('<b>',text)
            parser=OutsideEmoji();parser.feed(text)
            self.assertNotRegex(parser.bare,'[\U0001f000-\U0001faff\u2600-\u27bf]')
            kb=options['reply_markup']
            self.assertEqual(kb.keyboard[-1][0].callback_data,'ny:menu')
            for row in kb.keyboard:
                for b in row:self.assertIn(b.icon_custom_emoji_id,PACK_IDS)
