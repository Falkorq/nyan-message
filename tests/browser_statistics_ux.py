"""First-screen value, adaptive/manual periods, archive entry and focus behavior."""
import hashlib,hmac,json,time,os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect
from browser_common import launch_browser, artifact_dir

fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=artifact_dir('statistics-ux')
errors=[]
with sync_playwright() as p:
    browser=launch_browser(p)
    for width in [320,390,1100]:
        ctx=browser.new_context(viewport={'width':width,'height':844},reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.route('https://telegram.org/**',lambda r:r.abort())
        page.goto(os.environ['UX_TEST_URL']+'/app#chats')
        row_sel='#desktop-chat-list .chat-row' if width>=1024 else '.chat-row'
        list_scope=page.locator('#desktop-chat-list' if width>=1024 else '#content')
        expect(page.locator(row_sel).first).to_be_visible()
        expect(page.locator('#period-picker')).to_have_value('all')
        expect(list_scope.locator('.list-count')).to_contain_text('чат')
        # The "За вчера" stripe is deliberately absent: it duplicates bot notifications.
        assert page.locator('.event-summary').count()==0
        page.screenshot(path=str(out/f'chats-{width}.png'))
        if width>=1024:
            page.locator('#desktop-navigation [data-screen=archive]').click()
        else:
            page.get_by_role('button',name='Архив переписки',exact=True).first.click()
        expect(page.locator('#title')).to_have_text('Архив переписки')
        page.evaluate("navigate('chats')")
        expect(page.locator(row_sel).first).to_be_visible()
        page.evaluate("$('period-picker').value='30';$('period-picker').dispatchEvent(new Event('change'))")
        expect(page.locator('#period-picker')).to_have_value('30')
        search=list_scope.get_by_role('searchbox',name='Поиск по чатам')
        with page.expect_response(lambda r:'/api/overview?' in r.url and 'q=' in r.url):
            search.fill('Синтетический')
            page.locator('#title').click()
        expect(list_scope.get_by_role('searchbox',name='Поиск по чатам')).not_to_be_focused()
        expect(page.locator('#period-picker')).to_have_value('30')
        page.evaluate("state.search='';state.analyticsView='rankings';state.rank='deleted';state.overviewAt=0;navigate('analytics')")
        expect(page.locator('.ranked-row').first).to_be_visible()
        page.locator('.ranked-row').first.click()
        expect(page.locator('#subtitle')).to_have_text('Архив переписки')
        expect(page.get_by_role('button',name='Удалённые',exact=True)).to_have_attribute('aria-pressed','true')
        assert '/archive/' in page.url or '#archive/' in page.url
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        ctx.close()
    browser.close()
assert not errors,errors
print('Statistics UX: first-screen value, period choice, archive/ranking paths and search focus passed')
