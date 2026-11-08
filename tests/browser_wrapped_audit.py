"""The D5 link opens all-time, all-account Wrapped; Free gets an explicit gate."""
import json
import os
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from playwright.sync_api import sync_playwright,expect
from test_webapp import signed

PRO=os.getenv('WRAPPED_PRO_URL','http://127.0.0.1:8795')
FREE=os.getenv('WRAPPED_FREE_URL','http://127.0.0.1:8796')
OUT=Path('outputs/rationality-audit-20261108');OUT.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in [320,390,1100]:
        for base,plan in [(PRO,'pro'),(FREE,'free')]:
            ctx=browser.new_context(viewport={'width':width,'height':900},is_mobile=width<600,has_touch=width<600,reduced_motion='reduce')
            ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false,"theme":"dark","palette":"ocean"}\');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
            page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            page.route('https://telegram.org/**',lambda r:r.abort())
            if plan=='pro':
                previews=[]
                page.on('request',lambda r:previews.append(r.url) if '/api/cards/preview?' in r.url else None)
                page.goto(base+'/#analytics',wait_until='networkidle')
                page.locator('#content .hub-segments').wait_for()
                # Start in a narrow account/period before following the notification.
                with page.expect_response(lambda r:'/api/overview?' in r.url and 'account=100' in r.url):
                    page.evaluate("$('account').value='100';$('account').dispatchEvent(new Event('change'))")
                page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
                # Card creation has a documented one-second per-actor budget.
                page.wait_for_timeout(1100)
                page.evaluate("location.hash='cards/all'")
                expect(page.locator('#cards-sheet')).to_be_visible()
                page.wait_for_function("()=>$('card-preview').naturalWidth>0 && !$('card-preview').hidden && !$('cards-form').matches('[aria-busy=true]')")
                expect(page.locator('#card-period')).to_have_value('all')
                expect(page.locator('#card-account')).to_have_value('')
                expect(page.locator('#card-title')).to_have_value('Мой Nyan Wrapped')
                query=parse_qs(urlsplit(previews[-1]).query,keep_blank_values=True)
                assert query['period']==['all'] and query['account']==[''],query
                assert query['metric']==['messages'],query
                page.screenshot(path=str(OUT/f'wrapped-{width}.png'))
                if width==390:
                    # A separate direct link still opens the previous calendar month.
                    page.locator('#cards-sheet .sheet-close').click()
                    page.wait_for_timeout(1100)
                    page.evaluate("location.hash='cards/month'")
                    expect(page.locator('#cards-sheet')).to_be_visible()
                    expect(page.locator('#card-period')).to_have_value('month')
                    page.wait_for_function("()=>$('card-preview').naturalWidth>0 && !$('card-preview').hidden && !$('cards-form').matches('[aria-busy=true]')")
            else:
                page.goto(base+'/#cards/all',wait_until='networkidle')
                expect(page.locator('#data-sheet')).to_be_visible()
                expect(page.locator('#data-title')).to_have_text('Что откроет Pro')
                expect(page.locator('#cards-sheet')).to_be_hidden()
                page.screenshot(path=str(OUT/f'wrapped-free-{width}.png'))
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            print(f'{width}px {plan}: passed',flush=True)
            ctx.close()
    browser.close()
assert not errors,errors
(OUT/'wrapped-browser-results.json').write_text(json.dumps({'widths':[320,390,1100],'plans':['free','pro'],'page_errors':errors},indent=2),encoding='utf-8')
print('Wrapped: six viewport/plan cases and monthly link passed')
