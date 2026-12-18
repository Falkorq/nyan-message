"""Tests for SEO landing page (/), robots.txt, sitemap.xml, /login, /pay, /app routing and HTTP semantics."""
import json
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from release_support import Harness
from test_webapp import TOKEN


class LandingSeoAndRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        service = BusinessToolsService(None, self.h.repo, None, {100: 'Личный'})
        self.app = create_app(TOKEN, self.h.repo, service, self.h.routes, product=self.h.product)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_landing_page_has_complete_seo_metadata_jsonld_and_content(self):
        with patch.dict(os.environ, {
            'PUBLIC_SITE_URL': 'https://nyan.example.test',
            'BOT_USERNAME': 'NyanMainBot',
            'PAYMENT_BOT_USERNAME': 'NyanPayBot',
            'PRO_PRICE_RUB': '149',
            'PRO_PRICE_STARS': '199',
        }):
            res = await self.client.get('/')
            self.assertEqual(res.status, 200)
            self.assertIn('text/html', res.headers['Content-Type'])
            html = await res.text()
        self.assertIn('<title>', html)
        self.assertIn('<meta name="description"', html)
        self.assertIn('rel="canonical" href="https://nyan.example.test/"', html)
        self.assertIn('property="og:title"', html)
        self.assertIn('name="twitter:card"', html)
        self.assertIn('Nyan message', html)
        self.assertIn('/login', html)
        self.assertIn('/pay', html)
        self.assertIn('https://t.me/NyanPayBot?start=pay', html)
        self.assertIn('149', html)
        self.assertIn('199', html)

        # Parse JSON-LD structured data blocks and confirm SoftwareApplication + FAQPage.
        ld_blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        self.assertGreaterEqual(len(ld_blocks), 2)
        types = set()
        for raw in ld_blocks:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and '@type' in parsed:
                types.add(parsed['@type'])
        self.assertIn('SoftwareApplication', types)
        self.assertIn('FAQPage', types)

    async def test_landing_serves_brand_artwork_and_masks(self):
        html = await (await self.client.get('/')).text()
        css = await (await self.client.get('/landing.css')).text()
        self.assertNotIn('cat-mark', html)
        self.assertNotIn('nyan-dusk.webp', html + css)
        self.assertRegex(html, r'<img\b[^>]*\bsrc="/nyan-message-logo\.svg(?:\?[^"]*)?"')
        artwork = Path(__file__).resolve().parents[1] / 'design' / 'banners-20261108'
        for name in ('nyan-menu.jpg', 'nyan-pro.jpg', 'nyan-menu-mask.webp', 'nyan-pro-mask.webp'):
            with self.subTest(image=name):
                url = f'/{name}?v=20261217-v7'
                self.assertIn(url, css if name.endswith('.webp') else html)
                response = await self.client.get(url)
                self.assertEqual(response.status, 200)
                data = await response.read()
                if name.endswith('.webp'):
                    self.assertEqual(response.content_type, 'image/webp')
                    self.assertEqual(data[:4], b'RIFF')
                    self.assertEqual(data[8:12], b'WEBP')
                else:
                    self.assertEqual(response.content_type, 'image/jpeg')
                    self.assertTrue(data.startswith(b'\xff\xd8\xff'))
                    source = artwork / name.replace('nyan-', '').replace('.jpg', '-art.jpg')
                    self.assertEqual(data, source.read_bytes())

    async def test_robots_and_sitemap(self):
        with patch.dict(os.environ, {'PUBLIC_SITE_URL': 'https://nyan.example.test'}):
            robots = await self.client.get('/robots.txt')
            self.assertEqual(robots.status, 200)
            robots_text = await robots.text()
            self.assertIn('Disallow: /api/', robots_text)
            self.assertIn('Disallow: /admin', robots_text)
            self.assertIn('Sitemap: https://nyan.example.test/sitemap.xml', robots_text)

            sitemap = await self.client.get('/sitemap.xml')
            self.assertEqual(sitemap.status, 200)
            xml = await sitemap.text()
            self.assertIn('<loc>https://nyan.example.test/</loc>', xml)
            self.assertIn('<loc>https://nyan.example.test/pay</loc>', xml)
            self.assertIn('<loc>https://nyan.example.test/help</loc>', xml)
            self.assertIn('<loc>https://nyan.example.test/privacy</loc>', xml)
            self.assertIn('<loc>https://nyan.example.test/terms</loc>', xml)

    async def test_login_pay_app_and_miniapp_query_routing(self):
        for path in ('/login', '/pay'):
            res = await self.client.get(path)
            self.assertEqual(res.status, 200, path)
            self.assertEqual(res.headers['Cache-Control'], 'no-store')
            text = await res.text()
            self.assertIn('/site_app.js?v=20261217-v3', text)

        # Mini App requests with ?app_version= serve index.html, as does /app.
        for path in ('/app', '/?app_version=20261217-v8'):
            res = await self.client.get(path)
            self.assertEqual(res.status, 200)
            self.assertIn('id="appearance-bootstrap"', await res.text())

    async def test_http_405_allow_header_and_clean_non_api_404(self):
        mna = await self.client.post('/help')
        self.assertEqual(mna.status, 405)
        self.assertIn('Allow', mna.headers)
        missing = await self.client.get('/definitely-nonexistent-page-xyz')
        self.assertEqual(missing.status, 404)
        self.assertNotIn('application/json', missing.headers.get('Content-Type', ''))


if __name__ == '__main__':
    unittest.main()
