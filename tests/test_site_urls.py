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
            self.assertEqual(site_urls.web_url(), 'https://example.org/app')

    def test_web_url_default_without_env(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(site_urls.mini_app_url(), '')
            self.assertEqual(site_urls.web_url(), 'https://web.nyaaa.moe')
            self.assertEqual(site_urls.web_link('chats'), 'https://web.nyaaa.moe/chats')


if __name__ == '__main__':
    unittest.main()
