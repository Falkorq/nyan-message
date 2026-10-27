"""Card assets: pending downloads, retry after error, exact nickname PNG."""
import hashlib,hmac,json,time,os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

base=os.getenv('UX_TEST_URL','http://127.0.0.1:8768')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/ux');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    ctx=browser.new_context(viewport={'width':375,'height':812},accept_downloads=True)
    ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':'dark','avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
    page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    page.route('https://telegram.org/**',lambda route:route.abort())
    plan=[(202,{'state':'loading_avatars','loaded':1,'total':3})]
    def preview(route):
        if plan:
            status,body=plan.pop(0)
            route.fulfill(status=status,content_type='application/json',body=json.dumps(body))
        else:route.continue_()
    page.route('**/api/cards/preview?**',preview)
    page.goto(base+'/#cards')
    expect(page.locator('#card-status')).to_contain_text('1 из 3',timeout=15000)
    expect(page.locator('#card-preview')).not_to_be_visible()
    expect(page.locator('#card-download')).to_be_disabled()
    expect(page.locator('#card-send')).to_be_disabled()
    expect(page.locator('#card-preview')).to_be_visible(timeout=15000)
    previous=page.locator('#card-preview').get_attribute('src')
    page.locator('.card-advanced summary').click()
    plan.append((503,{'error':'Не удалось загрузить все аватарки из Telegram. Повторите позже.'}))
    page.locator('#card-title').fill('ꪎꪝꪝᦔ')
    assert page.locator('#card-preview').get_attribute('src')==previous
    expect(page.locator('#card-error')).to_contain_text('Не удалось загрузить все аватарки',timeout=15000)
    expect(page.locator('#card-preview')).to_be_visible()
    expect(page.locator('#card-status')).to_contain_text('предыдущий вариант')
    expect(page.locator('#card-download')).to_be_disabled()
    page.locator('#card-create').click()
    expect(page.locator('#card-preview')).to_be_visible(timeout=15000)
    page.locator('.card-more summary').click()
    with page.expect_download() as download:page.locator('#card-download').click()
    download.value.save_as(out/'tai-nickname.png')
    assert not errors,errors
    ctx.close();browser.close()
print('Card assets: pending progress, disabled export, explicit photo error, successful retry and nickname PNG; JS errors: 0')
