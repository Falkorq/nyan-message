from mini_app_links import mini_app_url
import asyncio
import json
import sqlite3
import time
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, ImageChops
from business_tools.avatars import AvatarCache
from business_tools.m3_palette import CARD_COLORS
from business_tools.repository import BusinessToolsRepository
from business_tools.service import BusinessToolsService
from business_tools.ui import BusinessToolsUI
from business_tools.webapp import create_app
from business_tools.share_cards import render_card, options
from test_webapp import TOKEN, signed


class CardApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.routes={100:1,300:3};self.repo=BusinessToolsRepository(self.db,self.routes);self.repo.migrate()
        self.bot=SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(username='SyntheticNyanBot')),send_photo=AsyncMock(),get_user_profile_photos=AsyncMock(return_value=SimpleNamespace(photos=[])))
        self.service=BusinessToolsService(self.bot,self.repo,None,{100:'Личный',300:'Чужой'})
        self.avatars=AvatarCache(self.bot,self.db,job_interval=0)
        for i in range(12):
            self.repo.record_message('100',100,1,i+1,dict(chat_id=200+i,chat_name=f'Личное имя {i}',
                sender_id=200+i,type='text',text='private text never in cards',sent_at=int(time.time())-1,metadata={}))
        self.client=TestClient(TestServer(create_app(TOKEN,self.repo,self.service,self.routes,self.avatars)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close();self.db.close()

    async def post(self,path,body,actor=100):
        return await self.client.post(path,json=body,headers={'Authorization':'tma '+signed(actor)})

    async def make_card(self,**config):
        response=await self.post('/api/cards/preview?period=all&metric=messages',config)
        self.assertEqual(response.status,200,await response.text() if response.status!=200 else '')
        return response,await response.read()

    async def test_month_card_excludes_current_month_and_labels_calendar_end(self):
        from business_tools.analytics import period_bounds,MOSCOW
        from datetime import datetime
        start,end=period_bounds('month')
        for mid,stamp in [(900,start),(901,end-1),(902,end)]:
            self.repo.record_message('100',100,1,mid,dict(chat_id=999,chat_name='Monthly',sender_id=999,type='text',text='synthetic',sent_at=stamp))
        with patch('business_tools.web_cards.render_card',wraps=render_card) as renderer:
            response=await self.post('/api/cards/preview?period=month',{'hide_avatars':True})
            self.assertEqual(response.status,200)
            await response.read()
        data=renderer.call_args.args[0]
        self.assertEqual(data['summary']['messages'],2)
        self.assertTrue(data['period_label'].endswith(datetime.fromtimestamp(end-1,MOSCOW).strftime('%d.%m.%Y')))

    async def test_merged_card_renders_cached_photo_when_preferred_account_is_retrying(self):
        self.routes[101]=1
        self.repo.record_message('101',101,1,99,dict(chat_id=200,chat_name='Same contact',sender_id=200,
            type='text',text='test',sent_at=int(time.time()),metadata={}))
        photo=BytesIO();Image.new('RGB',(64,64),'red').save(photo,format='PNG');data=photo.getvalue()
        self.avatars._save((100,200),data,86400)
        self.avatars._save((101,200),None,30,status='retry')
        with patch('business_tools.web_cards.render_card',wraps=render_card) as renderer:
            _,png=await self.make_card(template='summary',palette='graphite')
        self.assertEqual(Image.open(BytesIO(png)).size,(1080,1440))
        self.assertEqual(renderer.call_args.args[2][101,200],data)

    async def test_png_and_exact_preview_sent_to_actor_only_once(self):
        response,png=await self.make_card(template='top')
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size,(1080,1440));self.assertEqual(image.format,'PNG')
        sent=[]
        async def capture(recipient,file,**kwargs):sent.append((recipient,file.read()))
        self.bot.send_photo.side_effect=capture
        token=response.headers['X-Card-Token']
        denied=await self.post('/api/cards/send',{'token':token},300)
        self.assertEqual(denied.status,404)
        for _ in range(2):
            delivery=await self.post('/api/cards/send',{'token':token,'chat_id':999})
            self.assertEqual(delivery.status,200)
        self.assertEqual(sent,[(100,png)])
        self.assertEqual(self.bot.send_photo.call_args.kwargs['caption'],'Мои итоги · <a href="https://t.me/SyntheticNyanBot">Nyan message</a>')
        self.assertEqual(self.bot.send_photo.call_args.kwargs['parse_mode'],'HTML')
        self.bot.get_me.assert_awaited_once()

    async def test_auth_cross_account_and_bounded_options(self):
        self.assertEqual((await self.client.post('/api/cards/preview',json={})).status,401)
        self.assertEqual((await self.post('/api/cards/preview?account=300',{})).status,400)
        self.assertEqual((await self.post('/api/cards/preview',{'title':'x'*3000})).status,413)
        for config in [{'palette':'invalid'},{'template':'bad'},{'hide_names':'yes'}]:
            self.assertEqual((await self.post('/api/cards/preview',config)).status,400)

    async def test_caption_rejects_invalid_configured_link_and_uses_actual_bot(self):
        response,_=await self.make_card(hide_avatars=True)
        with patch.dict('os.environ',{'BOT_USERNAME':'bad\" onclick=\"x'}):
            sent=await self.post('/api/cards/send',{'token':response.headers['X-Card-Token']})
        self.assertEqual(sent.status,200)
        self.assertEqual(self.bot.send_photo.call_args.kwargs['caption'],'Мои итоги · <a href="https://t.me/SyntheticNyanBot">Nyan message</a>')

    async def test_access_revoked_while_resolving_bot_name_cannot_send_photo(self):
        response,_=await self.make_card(hide_avatars=True)
        async def identify():
            self.routes.pop(100)
            return SimpleNamespace(username='SyntheticNyanBot')
        self.bot.get_me.side_effect=identify
        with patch.dict('os.environ',{'BOT_USERNAME':''}):
            sent=await self.post('/api/cards/send',{'token':response.headers['X-Card-Token']})
        self.assertIn(sent.status,(400,403,409))
        self.bot.send_photo.assert_not_awaited()

    async def test_first_preview_waits_for_every_avatar_in_template(self):
        photo=BytesIO();Image.new('RGB',(64,64),'#59a6d8').save(photo,format='PNG')
        gate=asyncio.Event()
        async def delayed_photos(chat, **kwargs):
            await gate.wait()
            return SimpleNamespace(photos=[[SimpleNamespace(width=64,height=64,file_id=str(chat))]])
        self.bot.get_user_profile_photos.side_effect=delayed_photos
        self.bot.get_file=AsyncMock(return_value=SimpleNamespace(file_path='photo'))
        self.bot.download_file=AsyncMock(return_value=photo.getvalue())
        task=asyncio.create_task(self.post('/api/cards/preview?period=all',{'template':'summary'}))
        for _ in range(100):
            if self.bot.get_user_profile_photos.await_count:break
            await asyncio.sleep(.01)
        self.assertFalse(task.done())
        gate.set()
        with patch('business_tools.web_cards.render_card',wraps=render_card) as render:
            response=await task
        self.assertEqual(response.status,200)
        self.assertEqual(response.headers['X-Card-Missing-Avatars'],'0')
        self.assertEqual(len(render.call_args.args[2]),3)
        self.assertEqual(self.bot.download_file.await_count,3)

    async def test_pending_or_failed_photos_never_produce_exportable_preview(self):
        for index, (result, status) in enumerate([(({},3,0,0),202), (({},0,0,3),503)]):
            if index:await asyncio.sleep(1.01)
            with patch.object(self.avatars,'collect',AsyncMock(return_value=result)):
                response=await self.post('/api/cards/preview?period=all',{'template':'summary'})
            self.assertEqual(response.status,status)
            self.assertNotIn('X-Card-Token',response.headers)
            self.assertEqual(response.content_type,'application/json')
            await response.read()

    async def test_privacy_options_skip_photo_fetches(self):
        with patch.object(self.avatars,'collect',AsyncMock()) as collect:
            response,_=await self.make_card(hide_names=True)
            self.assertEqual(response.status,200)
            collect.assert_not_awaited()

    async def test_single_chat_card_does_not_include_other_chats_totals(self):
        with patch('business_tools.web_cards.render_card',wraps=render_card) as render:
            response=await self.post('/api/cards/preview?period=all&chat=200',{'template':'summary','hide_avatars':True})
        self.assertEqual(response.status,200,await response.text() if response.status!=200 else '')
        data=render.call_args.args[0]
        self.assertEqual(data['summary']['messages'],1)
        self.assertEqual([c['chat_id'] for c in data['contacts']],[200])
        await response.read()

    async def test_card_chat_filter_obeys_account_access(self):
        response=await self.post('/api/cards/preview?account=300&chat=200',{'template':'summary'})
        self.assertEqual(response.status,400)

    async def test_erasure_or_revoked_access_invalidates_preview(self):
        self.db.execute('CREATE TABLE account_state(account_id,owner_id,collecting,erased_through)')
        self.db.execute('INSERT INTO account_state VALUES(100,1,1,0)')
        response,_=await self.make_card(template='summary')
        token=response.headers['X-Card-Token']
        self.db.execute('UPDATE account_state SET erased_through=100')
        self.assertEqual((await self.post('/api/cards/send',{'token':token})).status,409)
        self.bot.send_photo.assert_not_awaited()
        del self.routes[100]
        self.assertEqual((await self.post('/api/cards/send',{'token':token})).status,403)

    async def test_send_failure_does_not_automatically_duplicate(self):
        response,_=await self.make_card()
        token=response.headers['X-Card-Token'];self.bot.send_photo.side_effect=TimeoutError()
        self.assertEqual((await self.post('/api/cards/send',{'token':token})).status,502)
        self.assertEqual((await self.post('/api/cards/send',{'token':token})).status,409)
        self.assertEqual(self.bot.send_photo.await_count,1)

    async def test_bot_command_opens_card_creator(self):
        ui=BusinessToolsUI(self.bot,self.service,self.repo,self.routes,Path('unused.jpg'))
        self.bot.send_message=AsyncMock()
        message=SimpleNamespace(from_user=SimpleNamespace(id=100),chat=SimpleNamespace(id=100),text='/wrapped')
        with patch.dict('os.environ',{'WEBAPP_URL':'https://example.com'}):
            await ui.handle_command(message)
        kwargs=self.bot.send_message.await_args.kwargs
        self.assertEqual(kwargs['reply_markup'].keyboard[0][0].web_app.url,mini_app_url('https://example.com','cards'))


class CardPrivacyTests(unittest.TestCase):
    def test_labels_stay_inside_their_boxes_with_fallback_fonts_and_large_values(self):
        from business_tools.card_text import CardText
        for value in ['01:00–02:00','999 999 999 999','ваши голосовые','ꪎꪝꪝᦔ','𓆩𓆪 🌸']:
            image=Image.new('RGB',(500,180),'black')
            rect=(32,48,448,108)
            CardText(image).box(value,rect,64,'white',True,min_size=24)
            bounds=image.getbbox()
            self.assertIsNotNone(bounds,value)
            self.assertGreaterEqual(bounds[0],rect[0]-1,value)
            self.assertGreaterEqual(bounds[1],rect[1]-1,value)
            self.assertLessEqual(bounds[2],rect[2]+1,value)
            self.assertLessEqual(bounds[3],rect[3]+1,value)

    def test_tai_viet_and_new_tai_lue_nickname_is_not_replaced_or_normalized(self):
        from business_tools.card_text import CardText,cmap
        writer=CardText(Image.new('RGB',(1080,1440),'white'))
        for bold in (False,True):
            clusters=list(writer.clusters('ꪎꪝꪝᦔ',bold))
            self.assertEqual(''.join(c for c,_ in clusters),'ꪎꪝꪝᦔ')
            for cluster,path in clusters:
                self.assertTrue({ord(c) for c in cluster} <= cmap(path))
            writer.text('ꪎꪝꪝᦔ',(60,100),64,'black',bold,width=900)

    def test_unicode_uses_actual_glyphs_and_emoji_clusters(self):
        from business_tools.card_text import CardText, EMOJI
        writer=CardText(Image.new('RGB',(1080,1440),'white'))
        value='Лиса 🌸 𝓕𝓪𝓵𝓴𝓸𝓻 𓆩𓆪 中文 👨‍👩‍👧‍👦 🇷🇺'
        clusters=list(writer.clusters(value))
        self.assertEqual(''.join(c for c,_ in clusters),value)
        self.assertTrue(any(c=='👨‍👩‍👧‍👦' and path==EMOJI for c,path in clusters))
        writer.text(value,(30,30),40,'black',width=1000)

    def test_card_only_wordmark_is_earless_and_wide(self):
        root=Path(__file__).resolve().parents[1]/'assets'/'branding'
        for theme in ('dark','light'):
            with Image.open(root/f'nyan-message-wordmark-card-{theme}.png') as image:
                alpha=image.getchannel('A')
                self.assertGreater(image.width,image.height*1.8,theme)
                # No detached ear-base islands above the letterforms: the first
                # occupied rows must be continuous, not two separate alpha bands.
                occupied=[alpha.crop((0,y,image.width,y+1)).getbbox() is not None for y in range(120)]
                first=occupied.index(True)
                self.assertLessEqual(first,3,theme)
                top=alpha.crop((0,first,image.width,first+1)).getbbox()
                self.assertGreater(top[2]-top[0],image.width*.5,theme)
                self.assertTrue(all(occupied[first:120]),theme)

    def test_footer_wordmark_is_centred_in_every_template_and_theme(self):
        contacts=[dict(chat_id=200+i,avatar_account_id=100,display_name=f'Собеседник {i+1}',username=f'peer{i}',
            total_messages=12000-i*900,peer_messages=7000-i*500,voice=80-i*4,voice_seconds=3600-i*210,
            deleted=40-i*2,own_deleted=20-i,rankings={'total_messages':{'position':i+1,'state':'same','change':0}})
            for i in range(10)]
        data=dict(contacts=contacts,period_label='30 дней',metric='messages',metric_title='Сообщения',scope_label='Все аккаунты',
            summary=dict(messages=48210,own=26102,peer=22108),hours=[1]*24,mine=dict(voice_seconds=5400,voice_missing=0),
            coverage=dict(detailed=48210,undetailed=0,partial_period=False,recovering=False))
        for template in ('top','summary'):
            for style in ('dark','light'):
                config=options(dict(template=template,style=style,palette='lavender'))
                png=render_card(data,config,{})
                with Image.open(BytesIO(png)) as image:
                    footer=image.crop((0,1330,1080,1440)).convert('RGB')
                    background=Image.new('RGB',footer.size,CARD_COLORS['lavender'][style]['surface'])
                    box=ImageChops.difference(footer,background).getbbox()
                    self.assertIsNotNone(box,(template,style))
                    left,top,right,bottom=box
                    self.assertGreaterEqual(top,0,(template,style,box))
                    self.assertLessEqual(bottom,90,(template,style,box))
                    self.assertLessEqual(right-left,200,(template,style,box))
                    self.assertLessEqual(bottom-top,80,(template,style,box))
                    self.assertLessEqual(abs((left+right)/2-540),4,(template,style,box))

    def test_hidden_names_and_photos_cannot_change_exported_pixels(self):
        data=dict(contacts=[dict(chat_id=200,avatar_account_id=100,display_name='Secret Alice',username='private',total_messages=123)],
                  period_label='30 дней',metric='messages',metric_title='По числу сообщений',scope_label='Все аккаунты',
                  summary=dict(messages=123,own=60),hours=[1]*24,mine=dict(voice_seconds=12,voice_missing=0),
                  coverage=dict(detailed=24,undetailed=0,partial_period=False,recovering=False))
        photo=BytesIO();Image.new('RGB',(50,50),'red').save(photo,format='PNG')
        for template in ['top','summary']:
            config=options(dict(template=template,hide_names=True))
            first=render_card(data,config,{(100,200):photo.getvalue()})
            data['contacts'][0]['display_name']='Another private name'
            second=render_card(data,config,{})
            self.assertEqual(first,second)
            self.assertNotIn(b'Secret',first)
