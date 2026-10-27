"""Floating dock geometry, spring feedback and motion preferences; synthetic only."""
import hashlib,hmac,json,time,os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/redesign');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv('UX_BROWSER_PATH',r'C:\Program Files\Google\Chrome\Application\chrome.exe'),headless=True)
    for width,theme,motion in [(375,'dark','no-preference'),(320,'light','reduce')]:
        ctx=browser.new_context(viewport={'width':width,'height':812},reduced_motion=motion)
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda r:r.abort())
        page.goto(os.getenv('UX_TEST_URL','http://127.0.0.1:8768')+'/#chats')
        expect(page.locator('.chat-row').first).to_be_visible(timeout=15000)
        assert page.locator('.chat-row').first.evaluate('e=>getComputedStyle(e).borderTopWidth')=='0px'
        dock=page.locator('#navigation')
        assert dock.evaluate('e=>{const r=e.getBoundingClientRect();return r.left>=16 && r.right<=innerWidth-16 && r.bottom<=innerHeight-10 && r.height===64}')
        page.locator('#navigation [data-screen=analytics]').click()
        expect(page.locator('#navigation [data-screen=analytics]')).to_have_attribute('aria-current','page')
        assert dock.evaluate("e=>getComputedStyle(e).getPropertyValue('--dock-index').trim()")=='1'
        assert dock.evaluate("e=>getComputedStyle(e,'::before').transform")!='none'
        icon=page.locator('#navigation [aria-current=page] .nav-indicator')
        assert icon.evaluate('e=>getComputedStyle(e).animationName')=='none'
        for key in ('settings','chats','analytics'):
            page.locator(f'#navigation [data-screen={key}]').click()
            expect(page.locator(f'#navigation [data-screen={key}]')).to_have_attribute('aria-current','page')
        page.evaluate("() => Promise.all(document.querySelector('#navigation').getAnimations({subtree:true}).map(a=>a.finished.catch(()=>{})))")
        expect(page.locator('.analytics-hero')).to_be_visible(timeout=15000)
        assert page.locator('#navigation .nav-indicator').evaluate_all('els=>els.every(e=>e.getAnimations({subtree:true}).length===0)')
        assert page.locator('#navigation button').evaluate_all('els=>els.every(e=>e.getBoundingClientRect().height>=48)')
        page.screenshot(path=str(out/f'floating-dock-{width}.png'))
        if motion=='no-preference':
            page.evaluate("() => {preferences.motion='off';applyPreferences();}")
            page.locator('#navigation [data-screen=chats]').click()
            assert dock.evaluate('e=>e.getAnimations({subtree:true}).length')==0
            assert dock.evaluate("e=>getComputedStyle(e,'::before').transitionDuration")=='0s'
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        ctx.close()
    browser.close()
assert not errors,errors
print('Dock: floating geometry, moving capsule, stable icons, rapid switching, reduced motion, motion off; no borders/overflow/JS errors')
