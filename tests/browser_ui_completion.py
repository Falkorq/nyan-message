"""Synthetic local browser checks. Native Android/iOS transition is not proven.

Run with browser_fixture.py on 8765 (Pro) and 8769 (--free).
"""
import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

OUT=Path('outputs/journey-improvements-2026-10-27');OUT.mkdir(parents=True,exist_ok=True)
PRO=os.getenv('UI_PRO_URL','http://127.0.0.1:8765');FREE=os.getenv('UI_FREE_URL','http://127.0.0.1:8769')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
AUTH=urlencode(fields)
errors=[];results=[]

def settle(page):
    page.wait_for_function("() => document.querySelector('#content').getAttribute('aria-busy')==='false'")

def go(page,screen):
    page.evaluate('(screen)=>navigate(screen)',screen);settle(page)

def dock(page):
    page.wait_for_timeout(400)
    value=page.evaluate("""() => {
      const nav=$('navigation'),b=nav.querySelector('[aria-current=page]'),s=getComputedStyle(nav,'::before');
      const capsule=nav.getBoundingClientRect().left+parseFloat(s.left)+new DOMMatrix(s.transform).m41+parseFloat(s.width)/2;
      return {screen:b?.dataset.screen,delta:Math.abs(capsule-(b.getBoundingClientRect().left+b.offsetWidth/2)),index:nav.style.getPropertyValue('--dock-index')};
    }""")
    assert value['delta']<2,value
    return value

def create(browser,width=390,theme='light',motion='reduce',free=False,avatars=False,actor=100):
    fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':actor})}
    fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
    context=browser.new_context(viewport={'width':width,'height':712 if width==320 else 844},has_touch=True,is_mobile=True,color_scheme=theme,reduced_motion=motion)
    context.add_init_script("localStorage.setItem('nyan-interface',"+json.dumps(json.dumps({'theme':theme}))+');'+
        'window.nativeCalls=[];window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+
        ',ready(){},expand(){},isVersionAtLeast(){return false;},BackButton:{onClick(){},show(){},hide(){}},'+
        'openTelegramLink(url){nativeCalls.push(["open",url]);},close(){nativeCalls.push(["close"]);},showAlert(text){nativeCalls.push(["alert",text]);}}};')
    page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
    page.route('https://telegram.org/**',lambda route:route.abort())
    if not avatars:page.route('**/api/avatars/*?**',lambda route:route.fulfill(status=204,headers={'X-Avatar-State':'none'}))
    page.goto((FREE if free else PRO)+'/#chats');page.wait_for_load_state('networkidle');settle(page)
    return context,page

def snapshot(page,name):
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),name
    page.screenshot(path=str(OUT/(name+'.png')),full_page=True)

def geometry(row):
    return row.evaluate("""e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {width:r.width,height:r.height,x:r.x,radius:s.borderRadius,padding:s.padding,transform:s.transform,filter:s.filter};}""")

with sync_playwright() as playwright:
    browser=playwright.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in (() if os.getenv('UI_TARGETED_ONLY') else (320,390)):
        for theme in ('light','dark'):
            for motion in ('no-preference','reduce'):
                name=f'{width}-{theme}-{motion}'
                context,page=create(browser,width,theme,motion)
                expect(page.locator('.chat-row')).to_have_count(50)
                row=page.locator('.chat-row').nth(1);rect=row.bounding_box();before=geometry(row)
                session=context.new_cdp_session(page)
                x=rect['x']+40;y=rect['y']+rect['height']/2
                session.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x,'y':y}]})
                page.wait_for_timeout(500)
                assert geometry(row)==before,(name,before,geometry(row))
                assert row.evaluate("e=>e.classList.contains('row-pressed')")
                snapshot(page,'hold-'+name)
                for step in range(1,13):
                    session.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x,'y':y-step*12}]})
                    page.wait_for_timeout(20)
                session.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
                page.wait_for_timeout(250)
                assert geometry(row)==before,(name,'swipe geometry')
                assert not row.evaluate("e=>e.classList.contains('row-pressed')")
                assert page.evaluate('scrollY')>20,name+' native scrolling blocked'
                assert page.evaluate('location.hash')=='#chats'
                assert page.locator('.chat-row md-ripple').count()==0
                # Cancelled gesture must not open a row even if a click follows.
                row.dispatch_event('click',{'detail':1});assert page.evaluate('location.hash')=='#chats'
                row.scroll_into_view_if_needed();row.tap();settle(page)
                expect(page.locator('.conversation-summary')).to_be_visible()
                go(page,'analytics');page.locator('.skip-link').focus();page.keyboard.press('Enter')
                assert page.evaluate('location.hash')=='#analytics'
                assert page.evaluate("document.activeElement.id")=='content'
                go(page,'settings');expect(page.locator('#notify-edits')).to_be_enabled()
                page.locator('.skip-link').focus();page.keyboard.press('Enter')
                assert page.evaluate('location.hash')=='#settings'
                assert page.evaluate("document.activeElement.id")=='settings-page'
                snapshot(page,'pro-settings-'+name);context.close()
                context,page=create(browser,width,theme,motion,free=True)
                expect(page.locator('.free-summary .kpi')).to_have_count(3)
                expect(page.locator('.pro-features')).to_contain_text('Что откроет Pro')
                preview=page.get_by_role('button',name='Посмотреть пример Pro',exact=True)
                assert preview.bounding_box()['y']+preview.bounding_box()['height']<page.viewport_size['height']-76,(name,preview.bounding_box())
                expect(page.locator('.pro-feature-details')).not_to_have_attribute('open','')
                assert page.locator('.free-summary').bounding_box()['height']<130
                assert dock(page)['screen']=='analytics'
                snapshot(page,'free-'+name)
                page.get_by_role('button',name='Посмотреть пример Pro').click()
                expect(page.locator('#data-sheet')).to_contain_text('Вымышленный чат')
                snapshot(page,'pro-example-'+name);page.locator('#data-sheet .sheet-close').click()
                go(page,'info');expect(page.locator('#content')).to_contain_text('Правила расчёта')
                assert dock(page)['screen']=='settings'
                go(page,'archive');expect(page.locator('#content')).to_contain_text('Архив доступен в Pro')
                assert dock(page)['screen']=='analytics'
                snapshot(page,'free-archive-'+name)
                go(page,'settings');expect(page.locator('#notify-edits')).to_be_enabled()
                assert dock(page)['index']=='1'
                snapshot(page,'free-settings-'+name)
                context.close();results.append({'matrix':name,'hold_swipe_tap_free_pro':True})

    # Delay responses without blocking the browser; requests must be serialized.
    context,page=create(browser)
    go(page,'settings');expect(page.locator('#notify-edits')).to_be_enabled()
    page.locator('#notify-edits').set_checked(True);page.locator('#notify-deletions').set_checked(True)
    expect(page.locator('#notification-status')).not_to_have_text('Сохраняем…')
    held=[];patches=[]
    def preferences(route):
        if route.request.method!='PATCH':route.continue_();return
        patches.append(route.request.post_data_json)
        response=route.fetch();held.append((route,response))
    page.route('**/api/preferences',preferences)
    page.locator('#notify-edits').uncheck();page.locator('#notify-deletions').uncheck();page.locator('#notify-own').check();page.locator('#notify-own').uncheck()
    page.wait_for_timeout(250);assert len(patches)==1,patches
    for index in range(4):
        deadline=time.monotonic()+5
        while len(held)<index+1 and time.monotonic()<deadline:page.wait_for_timeout(50)
        assert len(held)==index+1,(index,patches,held)
        route,response=held[index];route.fulfill(response=response)
        if index<3:
            expect(page.locator('#notify-deletions')).not_to_be_checked()
    expect(page.locator('#notification-status')).to_have_text('Сохранено')
    server=page.request.get(PRO+'/api/preferences',headers={'Authorization':'tma '+AUTH}).json()
    for key,element in [('edits','notify-edits'),('deletions','notify-deletions'),('own','notify-own')]:
        assert page.locator('#'+element).is_checked()==server[key]
    page.unroute('**/api/preferences',preferences)
    failed=[]
    def fail_once(route):
        if route.request.method=='PATCH' and not failed:
            failed.append(route)
        else:route.continue_()
    page.route('**/api/preferences',fail_once)
    page.locator('#notify-edits').check();page.locator('#notify-deletions').check()
    deadline=time.monotonic()+5
    while not failed and time.monotonic()<deadline:page.wait_for_timeout(50)
    failed[0].fulfill(status=503,json={'error':'Синтетическая ошибка сохранения'})
    expect(page.locator('#notification-status')).to_contain_text('Синтетическая ошибка')
    expect(page.locator('#notify-edits')).not_to_be_checked();expect(page.locator('#notify-deletions')).to_be_checked()
    server=page.request.get(PRO+'/api/preferences',headers={'Authorization':'tma '+AUTH}).json()
    assert server['edits'] is False and server['deletions'] is True
    results.append({'serialized_preferences_and_independent_error':True})
    page.locator('[data-settings-tab=data]').click()
    page.evaluate("state.overview.bot_username='SyntheticNyanBot'")
    page.locator('#manage-data').click()
    assert page.evaluate('nativeCalls.slice(-2)')==[['open','https://t.me/SyntheticNyanBot?start=data'],['close']]
    page.evaluate('Telegram.WebApp.close=undefined;nativeCalls=[]')
    page.locator('#manage-data').click();assert page.evaluate('nativeCalls.map(x=>x[0])')==['open','alert']
    page.evaluate('Telegram.WebApp.openTelegramLink=()=>{throw Error("synthetic")};nativeCalls=[]')
    page.locator('#manage-data').click();assert page.evaluate('nativeCalls[0][0]')=='alert'
    page.evaluate('Telegram.WebApp.openTelegramLink=undefined;nativeCalls=[]')
    page.locator('#manage-data').click();assert page.evaluate('nativeCalls[0][0]')=='alert'
    page.evaluate('state.overview.bot_username=null;nativeCalls=[]')
    page.locator('#manage-data').click();assert page.evaluate('nativeCalls[0][0]')=='alert'
    context.close();results.append({'sdk_dispatch_close_and_fallbacks_only':True})

    # Free dock during a pending request, error, rapid route changes and plan changes.
    context,page=create(browser,free=True)
    pending=[]
    page.route('**/api/overview?**',lambda route:pending.append(route))
    page.evaluate("state.overviewAt=0;navigate('settings')")
    page.wait_for_timeout(450);assert dock(page)['index']=='1'
    pending.pop().fulfill(status=503,json={'error':'Синтетический сбой','code':'server_error'})
    settle(page);assert dock(page)['index']=='1'
    page.unroute('**/api/overview?**')
    page.evaluate("navigate('analytics');navigate('settings');navigate('analytics');navigate('settings')")
    settle(page);assert dock(page)['index']=='1'
    pro_data=page.request.get(PRO+'/api/overview',headers={'Authorization':'tma '+AUTH}).json()
    page.route('**/api/overview?**',lambda route:route.fulfill(json=pro_data))
    page.evaluate('state.overviewAt=0;void load()');settle(page)
    assert page.evaluate('document.documentElement.dataset.plan')=='pro'
    assert dock(page)['index']=='2'
    page.unroute('**/api/overview?**')
    # The server is Free again, while the browser still holds a Pro overview.
    page.evaluate("state.overviewAt=Date.now();state.overviewKey=params().toString();navigate('chats',{account_id:100,chat_id:1000})")
    settle(page);expect(page.locator('.free-summary .kpi')).to_have_count(3)
    assert page.evaluate('document.documentElement.dataset.plan')=='free'
    assert dock(page)['index']=='0'
    go(page,'settings');assert dock(page)['index']=='1';context.close()
    results.append({'free_dock_loading_error_rapid_plan_changes':True})

    # Two requests that never answer must release both browser slots by timeout.
    context,page=create(browser,avatars=True)
    # Start with photo-free responses before explicitly exercising the queue.
    page.route('**/api/avatars/*?**',lambda route:route.fulfill(status=204))
    page.wait_for_timeout(100);page.evaluate('avatarJobs.forEach(j=>j.controller.abort());avatarQueue=[];avatarMemory.clear()')
    page.unroute('**/api/avatars/*?**')
    requests=[]
    def stalls(route):
        requests.append(route)
        if len(requests)>2:route.fulfill(status=204,headers={'X-Avatar-State':'none'})
    page.route('**/api/avatars/*?**',stalls)
    page.evaluate('observeAvatars()')
    page.wait_for_function("() => Array.from(avatarMemory.values()).filter(x=>x.state==='retry').length>=2",timeout=10000)
    page.wait_for_function("() => Array.from(avatarMemory.values()).some(x=>x.state==='none')",timeout=5000)
    assert len(requests)>2
    for route in requests[:2]:route.abort()
    page.unroute('**/api/avatars/*?**',stalls)
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
    page.route('**/api/avatars/*?**',lambda route:route.fulfill(status=200,body=png,content_type='image/png',headers={'X-Avatar-State':'ready'}))
    page.evaluate('avatarMemory.clear();observeAvatars()')
    expect(page.locator('.avatar.has-photo').first).to_be_visible()
    page.unroute('**/api/avatars/*?**')
    page.route('**/api/avatars/*?**',lambda route:route.fulfill(status=503,json={'error':'synthetic'}))
    page.evaluate('avatarMemory.forEach(x=>x.until=0);observeAvatars()')
    page.wait_for_function("() => Array.from(avatarMemory.values()).some(x=>x.state==='retry' && x.blob)")
    expect(page.locator('.avatar.has-photo').first).to_be_visible()
    context.close();results.append({'avatar_timeouts_release_queue_and_keep_last_photo':True})
    browser.close()

assert not errors,errors
(OUT/('results-targeted.json' if os.getenv('UI_TARGETED_ONLY') else 'results.json')).write_text(json.dumps({'checks':results,'pageerrors':errors,'native_telegram_verified':False},ensure_ascii=False,indent=2),encoding='utf-8')
print(f'UI completion: {len(results)} scenarios passed; '+('targeted checks' if os.getenv('UI_TARGETED_ONLY') else '320/390, light/dark, motion/reduced')+'; no pageerrors.')
