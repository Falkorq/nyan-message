import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from aiohttp.test_utils import TestClient, TestServer
from memberships import Memberships
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from release_support import Harness
from test_webapp import signed, TOKEN


class ProOnboardingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.members=Memberships(self.h.db);self.members.complimentary(1,True)
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,
            BusinessToolsService(self.h.bot,self.h.repo,None,{}),self.h.routes,product=self.h.product,memberships=self.members)))
        await self.client.start_server();self.addAsyncCleanup(self.client.close)
        self.headers={'Authorization':'tma '+signed(100)}

    async def test_guidance_is_owner_scoped_and_survives_reload(self):
        data=await (await self.client.get('/api/overview',headers=self.headers)).json()
        self.assertTrue(data['pro_onboarding_needed'])
        response=await self.client.post('/api/pro-onboarding',headers=self.headers)
        self.assertEqual(response.status,200)
        self.assertTrue((await response.json())['show'])
        response=await self.client.post('/api/pro-onboarding',headers=self.headers)
        self.assertEqual(response.status,200)
        self.assertFalse((await response.json())['show'])
        data=await (await self.client.get('/api/overview',headers=self.headers)).json()
        self.assertFalse(data['pro_onboarding_needed'])
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM pro_onboarding_state').fetchone()[0],1)
        self.h.product.erase(1,self.h.inbox)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM pro_onboarding_state').fetchone()[0],0)

    async def test_free_and_unsigned_users_cannot_consume_guidance(self):
        response=await self.client.post('/api/pro-onboarding',headers={'Authorization':'tma '+signed(300)})
        self.assertEqual(response.status,403)
        response=await self.client.post('/api/pro-onboarding')
        self.assertEqual(response.status,401)

    async def test_simultaneous_tabs_have_one_guidance_winner(self):
        import asyncio
        responses=await asyncio.gather(*(self.client.post('/api/pro-onboarding',headers=self.headers) for _ in range(3)))
        results=await asyncio.gather(*(response.json() for response in responses))
        self.assertEqual(sum(result['show'] for result in results),1)

    async def test_activation_has_one_cta_and_no_internal_order(self):
        from billing import Billing
        from billing_ui import BillingUI
        from product_copy import PRO_ACTIVATED
        ui=BillingUI(self.h.bot,Billing(self.members,self.h.routes))
        await ui.activated(100)
        call=self.h.bot.send_message.await_args
        self.assertNotIn('Заказ:',call.args[1]);self.assertIn('Pro включён',call.args[1])
        self.assertEqual(len(call.kwargs['reply_markup'].keyboard),2)
        self.assertEqual(call.kwargs['reply_markup'].keyboard[0][0].text,'Открыть статистику')
        self.assertEqual(call.kwargs['reply_markup'].keyboard[-1][0].callback_data,'ny:menu')

    async def test_locked_statistics_edits_message_and_does_not_promise_used_trial(self):
        from business_tools.ui import BusinessToolsUI
        self.members.complimentary(1,False);self.members.grant_channel_bonus(1,'@nyanPJ')
        # Used bonus, already expired.
        self.h.db.execute('UPDATE membership_bonuses SET pro_until=1 WHERE owner_id=1')
        ui=BusinessToolsUI(self.h.bot,BusinessToolsService(self.h.bot,self.h.repo,None,{}),self.h.repo,self.h.routes,Path('banner.jpg'))
        ui.memberships=self.members;ui.edit=AsyncMock();self.h.bot.answer_callback_query=AsyncMock()
        call=SimpleNamespace(id='locked',from_user=SimpleNamespace(id=100),message=SimpleNamespace(message_id=77,chat=SimpleNamespace(id=100)))
        self.assertFalse(await ui.authorized_callback(call))
        ui.edit.assert_awaited_once();self.h.bot.send_message.assert_not_awaited()
        self.assertNotIn('Пробника',ui.edit.await_args.args[2])
