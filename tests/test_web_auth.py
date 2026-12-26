"""Comprehensive tests for browser authentication (Telegram Login Widget, Bot login, Email OTP, CSRF, cookies)."""
import hashlib
import hmac
import json
import os
import sqlite3
import time
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from memberships import Memberships
from release_support import Harness
from test_webapp import TOKEN, signed
from web_auth import AuthError, SESSION_COOKIE, WebAuth, verify_telegram_widget


def sign_widget(actor=100, stamp=None, token=TOKEN, **extra):
    payload = {'id': actor, 'auth_date': int(time.time()) if stamp is None else int(stamp), 'first_name': 'Nyan'}
    payload.update(extra)
    lines = [f'{k}={payload[k]}' for k in sorted(payload) if payload[k] not in (None, '')]
    secret = hashlib.sha256(token.encode('utf-8')).digest()
    payload['hash'] = hmac.new(secret, '\n'.join(lines).encode('utf-8'), hashlib.sha256).hexdigest()
    return payload


class TelegramWidgetUnitTests(unittest.TestCase):
    def test_valid_expired_and_tampered_payloads(self):
        good = sign_widget(100, stamp=10000)
        self.assertEqual(verify_telegram_widget(good, TOKEN, now=10010), 100)
        bad_sig = dict(good, first_name='Tampered')
        with self.assertRaises(AuthError):
            verify_telegram_widget(bad_sig, TOKEN, now=10010)
        with self.assertRaises(AuthError):
            verify_telegram_widget(good, TOKEN, now=12000)
        with self.assertRaises(AuthError):
            verify_telegram_widget(good, 'wrong-token', now=10010)


class WebAuthApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.sent_emails = []

        def fake_sender(email, subject, body, code):
            self.sent_emails.append((email, subject, body, code))

        self.members = Memberships(self.h.db, [1])
        self.web_auth = WebAuth(
            self.h.db,
            self.h.routes,
            TOKEN,
            email_sender=fake_sender,
            secret='synthetic-web-auth-secret',
        )
        service = BusinessToolsService(None, self.h.repo, None, {100: 'Личный'})
        self.app = create_app(
            TOKEN,
            self.h.repo,
            service,
            self.h.routes,
            product=self.h.product,
            memberships=self.members,
            web_auth=self.web_auth,
        )
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_telegram_widget_login_cookie_csrf_and_logout(self):
        me = await (await self.client.get('/api/auth/me')).json()
        self.assertFalse(me['authenticated'])
        res = await self.client.post('/api/auth/telegram/widget', json=sign_widget(100))
        self.assertEqual(res.status, 200)
        data = await res.json()
        self.assertTrue(data['ok'])
        csrf = data['csrf_token']
        self.assertTrue(csrf)
        cookie = res.cookies.get(SESSION_COOKIE)
        self.assertIsNotNone(cookie)
        self.assertTrue(cookie['httponly'])

        # Authenticated GET works with browser cookie alone.
        me_after = await (await self.client.get('/api/auth/me')).json()
        self.assertTrue(me_after['authenticated'])
        self.assertEqual(me_after['actor'], 100)
        self.assertEqual(me_after['method'], 'telegram_widget')
        ov = await self.client.get('/api/overview?period=30')
        self.assertEqual(ov.status, 200)

        # Mutating cookie request WITHOUT X-CSRF-Token is rejected 403 csrf_required.
        no_csrf = await self.client.patch('/api/preferences', json={'paused': True})
        self.assertEqual(no_csrf.status, 403)
        self.assertEqual((await no_csrf.json())['code'], 'csrf_required')

        # With valid X-CSRF-Token, PATCH succeeds.
        ok_patch = await self.client.patch(
            '/api/preferences',
            json={'paused': True},
            headers={'X-CSRF-Token': csrf},
        )
        self.assertEqual(ok_patch.status, 200)
        self.assertTrue((await ok_patch.json())['paused'])

        # Logout invalidates session.
        out = await self.client.post('/api/auth/logout', headers={'X-CSRF-Token': csrf})
        self.assertEqual(out.status, 200)
        self.assertEqual((await self.client.get('/api/overview')).status, 401)

    async def test_telegram_widget_redirect_callback_sets_cookie_without_eval(self):
        # The login page uses data-auth-url (redirect flow) so CSP does not need 'unsafe-eval'.
        good = sign_widget(100)
        good['next'] = '/app?tab=overview'
        res = await self.client.get('/api/auth/telegram/widget/callback', params=good, allow_redirects=False)
        self.assertEqual(res.status, 303)
        self.assertEqual(res.headers['Location'], '/app?tab=overview')
        cookie = res.cookies.get(SESSION_COOKIE)
        self.assertIsNotNone(cookie)
        self.assertTrue(cookie['httponly'])
        me = await (await self.client.get('/api/auth/me')).json()
        self.assertTrue(me['authenticated'])
        self.assertEqual(me['actor'], 100)
        self.assertEqual(me['method'], 'telegram_widget')

        # Tampered payload → back to /login with an error flag and no session cookie.
        bad = dict(sign_widget(101), first_name='Tampered')
        bad_res = await self.client.get('/api/auth/telegram/widget/callback', params=bad, allow_redirects=False)
        self.assertEqual(bad_res.status, 303)
        self.assertEqual(bad_res.headers['Location'], '/login?login_error=1')
        self.assertIsNone(bad_res.cookies.get(SESSION_COOKIE))

        # Off-site next targets are ignored.
        offsite = sign_widget(100)
        offsite['next'] = '//evil.example/'
        off_res = await self.client.get('/api/auth/telegram/widget/callback', params=offsite, allow_redirects=False)
        self.assertEqual(off_res.status, 303)
        self.assertEqual(off_res.headers['Location'], '/chats')

        # Signed Telegram users without an invitation are sent back to /login.
        stranger = await self.client.get('/api/auth/telegram/widget/callback', params=sign_widget(102), allow_redirects=False)
        self.assertEqual(stranger.status, 303)
        self.assertEqual(stranger.headers['Location'], '/login?login_error=1')

    async def test_bot_onetap_challenge_approve_consume_and_deny(self):
        start = await self.client.post('/api/auth/telegram/start')
        self.assertEqual(start.status, 200)
        token = (await start.json())['token']
        poll1 = await (await self.client.get(f'/api/auth/telegram/poll?token={token}')).json()
        self.assertEqual(poll1['status'], 'pending')

        self.assertTrue(self.web_auth.approve_challenge(token, 100))
        poll2 = await self.client.get(f'/api/auth/telegram/poll?token={token}')
        self.assertEqual(poll2.status, 200)
        body2 = await poll2.json()
        self.assertEqual(body2['status'], 'authenticated')
        self.assertIsNotNone(poll2.cookies.get(SESSION_COOKIE))
        # Second poll reports consumed (single-use).
        poll3 = await (await self.client.get(f'/api/auth/telegram/poll?token={token}')).json()
        self.assertEqual(poll3['status'], 'consumed')

        # Denial path.
        start2 = await (await self.client.post('/api/auth/telegram/start')).json()
        self.assertTrue(self.web_auth.deny_challenge(start2['token']))
        poll_denied = await (await self.client.get(f'/api/auth/telegram/poll?token={start2["token"]}')).json()
        self.assertEqual(poll_denied['status'], 'denied')

    async def test_email_bind_otp_login_lockout_duplicate_and_erasure(self):
        tma = {'Authorization': 'tma ' + signed(100)}
        # Bind email from Mini App auth.
        bind_start = await self.client.post(
            '/api/auth/email/bind/start',
            json={'email': 'User@Example.COM'},
            headers=tma,
        )
        self.assertEqual(bind_start.status, 200)
        self.assertEqual(len(self.sent_emails), 1)
        code = self.sent_emails[-1][3]

        # Wrong code fails; correct code binds.
        bad = await self.client.post(
            '/api/auth/email/bind/verify',
            json={'email': 'user@example.com', 'code': '000000' if code != '000000' else '111111'},
            headers=tma,
        )
        self.assertEqual(bad.status, 400)
        good = await self.client.post(
            '/api/auth/email/bind/verify',
            json={'email': 'user@example.com', 'code': code},
            headers=tma,
        )
        self.assertEqual(good.status, 200)
        self.assertEqual((await good.json())['email'], 'user@example.com')

        # Another owner cannot steal the same email (409).
        tma_other = {'Authorization': 'tma ' + signed(300)}
        conflict = await self.client.post(
            '/api/auth/email/bind/start',
            json={'email': 'user@example.com'},
            headers=tma_other,
        )
        self.assertEqual(conflict.status, 409)

        # Unbound email login returns neutral 200 without sending email.
        sent_before = len(self.sent_emails)
        unknown = await self.client.post('/api/auth/email/login/start', json={'email': 'nobody@example.com'})
        self.assertEqual(unknown.status, 200)
        self.assertEqual(len(self.sent_emails), sent_before)

        # Bound email login sends OTP and establishes browser session.
        login_start = await self.client.post('/api/auth/email/login/start', json={'email': 'user@example.com'})
        self.assertEqual(login_start.status, 200)
        self.assertEqual(len(self.sent_emails), sent_before + 1)
        login_code = self.sent_emails[-1][3]

        # Test 5-attempt lockout on fresh OTP.
        wrong = '999999' if login_code != '999999' else '888888'
        for _ in range(5):
            r = await self.client.post('/api/auth/email/login/verify', json={'email': 'user@example.com', 'code': wrong})
            self.assertEqual(r.status, 400)
        locked = await self.client.post('/api/auth/email/login/verify', json={'email': 'user@example.com', 'code': login_code})
        self.assertEqual(locked.status, 429)

        # Re-issue OTP and succeed.
        await self.client.post('/api/auth/email/login/start', json={'email': 'user@example.com'})
        login_code2 = self.sent_emails[-1][3]
        ok_login = await self.client.post('/api/auth/email/login/verify', json={'email': 'user@example.com', 'code': login_code2})
        self.assertEqual(ok_login.status, 200)
        self.assertIsNotNone(ok_login.cookies.get(SESSION_COOKIE))
        self.assertEqual((await self.client.get('/api/overview')).status, 200)

        # Erasure wipes user_emails & web_sessions immediately.
        self.h.product.erase(1, self.h.inbox)
        self.assertIsNone(self.web_auth.get_email(1))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM web_sessions WHERE owner_id=1').fetchone()[0], 0)
        self.assertEqual((await self.client.get('/api/overview')).status, 401)

    async def test_route_revocation_invalidates_browser_session(self):
        res = await self.client.post('/api/auth/telegram/widget', json=sign_widget(100))
        self.assertEqual(res.status, 200)
        self.assertEqual((await self.client.get('/api/overview')).status, 200)
        del self.h.routes[100]
        self.assertEqual((await self.client.get('/api/overview')).status, 401)


if __name__ == '__main__':
    unittest.main()
