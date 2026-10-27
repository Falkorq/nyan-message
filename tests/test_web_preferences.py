import unittest
import asyncio
from aiohttp.test_utils import TestClient,TestServer
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from release_support import Harness
from test_webapp import TOKEN,signed


class WebPreferencesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness()
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,BusinessToolsService(None,self.h.repo,None,{}),self.h.routes,product=self.h.product)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close();self.h.close()

    async def test_changes_are_shared_with_bot_and_scoped_to_owner(self):
        headers={'Authorization':'tma '+signed()}
        response=await self.client.patch('/api/preferences',json={'paused':True,'deletions':False},headers=headers)
        self.assertEqual(response.status,200)
        self.assertFalse(self.h.product.notifications(1,'delete'))
        own=await (await self.client.get('/api/preferences',headers=headers)).json()
        other=await (await self.client.get('/api/preferences',headers={'Authorization':'tma '+signed(300)})).json()
        self.assertTrue(own['paused']);self.assertFalse(other['paused'])
        self.assertFalse(own['deletions']);self.assertTrue(other['deletions'])
        self.assertEqual((await self.client.patch('/api/preferences',json={'owner_id':3},headers=headers)).status,400)
        self.assertEqual((await self.client.patch('/api/preferences',json={'paused':'yes'},headers=headers)).status,400)
        self.assertEqual((await self.client.get('/api/preferences')).status,401)

    async def test_pausing_discards_only_this_owners_pending_notifications(self):
        self.h.db.execute("INSERT INTO outbox(recipient_id,data,created_at) VALUES(1,'{}',1)")
        self.h.db.execute("INSERT INTO outbox(recipient_id,data,created_at) VALUES(3,'{}',1)")
        self.h.db.commit()
        response=await self.client.patch('/api/preferences',json={'paused':True},headers={'Authorization':'tma '+signed()})
        self.assertEqual(response.status,200)
        rows=self.h.db.execute('SELECT recipient_id FROM outbox').fetchall()
        self.assertEqual([r[0] for r in rows],[3])

    async def test_author_preferences_mirror_bot_settings_without_changing_other_owners(self):
        headers={'Authorization':'tma '+signed()}
        data=await (await self.client.get('/api/preferences',headers=headers)).json()
        self.assertFalse(data['own']);self.assertTrue(data['peers'])
        response=await self.client.patch('/api/preferences',json={'own':True,'peers':False},headers=headers)
        self.assertEqual(response.status,200)
        self.assertEqual(self.h.db.execute('SELECT only_others FROM settings WHERE recipient_id=1').fetchone()[0],0)
        self.assertFalse((await response.json())['peers'])
        self.h.db.execute('UPDATE settings SET only_others=1 WHERE recipient_id=1');self.h.db.commit()
        self.assertFalse((await (await self.client.get('/api/preferences',headers=headers)).json())['own'])
        other=await (await self.client.get('/api/preferences',headers={'Authorization':'tma '+signed(300)})).json()
        self.assertFalse(other['own']);self.assertTrue(other['peers'])

    async def test_slow_patch_body_cannot_restore_another_clients_old_settings(self):
        started=asyncio.Event();release=asyncio.Event()
        async def body():
            yield b'{"edits":'
            started.set();await release.wait()
            yield b'false}'
        headers={'Authorization':'tma '+signed()}
        pending=asyncio.create_task(self.client.patch('/api/preferences',data=body(),headers=headers))
        try:
            await asyncio.wait_for(started.wait(),1);await asyncio.sleep(.05)
            response=await self.client.patch('/api/preferences',json={'paused':True,'deletions':False},headers=headers)
            self.assertEqual(response.status,200)
        finally:release.set()
        response=await pending;self.assertEqual(response.status,200)
        final=await (await self.client.get('/api/preferences',headers=headers)).json()
        self.assertTrue(final['paused']);self.assertFalse(final['edits']);self.assertFalse(final['deletions'])
