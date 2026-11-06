"""Exercise the installed Telegram SDK against a local synthetic Bot API."""
import json
import sqlite3
import time
import unittest
from urllib.parse import parse_qsl
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestServer
from telebot import asyncio_helper, types
from telebot.async_telebot import AsyncTeleBot
from billing import Billing
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from stars_payments import StarsPayments


class StarsWireTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_sends_native_period_and_cancellation_to_bot_api(self):
        requests = []
        async def endpoint(request):
            method = request.match_info['method']
            params = dict(parse_qsl(await request.text(),keep_blank_values=True))
            requests.append((method, params))
            result = ('https://t.me/$synthetic_invoice' if method == 'createInvoiceLink' else
                      True if method == 'editUserStarSubscription' else
                      dict(message_id=1,date=int(time.time()),chat=dict(id=100,type='private'),text='synthetic'))
            return web.json_response(dict(ok=True,result=result))
        app = web.Application()
        app.router.add_route('*','/bot{token}/{method}',endpoint)
        server = TestServer(app)
        await server.start_server()
        bot = AsyncTeleBot('123456789:synthetic_token_for_local_test')
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        try:
            with patch.object(asyncio_helper,'API_URL',str(server.make_url('/'))+'bot{0}/{1}'):
                stars = StarsPayments(bot,Billing(Memberships(db),{100:100}),199)
                order = await stars.create(100,TERMS_VERSION)
                self.assertEqual(requests[0][0],'createInvoiceLink')
                params = requests[0][1]
                self.assertEqual(params['currency'],'XTR')
                self.assertEqual(params['subscription_period'],str(PERIOD_SECONDS))
                self.assertEqual(json.loads(params['prices']),[{'label':'Nyan Pro · 30 дней','amount':199}])
                self.assertEqual(params['payload'],order['id'])
                self.assertEqual(params['provider_token'],'')
                paid = types.Message.de_json(dict(message_id=2,date=int(time.time()),chat=dict(id=100,type='private'),
                    **{'from':dict(id=100,is_bot=False,first_name='Synthetic')},successful_payment=dict(currency='XTR',
                    total_amount=199,invoice_payload=order['id'],telegram_payment_charge_id='synthetic-charge',
                    provider_payment_charge_id='',is_recurring=True,is_first_recurring=True,
                    subscription_expiration_date=int(time.time())+PERIOD_SECONDS)))
                await stars.successful(paid)
                await stars.cancel(100,order['id'])
                self.assertEqual(requests[-1][0],'editUserStarSubscription')
                self.assertEqual(requests[-1][1]['telegram_payment_charge_id'],'synthetic-charge')
                self.assertEqual(requests[-1][1]['is_canceled'].lower(),'true')
                self.assertTrue(stars.billing.memberships.pro(100))
        finally:
            await bot.close_session()
            db.close()
            await server.close()
