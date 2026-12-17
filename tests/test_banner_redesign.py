"""Real screen transitions on a synthetic Telegram transport, without live sends."""
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from telebot import types
from telebot.asyncio_helper import ApiTelegramException
from public_ui import PublicUI
from ui_messages import edit_text_screen,edit_photo_screen,replace_screen
from ui_banners import banner_for


def error(code,text):
    return ApiTelegramException('synthetic',None,{'error_code':code,'description':text})


def message(mid,photo=False):
    return SimpleNamespace(message_id=mid,chat=SimpleNamespace(id=100),
        photo=[SimpleNamespace(file_id='art-'+str(mid))] if photo else None)


class BannerTransitionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events=[]
        async def send_text(*args,**kwargs):self.events.append('text');return message(21)
        async def send_photo(*args,**kwargs):self.events.append('photo');return message(22,True)
        async def delete(*args,**kwargs):self.events.append('delete')
        self.bot=SimpleNamespace(send_message=AsyncMock(side_effect=send_text),
            send_photo=AsyncMock(side_effect=send_photo),delete_message=AsyncMock(side_effect=delete),
            edit_message_text=AsyncMock(),edit_message_caption=AsyncMock(),edit_message_media=AsyncMock(),
            edit_message_reply_markup=AsyncMock())
        self.ui=PublicUI(self.bot,None,{},None,None,None,None,None,None)

    async def test_decorative_photo_to_text_removes_photo_after_success_and_updates_context(self):
        token=self.ui.current_message.set(message(20,True))
        try:
            await self.ui.send(100,'Settings',banner='notifications')
            self.assertEqual(self.events,['text','delete'])
            self.bot.delete_message.assert_awaited_once_with(100,20)
            self.bot.edit_message_caption.assert_not_awaited()
            self.assertEqual(self.ui.current_message.get().message_id,21)
            await self.ui.send(100,'Next setting')
            self.bot.edit_message_text.assert_awaited_once()
            self.assertEqual(self.bot.edit_message_text.await_args.kwargs['message_id'],21)
        finally:self.ui.current_message.reset(token)

    async def test_text_to_banner_retires_old_text_and_photo_to_photo_edits(self):
        token=self.ui.current_message.set(message(20))
        try:
            await self.ui.send(100,'Pro',banner='pro')
            self.assertEqual(self.events,['photo','delete'])
            await self.ui.send(100,'New caption',banner='pro')
            self.bot.edit_message_caption.assert_awaited_once()
            self.assertEqual(self.bot.send_photo.await_count,1)
        finally:self.ui.current_message.reset(token)

    async def test_failed_new_send_keeps_old_screen(self):
        self.bot.send_message.side_effect=error(429,'Too Many Requests')
        token=self.ui.current_message.set(message(20,True))
        try:
            with self.assertRaises(ApiTelegramException):await self.ui.send(100,'Settings')
            self.bot.delete_message.assert_not_awaited()
            self.assertEqual(self.ui.current_message.get().message_id,20)
        finally:self.ui.current_message.reset(token)

    async def test_expired_old_photo_cleanup_does_not_duplicate_new_screen(self):
        self.bot.delete_message.side_effect=error(400,'message to delete not found')
        result=await replace_screen(self.bot,100,20,lambda:self.bot.send_message(100,'Settings'))
        self.assertEqual(result.message_id,21)
        self.bot.send_message.assert_awaited_once()
        self.bot.edit_message_reply_markup.assert_awaited_once()

    async def test_profile_photo_to_text_replaces_type_mismatch_but_preserves_rate_limit(self):
        self.bot.edit_message_text.side_effect=error(400,'there is no text in the message to edit')
        await edit_text_screen(self.bot,100,20,'History',None)
        self.assertEqual(self.events,['text','delete'])
        self.events.clear();self.bot.edit_message_text.side_effect=error(429,'Too Many Requests')
        with self.assertRaises(ApiTelegramException):await edit_text_screen(self.bot,100,21,'History',None)
        self.assertEqual(self.events,[])

    async def test_real_profile_photo_and_caption_are_preserved_on_fallback(self):
        self.bot.edit_message_media.side_effect=error(400,'message to edit not found')
        data=io.BytesIO(b'synthetic profile photo')
        media=types.InputMediaPhoto(data,caption='<b>Photo version</b>',parse_mode='HTML')
        await edit_photo_screen(self.bot,100,20,media,None)
        self.assertEqual(self.events,['photo','delete'])
        sent=self.bot.send_photo.await_args
        self.assertIs(sent.args[1],data)
        self.assertEqual(sent.kwargs['caption'],'<b>Photo version</b>')
        self.assertEqual(data.tell(),0)

    async def test_legacy_statistics_keep_filters_when_photo_becomes_text(self):
        from release_support import Harness
        from business_tools.ui import BusinessToolsUI
        from business_tools.service import BusinessToolsService
        h=Harness();self.addCleanup(h.close)
        ui=BusinessToolsUI(self.bot,BusinessToolsService(None,h.repo,None,{}),h.repo,h.routes,Path('banner.jpg'))
        state=ui.state(100,20);state.update(account=100,period='7',side='p',page=3)
        ui.save_state(100,20,state)
        self.bot.edit_message_text.side_effect=error(400,'there is no text in the message to edit')
        await ui.edit(100,20,'Statistics',None)
        self.assertEqual(ui.state(100,21),state)

    async def test_text_screen_at_other_actor_is_not_edited_or_deleted(self):
        token=self.ui.current_message.set(message(20,True))
        try:
            await self.ui.send(300,'Settings')
            self.bot.delete_message.assert_not_awaited()
            self.bot.edit_message_text.assert_not_awaited()
        finally:self.ui.current_message.reset(token)


class BannerAssetsTests(unittest.TestCase):
    def test_only_entry_banners_and_useful_connection_guide_are_active(self):
        for key in ('menu','pro','referrals','help','connect'):self.assertTrue(banner_for(key).is_file())
        for key in ('notifications','erase','data','status','profiles','rules','settings','events','watch','invite','../menu'):
            self.assertIsNone(banner_for(key))
