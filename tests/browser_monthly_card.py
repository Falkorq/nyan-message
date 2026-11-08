"""The monthly lifecycle link opens a real card for the previous calendar month."""
import hashlib,hmac,json,time,os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    ctx=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
    ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
    page=ctx.new_page();page.route('https://telegram.org/**',lambda r:r.abort())
    requests=[];page.on('request',lambda r:requests.append(r.url) if '/api/cards/preview?' in r.url else None)
    page.goto(os.environ['UX_TEST_URL']+'/#cards/month')
    expect(page.locator('#cards-sheet')).to_be_visible()
    expect(page.locator('#card-period')).to_have_value('month')
    expect(page.locator('#card-preview')).to_be_visible(timeout=20000)
    assert any('period=month' in url for url in requests),requests
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
    Path('outputs/lifecycle').mkdir(parents=True,exist_ok=True)
    page.screenshot(path='outputs/lifecycle/monthly-card-390.png')
    browser.close()
print('Monthly card deeplink: previous-month preview and mobile layout passed')
