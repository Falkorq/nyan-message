"""UI regressions from the Nov 8 export; uses browser_fixture.py, never live data.

PYTHONPATH=. python tests/browser_fixture.py --port 8793 --rankings --deep-data --cards --archive
PYTHONPATH=. python tests/browser_ui_regressions.py
"""
import json
import os
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from test_webapp import signed

BASE=os.getenv('UI_FIX_URL','http://127.0.0.1:8793')
OUT=Path('outputs/ui-fix-20261108')
OUT.mkdir(parents=True,exist_ok=True)
errors=[]
checks=[]
stats_requests=[]
http_errors=[]
TABS=[('summary','Общая сводка'),('mine','Твои цифры'),('rankings','Рейтинги')]
SETTINGS=[('notifications','Уведомления'),('data','Данные'),('appearance','Оформление')]
PALETTES=['lavender','ocean','mint','rose','amber','graphite']


def ready(page):
    page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
    page.wait_for_load_state('networkidle')
    page.evaluate('document.fonts.ready')


def bounded(page,group):
    # Wait for the animated indicator to reach its target.
    page.wait_for_timeout(330)
    geometry=group.evaluate('''e=>{
      const g=e.getBoundingClientRect(),i=e.querySelector('.segment-indicator').getBoundingClientRect();
      const b=e.querySelector('[aria-pressed=true]').getBoundingClientRect();
      return {inside:i.top>=g.top && i.bottom<=g.bottom+1 && i.left>=g.left-1 && i.right<=g.right+1,
        matches:Math.abs(i.left-b.left)<1 && Math.abs(i.width-b.width)<1 && Math.abs(i.height-b.height)<1};
    }''')
    assert geometry['inside'] and geometry['matches'],geometry
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'), 'Horizontal overflow'
    for b in group.get_by_role('button').all():
        assert b.evaluate('''e=>{const r=e.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return hit && e.contains(hit);}'''), 'Tab click intercepted'


def analytics(page,key):
    group=page.locator('#content .hub-segments')
    group.get_by_role('button',name=dict(TABS)[key],exact=True).click()
    expect(group.locator('[aria-pressed=true]')).to_have_count(1)
    expect(page.locator('.analytics-content')).to_have_count(1)
    region=page.get_by_role('region',name=dict(TABS)[key],exact=True)
    expect(region).to_be_visible()
    expect(page.locator('.analytics-hero')).to_have_count(1 if key=='summary' else 0)
    expect(page.locator('#ranking-list')).to_have_count(1 if key=='rankings' else 0)
    expect(page.locator('.kpi-label',has_text='Твоих сообщений')).to_have_count(1 if key=='mine' else 0)
    # Every rendered analytics block belongs to the one current region.
    assert page.locator('#content .panel').count()==region.locator('.panel').count()
    bounded(page,group)


def settings(page,key):
    group=page.locator('#settings-segments .hub-segments')
    group.get_by_role('button',name=dict(SETTINGS)[key],exact=True).click()
    expect(group.locator('[aria-pressed=true]')).to_have_count(1)
    for panel,_ in SETTINGS:
        expect(page.locator(f'[data-settings-panel={panel}]')).to_be_visible() if panel==key else expect(page.locator(f'[data-settings-panel={panel}]')).to_be_hidden()
    bounded(page,group)


def bottom_clear(page):
    page.evaluate('scrollTo(0,document.documentElement.scrollHeight)')
    last=page.locator('#settings-sheet [data-settings-panel]:not([hidden]) button:visible, #settings-sheet [data-settings-panel]:not([hidden]) input:visible').last
    nav=page.locator('#navigation').bounding_box()
    box=last.bounding_box()
    assert box['y']+box['height']<=nav['y'],(box,nav)
    page.evaluate('scrollTo(0,0)')


with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    cases=[(320,True),(360,True),(390,True),(430,True),(1100,False),(360,False)]
    if os.getenv('UI_FIX_DESKTOP_ONLY'):
        cases=[(360,False)]
    for width,mobile in cases:
        # All contexts share fixture owner 1. Leave enough of its real
        # 40 requests/minute budget for one scenario; do not disable the guard.
        while sum(stamp>time.monotonic()-60 for stamp in stats_requests)>14:
            time.sleep(.5)
        ctx=browser.new_context(viewport={'width':width,'height':844},is_mobile=mobile,has_touch=mobile)
        ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false,"theme":"dark","palette":"ocean"}\');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page()
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda r:stats_requests.append(time.monotonic()) if '/api/' in r.url and not any(path in r.url for path in ['/api/preferences','/api/engagement']) else None)
        page.on('response',lambda r:http_errors.append(f'{r.status}: {r.url}') if r.status>=400 else None)
        page.route('https://telegram.org/**',lambda r:r.abort())
        page.goto(BASE+'/#analytics',wait_until='networkidle')
        ready(page)
        period=page.locator('#period-picker').input_value()
        # Repeated and rapid switching used to accumulate all the sections.
        for key in ['mine','rankings','summary','rankings','mine','summary']:
            analytics(page,key)
            expect(page.locator('#period-picker')).to_have_value(period)
        page.locator('#content .hub-segments button').first.focus()
        page.keyboard.press('Tab')
        expect(page.get_by_role('button',name='Твои цифры',exact=True)).to_be_focused()
        page.keyboard.press('Enter')
        expect(page.locator('.analytics-content')).to_have_attribute('aria-label','Твои цифры')
        page.evaluate("for(const b of document.querySelectorAll('#content .hub-segments button'))b.click()")
        analytics(page,'rankings')
        with page.expect_response(lambda r:'/api/overview?' in r.url and 'period=30' in r.url):
            page.evaluate("$('period-picker').value='30';$('period-picker').dispatchEvent(new Event('change'))")
        ready(page)
        expect(page.locator('.analytics-content')).to_have_attribute('aria-label','Рейтинги')
        expect(page.locator('#period-picker')).to_have_value('30')
        # The title must be a whole word on one line.
        assert page.locator('#title').evaluate("e=>e.getBoundingClientRect().height<=parseFloat(getComputedStyle(e).lineHeight)+1")
        expect(page.locator('#scope-caption')).to_be_hidden()
        for key,_ in TABS:
            analytics(page,key)
            if width in [320,390]:
                page.screenshot(path=str(OUT/f'analytics-{key}-{width}.png'))

        page.locator('#navigation [data-screen=settings]').click()
        ready(page)
        for palette in PALETTES:
            settings(page,'appearance')
            page.locator(f'input[name=palette][value={palette}]').check()
            page.evaluate('scrollTo(0,0)')
            expect(page.locator('html')).to_have_attribute('data-palette',palette)
            for key,_ in SETTINGS:
                settings(page,key)
                bottom_clear(page)
                if palette=='ocean' and width in [320,390]:
                    page.screenshot(path=str(OUT/f'settings-{key}-{width}.png'),full_page=True)
            checks.append(f'{width}px dark {palette}: 3 settings panels, indicator, hits, bottom scroll')

        if width==390:
            settings(page,'appearance')
            page.locator('#setting-theme').select_option('light',force=True)
            expect(page.locator('html')).to_have_attribute('data-theme','light')
            for palette in PALETTES:
                settings(page,'appearance')
                page.locator(f'input[name=palette][value={palette}]').check()
                page.evaluate('scrollTo(0,0)')
                for key,_ in SETTINGS:
                    settings(page,key);bottom_clear(page)
                checks.append(f'390px light {palette}: 3 settings panels')
            settings(page,'appearance')
            page.locator('#setting-theme').select_option('dark',force=True)

        # Leave final screenshots in the Ocean palette from the report.
        settings(page,'appearance')
        page.locator('input[name=palette][value=ocean]').check()
        page.evaluate('scrollTo(0,0)')
        page.emulate_media(reduced_motion='reduce')
        assert page.locator('#settings-segments .segment-indicator').evaluate('e=>getComputedStyle(e).transitionDuration')=='0s'

        # If relative/sticky positioning is unsupported, the grid still contains the indicator.
        page.add_style_tag(content='.hub-segments{position:static!important;transform:none!important}')
        for key,_ in SETTINGS:
            settings(page,key)
        page.get_by_role('button',name='Данные',exact=True).focus()
        page.keyboard.press('Tab')
        expect(page.get_by_role('button',name='Оформление',exact=True)).to_be_focused()
        assert page.get_by_role('button',name='Оформление',exact=True).evaluate("e=>getComputedStyle(e).outlineStyle!=='none'")
        # The Material ripple is the extra hover capsule from the reference image.
        assert page.locator('#settings-segments button').last.evaluate("e=>getComputedStyle(e).getPropertyValue('--md-ripple-hover-opacity').trim()")=='0'

        # Emulated Telegram safe areas and a short/rotated viewport.
        page.add_style_tag(content=':root{--tg-safe-area-inset-top:20px;--tg-safe-area-inset-bottom:12px;--tg-content-safe-area-inset-bottom:16px}')
        page.set_viewport_size({'width':width,'height':540})
        settings(page,'data');bottom_clear(page)
        assert page.locator('#navigation').bounding_box()['y']+64<=540-28
        page.set_viewport_size({'width':width,'height':844})

        page.evaluate("navigate('chats')")
        ready(page)
        with page.expect_response(lambda r:'/api/chats/' in r.url):
            page.locator('.chat-row').first.click()
        ready(page)
        expect(page.locator('#scope-caption')).to_be_hidden()
        for key,label in [('activity','Ритм и события'),('overview','Обзор и медиа'),('activity','Ритм и события'),('overview','Обзор и медиа')]:
            # A hash navigation starts on a later event-loop turn. Wait for its
            # response before checking idle, otherwise the previous panel can
            # still be visible just before the new load clears it.
            section='words' if key=='overview' else key
            with page.expect_response(lambda r:'/api/chats/' in r.url and f'section={section}' in r.url):
                page.get_by_role('tab',name=label).click()
            ready(page)
            expect(page.locator('[role=tabpanel]:not([hidden])')).to_have_count(1)
            expect(page.locator('[role=tab][aria-selected=true]')).to_have_count(1)
            expect(page.locator(f'#detail-panel-{key}')).to_be_visible()
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        # The period follows the header directly, with no placeholder copy row.
        gap=page.locator('.scope-bar').evaluate("e=>e.getBoundingClientRect().top-document.querySelector('#chat-context').getBoundingClientRect().bottom")
        assert gap<24,gap
        with page.expect_response(lambda r:'/api/chats/' in r.url and 'period=7' in r.url):
            page.evaluate("$('period-picker').value='7';$('period-picker').dispatchEvent(new Event('change'))")
        ready(page)
        expect(page.locator('#detail-panel-overview')).to_be_visible()
        expect(page.locator('#period-picker')).to_have_value('7')
        if width in [320,390]:
            page.evaluate('scrollTo(0,0)')
            page.screenshot(path=str(OUT/f'profile-{width}.png'))
        page.get_by_role('tab',name='Обзор и медиа').focus()
        page.keyboard.press('ArrowRight')
        with page.expect_response(lambda r:'/api/chats/' in r.url and 'section=activity' in r.url):
            page.keyboard.press('Enter')
        ready(page)
        expect(page.locator('#detail-panel-activity')).to_be_visible()
        checks.append(f'{width}px: analytics repeat/rapid/keyboard + period, profile panels + keyboard + compact header, safe areas/540px')
        print(f'Completed {width}px {"touch" if mobile else "desktop"}',flush=True)
        ctx.close()
    browser.close()

assert not errors,errors
assert not http_errors,http_errors
(OUT/'browser-results.json').write_text(json.dumps({'checks':checks,'page_errors':errors,'http_errors':http_errors},ensure_ascii=False,indent=2),encoding='utf-8')
print(f'Passed: {len(checks)} groups, 5 widths + narrow desktop, 6 palettes, dark/light, no page errors')
