"""End-to-end Playwright QA for SEO landing (/), /login, /pay, browser-mode /app, email binding, 12-theme contrast & /admin."""
import argparse
import asyncio
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from aiohttp import web
from playwright.sync_api import sync_playwright, expect

from billing import Billing
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from growth import Growth
from growth_admin import GrowthAdmin
from memberships import Memberships
from payment_providers import CryptoPay, Invoice
from release_support import Harness
from browser_common import launch_browser, artifact_dir
from web_auth import WebAuth


def luminance(rgb):
    vals = [v / 255.0 for v in rgb]
    vals = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast_ratio(rgb1, rgb2):
    l1, l2 = luminance(rgb1), luminance(rgb2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def parse_rgb(css_color):
    nums = [int(n) for n in re.findall(r'\d+', css_color)[:3]]
    return nums if len(nums) == 3 else [0, 0, 0]


def find_free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-dir')
    args = parser.parse_args()
    if args.output_dir:
        out = Path(args.output_dir)
        out.mkdir(parents=True, exist_ok=True)
    else:
        out = artifact_dir('site-and-web-auth')
    tmp = tempfile.TemporaryDirectory()
    port = find_free_port()
    base = f'http://127.0.0.1:{port}'

    os.environ['BOT_USERNAME'] = 'NyanMessageTestBot'
    os.environ['PAYMENT_BOT_USERNAME'] = 'NyanPayTestBot'
    os.environ['PUBLIC_SITE_URL'] = base
    os.environ['PRO_PRICE_RUB'] = '149'
    os.environ['PRO_PRICE_STARS'] = '199'

    sent_codes = []
    ready_event = threading.Event()
    stop_holder = {}
    state_holder = {}

    def run_server():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def boot():
            h = Harness(str(Path(tmp.name) / 'site_qa.sqlite3'))
            h.db.execute('PRAGMA journal_mode=WAL')
            now = int(time.time())
            for i in range(6):
                raw = h.message(i + 1, text=f'Тестовое сообщение {i}', mid=i + 1)
                raw['business_message']['chat']['id'] = 2000 + i
                raw['business_message']['chat']['first_name'] = f'Контакт {i}'
                await h.feed(raw)
            h.db.execute("UPDATE business_stats_progress SET value=1 WHERE name='backfill_complete'")
            h.db.commit()

            members = Memberships(h.db)
            # Make owner 1 start as Free so we can verify website checkout unlocking Pro!
            provider = CryptoPay('synthetic-token')
            provider.create = AsyncMock(
                side_effect=lambda order, cb: Invoice(
                    'inv-site-1', order['id'], order['amount'], 'RUB', 'active', f'https://t.me/CryptoBot?start={order["id"]}'
                )
            )
            provider.get = AsyncMock(
                side_effect=lambda order: Invoice('inv-site-1', order['id'], order['amount'], 'RUB', 'paid')
            )
            billing = Billing(members, h.routes, {'cryptobot': provider}, base, amount='149')
            growth = Growth(h.db, h.routes, {100})
            growth.ui(100, 'qa:start', 'start', now)
            growth_admin = GrowthAdmin(growth)

            def fake_email(email, subject, body, code):
                sent_codes.append((email, code))

            web_auth = WebAuth(h.db, h.routes, 'test-token', email_sender=fake_email, secret='qa-secret')
            service = BusinessToolsService(None, h.repo, None, {100: 'Личный аккаунт'})
            app = create_app(
                'test-token',
                h.repo,
                service,
                h.routes,
                product=h.product,
                memberships=members,
                billing=billing,
                growth_admin=growth_admin,
                web_auth=web_auth,
            )
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, '127.0.0.1', port)
            await site.start()
            state_holder.update(h=h, web_auth=web_auth, members=members, provider=provider, loop=loop)
            stop_future = loop.create_future()
            stop_holder['future'] = stop_future
            ready_event.set()
            try:
                await stop_future
            finally:
                await runner.cleanup()
                h.close()

        loop.run_until_complete(boot())
        loop.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    assert ready_event.wait(15), 'QA server failed to start'

    errors = []
    console_errors = []
    report = {'contrast': {}, 'checks': []}

    try:
        with sync_playwright() as p:
            browser = launch_browser(p)

            # 1. Landing Page QA (1440x900 desktop & 390x844 mobile)
            for label, vp in (('desktop', {'width': 1440, 'height': 900}), ('mobile', {'width': 390, 'height': 844})):
                ctx = browser.new_context(viewport=vp, reduced_motion='reduce')
                page = ctx.new_page()
                page.on('pageerror', lambda e: errors.append(f'landing-{label}: {e}'))
                page.on('console', lambda m: console_errors.append(f'landing-{label}: {m.text}') if m.type == 'error' else None)
                page.goto(base + '/', wait_until='networkidle')
                expect(page.locator('h1')).to_contain_text('Nyan message')
                assert not page.evaluate('document.documentElement.scrollWidth > innerWidth'), f'Overflow on landing {label}'

                # Showcase carousel interaction
                tabs = page.locator('.carousel-tabs button[role=tab]')
                assert tabs.count() == 4
                tabs.nth(1).click()
                expect(tabs.nth(1)).to_have_attribute('aria-selected', 'true')

                # FAQ accordion opens cleanly
                faq = page.locator('.faq-item').first
                faq.locator('summary').click()
                expect(faq).to_have_attribute('open', '')

                # Mobile drawer check
                if label == 'mobile':
                    page.locator('.menu-toggle').click()
                    expect(page.locator('#mobile-drawer')).to_be_visible()
                    page.locator('.drawer-close').click()
                    expect(page.locator('#mobile-drawer')).to_be_hidden()

                # Landing WCAG AA contrast spot-checks
                h1_c = parse_rgb(page.locator('h1').evaluate('e=>getComputedStyle(e).color'))
                bg_c = parse_rgb(page.locator('body').evaluate('e=>getComputedStyle(e).backgroundColor'))
                cta_fg = parse_rgb(page.locator('.pill-cta-primary').first.evaluate('e=>getComputedStyle(e).color'))
                cta_bg = parse_rgb(page.locator('.pill-cta-primary').first.evaluate('e=>getComputedStyle(e).backgroundColor'))
                assert contrast_ratio(h1_c, bg_c) >= 4.5, (h1_c, bg_c)
                assert contrast_ratio(cta_fg, cta_bg) >= 4.5, (cta_fg, cta_bg)

                page.evaluate('scrollTo(0, 0)')
                page.screenshot(path=str(out / f'landing-{label}.png'), full_page=True)
                report['checks'].append(f'landing-{label}-passed')
                ctx.close()

            # 2. Pure Browser Flow (NO Telegram WebApp SDK!): /app -> /login -> bot approval -> /pay -> /app (Pro + 12 themes + email bind) -> /admin
            ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, reduced_motion='reduce')
            page = ctx.new_page()
            page.on('pageerror', lambda e: errors.append(f'browser-flow: {e}'))
            page.on('console', lambda m: console_errors.append(f'browser-flow: {m.text}') if m.type == 'error' else None)
            page.route(
                'https://telegram.org/**',
                lambda r: r.fulfill(status=200, content_type='application/javascript', body=''),
            )

            # Unauthenticated /app offers browser login button
            page.goto(base + '/app', wait_until='networkidle')
            expect(page.get_by_role('button', name='Войти в браузере')).to_be_visible()
            page.get_by_role('button', name='Войти в браузере').click()
            page.wait_for_url('**/login*')
            page.screenshot(path=str(out / 'login-page.png'), full_page=True)

            # Start bot one-tap login & approve in backend
            with page.expect_response(lambda r: '/api/auth/telegram/start' in r.url) as resp_info:
                page.locator('#tg-bot-login-btn').click()
            token = resp_info.value.json()['token']
            # Approve challenge directly on server loop thread
            async def _approve():
                return state_holder['web_auth'].approve_challenge(token, 100)
            fut = asyncio.run_coroutine_threadsafe(_approve(), state_holder['loop'])
            assert fut.result(5) is True
            # Polling automatically authenticates and redirects to /app
            page.wait_for_url('**/app*', timeout=15000)
            expect(page.locator('.free-summary')).to_be_visible(timeout=10000)
            report['checks'].append('browser-onetap-login-to-free-app')

            # Website Checkout (/pay) unlocks Pro!
            page.goto(base + '/pay', wait_until='networkidle')
            expect(page.locator('#pay-account-status')).to_contain_text('Free')
            page.screenshot(path=str(out / 'pay-page.png'), full_page=True)
            page.locator('#pay-terms-accept').check()
            page.locator('#pay-providers button').first.click()
            expect(page.locator('#pay-active-order')).to_be_visible(timeout=10000)
            page.locator('#order-check-btn').click()
            expect(page.locator('#pay-account-status')).to_contain_text('Pro', timeout=10000)
            report['checks'].append('website-checkout-unlocks-pro')

            # Now /app in pure browser shows full Pro chats, analytics & 12-theme split-track WCAG contrast >= 3.0!
            page.goto(base + '/app#analytics', wait_until='networkidle')
            expect(page.locator('.analytics-hero')).to_be_visible(timeout=10000)
            # Dismiss one-time "Pro включён" onboarding sheet if shown after upgrading.
            if page.locator('#data-sheet[open]').count():
                page.locator('#data-sheet .sheet-close').click()
                expect(page.locator('#data-sheet')).to_be_hidden()
            page.screenshot(path=str(out / 'app-browser-pro.png'), full_page=True)
            min_track_ratio = 99.0
            for theme_name in ('light', 'dark'):
                for pal in ('lavender', 'ocean', 'mint', 'rose', 'amber', 'graphite'):
                    page.evaluate(
                        '([t, p]) => { document.documentElement.dataset.theme = t; document.documentElement.dataset.palette = p; }',
                        [theme_name, pal],
                    )
                    track_bg = parse_rgb(page.locator('.analytics-hero .split-track').evaluate('e=>getComputedStyle(e).backgroundColor'))
                    fill_bg = parse_rgb(page.locator('.analytics-hero .split-track span').evaluate('e=>getComputedStyle(e).backgroundColor'))
                    ratio = contrast_ratio(track_bg, fill_bg)
                    min_track_ratio = min(min_track_ratio, ratio)
                    assert ratio >= 3.0, f'split-track contrast failed for {theme_name}/{pal}: {ratio:.2f}'
            report['contrast']['split_track_min_12_themes'] = round(min_track_ratio, 2)
            report['checks'].append('12-themes-split-track-contrast-passed')

            # Email binding inside Settings -> Данные
            page.locator('#navigation [data-screen=settings]').click()
            page.locator('#settings-segments').get_by_role('button', name='Данные', exact=True).click()
            expect(page.locator('#browser-account-panel')).to_be_visible()
            page.locator('#bind-email-input').fill('qa-user@example.test')
            page.locator('#bind-email-send').click()
            expect(page.locator('#email-verify-form')).to_be_visible(timeout=10000)
            assert sent_codes, 'Expected OTP email to be sent'
            page.locator('#bind-email-code').fill(sent_codes[-1][1])
            page.locator('#bind-email-verify').click()
            expect(page.locator('#account-email-status')).to_contain_text('qa-user@example.test', timeout=10000)
            report['checks'].append('email-binding-otp-flow-passed')

            # Owner Admin panel (/admin) in pure browser session: contrast + 44px buttons + focus retention + chart axes
            page.goto(base + '/admin', wait_until='networkidle')
            expect(page.locator('.metric-grid').first).to_be_visible(timeout=10000)
            expect(page.locator('.chart-axis').first).to_be_visible()
            assert page.locator('.eyebrow').count() == 0
            page.screenshot(path=str(out / 'admin-page.png'), full_page=True)
            # Verify input border contrast >= 3.0 in dark & light themes
            for t in ('dark', 'light'):
                page.evaluate('v=>document.documentElement.dataset.theme=v', t)
                bg = parse_rgb(page.locator('html').evaluate('e=>getComputedStyle(e).backgroundColor'))
                border = parse_rgb(page.locator('#days').evaluate('e=>getComputedStyle(e).borderColor'))
                ratio = contrast_ratio(bg, border)
                assert ratio >= 3.0, f'admin {t} control border contrast too low: {ratio:.2f}'
                report['contrast'][f'admin_border_{t}'] = round(ratio, 2)
            # Users tab: search box keeps focus after debounced fetch & td button height >= 44px
            page.locator('#tabs').get_by_role('button', name='Пользователи', exact=True).click()
            search_box = page.get_by_role('searchbox', name='Поиск пользователей')
            expect(search_box).to_be_visible()
            td_btn = page.locator('td button').first
            if td_btn.count():
                assert td_btn.bounding_box()['height'] >= 44
            search_box.focus()
            search_box.type('100')
            page.wait_for_timeout(600)
            expect(search_box).to_be_focused()
            report['checks'].append('admin-browser-session-a11y-passed')

            ctx.close()
            browser.close()
    finally:
        if 'future' in stop_holder and 'loop' in state_holder:
            state_holder['loop'].call_soon_threadsafe(stop_holder['future'].set_result, None)
        thread.join(timeout=5)
        tmp.cleanup()

    assert not errors, f'Page errors: {errors}'
    assert not console_errors, f'Console errors: {console_errors}'
    (out / 'qa-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Site & Web Auth QA PASSED:', json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
