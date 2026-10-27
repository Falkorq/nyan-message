"""Synthetic Free UI checks; no live Telegram or payment calls."""
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
out = Path('outputs/freemium')
out.mkdir(parents=True, exist_ok=True)
errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
    for width, height in [(320, 712), (390, 844), (1100, 900)]:
        context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce')
        context.add_init_script('window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+
            ',ready(){},expand(){},openTelegramLink(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://telegram.org/**', lambda route: route.abort())
        page.goto(os.getenv('UX_TEST_URL', 'http://127.0.0.1:8769')+'/#chats')
        page.wait_for_load_state('networkidle')
        expect(page.locator('#title')).to_have_text('Статистика за 7 дней')
        expect(page.locator('.kpi')).to_have_count(3)
        expect(page.locator('#card-action')).not_to_be_visible()
        expect(page.locator('.scope-bar')).not_to_be_visible()
        expect(page.locator('.chat-row')).to_have_count(0)
        expect(page.locator('#status')).not_to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path=str(out/f'free-{width}.png'), full_page=True)
        page.locator('#navigation [data-screen=settings]').click()
        expect(page.locator('#notify-edits')).to_be_enabled()
        expect(page.locator('#import-open')).not_to_be_visible()
        page.screenshot(path=str(out/f'settings-{width}.png'), full_page=True)
        page.goto(os.getenv('UX_TEST_URL', 'http://127.0.0.1:8769')+'/#chat/100/1000/overview')
        expect(page.locator('#title')).to_have_text('Статистика за 7 дней')
        expect(page.locator('.kpi')).to_have_count(3)
        context.close()
    browser.close()
assert not errors, errors
print('Free browser checks passed at 320, 390 and 1100 px.')
