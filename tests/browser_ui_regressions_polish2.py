"""Regression checks for the six Nov 9 UI defects (synthetic fixture only).

Start with:
  PYTHONPATH=. python tests/browser_fixture.py --port 8799 --rankings --deep-data --cards --archive --combined
Then:
  PYTHONPATH=. python tests/browser_ui_regressions_polish2.py
"""
import hashlib
import hmac
import io
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv('UI_REGRESSION_URL', 'http://127.0.0.1:8799')
OUT = Path('outputs/ui-regressions-20261109')
OUT.mkdir(parents=True, exist_ok=True)
CHROME = os.getenv('UI_TEST_CHROME', r'C:\Program Files\Google\Chrome\Application\chrome.exe')
fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
AUTH = urlencode(fields)
PNG = io.BytesIO(); Image.new('RGB', (64, 64), 'red').save(PNG, format='PNG'); PNG = PNG.getvalue()
errors = []
results = []
stats_requests = []


def pace():
    while sum(stamp > time.monotonic() - 60 for stamp in stats_requests) > 12:
        time.sleep(1)


def init_script(theme='dark', avatars=False, safe=False):
    prefs = json.dumps({'theme': theme, 'avatars': avatars})
    script = ('localStorage.setItem("nyan-interface",' + json.dumps(prefs) + ');'
              'window.Telegram={WebApp:{initData:' + json.dumps(AUTH) + ',ready(){},expand(){},'
              'BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
    if safe:
        script += 'window.addEventListener("load",()=>{const r=document.documentElement.style;r.setProperty("--tg-safe-area-inset-top","20px");r.setProperty("--tg-safe-area-inset-bottom","12px");r.setProperty("--tg-content-safe-area-inset-top","8px");r.setProperty("--tg-content-safe-area-inset-bottom","16px");});'
    return script


def ready(page):
    page.wait_for_function("()=>document.querySelector('#content').getAttribute('aria-busy')==='false'")
    page.wait_for_load_state('networkidle')


def nav_geometry(page):
    return page.evaluate('''() => {
      const r = s => { const e=document.querySelector(s); if(!e) return null; const b=e.getBoundingClientRect(); return {top:+b.top.toFixed(1),bottom:+b.bottom.toFixed(1),height:+b.height.toFixed(1)}; };
      const nav=document.querySelector('.detail-navigation');
      return {scrollY:+scrollY.toFixed(1),header:r('#chat-context'),scope:r('.scope-bar'),nav:r('.detail-navigation'),
        body:r('#content > .view-body'),first:r('#content > .view-body > *'),position:nav?getComputedStyle(nav).position:null,
        top:nav?getComputedStyle(nav).top:null};
    }''')


def check_nav(page, label):
    data = nav_geometry(page)
    assert data['nav'] and data['body'] and data['first'], (label, data)
    assert data['position'] in ('relative', 'static'), (label, data)
    assert data['top'] in ('auto', '0px'), (label, data)
    assert data['nav']['top'] >= data['scope']['bottom'] - 1, (label, data)
    assert data['nav']['bottom'] <= data['body']['top'] + 1, (label, data)
    assert data['nav']['bottom'] <= data['first']['top'] + 1, (label, data)
    assert data['nav']['bottom'] <= data['nav']['top'] + data['nav']['height'] + 1, (label, data)
    return data


def contrast(rgb_a, rgb_b):
    def lum(rgb):
        value = [v / 255 for v in rgb[:3]]
        value = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in value]
        return .2126 * value[0] + .7152 * value[1] + .0722 * value[2]
    a, b = sorted((lum(rgb_a), lum(rgb_b)))
    return (b + .05) / (a + .05)


def rgb(text):
    text = text.strip()
    if text.startswith('#'):
        text = text.lstrip('#')
        if len(text) == 3:
            text = ''.join(ch * 2 for ch in text)
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    nums = [float(x) for x in __import__('re').findall(r'[\d.]+', text)[:3]]
    return tuple(round(x) for x in nums)


def selected_metrics(page, group_selector):
    return page.evaluate('''group => {
      const g=document.querySelector(group); if(!g)return {missing:true};
      const i=g.querySelector('.segment-indicator');
      const b=g.querySelector('[aria-pressed=true],[aria-selected=true]');
      if(!b)return {missing:false,hasSelected:false};
      const style=e=>getComputedStyle(e);
      return {missing:false,hasSelected:true,groupBg:style(g).backgroundColor, indicatorBg:i?style(i).backgroundColor:null,
        selectedBg:style(b).backgroundColor, selectedColor:style(b).color,
        indicatorOutline:i?style(i).outlineStyle:'none', indicatorOutlineWidth:i?style(i).outlineWidth:'0px',
        selectedOutline:style(b).outlineStyle, selectedOutlineWidth:style(b).outlineWidth,
        groupWidth:g.getBoundingClientRect().width};
    }''', group_selector)


def pointer_click(page, locator):
    # Trigger the real button click without Playwright's scroll-into-view,
    # which would move the page before the app captures its visual anchor.
    locator.evaluate('e=>e.click()')


def check_selected(page, group_selector, label, threshold=3):
    for _ in range(30):
        m = selected_metrics(page, group_selector)
        if m.get('hasSelected'):
            break
        page.wait_for_timeout(100)
    else:
        raise AssertionError((label, 'no selected control', m))
    fill = rgb(m['indicatorBg'] or m['selectedBg'])
    bg = rgb(m['groupBg'])
    text = rgb(m['selectedColor'])
    fill_ratio = contrast(fill, bg)
    text_ratio = contrast(text, fill)
    assert m['indicatorOutline'] == 'none' or m['indicatorOutlineWidth'] == '0px', (label, m)
    assert m['selectedOutline'] == 'none' or m['selectedOutlineWidth'] == '0px', (label, m)
    assert fill_ratio >= threshold, (label, 'fill', fill_ratio, m)
    assert text_ratio >= 4.5, (label, 'text', text_ratio, m)
    return {'label': label, 'fill': fill_ratio, 'text': text_ratio, **m}


def detail_page(page, chat=1000):
    page.goto(BASE + '/#chats', wait_until='networkidle')
    ready(page)
    page.locator('.chat-row').filter(has_text='Синтетический чат').first.click()
    page.wait_for_function("()=>state.selected && state.detail && document.querySelector('.detail-navigation')")
    ready(page)
    expect(page.locator('.detail-navigation')).to_be_visible()


def open_events(page):
    page.get_by_role('tab', name='Ритм и события').click()
    page.wait_for_function("()=>state.section==='activity' && document.querySelector('#detail-panel-activity') && !document.querySelector('#detail-panel-activity').hidden")
    ready(page)


def open_overview(page):
    page.get_by_role('tab', name='Обзор и медиа').click()
    page.wait_for_function("()=>state.section==='overview' && document.querySelector('#detail-panel-overview') && !document.querySelector('#detail-panel-overview').hidden && document.querySelector('.side-selector')")
    ready(page)


def with_context(browser, width, height, theme, avatars=False, safe=False):
    pace()
    ctx = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce')
    ctx.add_init_script(init_script(theme, avatars, safe))
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: stats_requests.append(time.monotonic()) if '/api/' in r.url and '/api/preferences' not in r.url and '/api/engagement' not in r.url else None)
    page.route('https://telegram.org/**', lambda r: r.abort())
    return ctx, page


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True)

    # 1, 2, 6, 4: detail flow geometry, anchor, footer, loading marks.
    for width, height, theme, safe in [(390, 844, 'dark', True), (390, 844, 'light', False),
                                       (320, 844, 'light', True), (320, 844, 'dark', False)]:
        ctx, page = with_context(browser, width, height, theme, avatars=True, safe=safe)
        held = []
        page.route('**/api/avatars/*?**', lambda r: r.fulfill(status=202, headers={'X-Avatar-State': 'pending', 'Retry-After': '3'}))
        detail_page(page)

        # Navigation must stay in flow at the top and at every scroll position.
        initial = check_nav(page, f'initial {width} {theme}')
        for fraction in (0, .25, .5, .9):
            page.evaluate('f=>scrollTo(0,(document.documentElement.scrollHeight-innerHeight)*f)', fraction)
            page.wait_for_timeout(60)
            check_nav(page, f'scroll {fraction} {width} {theme}')
        page.evaluate('scrollTo(0,0)')
        page.wait_for_timeout(60)

        # Retained navigation node must keep the same flow geometry after section updates.
        page.evaluate('window.savedNav=document.querySelector(".detail-navigation")')
        open_events(page)
        assert page.evaluate('window.savedNav===document.querySelector(".detail-navigation")')
        check_nav(page, f'events {width} {theme}')
        page.screenshot(path=str(OUT / f'detail-{width}-{theme}-{"safe" if safe else "plain"}.png'))
        open_overview(page)
        assert page.evaluate('window.savedNav===document.querySelector(".detail-navigation")')
        check_nav(page, f'overview-again {width} {theme}')

        # Author switch keeps the selector at the same viewport position through a delayed response.
        page.evaluate("scrollTo(0, document.querySelector('.side-selector').getBoundingClientRect().top+scrollY-180)")
        page.wait_for_timeout(100)
        before = page.evaluate("document.querySelector('.side-selector').getBoundingClientRect().top")
        page.route('**/api/chats/**', lambda r: held.append(r))
        pointer_click(page, page.locator('.side-selector').get_by_role('button', name='Собеседник', exact=True))
        page.wait_for_function("()=>document.querySelector('#content').getAttribute('aria-busy')==='true'")
        page.wait_for_timeout(120)
        during = page.evaluate("document.querySelector('.side-selector').getBoundingClientRect().top")
        assert abs(during - before) <= 3, (width, theme, before, during)
        assert page.locator('.side-selector button[aria-pressed=true]').inner_text() == 'Собеседник'
        assert held, 'author request was not issued'
        held[-1].continue_()
        ready(page)
        page.wait_for_function("()=>state.side==='p' && state.detail && document.querySelector('.side-selector')")
        after = page.evaluate("document.querySelector('.side-selector').getBoundingClientRect().top")
        assert abs(after - before) <= 4, (width, theme, before, after)
        assert page.evaluate("state.side==='p'")
        page.unroute('**/api/chats/**')

        # Fast author switching: oldest response must not win or leave stale presentation.
        page.evaluate('detailMemory.clear()')
        held2 = []
        page.route('**/api/chats/**', lambda r: held2.append(r))
        side_buttons = page.locator('.side-selector button')
        pointer_click(page, side_buttons.nth(1))
        pointer_click(page, side_buttons.nth(0))
        page.wait_for_function("()=>document.querySelector('#content').getAttribute('aria-busy')==='true'")
        for _ in range(30):
            if len(held2) >= 2:
                break
            page.wait_for_timeout(100)
        assert len(held2) >= 2, len(held2)
        assert page.locator('.side-selector button[aria-pressed=true]').inner_text() == 'Оба автора'
        held2[0].abort()
        held2[-1].continue_()
        ready(page)
        page.wait_for_function("()=>state.side==='both' && state.detail && document.querySelector('.side-selector')")
        assert page.evaluate("state.side==='both'")
        page.unroute('**/api/chats/**')

        # A failed switch reverts to the author whose data remains on screen.
        page.evaluate("detailMemory.clear()")
        page.evaluate("scrollTo(0, document.querySelector('.side-selector').getBoundingClientRect().top+scrollY-180)")
        page.wait_for_timeout(80)
        error_before = page.evaluate("document.querySelector('.side-selector').getBoundingClientRect().top")
        page.route('**/api/chats/**', lambda r: r.fulfill(status=503, json={'error': 'Синтетическая ошибка загрузки'}))
        pointer_click(page, page.locator('.side-selector').get_by_role('button', name='Ты', exact=True))
        page.wait_for_function("()=>document.querySelector('#status').dataset.error==='true' && document.querySelector('#content').getAttribute('aria-busy')==='false'")
        page.wait_for_function("()=>state.side==='both' && document.querySelector('.side-selector')")
        error_after = page.evaluate("document.querySelector('.side-selector').getBoundingClientRect().top")
        assert abs(error_after - error_before) <= 4, (width, theme, error_before, error_after)
        assert page.locator('.side-selector button[aria-pressed=true]').inner_text() == 'Оба автора'
        assert page.evaluate("state.detail && state.detail.coverage")
        page.unroute('**/api/chats/**')

        # Period switch keeps the current anchor instead of jumping to the top.
        page.evaluate("scrollTo(0, document.querySelector('.side-selector').getBoundingClientRect().top+scrollY-160)")
        page.wait_for_timeout(80)
        period_before = page.evaluate("document.querySelector('.side-selector').getBoundingClientRect().top")
        with page.expect_response(lambda r: '/api/chats/' in r.url and 'period=30' in r.url):
            page.evaluate("$('period-picker').value='30';$('period-picker').dispatchEvent(new Event('change'))")
        ready(page)
        page.wait_for_function("()=>state.period==='30' && state.detail && document.querySelector('.side-selector')")
        period_after = page.evaluate("()=>{const e=document.querySelector('.side-selector');return e?e.getBoundingClientRect().top:-999}")
        assert abs(period_after - period_before) <= 5, (width, theme, period_before, period_after)
        assert page.evaluate("state.period==='30'")

        # Loading marks: three dots in rounded badges, no vertical caret; accessible names stay.
        loading = page.evaluate('''() => {
          const host=brandLoading();host.id='probe-loading';document.body.append(host);
          const dots=host.querySelectorAll('.loading-dots>span');
          const dotStyle=dots[0]?getComputedStyle(dots[0]):null;
          const result={count:dots.length,caret:host.querySelectorAll('.loading-caret').length,
            role:host.getAttribute('role'),label:host.getAttribute('aria-label'),
            dotWidth:dotStyle?dotStyle.width:null,dotHeight:dotStyle?dotStyle.height:null};
          host.remove();return result;
        }''')
        assert loading['count'] == 3, loading
        assert loading['caret'] == 0, loading
        assert loading['role'] == 'status' and loading['label'] == 'Загружаем данные', loading
        if not page.locator('.avatar[data-avatar-state=pending]').count():
            page.get_by_role('button', name='Вернуться к чатам', exact=True).click()
            page.wait_for_function("()=>document.querySelector('.chat-row .avatar[data-avatar-state=pending]')")
        pending = page.evaluate('''() => {
          const e=document.querySelector('.avatar[data-avatar-state=pending]');if(!e)return null;
          const s=getComputedStyle(e,'::after');
          return {label:e.getAttribute('aria-label'),title:e.title,background:s.backgroundImage,
            content:s.content,width:s.width,height:s.height,radius:s.borderRadius};
        }''')
        assert pending, (width, theme, 'no pending avatar')
        assert 'загружается' in pending['label'].lower(), pending
        assert pending['background'].count('radial-gradient') >= 3, pending
        assert 'linear-gradient' not in pending['background'], pending
        assert pending['width'] == '20px' and pending['height'] == '14px' and pending['radius'] == '5px', pending
        assert pending['content'] not in ('"…"', "'…'"), pending

        ctx.close()
        results.append({'width': width, 'height': height, 'theme': theme, 'safe': safe, 'initial': initial})
        print(f'PASS layout/anchor/loading {width}px {theme} safe={safe}', flush=True)

    # 6: stacked info copy and compact footer on the events panel.
    for width, height, theme in [(390, 844, 'dark'), (320, 844, 'light')]:
        ctx, page = with_context(browser, width, height, theme, avatars=False)

        def chat_route(route):
            if '/api/chats/' in route.request.url:
                response = route.fetch()
                data = response.json()
                data.setdefault('coverage', {})['unknown'] = 4
                route.fulfill(status=response.status, json=data)
            else:
                route.continue_()

        page.route('**/api/chats/**', chat_route)
        detail_page(page)
        open_events(page)
        layout = page.evaluate('''() => {
          const note=document.querySelector('.info-note'),copy=note?.querySelector('.info-copy');
          const ps=copy?Array.from(copy.querySelectorAll('p')):[];
          const footer=document.querySelector('footer');
          return {notes:document.querySelectorAll('.info-note').length,copies:note?.querySelectorAll('.info-copy').length,
            paragraphs:ps.length,
            boxes:ps.map(p=>{const b=p.getBoundingClientRect();return {top:b.top,bottom:b.bottom,left:b.left,right:b.right,width:b.width}}),
            noteBottom:note?note.getBoundingClientRect().bottom:null,
            footerTop:footer?footer.getBoundingClientRect().top:null,
            scrollWidth:document.documentElement.scrollWidth,innerWidth};
        }''')
        assert layout['notes'] == 1 and layout['copies'] == 1, (width, theme, layout)
        assert layout['paragraphs'] >= 2, (width, theme, layout)
        assert layout['boxes'][1]['top'] >= layout['boxes'][0]['bottom'] - 1, (width, theme, layout)
        assert abs(layout['boxes'][0]['left'] - layout['boxes'][1]['left']) <= 1, (width, theme, layout)
        gap = layout['footerTop'] - layout['noteBottom']
        assert 0 <= gap <= 40, (width, theme, gap, layout)
        assert layout['scrollWidth'] <= layout['innerWidth'], layout
        page.evaluate('scrollTo(0,document.documentElement.scrollHeight)')
        page.screenshot(path=str(OUT / f'events-footer-{width}-{theme}.png'))
        ctx.close()
        results.append({'width': width, 'theme': theme, 'footer_gap': gap, 'paragraphs': layout['paragraphs']})
        print(f'PASS events footer {width}px {theme}', flush=True)

    # 5: selected controls use filled/tonal roles, no permanent outlines, focus ring survives.
    for width, theme in [(390, 'dark'), (390, 'light')]:
        ctx, page = with_context(browser, width, 844, theme, avatars=False)
        detail_page(page)
        checks = [check_selected(page, '.detail-navigation', f'detail-nav {width} {theme}')]
        page.locator('#detail-tab-activity').focus()
        page.keyboard.press('Shift+Tab')
        focus = page.evaluate('''() => {const e=document.querySelector('#detail-tab-overview');const s=getComputedStyle(e);return {visible:e.matches(':focus-visible'),style:s.outlineStyle,width:s.outlineWidth,color:s.outlineColor,bg:getComputedStyle(e.closest('.detail-navigation').querySelector('.segment-indicator')).backgroundColor};}''')
        assert focus['visible'] and focus['style'] != 'none' and float(focus['width'].replace('px', '')) >= 2, focus
        page.get_by_role('button', name='Вернуться к чатам', exact=True).click()
        ready(page)
        with page.expect_response(lambda r: '/api/overview' in r.url):
            page.locator('#navigation [data-screen=analytics]').click()
        ready(page)
        page.wait_for_function("()=>state.screen==='analytics' && document.querySelector('.hub-segments')")
        checks.append(check_selected(page, '.hub-segments', f'hub {width} {theme}'))
        assert page.locator('.data-table-action').first.evaluate('e=>getComputedStyle(e).borderTopWidth') == '0px'
        page.locator('#card-action').click()
        expect(page.locator('#cards-sheet')).to_be_visible()
        expect(page.locator('.choice-segments')).to_be_visible()
        assert page.locator('#card-period + .choice-trigger').evaluate('e=>getComputedStyle(e).borderTopWidth') == '0px'
        checks.append(check_selected(page, '.choice-segments', f'choice {width} {theme}'))
        page.locator('#cards-sheet .sheet-close').click()
        page.evaluate("location.hash='#archive/100/1000'")
        page.wait_for_function("()=>document.querySelector('.archive-filters .archive-filter[aria-pressed=true]')")
        page.wait_for_timeout(150)
        checks.append(check_selected(page, '.archive-filters:has(.archive-filter[aria-pressed=true])', f'archive-filter {width} {theme}'))
        # Token roles must remain distinguishable in every palette and both themes.
        palette_checks = []
        for palette in ('lavender', 'ocean', 'mint', 'rose', 'amber', 'graphite'):
            for color_theme in ('light', 'dark'):
                page.evaluate('([p,t])=>{preferences.palette=p;preferences.theme=t;applyPreferences()}', [palette, color_theme])
                page.wait_for_timeout(40)
                values = page.evaluate('''() => {const s=getComputedStyle(document.documentElement);const g=n=>s.getPropertyValue(n).trim();return {primary:g('--md-sys-color-primary'),onPrimary:g('--md-sys-color-on-primary'),surface:g('--md-sys-color-surface-container')};}''')
                fill_ratio = contrast(rgb(values['primary']), rgb(values['surface']))
                text_ratio = contrast(rgb(values['onPrimary']), rgb(values['primary']))
                assert fill_ratio >= 3, (palette, color_theme, values, fill_ratio)
                assert text_ratio >= 4.5, (palette, color_theme, values, text_ratio)
                palette_checks.append({'palette': palette, 'theme': color_theme, 'fill': fill_ratio, 'text': text_ratio})
        ctx.close()
        results.append({'width': width, 'theme': theme, 'selected': checks, 'palettes': palette_checks})
        print(f'PASS selected states {width}px {theme}', flush=True)

    # 3: ranking avatars start on first paint, retry pending, and use combined accounts.
    for width, theme in [(390, 'dark'), (320, 'light')]:
        ctx, page = with_context(browser, width, 844, theme, avatars=True)
        requests = []

        def avatar_route(route):
            url = route.request.url
            requests.append(url)
            count = sum(1 for item in requests if item == url)
            # Exhaust the first bounded polling round, then let the active-screen
            # retry schedule pick the image up without a reload.
            if count <= 9:
                route.fulfill(status=202, headers={'X-Avatar-State': 'pending', 'Retry-After': '1'})
            else:
                route.fulfill(status=200, headers={'X-Avatar-State': 'ready', 'Content-Type': 'image/png'}, body=PNG)

        page.route('**/api/avatars/*?**', avatar_route)
        page.goto(BASE + '/#chats', wait_until='networkidle')
        ready(page)
        with page.expect_response(lambda r: '/api/overview' in r.url):
            page.locator('#navigation [data-screen=analytics]').click()
        ready(page)
        page.wait_for_function("()=>state.screen==='analytics' && document.querySelector('.hub-segments')")
        image_requests_before = len(requests)
        page.get_by_role('group', name='Раздел аналитики').get_by_role('button', name='Рейтинги', exact=True).click()
        page.wait_for_function("()=>document.querySelector('.ranking-list')")
        page.wait_for_function("()=>document.querySelectorAll('.ranking-list .avatar.has-photo').length>=2", timeout=45000)
        rows = page.locator('.ranked-row')
        assert rows.count() >= 2, rows.count()
        photos = page.locator('.ranking-list .avatar.has-photo').count()
        assert photos >= 2, photos
        assert len(requests) > image_requests_before, (image_requests_before, len(requests))
        assert any('accounts=' in url and '100' in url and '101' in url for url in requests), requests[:5]
        assert all('no visible photo' not in (page.locator('.ranking-list .avatar').nth(i).get_attribute('aria-label') or '') for i in range(min(photos, 2)))
        page.screenshot(path=str(OUT / f'ranking-avatars-{width}-{theme}.png'))
        ctx.close()
        results.append({'width': width, 'theme': theme, 'ranking_photos': photos, 'avatar_requests': len(requests)})
        print(f'PASS ranking avatars {width}px {theme}: {photos} photos, {len(requests)} requests', flush=True)

    # 3b: replacing an avatar node must not lose its scheduled retry.
    ctx, page = with_context(browser, 390, 844, 'dark', avatars=True)
    calls = []

    def retry_route(route):
        if '/99123?' in route.request.url:
            calls.append(time.monotonic())
            if len(calls) <= 3:
                route.fulfill(status=503)
            else:
                route.fulfill(status=200, headers={'X-Avatar-State': 'ready', 'Content-Type': 'image/png'}, body=PNG)
        else:
            route.fulfill(status=200, headers={'X-Avatar-State': 'ready', 'Content-Type': 'image/png'}, body=PNG)

    page.route('**/api/avatars/*?**', retry_route)
    page.goto(BASE + '/#chats', wait_until='networkidle')
    ready(page)
    page.evaluate('''() => {const e=document.createElement('span');e.id='review-photo';e.className='avatar';
      Object.assign(e.dataset,{account:'100',chat:'99123',initial:'R'});e.textContent='R';
      Object.assign(e.style,{position:'fixed',top:'160px',left:'20px',width:'44px',height:'44px',zIndex:'9999'});
      document.body.append(e);observeAvatars();}''')
    page.wait_for_function("()=>document.querySelector('#review-photo').dataset.avatarState==='retry'", timeout=15000)
    before = len(calls)
    page.evaluate("()=>{const e=document.querySelector('#review-photo');const copy=e.cloneNode(true);copy.id='review-photo';e.replaceWith(copy);observeAvatars();}")
    page.wait_for_function("()=>document.querySelector('#review-photo').classList.contains('has-photo')", timeout=15000)
    assert len(calls) > before, (before, len(calls))
    expect(page.locator('#review-photo')).to_have_attribute('data-avatar-state', 'ready')
    ctx.close()
    results.append({'retry_after_node_replacement': len(calls)})
    print('PASS retry survives avatar node replacement', flush=True)

    # 3c: an explicit absence is cached, not polled again on every repaint.
    ctx, page = with_context(browser, 390, 844, 'dark', avatars=True)
    requests = []
    none_url = [None]

    def none_route(route):
        url = route.request.url
        requests.append(url)
        if none_url[0] is None:
            none_url[0] = url
        if url == none_url[0]:
            route.fulfill(status=204, headers={'X-Avatar-State': 'none'})
        else:
            route.fulfill(status=200, headers={'X-Avatar-State': 'ready', 'Content-Type': 'image/png'}, body=PNG)

    page.route('**/api/avatars/*?**', none_route)
    page.goto(BASE + '/#chats', wait_until='networkidle')
    ready(page)
    page.wait_for_function("()=>document.querySelector('.chat-row .avatar[data-avatar-state=none]')")
    absent = page.locator('.chat-row .avatar[data-avatar-state=none]').first
    expect(absent).to_have_attribute('aria-label', 'Нет доступной фотографии')
    first_count = sum(1 for url in requests if url == none_url[0])
    page.evaluate('render()')
    page.wait_for_timeout(700)
    second_count = sum(1 for url in requests if url == none_url[0])
    assert first_count == 1 and second_count == 1, (first_count, second_count, none_url[0])
    ctx.close()
    results.append({'permanent_none_requests': second_count})
    print('PASS permanent-none cache', flush=True)

    # 3d: a photo answered for the previous period must not appear in the new one.
    ctx, page = with_context(browser, 390, 844, 'dark', avatars=False)
    held = []

    def stale_route(route):
        if not held:
            held.append(route)
        else:
            route.fulfill(status=204, headers={'X-Avatar-State': 'none'})

    page.route('**/api/avatars/*?**', stale_route)
    page.goto(BASE + '/#chats', wait_until='networkidle')
    ready(page)
    page.locator('#navigation [data-screen=analytics]').click()
    ready(page)
    page.get_by_role('group', name='Раздел аналитики').get_by_role('button', name='Рейтинги', exact=True).click()
    page.wait_for_function("()=>document.querySelector('.ranking-list')")
    page.evaluate("preferences.avatars=true;observeAvatars()")
    for _ in range(30):
        if held:
            break
        page.wait_for_timeout(100)
    assert held, 'no avatar request to hold'
    page.evaluate("$('period-picker').value='30';$('period-picker').dispatchEvent(new Event('change'))")
    page.wait_for_function("()=>state.period==='30' && document.querySelector('#content').getAttribute('aria-busy')==='false' && document.querySelector('.ranking-list')")
    try:
        held[0].fulfill(status=200, headers={'X-Avatar-State': 'ready', 'Content-Type': 'image/png'}, body=PNG)
    except Exception:
        pass
    page.wait_for_timeout(800)
    photos = page.locator('.ranking-list .avatar.has-photo').count()
    assert photos == 0, photos
    ctx.close()
    results.append({'stale_period_photos': photos})
    print('PASS stale period avatar isolation', flush=True)

    browser.close()

assert not errors, errors
(OUT / 'browser-results.json').write_text(json.dumps({'checks': results, 'page_errors': errors}, ensure_ascii=False, indent=2), encoding='utf-8')
print(f'PASS: {len(results)} groups; navigation flow, scroll anchor, events footer, loading dots, selected fills, ranking avatars; no page errors', flush=True)
