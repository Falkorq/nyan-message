"""Synthetic document-cache and versioned-entry regressions."""
import re
import unittest
from types import SimpleNamespace
from urllib.parse import parse_qs,urlsplit
from aiohttp.test_utils import TestClient,TestServer
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from mini_app_links import app_version,mini_app_url
from release_support import Harness


class EntryLinksTests(unittest.TestCase):
    def test_version_goes_before_fragment_and_keeps_public_query(self):
        link=mini_app_url('https://example.test/?mode=compact&app_version=old#settings','cards/all',revision='new')
        parsed=urlsplit(link)
        self.assertEqual(parsed.path,'/')
        self.assertEqual(parsed.fragment,'cards/all')
        self.assertEqual(parse_qs(parsed.query),{'mode':['compact'],'app_version':['new']})
        self.assertEqual(mini_app_url(link,revision='new'),link)

    def test_admin_path_and_current_build(self):
        link=urlsplit(mini_app_url('https://example.test/admin'))
        self.assertEqual(link.path,'/admin')
        self.assertEqual(parse_qs(link.query)['app_version'],[app_version()])
        self.assertEqual(app_version(),'20261108-rowheight1')


class DocumentCacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        admin=SimpleNamespace(growth=SimpleNamespace(authorized=lambda actor:False),close=lambda:None)
        self.client=TestClient(TestServer(create_app('test-token',self.h.repo,BusinessToolsService(None,self.h.repo,None,{}),self.h.routes,growth_admin=admin)))
        await self.client.start_server();self.addAsyncCleanup(self.client.close)

    async def test_documents_ignore_stale_conditionals_and_are_not_stored(self):
        for path in ('/','/index.html?app_version=old','/admin','/admin.html'):
            response=await self.client.get(path,headers={'If-None-Match':'"old-build"','If-Modified-Since':'Wed, 01 Jan 2031 00:00:00 GMT'})
            self.assertEqual(response.status,200,path)
            self.assertEqual(response.headers['Cache-Control'],'no-store, max-age=0, must-revalidate')
            self.assertNotIn('ETag',response.headers)
            self.assertIn('<!doctype html>',(await response.text()).lower())

    async def test_manual_reload_gives_primary_assets_fresh_keys_and_keeps_bootstrap(self):
        normal=await (await self.client.get('/')).text()
        fresh=await (await self.client.get('/?_reload=synthetic123')).text()
        bootstrap=lambda html:re.search(r'<script id="appearance-bootstrap">(.*?)</script>',html,re.S)[1]
        self.assertEqual(bootstrap(normal),bootstrap(fresh))
        resources=re.findall(r'(?:src|href)="(/[^\"]+\?v=[^\"]+)"',fresh)
        self.assertTrue(resources)
        self.assertTrue(all('&reload=synthetic123' in url for url in resources))
        self.assertIn('name="nyan-build" content="20261108-rowheight1"',fresh)
        invalid=await (await self.client.get('/',params={'_reload':'<unsafe>"'})).text()
        self.assertNotIn('<unsafe>',invalid)
        self.assertEqual(bootstrap(invalid),bootstrap(normal))
