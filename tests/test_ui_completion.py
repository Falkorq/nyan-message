"""UI regression contracts on in-memory data and fake Telegram/providers only."""
import asyncio
import re
import time
import unittest
from pathlib import Path
from html import unescape
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from billing import Billing
from billing_ui import BillingUI
from business_tools.avatars import AvatarCache
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from memberships import Memberships, TERMS_VERSION
from payment_providers import CryptoPay, Invoice, PaymentError
from profile_monitor.style import split_html
from profile_monitor.ui import ProfileUI
from release_support import Harness
from test_webapp import signed, TOKEN
from ui_text import telegram_length


def visible(value):
    return unescape(re.sub(r'<[^>]+>', '', value))


class AvatarRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness();await self.h.feed(self.h.message())
        self.now=1000
        self.cache=AvatarCache(None,self.h.db,job_interval=0,clock=lambda:self.now)
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,
            BusinessToolsService(None,self.h.repo,None,{}),self.h.routes,avatars=self.cache,product=self.h.product)))
        await self.client.start_server()
        self.headers={'Authorization':'tma '+signed(100)}

    async def asyncTearDown(self):
        await self.client.close();self.h.close()

    async def test_refresh_expires_negative_and_positive_but_not_other_owners(self):
        self.cache._save((100,200),None,21600)
        self.cache._save((300,400),b'\xff\xd8\xffother',86400)
        self.cache.bot_until=5000;self.cache.mt_until=6000
        response=await self.client.post('/api/avatars/refresh',headers=self.headers)
        self.assertEqual(response.status,200)
        self.assertEqual(self.h.db.execute('SELECT expires_at FROM business_avatar_cache WHERE account_id=100').fetchone()[0],0)
        self.assertGreater(self.h.db.execute('SELECT expires_at FROM business_avatar_cache WHERE account_id=300').fetchone()[0],self.now)
        self.assertEqual((self.cache.bot_until,self.cache.mt_until),(5000,6000))
        again=await self.client.post('/api/avatars/refresh',headers=self.headers)
        self.assertEqual(again.status,429);self.assertEqual(again.headers['Retry-After'],'60')
        self.now+=61
        self.cache._save((100,200),b'\xff\xd8\xffgood',86400)
        self.assertEqual((await self.client.post('/api/avatars/refresh?account=100',headers=self.headers)).status,200)
        self.assertEqual(self.cache.request(1,100,200,None)[1],b'\xff\xd8\xffgood')
        self.assertIn((100,200),self.cache.pending)

    async def test_auth_account_free_and_paused_access_are_preserved(self):
        self.assertEqual((await self.client.post('/api/avatars/refresh')).status,401)
        self.assertEqual((await self.client.post('/api/avatars/refresh?account=300',headers=self.headers)).status,400)
        self.h.db.execute('UPDATE account_state SET collecting=0 WHERE account_id=100');self.h.db.commit()
        self.cache._save((100,200),b'\xff\xd8\xffgood',86400)
        response=await self.client.get('/api/avatars/200?account=100',headers=self.headers)
        self.assertEqual(response.status,204);self.assertEqual(response.headers['X-Avatar-State'],'forbidden')
        self.assertEqual(response.headers['Cache-Control'],'no-store')

    async def test_served_resources_match_current_files_and_share_version(self):
        for doc_path in ('/app', '/'):
            response=await self.client.get(doc_path)
            self.assertEqual(response.headers['Cache-Control'],'no-store, max-age=0, must-revalidate')
            html=await response.text()
            resources=re.findall(r'(?:src|href)="(/[^"?]+\.(?:js|css)\?v=[^"]+)"',html)
            self.assertTrue(resources, doc_path)
            self.assertEqual(resources,re.findall(r'(?:src|href)="(/[^"?]+\.(?:js|css)(?:\?[^\"]*)?)"',html))
            expected_version = '20261217-v7' if doc_path == '/' else '20261218-v12'
            self.assertEqual({url.split('?v=')[1] for url in resources}, {expected_version})
            if doc_path=='/app':
                self.assertIn('/material.js?v=20261218-v12',resources)
            assets=Path(__file__).resolve().parents[1]/'business_tools'/'web'
            check=list(resources)+['/'+name+'?v=20261218-v12' for name in ('nyan-message-logo.svg','nyan-message-logo-light.svg','nyan-icon.webp')]
            for url in check:
                served=await self.client.get(url)
                self.assertEqual(served.status,200,url)
                self.assertEqual(served.headers['Cache-Control'],'public, max-age=31536000, immutable')
                self.assertEqual(await served.read(),(assets/url.split('?')[0].lstrip('/')).read_bytes(),url)

    async def test_erasure_removes_only_owners_refresh_limit(self):
        self.cache.refresh(1);self.cache.refresh(3)
        self.h.product.erase(1,self.h.inbox)
        self.assertEqual([r[0] for r in self.h.db.execute('SELECT owner_id FROM avatar_refresh_limits')],[3])

    async def test_missing_forbidden_retry_and_worker_recovery(self):
        bot=SimpleNamespace(get_user_profile_photos=AsyncMock(return_value=SimpleNamespace(photos=[])))
        self.cache.bot=bot
        for result,error in [('none',None),('forbidden',SimpleNamespace(error_code=403))]:
            if error:
                exc=Exception('synthetic');exc.error_code=403;bot.get_user_profile_photos.side_effect=exc
            else:bot.get_user_profile_photos.side_effect=None
            self.cache._save((100,200),None,0)
            self.cache.request(1,100,200,None);await asyncio.wait_for(self.cache.queue.join(),1)
            response=await self.client.get('/api/avatars/200?account=100',headers=self.headers)
            self.assertEqual(response.headers['X-Avatar-State'],result)
        self.cache._save((100,200),b'\xff\xd8\xfflast',0)
        bot.get_user_profile_photos.side_effect=TimeoutError()
        self.cache.request(1,100,200,None);await asyncio.wait_for(self.cache.queue.join(),1)
        response=await self.client.get('/api/avatars/200?account=100',headers=self.headers)
        self.assertEqual(await response.read(),b'\xff\xd8\xfflast')
        self.assertEqual(response.headers['X-Avatar-State'],'retry')
        # Unexpected worker errors still release the job and record a retry.
        with patch.object(self.cache,'_load',AsyncMock(side_effect=RuntimeError('synthetic'))):
            self.cache.request(1,100,201,None);await asyncio.wait_for(self.cache.queue.join(),1)
        self.assertNotIn((100,201),self.cache.pending)
        self.assertEqual(self.cache.request(1,100,201,None)[0],'retry')


class InvoiceScreenTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.provider=CryptoPay('synthetic')
        self.provider.create=AsyncMock(side_effect=lambda o,_:Invoice('42',o['id'],o['amount'],o['currency'],'active','https://t.me/CryptoBot?start=synthetic'))
        self.billing=Billing(Memberships(self.h.db),self.h.routes,{'cryptobot':self.provider},amount='237')
        self.ui=BillingUI(self.h.bot,self.billing);self.ui.send=AsyncMock()
        callbacks=[]
        self.h.bot.callback_query_handler=lambda **_:lambda f:callbacks.append(f) or f
        self.h.bot.message_handler=lambda **_:lambda f:f
        self.h.bot.answer_callback_query=AsyncMock();self.ui.register();self.callback=callbacks[0]
        self.order=await self.billing.create(1,'cryptobot',TERMS_VERSION)

    async def check(self):
        call=SimpleNamespace(id='test',from_user=SimpleNamespace(id=100),data='bill:check:'+self.order['id'],
            message=SimpleNamespace(chat=SimpleNamespace(id=100,type='private')))
        await self.callback(call)
        return self.ui.send.call_args.args[1:]

    async def test_unpaid_check_and_error_keep_same_invoice_and_no_duplicate(self):
        self.provider.get=AsyncMock(return_value=Invoice('42',self.order['id'],self.order['amount'],'RUB','active'))
        text,kb=await self.check()
        self.assertIn('237.00 RUB',text);self.assertNotIn(self.order['id'],text);self.assertIn('МСК',text)
        self.assertEqual(kb.keyboard[0][0].url,self.order['pay_url'])
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0],1)
        self.billing.db.execute('UPDATE purchase_orders SET checked_at=0');self.billing.db.commit()
        self.provider.get.side_effect=PaymentError('provider_unavailable')
        text,kb=await self.check()
        self.assertIn('Проверка не подтверждена',text);self.assertEqual(kb.keyboard[0][0].url,self.order['pay_url'])
        self.provider.create.assert_awaited_once()

    async def test_expired_cancelled_and_unavailable_payment_choices(self):
        for status in ('expired','cancelled'):
            self.h.db.execute('UPDATE purchase_orders SET status=?,checked_at=?',(status,int(time.time())));self.h.db.commit()
            text,kb=await self.check()
            self.assertFalse(any(b.url==self.order['pay_url'] for row in kb.keyboard for b in row))
            self.assertTrue(any('Создать новый' in b.text for row in kb.keyboard for b in row))
        with patch('billing_ui.public_url',return_value='https://example.test/terms'):
            await self.ui.payment_choices(100)
            text,kb=self.ui.send.call_args.args[1:]
            self.assertNotIn('скоро',text)
            self.assertFalse(any(b.callback_data=='bill:rubles' for row in kb.keyboard for b in row))
            self.billing.providers={};await self.ui.payment_choices(100)
            self.assertIn('нет доступных способов оплаты',self.ui.send.call_args.args[1])


class HistoryPaginationTests(unittest.TestCase):
    def test_balanced_html_utf16_and_no_lost_characters(self):
        original='<b>A &amp; B</b>\n<tg-emoji emoji-id="1">😀</tg-emoji><i>'+('😀 &lt;данные&gt; '*120)+'</i>'
        parts=split_html(original,67)
        self.assertEqual(''.join(map(visible,parts)),visible(original))
        self.assertTrue(all(telegram_length(part,'HTML')<=67 for part in parts))
        from xml.etree import ElementTree
        for part in parts:ElementTree.fromstring('<root>'+part+'</root>')
        emoji='<tg-emoji emoji-id="1">🏷️</tg-emoji>'
        boundary=split_html('x'*65+emoji+'z',67)
        self.assertEqual(boundary,['x'*65,emoji+'z'])

    def test_every_batch_and_every_field_survives_caption_pagination(self):
        groups=[]
        for batch in range(9):
            groups.append([dict(batch_id=str(batch),created_at=1+batch,field=field,
                old_value=f'OLD_{batch}_{field} '+('😀<&>'*100),new_value=f'NEW_{batch}_{field} '+('я'*140))
                for field in ('bio','first_name','last_name')])
        ui=ProfileUI.__new__(ProfileUI)
        ui.repo=SimpleNamespace(history_page=lambda owner,user_id,page,batches:groups[page] if page<len(groups) else [])
        texts=[];page=0
        while True:
            text,more=ui.history_caption_page(1,None,page,850)
            self.assertLessEqual(telegram_length(text,'HTML'),850);texts.append(text)
            if not more:break
            page+=1;self.assertLess(page,100)
        joined=''.join(map(visible,texts))
        # Inter-batch separators can cross a page; event contents are intact.
        for group in groups:
            for row in group:
                self.assertIn(row['old_value'],joined);self.assertIn(row['new_value'],joined)
                self.assertEqual(joined.count('NEW_'+row['batch_id']+'_'+row['field']),1)


if __name__=='__main__':unittest.main()
