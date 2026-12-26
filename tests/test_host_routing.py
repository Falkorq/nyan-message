import hashlib
import hmac
import json
import re
import sqlite3
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer
from business_tools.repository import BusinessToolsRepository
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app

TOKEN = 'test-token'


def signed(actor=100, stamp=None):
    fields = {'auth_date': str(int(time.time()) if stamp is None else stamp),
              'user': json.dumps({'id': actor}), 'query_id': 'test'}
    secret = hmac.new(b'WebAppData', TOKEN.encode(), hashlib.sha256).digest()
    fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class HostRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.routes = {100: 1}
        self.repo = BusinessToolsRepository(self.db, self.routes)
        self.repo.migrate()
        self.repo.record_message('100', 100, 1, 1,
            dict(chat_id=200, chat_name='Chat', chat_username='', sender_id=200,
                 type='text', text='hello', sent_at=int(time.time()), metadata={}))
        service = BusinessToolsService(None, self.repo, None, {100: 'Home'})
        billing = SimpleNamespace(db=self.db, providers={}, amount=149, memberships=None)
        self.app = create_app(TOKEN, self.repo, service, self.routes, billing=billing)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.db.close()

    async def get(self, path, host=None, **kwargs):
        headers = kwargs.pop('headers', {})
        if host:
            headers['Host'] = host
        kwargs.setdefault('allow_redirects', False)
        response = await self.client.get(path, headers=headers, **kwargs)
        await response.read()
        return response

    async def test_host_normalization_with_port(self):
        response = await self.get('/', host='WEB.NYAAA.MOE:443')
        self.assertEqual(response.status, 200)
        self.assertIn('data-web-next', await response.text())

    async def test_landing_host_serves_landing_and_redirects_app_paths(self):
        landing = await self.get('/', host='nyaaa.moe')
        self.assertEqual(landing.status, 200)
        self.assertIn('landing.css', await landing.text())
        app = await self.get('/app', host='nyaaa.moe')
        self.assertEqual((app.status, app.headers.get('Location')), (302, 'https://web.nyaaa.moe/chats'))
        login = await self.get('/login?next=/pay', host='nyaaa.moe')
        self.assertEqual((login.status, login.headers.get('Location')), (302, 'https://web.nyaaa.moe/login?next=/pay'))
        pay = await self.get('/pay?provider=x', host='nyaaa.moe')
        self.assertEqual((pay.status, pay.headers.get('Location')), (302, 'https://web.nyaaa.moe/pay?provider=x'))

    async def test_www_redirects_to_apex(self):
        response = await self.get('/pay?x=1', host='www.nyaaa.moe')
        self.assertEqual((response.status, response.headers.get('Location')), (301, 'https://nyaaa.moe/pay?x=1'))

    async def test_web_host_serves_spa_and_pay(self):
        spa = await self.get('/chats/42?period=7', host='web.nyaaa.moe')
        self.assertEqual(spa.status, 200)
        self.assertIn('data-web-next', await spa.text())
        self.assertEqual(spa.headers.get('Cache-Control'), 'no-store, max-age=0, must-revalidate')
        login = await self.get('/login', host='web.nyaaa.moe')
        self.assertEqual(login.status, 200)
        self.assertIn('data-web-next', await login.text())
        pay = await self.get('/pay', host='web.nyaaa.moe')
        self.assertEqual(pay.status, 200)
        self.assertIn('data-site-page="pay"', await pay.text())
        ret = await self.get('/payments/return', host='web.nyaaa.moe')
        self.assertEqual(ret.status, 200)
        self.assertIn('Оплата обрабатывается', await ret.text())
        app = await self.get('/app', host='web.nyaaa.moe')
        self.assertEqual((app.status, app.headers.get('Location')), (302, '/chats'))

    async def test_web_host_csp(self):
        response = await self.get('/chats', host='web.nyaaa.moe')
        csp = response.headers.get('Content-Security-Policy', '')
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertNotIn('web.telegram.org', csp)
        self.assertIn("script-src 'self' https://telegram.org", csp)

    async def test_stats_host_unchanged(self):
        app = await self.get('/app', host='stats.nyaaa.moe')
        self.assertEqual(app.status, 200)
        self.assertIn('nyan-build', await app.text())
        landing = await self.get('/', host='stats.nyaaa.moe')
        self.assertEqual(landing.status, 200)
        body = await landing.text()
        self.assertIn('landing.css', body)
        self.assertNotIn('data-web-next', body)
        login = await self.get('/login', host='stats.nyaaa.moe')
        self.assertIn('data-site-page="login"', await login.text())
        pay = await self.get('/pay', host='stats.nyaaa.moe')
        self.assertIn('data-site-page="pay"', await pay.text())

    async def test_unknown_host_falls_back_to_legacy(self):
        response = await self.get('/app', host='old.example')
        self.assertEqual(response.status, 200)
        self.assertIn('nyan-build', await response.text())
        home = await self.get('/', host='old.example')
        self.assertEqual(home.status, 200)
        self.assertNotIn('data-web-next', await home.text())

    async def test_web_assets_served_and_legacy_fonts_available(self):
        missing = await self.get('/assets/nope.js', host='web.nyaaa.moe')
        self.assertEqual(missing.status, 404)
        font = await self.get('/inter-400.woff2', host='web.nyaaa.moe')
        self.assertEqual(font.status, 200)

    async def test_web_spa_does_not_shadow_api(self):
        response = await self.get('/api/overview', host='web.nyaaa.moe')
        self.assertEqual(response.status, 401)
        self.assertIn('application/json', response.headers.get('Content-Type', ''))

    async def test_built_web_next_bundle_and_serving(self):
        root = Path(__file__).resolve().parent.parent
        built = (root / 'business_tools' / 'web_next' / 'index.html').read_text(encoding='utf-8')
        scripts = re.findall(r'<script[^>]*\bsrc="(/assets/index-[^"]+\.js)"', built)
        styles = re.findall(r'<link[^>]*\bhref="(/assets/index-[^"]+\.css)"', built)
        self.assertEqual(len(scripts), 1, built)
        self.assertEqual(len(styles), 1, built)
        self.assertIn('data-web-next', built)
        self.assertNotRegex(built, r'<script(?![^>]*\bsrc=)[^>]*>\s*\S')
        self.assertNotIn('sourceMappingURL', built)
        self.assertNotIn(scripts[0] + '.map', built)

        home = await self.get('/', host='web.nyaaa.moe')
        body = await home.text()
        self.assertIn('id="root"', body)
        self.assertIn('/assets/index-', body)
        self.assertIn(scripts[0], body)
        self.assertIn(styles[0], body)

        for url, kind in ((scripts[0], 'javascript'), (styles[0], 'css')):
            response = await self.get(url, host='web.nyaaa.moe')
            self.assertEqual(response.status, 200, url)
            self.assertEqual(response.headers.get('Cache-Control'), 'public, max-age=31536000, immutable')
            self.assertIn(kind, response.headers.get('Content-Type', ''))
            self.assertGreater(len(await response.read()), 100)

        deep = await self.get('/chats/42/deep', host='web.nyaaa.moe')
        self.assertEqual(deep.status, 200)
        self.assertIn('id="root"', await deep.text())
        self.assertIn('/assets/index-', await deep.text())

        font = await self.get('/inter-400.woff2', host='web.nyaaa.moe')
        self.assertEqual(font.status, 200)
        self.assertGreater(len(await font.read()), 1000)

        for probe in ('/assets/../webapp.py', '/assets/%2e%2e/webapp.py', '/assets/..%2fwebapp.py', '/assets/nope.js'):
            response = await self.get(probe, host='web.nyaaa.moe')
            self.assertEqual(response.status, 404, probe)
            self.assertNotIn(b'create_app', await response.read())

        for asset in (scripts[0], styles[0]):
            asset_path = root / 'business_tools' / 'web_next' / asset.lstrip('/')
            self.assertTrue(asset_path.is_file(), asset)
            self.assertFalse(Path(str(asset_path) + '.map').exists(), asset)


if __name__ == '__main__':
    unittest.main()
