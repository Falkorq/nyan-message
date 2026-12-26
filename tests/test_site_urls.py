import os
import unittest
from unittest.mock import patch

import site_urls


class SiteUrlsTests(unittest.TestCase):
    def test_normalize_host(self):
        self.assertEqual(site_urls.normalize_host('WEB.NYAAA.MOE:443'), 'web.nyaaa.moe')
        self.assertEqual(site_urls.normalize_host('nyaaa.moe.'), 'nyaaa.moe')
        self.assertEqual(site_urls.normalize_host(''), '')

    def test_defaults_from_stats_webapp_url(self):
        with patch.dict(os.environ, {'WEBAPP_URL': 'https://stats.nyaaa.moe'}, clear=True):
            self.assertEqual(site_urls.mini_app_url(), 'https://stats.nyaaa.moe')
            self.assertEqual(site_urls.web_url(), 'https://web.nyaaa.moe')
            self.assertEqual(site_urls.public_site_url(), 'https://nyaaa.moe')

    def test_explicit_web_url_and_links(self):
        with patch.dict(os.environ, {'WEB_URL': 'https://web.example.test/', 'PUBLIC_SITE_URL': 'https://example.test/'}, clear=True):
            self.assertEqual(site_urls.web_url(), 'https://web.example.test')
            self.assertEqual(site_urls.web_link('/chats'), 'https://web.example.test/chats')
            self.assertEqual(site_urls.web_link(''), 'https://web.example.test')
            self.assertEqual(site_urls.web_link('login?next=/pay'), 'https://web.example.test/login?next=/pay')
            self.assertEqual(site_urls.site_link('terms'), 'https://example.test/terms')

    def test_site_link_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(site_urls.site_link('terms'), 'https://nyaaa.moe/terms')

    def test_host_predicates(self):
        self.assertTrue(site_urls.is_web_host('web.nyaaa.moe:443'))
        self.assertTrue(site_urls.is_landing_host('nyaaa.moe'))
        self.assertTrue(site_urls.is_landing_host('www.nyaaa.moe'))
        self.assertTrue(site_urls.is_www_host('www.nyaaa.moe'))
        self.assertTrue(site_urls.is_stats_host('stats.nyaaa.moe'))
        for host in ('unknown.example', ''):
            self.assertFalse(site_urls.is_web_host(host))
            self.assertFalse(site_urls.is_landing_host(host))
            self.assertFalse(site_urls.is_www_host(host))
            self.assertFalse(site_urls.is_stats_host(host))

    def test_web_url_fallback_for_custom_webapp_url(self):
        with patch.dict(os.environ, {'WEBAPP_URL': 'https://example.org'}, clear=True):
            self.assertEqual(site_urls.web_url(), 'https://example.org')

    def test_web_url_default_without_env(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(site_urls.mini_app_url(), '')
            self.assertEqual(site_urls.web_url(), 'https://web.nyaaa.moe')
            self.assertEqual(site_urls.web_link('chats'), 'https://web.nyaaa.moe/chats')


class ConsumerTests(unittest.TestCase):
    def test_safe_next_defaults_and_rejects_external(self):
        import web_auth
        self.assertEqual(web_auth.safe_next('//evil.com'), '/chats')
        self.assertEqual(web_auth.safe_next(''), '/chats')
        self.assertEqual(web_auth.safe_next('/pay'), '/pay')
        self.assertEqual(web_auth.safe_next('/pay?x=1'), '/pay?x=1')
        self.assertEqual(web_auth.safe_next('https://evil.com'), '/chats')
        self.assertEqual(web_auth.safe_next('/\\evil'), '/chats')

    def test_platega_return_url_uses_web_url(self):
        from types import SimpleNamespace
        import billing
        fake_db = None
        memberships = SimpleNamespace(db=fake_db)
        env = {
            'PLATEGA_PAYMENTS_ENABLED': '1', 'PLATEGA_MERCHANT_ID': '123e4567-e89b-12d3-a456-426614174000',
            'PLATEGA_SECRET': 's', 'WEBAPP_URL': 'https://stats.nyaaa.moe', 'BOT_USERNAME': 'nyan_bot', 'PRO_PRICE_RUB': '149',
        }
        with patch.dict(os.environ, env, clear=True):
            result = billing.Billing.from_env(memberships, {})
        self.assertEqual(result.base_url, 'https://stats.nyaaa.moe')
        self.assertEqual(result.providers['platega'].return_url, 'https://web.nyaaa.moe/payments/return')

    def test_landing_canonical_uses_public_site_url(self):
        import site_pages
        env = {'PUBLIC_SITE_URL': 'https://nyaaa.moe', 'WEBAPP_URL': 'https://stats.nyaaa.moe'}
        with patch.dict(os.environ, env, clear=True):
            html = site_pages.render_landing_page()
        self.assertTrue('<link rel="canonical" href="https://nyaaa.moe/">' in html, 'canonical is not public site')
        self.assertTrue('<meta property="og:url" content="https://nyaaa.moe/">' in html, 'og:url is not public site')

    def test_landing_origin_uses_request_when_public_site_unset(self):
        import site_pages
        env = {'WEBAPP_URL': 'https://stats.nyaaa.moe'}
        with patch.dict(os.environ, env, clear=True):
            html = site_pages.render_landing_page('https://web.nyaaa.moe')
        self.assertTrue('<link rel="canonical" href="https://web.nyaaa.moe/">' in html, 'request origin ignored')
        self.assertTrue('<meta property="og:url" content="https://web.nyaaa.moe/">' in html, 'og:url ignores origin')
        with patch.dict(os.environ, {'PUBLIC_SITE_URL': 'https://nyaaa.moe'}, clear=True):
            explicit = site_pages.render_landing_page('https://web.nyaaa.moe')
        self.assertTrue('<link rel="canonical" href="https://nyaaa.moe/">' in explicit, 'PUBLIC_SITE_URL must win')

    def test_browser_links_point_to_web_app(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        return_page = (root / 'billing_web.py').read_text(encoding='utf-8')
        self.assertIn('href="/chats"', return_page)
        self.assertNotIn('href="/app"', return_page)
        _ = root


if __name__ == '__main__':
    unittest.main()
