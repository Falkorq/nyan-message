"""Wide viewport sanity for chat list, card settings and analytics."""
import hashlib
import hmac
import json
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

BASE = 'http://127.0.0.1:8789'
OUT = Path('outputs/m3-fixes-20261107')
OUT.mkdir(parents=True, exist_ok=True)
fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
AUTH = urlencode(fields)
INIT = ('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.calls=[];window.Telegram={WebApp:{initData:' +
        json.dumps(AUTH) + ',initDataUnsafe:{user:{id:100}},ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},'
        'openTelegramLink(){},showAlert(){},close(){},isVersionAtLeast(){return false;}}};')

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
    context = browser.new_context(viewport={'width': 1100, 'height': 900})
    context.add_init_script(INIT)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('https://telegram.org/**', lambda route: route.abort())
    page.goto(BASE + '/#chats', wait_until='domcontentloaded')
    page.wait_for_function("()=>$('content').children.length>0 && $('content').getAttribute('aria-busy')==='false'")
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
    page.screenshot(path=str(OUT / 'chats-wide.png'), full_page=True)
    page.get_by_role('button', name='Создать карточку', exact=True).click()
    page.wait_for_selector('#cards-sheet[open]')
    page.wait_for_timeout(700)
    group = page.locator('#cards-sheet .choice-segments').nth(1)
    assert group.locator('button').count() == 5
    assert group.locator('button').evaluate_all('els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)')
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
    page.screenshot(path=str(OUT / 'card-settings-wide.png'))
    page.locator('#cards-sheet .sheet-close').click()
    page.locator('#navigation [data-screen=analytics]').click()
    page.wait_for_function("()=>state.screen==='analytics'")
    page.wait_for_selector('#content .hub-segments')
    page.wait_for_timeout(350)
    page.screenshot(path=str(OUT / 'analytics-wide.png'), full_page=True)
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
    assert not errors, errors
    context.close(); browser.close()
print('Wide 1100px: chats, card settings and analytics passed')
