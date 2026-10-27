"""Conversion/retention UX acceptance on synthetic, authenticated fixtures."""
import copy
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

PRO=os.environ['UI_PRO_URL'];FREE=os.environ['UI_FREE_URL']
OUT=Path('outputs/journey-improvements-2026-10-27');OUT.mkdir(parents=True,exist_ok=True)
errors=[];checks=[]

def auth(actor=100):
    fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':actor})}
    secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
    fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
    return urlencode(fields)

def ready(page):page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")

def go(page,screen):
    page.evaluate('(screen)=>navigate(screen)',screen)
    page.wait_for_function("screen=>state.screen===screen&&$('content').getAttribute('aria-busy')==='false'",arg=screen)

def capture(page,name):
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),name
    page.screenshot(path=str(OUT/(name+'.png')),full_page=True)

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    api=p.request.new_context()
    models={}
    for base,actor in [(FREE,100),(FREE,500),(FREE,600),(FREE,700),(PRO,100)]:
        response=api.get(base+'/api/overview',headers={'Authorization':'tma '+auth(actor)})
        assert response.ok;models[(base,actor)]=response.json()

    def create(base=FREE,actor=100,width=390,theme='light',model=None):
        ctx=browser.new_context(viewport={'width':width,'height':712 if width==320 else 844},has_touch=True,is_mobile=True,reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme}))+');window.calls=[];window.Telegram={WebApp:{initData:'+json.dumps(auth(actor))+',ready(){},expand(){},isVersionAtLeast(){return false;},BackButton:{onClick(){},show(){},hide(){}},openTelegramLink(url){calls.push(["open",url])},close(){calls.push(["close"])},showAlert(text){calls.push(["alert",text])}}};')
        page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.route('**/api/avatars/*?**',lambda route:route.fulfill(status=204))
        data=copy.deepcopy(model or models[(base,actor)])
        page.route('**/api/overview?**',lambda route:route.fulfill(json=data))
        page.goto(base+'/#chats');page.wait_for_load_state('networkidle');ready(page)
        return ctx,page

    for width in (320,390):
        for theme in ('light','dark'):
            for actor,command,label in [(500,'connect','Подключить аккаунт в боте'),(600,'check','Проверить первое сообщение'),(700,'connect','Подключить аккаунт в боте')]:
                ctx,page=create(actor=actor,width=width,theme=theme)
                action=page.get_by_role('button',name=label,exact=True)
                assert action.bounding_box()['y']<page.locator('.free-summary').bounding_box()['y']
                rect=page.get_by_role('button',name='Посмотреть пример Pro',exact=True).bounding_box()
                assert rect['y']+rect['height']<page.locator('#navigation').bounding_box()['y'],(width,theme,actor,rect)
                capture(page,f'activation-{actor}-{width}-{theme}')
                action.click();assert page.evaluate('calls')==[['open',f'https://t.me/SyntheticNyanBot?start={command}'],['close']]
                ctx.close()
            ctx,page=create(width=width,theme=theme)
            page.get_by_role('button',name='Настроить уведомления',exact=True).click()
            expect(page.locator('#notify-edits')).to_be_enabled()
            assert page.evaluate('calls')==[]
            capture(page,f'connected-notifications-{width}-{theme}');ctx.close()
    checks.append('State-specific activation and visible Pro actions at 320/390, light/dark')

    paused=copy.deepcopy(models[(FREE,100)]);paused['connection_states'][0]['state']='paused'
    ctx,page=create(model=paused)
    page.get_by_role('button',name='Управлять сохранением в боте',exact=True).click()
    assert page.evaluate('calls')==[['open','https://t.me/SyntheticNyanBot?start=data'],['close']]
    ctx.close();checks.append('Paused collection routes to explicit management')

    # Confirmed notification preferences; focus assistance never changes filters.
    api.patch(FREE+'/api/preferences',headers={'Authorization':'tma '+auth()},data=json.dumps({'paused':False,'edits':True,'deletions':True,'peers':True,'own':False}))
    ctx,page=create();page.get_by_role('button',name='Настроить уведомления',exact=True).click()
    expect(page.locator('#notify-edits')).to_be_enabled()
    page.locator('#notify-edits').uncheck();page.locator('#notify-deletions').uncheck()
    expect(page.locator('#notification-summary')).to_contain_text('не выбраны события')
    expect(page.locator('#notify-enabled')).to_be_checked()
    page.locator('#notification-fix').click();assert page.evaluate('document.activeElement.id')=='notify-edits'
    expect(page.locator('#notify-edits')).not_to_be_checked()
    capture(page,'notifications-no-events')
    page.locator('#notify-edits').check();page.locator('#notify-peers').uncheck()
    expect(page.locator('#notification-summary')).to_contain_text('не выбраны авторы')
    page.locator('#notification-fix').click();assert page.evaluate('document.activeElement.id')=='notify-peers'
    expect(page.locator('#notify-peers')).not_to_be_checked()
    page.locator('#notify-enabled').uncheck();expect(page.locator('#notification-summary')).to_contain_text('на паузе')
    expect(page.locator('#notification-fix')).to_be_hidden();ctx.close()
    checks.append('Effective notification state and non-mutating recovery for empty event/author filters')

    for theme in ('light','dark'):
        paid=copy.deepcopy(models[(PRO,100)]);paid['membership']={'plan':'pro','pro_until':int(time.time())+3*86400,'complimentary':False}
        ctx,page=create(PRO,width=320,theme=theme,model=paid)
        expect(page.locator('.renewal-note')).to_be_visible()
        expect(page.get_by_role('button',name='Архив переписки',exact=True)).to_be_visible()
        go(page,'settings');expect(page.locator('#membership-status')).to_contain_text('Pro до')
        expect(page.locator('#membership-action')).to_have_text('Продлить Pro')
        page.locator('[data-settings-tab=data]').click()
        expect(page.locator('.connection-account')).to_have_count(2)
        expect(page.locator('#connection-settings')).to_contain_text('Личный')
        expect(page.locator('#connection-settings')).to_contain_text('Второй')
        expect(page.locator('#saving-status')).to_have_text('Активных подключений: 1 из 2')
        capture(page,'renewal-accounts-'+theme)
        page.locator('#membership-action').click();assert page.evaluate('calls.at(-1)')==['close']
        assert page.evaluate('calls[0]')==['open','https://t.me/SyntheticNyanBot?start=subscription']
        ctx.close()
    checks.append('Authoritative Pro expiry, visible renewal and named account states')

    gifted=copy.deepcopy(paid);gifted['membership']={'plan':'pro','complimentary':True,'pro_until':0}
    ctx,page=create(PRO,model=gifted);expect(page.locator('.renewal-note')).to_have_count(0)
    go(page,'settings');expect(page.locator('#membership-status')).to_contain_text('по приглашению')
    expect(page.locator('#membership-action')).to_have_text('Моя подписка');ctx.close()
    testing=copy.deepcopy(paid);testing['membership']['test_mode']=True
    ctx,page=create(PRO,model=testing);expect(page.locator('.renewal-note')).to_have_count(0)
    go(page,'settings');expect(page.locator('#membership-note')).to_contain_text('Тестовый тариф')
    expect(page.locator('#membership-action')).to_have_text('Моя подписка');ctx.close()
    expired=copy.deepcopy(models[(FREE,100)]);expired['membership']={'plan':'free','pro_until':int(time.time())-3600,'complimentary':False}
    ctx,page=create(model=expired);go(page,'settings')
    expect(page.locator('#membership-action')).to_have_text('Вернуть Pro')
    expect(page.locator('#membership-note')).to_contain_text('бесплатно')
    page.locator('[data-settings-tab=data]').click();page.locator('#settings-archive').click();ready(page)
    expect(page.locator('#content')).to_contain_text('Архив доступен в Pro');ctx.close()
    checks.append('Complimentary and expired plans have truthful actions; archive remains gated')

    ctx,page=create();held=[]
    page.route('**/api/preferences',lambda route:held.append(route) if route.request.method=='GET' else route.continue_())
    go(page,'settings');expect(page.locator('#notification-status')).to_have_text('Загружаем настройки…')
    expect(page.locator('#notify-edits')).to_be_disabled()
    assert held;held.pop().fulfill(status=503,json={'error':'Синтетическая ошибка загрузки'})
    expect(page.locator('#notification-retry')).to_be_visible()
    page.unroute('**/api/preferences');page.locator('#notification-retry').click()
    expect(page.locator('#notify-edits')).to_be_enabled();expect(page.locator('#notification-retry')).to_be_hidden()
    ctx.close();checks.append('Slow/failed settings load has feedback and a working retry')
    api.dispose();browser.close()

assert not errors,errors
(OUT/'journey-results.json').write_text(json.dumps({'checks':checks,'pageerrors':errors,'native_telegram_verified':False},ensure_ascii=False,indent=2),encoding='utf-8')
print(f'Journey UX: {len(checks)} scenario groups passed; no JS errors.')
