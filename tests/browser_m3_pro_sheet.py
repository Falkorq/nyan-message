"""Pro enabled sheet spacing and action geometry."""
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
    for width in (320, 360, 390, 480):
        browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
        context = browser.new_context(viewport={'width': width, 'height': 900}, has_touch=True, is_mobile=width < 600)
        context.add_init_script(INIT)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://telegram.org/**', lambda route: route.abort())
        def overview(route):
            response = route.fetch()
            data = response.json()
            data.update(pro_onboarding_needed=True, membership={'plan': 'pro'})
            route.fulfill(response=response, json=data)
        page.route('**/api/overview?*', overview)
        page.route('**/api/pro-onboarding', lambda route: route.fulfill(json={'show': True}))
        page.goto(BASE + '/#chats', wait_until='domcontentloaded')
        expect(page.get_by_role('heading', name='Pro включён', exact=True)).to_be_visible()
        actions = page.locator('.pro-activated-actions button')
        assert actions.count() == 3
        boxes = actions.evaluate_all("els=>els.map(e=>e.getBoundingClientRect()).map(r=>({w:r.width,h:r.height,t:r.top,b:r.bottom}))")
        assert len({round(b['w']) for b in boxes}) == 1
        assert len({round(b['h']) for b in boxes}) == 1
        assert all(round(boxes[i + 1]['t'] - boxes[i]['b']) == 8 for i in range(2))
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(OUT / f'pro-activated-{width}.png'))
        page.locator('#data-sheet .sheet-close').click()
        expect(page.locator('#data-sheet')).to_be_hidden()
        assert not errors, errors
        context.close(); browser.close()
print('Pro enabled sheet: spacing and close at 320/360/390/480 passed')
