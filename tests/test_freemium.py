import time
import unittest
from aiohttp.test_utils import TestClient, TestServer
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from memberships import Memberships
from release_support import Harness
from test_webapp import signed, TOKEN


class FreemiumApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.members = Memberships(self.h.db)
        self.h.product.memberships = self.members
        self.client = TestClient(TestServer(create_app(TOKEN, self.h.repo,
            BusinessToolsService(self.h.bot, self.h.repo, None, {}), self.h.routes,
            product=self.h.product, memberships=self.members)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.h.close()

    async def get(self, path):
        return await self.client.get(path, headers={'Authorization': 'tma '+signed(100)})

    async def test_free_returns_only_seven_day_counts_even_when_request_asks_for_all(self):
        await self.h.feed(self.h.message())
        response = await self.get('/api/overview?period=all&ranking=1')
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertEqual(data['period'], '7')
        self.assertEqual(data['membership']['plan'], 'free')
        self.assertEqual(data['messages'], 1)
        self.assertNotIn('chats', data)
        self.assertNotIn('words', data)
        self.assertNotIn('top_chats', data)
        self.assertNotIn('days', data)
        self.assertEqual((await self.get('/api/overview?account=300')).status, 400)

    async def test_direct_premium_routes_forbidden_and_notifications_still_available(self):
        for path in ['/api/chats/200?account=100', '/api/import/current', '/api/cards/preview', '/api/avatars/200?account=100']:
            response = await self.get(path)
            self.assertEqual(response.status, 403, path)
            self.assertEqual((await response.json())['code'], 'pro_required')
        response = await self.client.post('/api/import/preview', data=b'not-json',
            headers={'Authorization': 'tma '+signed(100)})
        self.assertEqual(response.status, 403)
        self.assertEqual((await self.get('/api/preferences')).status, 200)
        response=await self.client.post('/api/avatars/refresh',headers={'Authorization':'tma '+signed(100)})
        self.assertEqual(response.status,403)
        self.assertEqual((await response.json())['code'],'pro_required')

    async def test_expired_subscription_cannot_reuse_premium_cache(self):
        self.members.complimentary(1, True)
        await self.h.feed(self.h.message())
        pro = await (await self.get('/api/overview?period=all')).json()
        self.assertIn('chats', pro)
        self.members.complimentary(1, False)
        free = await (await self.get('/api/overview?period=all')).json()
        self.assertNotIn('chats', free)
        self.assertEqual(free['membership']['plan'], 'free')
        # Subscription expiry does not remove routing or pause collection.
        await self.h.feed(self.h.message(uid=2, mid=2))
        self.assertEqual(self.h.routes[100], 1)
        self.assertTrue(self.h.product.allows(100))
        free = await (await self.get('/api/overview')).json()
        self.assertEqual(free['messages'], 2)

    async def test_test_controls_change_real_api_entitlements_without_erasing_history(self):
        from test_subscription_ui import TestSubscriptionUI, DEFAULT_TEST_ACCOUNT
        from billing import Billing
        actor = 101
        self.h.routes[actor] = actor
        self.h.product.ensure(actor, actor)
        self.h.db.commit()
        controls = TestSubscriptionUI(self.h.bot, Billing(self.members, self.h.routes), {100}, test_account=actor)
        async def overview():
            response = await self.client.get('/api/overview?period=all',
                headers={'Authorization': 'tma '+signed(actor)})
            self.assertEqual(response.status, 200)
            return await response.json()
        self.assertNotIn('chats', await overview())
        controls.change(actor, 'pro', 300)
        self.assertIn('chats', await overview())
        controls.change(actor, 'expire')
        self.assertNotIn('chats', await overview())
        self.assertEqual(self.h.routes[actor], actor)
        self.assertTrue(self.h.product.allows(actor))
