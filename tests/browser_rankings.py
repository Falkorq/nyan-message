"""Run against browser_fixture.py --rankings, with synthetic data only."""
import hashlib, hmac, json, time, os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

fields={'auth_date':str(int(time.time())), 'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/browser');out.mkdir(parents=True,exist_ok=True)
errors=[]
base=os.getenv('UX_TEST_URL','http://127.0.0.1:8768')
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,theme in [(320,'light'),(375,'dark'),(812,'light')]:
        ctx=browser.new_context(viewport={'width':width,'height':812})
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(base+'/#rankings');page.wait_for_load_state('networkidle')
        page.evaluate("() => {document.getElementById('period-picker').value='7';document.getElementById('period-picker').dispatchEvent(new Event('change'));}")
        page.wait_for_load_state('networkidle')
        page.wait_for_function("() => state.overview && document.getElementById('content').getAttribute('aria-busy')==='false'")
        expect(page.locator('.rank-movement.up').first).to_be_visible()
        expect(page.locator('.rank-movement.down').first).to_be_visible()
        expect(page.locator('.rank-movement.new').first).to_be_visible()
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        first=page.locator('.ranked-row').first
        assert '#1' in first.inner_text()
        assert 'Выше на' in first.locator('.rank-movement').get_attribute('aria-label')
        page.screenshot(path=str(out/f'rankings-{width}-{theme}.png'))
        page.get_by_role('group',name='Показатель рейтинга').get_by_role('button',name='Голосовые',exact=True).click()
        page.wait_for_load_state('networkidle')
        expect(page.locator('.rank-movement.up')).to_have_count(0)
        page.evaluate("() => {document.getElementById('period-picker').value='all';document.getElementById('period-picker').dispatchEvent(new Event('change'));}")
        expect(page.locator('.rank-comparison')).to_contain_text('нет предыдущего периода')
        expect(page.locator('.rank-movement')).to_have_count(0)
        page.goto(base+'/#chat/100/1000/content');page.wait_for_load_state('networkidle')
        for label in ['Подарки','Закрепления сообщений','Сообщения с оформлением']:
            expect(page.locator('.media-row').filter(has_text=label)).to_be_visible()
        for raw in ['pinned_message','rich_message']:
            assert raw not in page.locator('#content').inner_text()
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(out/f'media-labels-{width}-{theme}.png'))
        ctx.close()
    browser.close()
assert not errors,errors
print('Rankings and media labels: 3 viewports, light/dark, up/down/new, metric switch, all-time, localized media; JS errors: 0')
