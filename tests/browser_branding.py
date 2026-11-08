"""Supplied branding in the real Mini App, including slow/error boot paths."""
import json
import os
import re
from urllib.parse import parse_qs,urlsplit
from xml.etree import ElementTree
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from test_webapp import signed

BASE=os.environ['UX_TEST_URL']
OUT=Path(os.getenv('BRAND_ARTIFACT_DIR','outputs/branding-transparent-20261108/browser'));OUT.mkdir(parents=True,exist_ok=True)
errors=[];contrasts=[]


def luminance(rgb):
    values=[v/255 for v in rgb]
    values=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in values]
    return sum(v*w for v,w in zip(values,(.2126,.7152,.0722)))


def no_backplate(locator):
    styles=locator.evaluate('e=>{const s=getComputedStyle(e);return [s.backgroundColor,s.backgroundImage,s.boxShadow,s.borderTopWidth,s.borderRadius]}')
    assert styles==['rgba(0, 0, 0, 0)','none','none','0px','0px'],styles


for name in ('nyan-message-logo.svg','nyan-message-logo-light.svg','nyan-message-splash-mobile.svg','nyan-message-splash-desktop.svg'):
    svg=ElementTree.fromstring((Path('business_tools/web')/name).read_bytes())
    assert not any(e.tag.split('}')[-1] in ('rect','image') for e in svg.iter()),name
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in (320,390,1100):
        for theme in ('light','dark'):
            ctx=browser.new_context(viewport={'width':width,'height':844},reduced_motion='reduce')
            ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'avatars':False,'theme':theme}))+');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
            page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
            page.route('https://telegram.org/**',lambda route:route.abort())
            pending=[];page.route('**/api/overview?*',lambda route:pending.append(route))
            page.goto(BASE+'/#chats',wait_until='domcontentloaded')
            expect(page.locator('.brand-loading')).to_be_visible()
            visible_logo=page.locator('.brand-loading img:visible')
            expect(visible_logo).to_have_count(1)
            page.wait_for_function("()=>Array.from(document.querySelectorAll('.brand-loading img')).some(e=>getComputedStyle(e).display!=='none' && e.naturalWidth>0)")
            source=visible_logo.evaluate('e=>e.currentSrc')
            assert ('nyan-message-logo-light.svg' if theme=='light' else 'nyan-message-logo.svg') in source,source
            no_backplate(page.locator('.brand-loading'));no_backplate(page.locator('.brand-loading .brand-logo'))
            svg=ElementTree.fromstring(page.request.get(source).body())
            fills=set(e.get('fill') for e in svg.iter() if e.get('fill'))
            for palette in ('lavender','ocean','mint','rose','amber','graphite'):
                page.evaluate('value=>document.documentElement.dataset.palette=value',palette)
                background=page.locator('body').evaluate('e=>getComputedStyle(e).backgroundColor')
                bg=luminance([int(v) for v in re.findall(r'\d+',background)[:3]])
                for fill in fills:
                    fg=luminance([int(fill[i:i+2],16) for i in (1,3,5)])
                    ratio=(max(bg,fg)+.05)/(min(bg,fg)+.05)
                    assert ratio>=4.5,(theme,palette,fill,background,ratio)
                    contrasts.append(dict(theme=theme,palette=palette,ratio=round(ratio,2)))
            page.evaluate("document.documentElement.dataset.palette='lavender'")
            expect(page.locator('#status')).to_contain_text('Загружаем статистику')
            assert page.locator('.brand-picture img').evaluate('e=>getComputedStyle(e).transform')=='none'
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            page.screenshot(path=str(OUT/f'loading-{width}-{theme}.png'))
            page.unroute('**/api/overview?*')
            assert pending
            if width==320 and theme=='light':
                pending.pop().fulfill(status=503,content_type='application/json',body=json.dumps({'error':'Synthetic load failure'}))
                expect(page.locator('.brand-loading')).to_have_count(0)
                expect(page.locator('#status')).to_contain_text('Synthetic load failure')
                page.locator('#status').get_by_role('button',name='Повторить',exact=True).click()
            else:pending.pop().continue_()
            expect(page.locator('.chat-row').first).to_be_visible()
            expect(page.locator('.brand-loading')).to_have_count(0)
            assert '/nyan-icon.webp?v=20261108-rowheight1' in page.locator('.brand-picture img').get_attribute('src')
            page.screenshot(path=str(OUT/f'header-{width}-{theme}.png'))
            page.evaluate("navigate('info')")
            expect(page.locator('.brand-wordmark')).to_be_visible()
            page.wait_for_function("()=>Array.from(document.querySelectorAll('.brand-wordmark img')).some(e=>getComputedStyle(e).display!=='none' && e.naturalWidth>0)")
            no_backplate(page.locator('.brand-wordmark'));no_backplate(page.locator('.brand-wordmark .brand-logo'))
            # Switching the theme changes the visible variant without a reload.
            alternate='dark' if theme=='light' else 'light'
            page.evaluate('value=>theme(value)',alternate)
            expect(page.locator('.brand-wordmark .brand-logo-'+alternate)).to_be_visible()
            page.evaluate('value=>theme(value)',theme)
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            page.screenshot(path=str(OUT/f'about-{width}-{theme}.png'))
            if width==390 and theme=='dark':
                page.evaluate("navigate('settings')")
                page.get_by_role('button',name='Оформление',exact=True).click()
                expect(page.locator('#app-version')).to_have_text('Версия приложения: 20261108-rowheight1')
                page.evaluate("sessionStorage.setItem('cache-test-session','preserve');localStorage.setItem('cache-test-local','preserve')")
                requests=[];page.on('request',lambda r:requests.append(r.url))
                with page.expect_navigation(wait_until='domcontentloaded') as navigation:
                    page.get_by_role('button',name='Перезагрузить приложение',exact=True).click()
                response=navigation.value
                assert response and response.headers['cache-control']=='no-store, max-age=0, must-revalidate'
                query=parse_qs(urlsplit(page.url).query)
                assert query['app_version']==['20261108-rowheight1'] and query['_reload']
                assert urlsplit(page.url).fragment=='settings'
                page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
                assert page.evaluate("sessionStorage.getItem('cache-test-session')")== 'preserve'
                assert page.evaluate("localStorage.getItem('cache-test-local')")== 'preserve'
                assert page.locator('html').get_attribute('data-theme')=='dark'
                assert any('/app.js?' in url and 'reload='+query['_reload'][0] in url for url in requests)
                page.get_by_role('button',name='Оформление',exact=True).click()
                page.screenshot(path=str(OUT/'hard-reload-390-dark.png'))
            ctx.close();print(f'{width}px {theme}: transparent logo/loading, readable palettes, theme switching and boot completion passed',flush=True)
    browser.close()
assert not errors,errors
(OUT/'contrast.json').write_text(json.dumps({'minimum_ratio':min(c['ratio'] for c in contrasts),'samples':contrasts},indent=2),encoding='utf-8')
print('Branding: no backplates, contrast, all viewport/theme cases, error and retry passed; hard reload preserves route/session/preferences')
