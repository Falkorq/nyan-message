"""Visual and layout checks for the React web workspace served on web.nyaaa.moe.

Run against tests/browser_fixture.py (host-resolver maps web.nyaaa.moe to 127.0.0.1):

    python tests/browser_fixture.py --port 8765 --archive --cards --deep-data --rankings --combined
    python tests/browser_web_workspace.py --screenshots outputs/web-workspace

The script never uses live Telegram or production data.
"""
import argparse
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from browser_common import WINDOWS_CHROME  # noqa: E402
from test_web_auth import sign_widget  # noqa: E402

VIEWPORTS = [(320, 568), (360, 740), (390, 844), (430, 932), (768, 1024), (1024, 768), (1280, 800), (1440, 900), (1920, 1080)]
DUAL_THEME_VIEWPORTS = {(390, 844), (1440, 900)}


def launch_browser(playwright):
    args = ['--host-resolver-rules=MAP web.nyaaa.moe 127.0.0.1']
    try:
        return playwright.chromium.launch(headless=True, args=args)
    except Exception:
        if WINDOWS_CHROME.is_file():
            return playwright.chromium.launch(executable_path=str(WINDOWS_CHROME), headless=True, args=args)
        raise


def new_context(browser, size, theme):
    context = browser.new_context(
        viewport={'width': size[0], 'height': size[1]},
        device_scale_factor=1,
        color_scheme=theme,
        reduced_motion='reduce',
        is_mobile=size[0] < 640,
        has_touch=size[0] < 640,
        locale='ru-RU',
    )
    prefs = json.dumps({'theme': theme, 'accent': 'violet', 'density': 'comfortable', 'avatars': True})
    context.add_init_script("localStorage.setItem('nyan-web-prefs', " + json.dumps(prefs) + ");")
    context.add_init_script("localStorage.removeItem('nyan-pro-onboarding:' + '100');")
    return context


def authenticate(page, base, actor=100):
    page.goto(base + '/login', wait_until='domcontentloaded')
    result = page.evaluate(
        """async (payload) => {
            const response = await fetch('/api/auth/telegram/widget', {
                method: 'POST', credentials: 'same-origin',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(payload),
            });
            return response.status;
        }""",
        sign_widget(actor),
    )
    assert result == 200, f'synthetic widget login returned {result}'


LAYOUT_JS = """() => {
  const visible = (el) => !!el && getComputedStyle(el).display !== 'none' && getComputedStyle(el).visibility !== 'hidden' && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
  const main = document.querySelector('main');
  const topbar = document.querySelector('[class*="topbar"]');
  const rail = document.querySelector('aside[aria-label="Боковая панель"]');
  const dock = document.querySelector('nav[aria-label="Основные разделы"]');
  const info = {
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    innerHeight: window.innerHeight,
    mainClientHeight: main ? main.clientHeight : null,
    mainScrollHeight: main ? main.scrollHeight : null,
    dockVisible: visible(dock),
    railVisible: visible(rail),
    topbarVisible: visible(topbar),
  };
  if (main) main.scrollTop = main.scrollHeight;
  if (dock && visible(dock) && main) {
    const dockTop = dock.getBoundingClientRect().top;
    const items = Array.from(main.querySelectorAll('a,button,h1,h2,h3,section,article,p,li,img,label,tr,dl,table,select,input,textarea,summary')).filter((el) => {
      const r = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && style.visibility !== 'hidden' && style.position !== 'fixed' && !el.closest('details:not([open])');
    });
    const maxBottom = items.length ? Math.max(...items.map((el) => el.getBoundingClientRect().bottom)) : main.getBoundingClientRect().top;
    info.dockTop = dockTop;
    info.lastContentBottom = maxBottom;
    info.dockGap = dockTop - maxBottom;
    info.dockRect = dock.getBoundingClientRect().toJSON();
  }
  if (topbar && visible(topbar) && main) {
    info.topbarGap = main.getBoundingClientRect().top - topbar.getBoundingClientRect().bottom;
  }
  return info;
}"""


def assert_layout(page, label, size, shell=True):
    page.wait_for_timeout(120)
    info = page.evaluate(LAYOUT_JS)
    width, height = size
    assert info['scrollWidth'] <= info['innerWidth'] + 1, f'{label}: horizontal overflow {info["scrollWidth"]} > {info["innerWidth"]}'
    if not shell:
        return info
    screen = label.split('@', 1)[0]
    expect_topbar = screen.startswith(('archive', 'settings', 'info', 'cards'))
    if width <= 639:
        assert info['dockVisible'], f'{label}: bottom dock is hidden on mobile'
        assert not info['railVisible'], f'{label}: rail should be hidden on mobile'
        if expect_topbar:
            assert info['topbarVisible'], f'{label}: brand row should be visible on mobile'
        else:
            assert not info['topbarVisible'], f'{label}: Mini App parity hides the brand row on this screen'
        assert info.get('dockGap', -999) >= 8, f'{label}: dock overlaps last content, gap={info.get("dockGap")}'
        assert info['dockRect']['bottom'] <= height + 1, f'{label}: dock extends past viewport bottom'
    elif width <= 1023:
        assert not info['dockVisible'], f'{label}: dock should be hidden at tablet width'
        assert not info['railVisible'], f'{label}: rail should be hidden at tablet width'
        assert info['topbarVisible'], f'{label}: top bar should be visible at tablet width'
    else:
        assert info['railVisible'], f'{label}: rail should be visible on desktop'
        assert not info['dockVisible'], f'{label}: dock should be hidden on desktop'
        assert not info['topbarVisible'], f'{label}: top bar should be hidden on desktop'
    if info['topbarVisible']:
        assert abs(info.get('topbarGap', 0)) <= 2, f'{label}: top bar overlaps main, gap={info.get("topbarGap")}'
    return info


SCREENS = [
    ('chats', '/chats', 'heading', 'Сводка'),
    ('chat-overview', '/chats/1000?account=all&period=30', 'text', 'Сообщений'),
    ('chat-activity', '/chats/1000?account=all&period=30&section=activity', 'text', 'Время ответа'),
    ('analytics', '/analytics', 'heading', 'Аналитика'),
    ('archive', '/archive', 'heading', 'Архив переписки'),
    ('archive-chat', '/archive/1000?account=all', 'heading', 'Архив переписки'),
    ('cards', '/cards', 'heading', 'Карточки'),
    ('settings-appearance', '/settings/appearance', 'heading', 'Настройки'),
    ('settings-notifications', '/settings/notifications', 'text', 'Уведомления в Telegram'),
    ('settings-account', '/settings/account', 'heading', 'Настройки'),
    ('settings-subscription', '/settings/subscription', 'heading', 'Настройки'),
    ('settings-import', '/settings/import', 'heading', 'Настройки'),
    ('info', '/info', 'heading', 'О данных'),
]


def capture_login(browser, base, size, theme, output):
    context = new_context(browser, size, theme)
    try:
        page = context.new_page()
        page.set_default_timeout(12_000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(base + '/login', wait_until='domcontentloaded')
        expect(page.get_by_role('heading', name='Вход')).to_be_visible()
        assert_layout(page, 'login', size, shell=False)
        if output:
            page.screenshot(path=str(output / f'login-{size[0]}x{size[1]}-{theme}.png'), animations='disabled')
        assert not errors, errors
    finally:
        context.close()


def capture_screens(browser, base, size, theme, output):
    context = new_context(browser, size, theme)
    try:
        page = context.new_page()
        page.set_default_timeout(15_000)
        errors = []
        console_errors = []
        bad_responses = []

        def on_response(response):
            if response.status >= 400:
                # The synthetic fixture does not mount billing providers; the real app serves this endpoint.
                if response.url.endswith('/api/billing/status') and response.status == 404:
                    return
                bad_responses.append((response.status, response.url))

        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('console', lambda message: console_errors.append(message.text) if message.type == 'error' and 'Failed to load resource' not in message.text else None)
        page.on('response', on_response)
        authenticate(page, base)
        summaries = []
        for label, path, kind, value in SCREENS:
            if label == 'chats':
                response = page.goto(base + path, wait_until='domcontentloaded')
                assert response and response.status == 200, f'{label}: HTTP {response.status if response else None}'
            else:
                # Navigate inside the SPA so the React Query cache is reused, as it is for a real user.
                page.evaluate(
                    "(path) => { window.history.pushState({}, '', path); window.dispatchEvent(new PopStateEvent('popstate')); }",
                    base + path,
                )
            extra_wait = {
                'settings-appearance': 'Тема',
                'settings-notifications': 'Уведомления в Telegram',
                'settings-account': 'Сессии',
                'settings-import': 'Загрузить и проверить',
            }.get(label)
            if extra_wait:
                expect(page.get_by_text(extra_wait, exact=False).first).to_be_visible()
            if label == 'chats' and size[0] <= 639:
                # Mobile chats show the full-height list column without the desktop summary pane.
                expect(page.get_by_role('heading', name='Чаты', exact=True)).to_be_visible()
            elif kind == 'heading':
                expect(page.get_by_role('heading', name=value, exact=True).first).to_be_visible()
            else:
                expect(page.get_by_text(value, exact=False).first).to_be_visible()
            page.wait_for_timeout(250)
            info = assert_layout(page, f'{label}@{size[0]}x{size[1]}:{theme}', size)
            page.evaluate("() => { const main = document.querySelector('main'); if (main) main.scrollTop = 0; }")
            page.wait_for_timeout(80)
            if output:
                page.screenshot(path=str(output / f'{label}-{size[0]}x{size[1]}-{theme}.png'), animations='disabled')
            summaries.append(f'{label}:gap={info.get("dockGap")}')
        assert not errors, f'{size} {theme} page errors: {errors}'
        assert not console_errors, f'{size} {theme} console errors: {console_errors[:5]}'
        assert not bad_responses, f'{size} {theme} failed responses: {bad_responses[:5]}'
        print(f'{size[0]}x{size[1]} {theme}: {len(SCREENS)} screens OK')
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://web.nyaaa.moe:8765')
    parser.add_argument('--screenshots', type=Path)
    parser.add_argument('--quick', action='store_true', help='Only 390x844 and 1440x900, light and dark')
    args = parser.parse_args()
    base = args.base.rstrip('/')
    if urlsplit(base).hostname not in ('web.nyaaa.moe', '127.0.0.1', 'localhost', '::1'):
        parser.error('--base must point at the local browser fixture')
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    viewports = [(390, 844), (1440, 900)] if args.quick else VIEWPORTS
    cases = []
    for size in viewports:
        themes = ('light', 'dark') if size in DUAL_THEME_VIEWPORTS or args.quick else ('light',)
        for theme in themes:
            cases.append((size, theme))
    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        try:
            for size, theme in cases:
                capture_login(browser, base, size, theme, args.screenshots)
                capture_screens(browser, base, size, theme, args.screenshots)
        finally:
            browser.close()
    print(f'Web workspace visual matrix passed: {len(cases)} viewport/theme cases, {len(SCREENS)} screens each.')


if __name__ == '__main__':
    main()
