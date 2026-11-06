"""Touch input, small screens and disk warning on synthetic local fixtures."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

base=os.environ['UX_TEST_URL']
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/phase6');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in (360,390,1100):
        ctx=browser.new_context(viewport={'width':width,'height':800},has_touch=True,is_mobile=width<760,reduced_motion='reduce')
        ctx.add_init_script('''window.Telegram={WebApp:{initData:AUTH,ready(){},expand(){},colorScheme:'dark',
            BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};'''.replace('AUTH',json.dumps(urlencode(fields))))
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(base+'/#chats');page.wait_for_load_state('networkidle')
        expect(page.locator('#content')).to_have_attribute('aria-busy','false')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        cdp=ctx.new_cdp_session(page)

        def swipe(locator,dx,dy,cancel=False):
            box=locator.bounding_box();x=box['x']+20;y=box['y']+box['height']/2
            cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x,'y':y}]})
            for i in range(1,9):
                cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x+dx*i/8,'y':y+dy*i/8}]})
                page.wait_for_timeout(18)
            cdp.send('Input.dispatchTouchEvent',{'type':'touchCancel' if cancel else 'touchEnd','touchPoints':[]})

        # Existing period sheet: short/canceled/horizontal gestures keep it open.
        page.evaluate("choiceSheet('period')")
        sheet=page.locator('#period-sheet');header=sheet.locator('.sheet-top')
        expect(sheet).to_be_visible()
        swipe(header,0,20);expect(sheet).to_be_visible()
        swipe(header,0,100,True);expect(sheet).to_be_visible()
        assert sheet.evaluate("e=>!e.style.transform && !e.classList.contains('sheet-dragging')")
        swipe(header,90,10);expect(sheet).to_be_visible()
        page.screenshot(path=str(out/f'sheet-{width}.png'))
        swipe(header,0,110);expect(sheet).not_to_be_visible()
        page.wait_for_function("() => !document.body.classList.contains('sheet-open')")

        # Delegated listener also handles dialogs created after app setup.
        page.evaluate("""() => {const d=document.createElement('dialog');d.id='gesture-fixture';d.className='sheet';
            d.innerHTML='<div class="sheet-top"><h2>Проверка жеста</h2><button>Кнопка</button></div><div style="height:120px">Содержимое</div>';
            document.body.append(d);d.showModal();}""")
        dynamic=page.locator('#gesture-fixture')
        swipe(dynamic.locator('button'),0,110);expect(dynamic).to_be_visible()
        swipe(dynamic.locator('.sheet-top'),0,110);expect(dynamic).not_to_be_visible()
        page.evaluate("document.getElementById('gesture-fixture').remove()")

        # Admin response is genuine; only disk quantities are synthetic to avoid a 6 GB file.
        def large_disk(route):
            response=route.fetch();data=response.json()
            data.update(storage_warning=True,storage_total_bytes=7*1024**3,wal_bytes=512*1024**2)
            route.fulfill(response=response,json=data)
        page.route('**/api/admin/operations?**',large_disk)
        page.goto(base+'/admin');page.wait_for_load_state('networkidle')
        page.get_by_role('button',name='Сервис',exact=True).click()
        expect(page.locator('#content')).to_contain_text('больше 6 ГБ')
        expect(page.locator('#content')).to_contain_text('WAL')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path=str(out/f'service-warning-{width}.png'),full_page=True)
        ctx.close()
    browser.close()
assert not errors,errors
print('PASS: native touch short/cancel/horizontal/close and dynamic sheets; 360/390/1100; admin >6 GiB warning')
