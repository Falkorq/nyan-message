"""Settings stay usable while the overview request is slow or unavailable.

Run with tests/browser_fixture.py listening on 8765.
"""
import hashlib
import hmac
import json
import os
import time
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright


BASE = os.getenv('UI_PRO_URL', 'http://127.0.0.1:8765')
assert urlsplit(BASE).hostname in {'127.0.0.1', 'localhost', '::1'}
fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(
    secret,
    '\n'.join(f'{key}={value}' for key, value in sorted(fields.items())).encode(),
    hashlib.sha256,
).hexdigest()
AUTH = urlencode(fields)


def check(browser):
    context = browser.new_context(
        viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True
    )
    context.add_init_script(
        "window.Telegram={WebApp:{initData:" + json.dumps(AUTH) +
        ",ready(){},expand(){},isVersionAtLeast(){return false;},"
        "BackButton:{onClick(){},show(){},hide(){}},"
        "openTelegramLink(){},close(){},showAlert(){}}};"
    )
    try:
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://telegram.org/**', lambda route: route.abort())
        pending = []
        page.route('**/api/overview?**', lambda route: pending.append(route))
        # Wait for the deferred scripts, not network idle. The overview is
        # intentionally held until after a successful settings read and write.
        page.goto(BASE + '/app#settings', wait_until='domcontentloaded')
        expect(page.locator('#settings-page')).to_be_visible()
        expect(page.locator('#notification-controls')).to_have_attribute('aria-busy', 'false')
        expect(page.locator('[data-preference]:enabled')).to_have_count(5)
        expect(page.locator('#notification-status')).to_have_text('')
        switch = page.get_by_role('switch', name='Мои сообщения')
        initial = switch.is_checked()
        switch.tap()
        expect(page.locator('#notification-status')).to_have_text('Сохранено')
        expect(page.locator('#content')).to_have_attribute('aria-busy', 'true')
        assert len(pending) == 1, 'the slow overview request was not captured'
        pending.pop(0).fulfill(
            status=429, headers={'Retry-After': '3'},
            json={'error': 'Статистика занята.', 'code': 'rate_limit'}
        )
        expect(page.locator('#content')).to_have_attribute('aria-busy', 'false')
        expect(switch).to_be_enabled()
        expect(switch).to_be_checked(checked=not initial)
        headers = {'Authorization': 'tma ' + AUTH}
        response = page.request.get(BASE + '/api/preferences', headers=headers)
        assert response.ok and response.json()['own'] != initial
        switch.tap()
        expect(page.locator('#notification-status')).to_have_text('Сохранено')
        assert page.request.get(BASE + '/api/preferences', headers=headers).json()['own'] == initial
        assert not errors, errors
    finally:
        context.close()


def main():
    with sync_playwright() as playwright:
        for engine in (playwright.chromium, playwright.webkit):
            browser = engine.launch(headless=True)
            try:
                check(browser)
                print(engine.name, 'passed')
            finally:
                browser.close()


if __name__ == '__main__':
    main()
