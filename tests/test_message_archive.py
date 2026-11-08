import json
import time
import tempfile
from pathlib import Path
import unittest
from aiohttp.test_utils import TestClient, TestServer
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from memberships import Memberships
from release_support import Harness
from test_webapp import signed, TOKEN


class MessageArchiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)

    async def conversation(self):
        await self.h.feed(self.h.message(text='старый секрет <script>'))
        await self.h.feed(self.h.message(2,'новая редакция',int(time.time())))
        await self.h.feed(self.h.delete(3))

    async def test_original_edit_and_delete_remain_encrypted_and_searchable(self):
        await self.conversation()
        self.assertIsNone(self.h.db.execute('SELECT * FROM messages').fetchone())
        store=self.h.repo.archive
        page=store.query(1)
        self.assertEqual(len(page['items']),1)
        entry=page['items'][0]
        self.assertTrue(entry['deleted_at'])
        self.assertEqual(entry['record']['text'],'новая редакция')
        self.assertEqual(entry['revisions'],2)
        self.assertEqual([v['kind'] for v in store.history(1,entry['id'])['items']],['delete','edit'])
        self.assertEqual(store.query(1,query='СТАРЫЙ СЕКРЕТ')['items'][0]['record']['text'],'старый секрет <script>')
        raw=b''.join(bytes(row[0]) for row in self.h.db.execute('SELECT data FROM archive_versions WHERE data IS NOT NULL'))
        self.assertNotIn('старый секрет'.encode(),raw);self.assertNotIn('новая редакция'.encode(),raw)
        with self.assertRaises(LookupError):store.history(3,entry['id'])
        with self.assertRaises(LookupError):store.query(3,account=100)
        self.assertEqual(store.query(3)['items'],[])
        self.assertEqual(len(store.query(1,events=True)['items']),2)

    async def test_archive_chat_list_groups_archived_events(self):
        await self.conversation()
        chats=self.h.repo.archive.chats(1)
        self.assertEqual(len(chats),1)
        self.assertEqual(chats[0]['chat_id'],200)
        self.assertEqual(chats[0]['deleted'],1)
        self.assertEqual(chats[0]['edited'],1)
        self.assertGreater(chats[0]['last_at'],0)

    async def test_prune_keeps_recent_versions_of_older_entries(self):
        store=self.h.repo.archive
        now=int(time.time())
        store.record(1,100,('c',200,1),'old','edit',{'type':'text','text':'старое'},now=now-40*86400)
        store.record(1,100,('c',200,1),'new','delete',{'type':'text','text':'новое'},now=now)
        self.h.db.commit()
        store.prune(now-20*86400)
        item=store.query(1)['items'][0]
        self.assertEqual(item['record']['text'],'новое')
        self.assertEqual([v['kind'] for v in store.history(1,item['id'])['items']],['delete'])

    async def test_duplicate_pause_erasure_and_retention_do_not_recreate_bodies(self):
        await self.conversation()
        count=self.h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0]
        await self.h.feed(self.h.delete(3))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],count)
        self.h.product.collection(1,False)
        await self.h.feed(self.h.message(4,'не сохранять',mid=2))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],count)
        self.h.product.erase(1,self.h.inbox)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM archive_messages').fetchone()[0],0)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],0)
        self.h.repo.archive.seed_existing()
        self.assertEqual(self.h.repo.archive.query(1)['items'],[])

    async def test_seed_existing_no_longer_copies_current_bodies(self):
        await self.h.feed(self.h.message())
        self.h.repo.archive.seed_existing();self.h.repo.archive.seed_existing()
        self.assertEqual(self.h.repo.archive.query(1)['items'],[])
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],0)

    async def test_search_continuation_can_cross_an_empty_matching_page(self):
        store=self.h.repo.archive
        for i in range(305):
            store.record(1,100,('c',200,i),'synthetic:'+str(i),'edit',{'text':'needle' if i==0 else 'other','type':'text'})
        self.h.db.commit()
        first=store.query(1,query='needle')
        self.assertEqual(first['items'],[]);self.assertTrue(first['has_more'])
        second=store.query(1,query='needle',cursor=first['cursor'])
        self.assertEqual(second['items'][0]['record']['text'],'needle')

    async def test_signed_api_requires_pro_and_keeps_other_owners_private(self):
        await self.conversation()
        members=Memberships(self.h.db)
        app=create_app(TOKEN,self.h.repo,BusinessToolsService(self.h.bot,self.h.repo,None,{}),self.h.routes,
                       product=self.h.product,memberships=members)
        async with TestClient(TestServer(app)) as client:
            async def get(path,actor=100):return await client.get(path,headers={'Authorization':'tma '+signed(actor)})
            self.assertEqual((await client.get('/api/archive')).status,401)
            self.assertEqual((await get('/api/archive')).status,403)
            members.complimentary(1,True)
            response=await get('/api/archive');self.assertEqual(response.status,200)
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            chats=(await response.json())['chats'];self.assertEqual(chats[0]['chat_id'],200)
            chat_page=await (await get('/api/archive?chat=200')).json()
            item=chat_page['items'][0]
            self.assertEqual((await get('/api/archive/'+str(item['id'])+'/history',300)).status,403)
            members.complimentary(3,True)
            self.assertEqual((await get('/api/archive/'+str(item['id'])+'/history',300)).status,404)
            self.assertEqual((await get('/api/archive?account=300')).status,400)
            history=await (await get('/api/archive/'+str(item['id'])+'/history')).json()
            self.assertEqual(len(history['items']),2)
            self.h.product.erase(1,self.h.inbox)
            self.assertEqual((await (await get('/api/archive')).json())['chats'],[])

    async def test_disk_backed_worker_uses_owner_scoped_decryption(self):
        with tempfile.TemporaryDirectory() as folder:
            h=Harness(str(Path(folder)/'synthetic.sqlite3'))
            try:
                await h.feed(h.message(text='disk-secret-archive'))
                await h.feed(h.delete(2))
                members=Memberships(h.db,[1])
                app=create_app(TOKEN,h.repo,BusinessToolsService(h.bot,h.repo,None,{}),h.routes,
                               product=h.product,memberships=members)
                async with TestClient(TestServer(app)) as client:
                    response=await client.get('/api/archive?chat=200',headers={'Authorization':'tma '+signed(100)})
                    self.assertEqual(response.status,200)
                    self.assertEqual((await response.json())['items'][0]['record']['text'],'disk-secret-archive')
                h.cipher.validate_database_key(h.db)
            finally:h.close()
