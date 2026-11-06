"""A real local 403 must expose a useful Pro action, including on a small screen."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/subscription-gate')
out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for theme in ('light','dark'):
        context=browser.new_context(viewport={'width':360,'height':800},color_scheme=theme,reduced_motion='reduce')
        context.add_init_script('window.calls=[];window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+
            ',colorScheme:'+json.dumps(theme)+',ready(){},expand(){},close(){},openTelegramLink(url){calls.push(url)},'
            'BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=context.new_page()
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(os.getenv('UX_TEST_URL','http://127.0.0.1:8769')+'/')
        page.wait_for_load_state('networkidle')
        expect(page.locator('#title')).to_have_text('Статистика за 7 дней')
        result=page.evaluate("api('/api/archive',new URLSearchParams()).catch(error=>error.code)")
        assert result=='pro_required'
        expect(page.locator('#data-sheet')).to_be_visible()
        expect(page.locator('#data-title')).to_have_text('Что откроет Pro')
        action=page.locator('#data-sheet').get_by_role('button',name='Открыть подписку в боте',exact=True)
        expect(action).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path=str(out/f'pro-action-{theme}-360.png'),full_page=True)
        action.click()
        assert page.evaluate('calls')==['https://t.me/SyntheticNyanBot?start=subscription'], page.evaluate('({calls,bot:state.overview?.bot_username})')
        context.close()
    browser.close()
assert not errors,errors
print('Pro gate passed: authenticated 403, visible action, bot deep link, light/dark at 360 px.')
