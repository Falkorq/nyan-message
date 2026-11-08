"""First Pro routes, one-time local flag and keyboard-accessible actions."""
import hashlib,hmac,json,time,os
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
base=os.environ['UX_TEST_URL']
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for choice in ['Найти удалённые','Собрать карточку','Обзор статистики']:
        ctx=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',initDataUnsafe:{user:{id:100}},ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.route('https://telegram.org/**',lambda r:r.abort())
        def overview(route):
            response=route.fetch();data=response.json();data.update(pro_onboarding_needed=True,membership={'plan':'pro'})
            route.fulfill(response=response,json=data)
        page.route('**/api/overview?*',overview)
        page.route('**/api/pro-onboarding',lambda r:r.fulfill(json={'show':True}))
        page.goto(base+'/#chats')
        expect(page.get_by_role('heading',name='Pro включён',exact=True)).to_be_visible()
        page.get_by_role('button',name=choice,exact=True).click()
        if choice=='Найти удалённые':
            expect(page.locator('#title')).to_have_text('Архив переписки')
            expect(page.locator('.archive-chat-row').first).to_be_visible()
        elif choice=='Собрать карточку':expect(page.locator('#cards-sheet')).to_be_visible()
        else:expect(page.locator('.analytics-hero')).to_be_visible()
        page.reload();page.wait_for_load_state('networkidle')
        expect(page.get_by_role('heading',name='Pro включён',exact=True)).to_have_count(0)
        ctx.close()
    browser.close()
print('Pro onboarding: all three routes and one-time display passed')
