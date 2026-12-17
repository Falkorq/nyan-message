"""Focused browser acceptance for the 2026-11-09 tester videos.

Runs one case at a time so a failed area can be repeated without the rest:

  PYTHONPATH=. python tests/browser_fixture.py --port 8799 --rankings --deep-data --cards --archive --combined
  PYTHONPATH=. python tests/browser_tester_feedback_20261109.py --case nav
  PYTHONPATH=. python tests/browser_tester_feedback_20261109.py --case keyboard
  PYTHONPATH=. python tests/browser_tester_feedback_20261109.py --case touch
  PYTHONPATH=. python tests/browser_tester_feedback_20261109.py --case card

The fixture and all photos are synthetic. Native Android keyboard behaviour
cannot be reproduced here; viewport resize checks the layout contract only.
"""
import argparse
import base64
import hashlib
import hmac
import io
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding='utf-8')
BASE = os.getenv('UI_REGRESSION_URL', 'http://127.0.0.1:8799')
CHROME = os.getenv('UI_TEST_CHROME', r'C:\Program Files\Google\Chrome\Application\chrome.exe')
OUT = Path('outputs/tester-feedback-20261109')
OUT.mkdir(parents=True, exist_ok=True)
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lKDlSAAAAABJRU5ErkJggg==')
errors = []
results = []
requests = []


def auth_header():
    fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
    secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
    fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


AUTH = auth_header()


def init_script(theme='light', avatars=True, safe=True):
    prefs = json.dumps({'theme': theme, 'avatars': avatars})
    script = ('localStorage.setItem("nyan-interface",' + json.dumps(prefs) + ');'
              'window.Telegram={WebApp:{initData:' + json.dumps(AUTH) + ',ready(){},expand(){},'
              'BackButton:{onClick(f){window.__telegramBack=f},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
    if safe:
        script += ('window.addEventListener("load",()=>{const r=document.documentElement.style;'
                   'r.setProperty("--tg-safe-area-inset-top","20px");r.setProperty("--tg-content-safe-area-inset-top","56px");'
                   'r.setProperty("--tg-safe-area-inset-bottom","12px");r.setProperty("--tg-content-safe-area-inset-bottom","16px");});')
    return script


def wait(page, expression, timeout=20, label=None):
    for _ in range(int(timeout * 10)):
        if page.evaluate(expression):
            return
        page.wait_for_timeout(100)
    raise AssertionError(label or expression)


def ready(page):
    wait(page, "document.querySelector('#content').getAttribute('aria-busy')==='false'", label='content ready')


def context(browser, width, height, theme, avatars=True, safe=True, touch=False):
    ctx = browser.new_context(viewport={'width': width, 'height': height}, has_touch=touch, is_mobile=touch)
    ctx.add_init_script(init_script(theme, avatars, safe))
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: requests.append(r.url) if '/api/' in r.url else None)
    page.route('https://telegram.org/**', lambda r: r.abort())
    return ctx, page


def open_cards(page):
    page.goto(BASE + '/#cards', wait_until='load')
    wait(page, "document.querySelector('#cards-sheet').open && document.querySelector('#card-title')", label='cards sheet')
    page.wait_for_timeout(500)


def card_geometry(page):
    return page.evaluate('''() => {
      const pick=s=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();
        return {top:+b.top.toFixed(1),bottom:+b.bottom.toFixed(1),height:+b.height.toFixed(1)}};
      const title=document.querySelector('#card-title');
      return {open:document.querySelector('#cards-sheet').open, active:document.activeElement?.id,
        viewportHeight:innerHeight, visual:parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--visual-height')),
        sheet:pick('#cards-sheet'),scroll:pick('.cards-scroll'),footer:pick('.cards-export, .card-export'),title:pick('#card-title'),
        advanced:document.querySelector('.card-advanced').open, value:title.value, errors:[]};
    }''')


def nav_case(browser):
    ctx, page = context(browser, 390, 844, 'dark', avatars=True, safe=True)
    page.route('**/api/avatars/*?**', lambda r: r.fulfill(status=200, headers={'X-Avatar-State': 'ready', 'Content-Type': 'image/png'}, body=PNG))
    page.goto(BASE + '/#chats', wait_until='load')
    ready(page)
    page.locator('#navigation [data-screen=analytics]').click()
    wait(page, "state.screen==='analytics' && document.querySelector('.hub-segments')")
    page.locator('.hub-segments button').filter(has_text='Рейтинги').click()
    wait(page, "state.analyticsView==='rankings' && document.querySelector('.ranking-list')")
    page.evaluate("$('period-picker').value='7';$('period-picker').dispatchEvent(new Event('change'))")
    wait(page, "state.period==='7' && document.querySelector('.ranking-list')")
    page.evaluate("()=>{const s=document.querySelector('.ranking-metric select');s.value='peer_messages';s.dispatchEvent(new Event('change'))}")
    wait(page, "state.rank==='peer_messages' && document.querySelector('.ranking-list')")
    ready(page)
    page.evaluate("()=>{const rows=document.querySelectorAll('.ranking-list .ranked-row');rows[Math.min(5,rows.length-1)].scrollIntoView({block:'center'})}")
    page.wait_for_timeout(120)
    origin = page.evaluate('''() => ({scrollY:+scrollY.toFixed(1),period:state.period,rank:state.rank,view:state.analyticsView,
      account:$('account').value,safe:parseFloat(getComputedStyle(document.querySelector('main')).paddingTop)})''')
    page.locator('.ranking-list .ranked-row').nth(5).click()
    wait(page, "state.selected && state.detail && document.querySelector('.detail-navigation')", label='detail')
    assert page.evaluate('state.chatOrigin && state.chatOrigin.screen') == 'analytics'
    assert page.evaluate('state.chatOrigin.rank') == 'peer_messages'
    page.evaluate('window.__telegramBack()')
    wait(page, "state.screen==='analytics' && state.analyticsView==='rankings' && document.querySelector('.ranking-list')", label='return rankings')
    ready(page)
    after = page.evaluate('''() => ({scrollY:+scrollY.toFixed(1),period:state.period,rank:state.rank,view:state.analyticsView,
      titleTop:+document.querySelector('#title').getBoundingClientRect().top.toFixed(1),safe:parseFloat(getComputedStyle(document.querySelector('main')).paddingTop)})''')
    assert after['period'] == '7' and after['rank'] == 'peer_messages' and after['view'] == 'rankings', after
    assert abs(after['scrollY'] - origin['scrollY']) <= 6, (origin, after)
    assert after['titleTop'] >= after['safe'] + 2 or after['titleTop'] < 0, after
    # UI arrow uses the same origin.
    page.locator('.ranking-list .ranked-row').nth(1).click()
    wait(page, "state.selected && state.detail && document.querySelector('#chat-context .back')")
    page.locator('#chat-context .back').click()
    wait(page, "state.screen==='analytics' && state.analyticsView==='rankings' && document.querySelector('.ranking-list')")
    ready(page)
    # A small accidental scroll must not leave the title under Telegram chrome;
    # a deep intentional scroll stays where the reader left it.
    page.evaluate('scrollTo(0,24)')
    page.evaluate("document.querySelectorAll('.ranking-list .ranked-row')[1].click()")
    wait(page, "state.selected && state.detail")
    page.evaluate('backInApp()')
    wait(page, "state.screen==='analytics' && document.querySelector('.ranking-list')")
    ready(page)
    assert page.evaluate('scrollY') == 0, page.evaluate('scrollY')
    deep = page.evaluate("()=>{const y=Math.min(document.documentElement.scrollHeight-innerHeight,420);scrollTo(0,y);return scrollY}")
    page.evaluate("document.querySelectorAll('.ranking-list .ranked-row')[1].click()")
    wait(page, "state.selected && state.detail")
    page.evaluate('backInApp()')
    wait(page, "state.screen==='analytics' && document.querySelector('.ranking-list')")
    ready(page)
    assert abs(page.evaluate('scrollY') - deep) <= 6, (deep, page.evaluate('scrollY'))
    page.screenshot(path=str(OUT / 'nav-ranking-return.png'))
    # Cached ranking photos must already be painted on the first returned frame.
    page.evaluate('scrollTo(0,0)')
    wait(page, "document.querySelectorAll('.ranking-list .avatar.has-photo').length>=2")
    page.locator('.ranking-list .ranked-row').nth(0).click()
    wait(page, "state.selected && state.detail && document.querySelector('.detail-navigation')", label='cached detail')
    after_detail = len(requests)
    page.evaluate('''() => {
      window.__avatarFrames=[];
      requestAnimationFrame(()=>{backInApp();requestAnimationFrame(function tick(){
        const rows=[...document.querySelectorAll('.ranking-list .avatar')].slice(0,2);
        if(rows.length===2){
          window.__avatarFrames.push(rows.map(e=>({photo:e.classList.contains('has-photo'),state:e.dataset.avatarState||''})));
          if(window.__avatarFrames.length>=3)return;
        }
        if(window.__avatarFrames.length<3)requestAnimationFrame(tick);
      });});
    }''')
    page.wait_for_timeout(30)
    wait(page, "!state.selected && document.querySelector('.ranking-list')", label='cached return')
    wait(page, "window.__avatarFrames.length>=2", timeout=5, label='avatar frames')
    frames = page.evaluate('window.__avatarFrames')
    assert all(item['photo'] for frame in frames[:2] for item in frame), frames
    # Wait for the returned request wave, then confirm ready photos were not refetched.
    page.wait_for_timeout(800)
    returned = [u for u in requests[after_detail:] if '/api/avatars/' in u]
    first_two = {'/api/avatars/1000', '/api/avatars/1001'}
    assert not any(any(path in u for path in first_two) for u in returned), returned
    # Direct link has a safe fallback to Chats, not to a stale origin.
    direct = ctx.new_page()
    direct.on('pageerror', lambda e: errors.append(str(e)))
    direct.goto(BASE + '/#chat/100/1000/overview', wait_until='load')
    wait(direct, "state.selected && document.querySelector('#chat-context .back')", label='direct detail')
    direct.locator('#chat-context .back').click()
    wait(direct, "state.screen==='chats' && location.hash==='#chats' && document.querySelector('#title')", label='direct fallback')
    direct.close()
    ctx.close()
    results.append({'case': 'nav', 'origin': origin, 'after': after, 'avatar_frames': frames[:2]})


def keyboard_case(browser):
    for width, height, theme in ((320, 640, 'light'), (320, 640, 'dark'), (390, 844, 'light'), (390, 844, 'dark')):
        ctx, page = context(browser, width, height, theme, avatars=False, safe=True)
        page.route('**/api/cards/preview?**', lambda r: r.fulfill(status=200, headers={
            'Content-Type': 'image/png', 'X-Card-Token': 'synthetic', 'X-Card-Missing-Avatars': '0', 'X-Card-Failed-Avatars': '0'}, body=PNG))
        open_cards(page)
        if not page.evaluate("document.querySelector('.card-advanced').open"):
            page.locator('.card-advanced summary').click()
        title = page.locator('#card-title')
        title.click()
        title.fill('Я сосал?')
        page.wait_for_timeout(1400)
        before = card_geometry(page)
        assert before['active'] == 'card-title', before
        assert before['value'] == 'Я сосал?' and before['advanced'], before
        assert before['title']['bottom'] <= before['footer']['top'] + 1, before
        page.set_viewport_size({'width': width, 'height': 480})
        page.wait_for_timeout(450)
        small = card_geometry(page)
        assert small['open'] and small['active'] == 'card-title', small
        assert small['sheet']['bottom'] <= small['viewportHeight'] + 1, small
        assert small['footer']['bottom'] <= small['viewportHeight'] + 1, small
        assert small['title']['bottom'] <= small['footer']['top'] + 1, small
        assert small['advanced'] and small['value'] == 'Я сосал?', small
        page.keyboard.type('!')
        page.wait_for_timeout(1300)
        typed = card_geometry(page)
        assert typed['active'] == 'card-title' and typed['value'] == 'Я сосал?!', typed
        assert typed['title']['bottom'] <= typed['footer']['top'] + 1, typed
        page.locator('#cards-sheet .sheet-close').click()
        page.wait_for_timeout(120)
        page.evaluate("document.dispatchEvent(new CustomEvent('nyan-open-cards'))")
        wait(page, "document.querySelector('#cards-sheet').open")
        page.wait_for_timeout(600)
        reopened = card_geometry(page)
        assert reopened['value'] == 'Я сосал?!' and reopened['advanced'], reopened
        page.screenshot(path=str(OUT / f'keyboard-{width}-{theme}.png'))
        results.append({'case': 'keyboard', 'width': width, 'theme': theme, 'before': before, 'small': small, 'typed': typed, 'reopened': reopened})
        ctx.close()
    delayed_keyboard_case(browser)


def delayed_keyboard_case(browser):
    ctx, page = context(browser, 390, 844, 'light', avatars=False, safe=True)
    held = []

    def hold(route):
        held.append((route, route.request.post_data or ''))

    page.route('**/api/cards/preview?**', hold)
    open_cards(page)
    if not page.evaluate("document.querySelector('.card-advanced').open"):
        page.locator('.card-advanced summary').click()
    title = page.locator('#card-title')
    title.click()
    title.fill('')
    title.type('Я', delay=30)
    page.wait_for_timeout(500)
    assert held, 'first preview request missing'
    assert not page.evaluate("document.querySelector('#card-title').disabled"), 'input disabled during preview'
    assert page.evaluate('document.activeElement.id') == 'card-title'
    title.type(' сос', delay=120)
    page.wait_for_timeout(500)
    title.type('ал?', delay=150)
    latest = None
    for _ in range(80):
        if held:
            candidate = json.loads(held[-1][1])
            if candidate['title'].endswith('Я сосал?'):
                latest = candidate
                break
        page.wait_for_timeout(100)
    assert latest is not None, [json.loads(item[1])['title'] for item in held]
    assert page.evaluate('document.activeElement.id') == 'card-title'
    assert not page.evaluate("document.querySelector('#card-title').disabled")
    # The stale response must not publish; the newest request wins.
    try:
        held[0][0].fulfill(status=200, headers={
            'Content-Type': 'image/png', 'X-Card-Token': 'stale', 'X-Card-Missing-Avatars': '0',
            'X-Card-Failed-Avatars': '0'}, body=PNG)
    except Exception:
        pass
    page.wait_for_timeout(350)
    assert page.evaluate("document.querySelector('#card-preview').hidden") is True
    held[-1][0].fulfill(status=200, headers={
        'Content-Type': 'image/png', 'X-Card-Token': 'latest', 'X-Card-Missing-Avatars': '0',
        'X-Card-Failed-Avatars': '0'}, body=PNG)
    wait(page, "!document.querySelector('#card-preview').hidden")
    assert page.evaluate('document.activeElement.id') == 'card-title'
    assert page.evaluate("document.querySelector('#card-title').value") == 'Я сосал?'
    assert page.evaluate("document.querySelector('.card-advanced').open")
    results.append({'case': 'keyboard', 'delayed_requests': len(held), 'latest_title': latest['title']})
    page.screenshot(path=str(OUT / 'keyboard-delayed-preview.png'))
    for route, _ in held:
        try:
            route.abort()
        except Exception:
            pass
    page.unroute('**/api/cards/preview?**')
    ctx.close()


def touch_case(browser):
    for theme in ('light', 'dark'):
        ctx, page = context(browser, 390, 844, theme, avatars=True, safe=True, touch=True)
        open_cards(page)
        names = page.locator('.card-privacy .setting-toggle').nth(0)
        avatars = page.locator('.card-privacy .setting-toggle').nth(1)
        assert page.evaluate("getComputedStyle(document.querySelector('.setting-toggle')).webkitTapHighlightColor") in ('rgba(0, 0, 0, 0)', 'transparent')
        assert not page.evaluate("document.querySelector('#card-hide-avatars').checked")
        avatars.tap()
        assert page.evaluate("document.querySelector('#card-hide-avatars').checked")
        rects_before = page.evaluate("()=>[document.querySelector('#card-hide-names').closest('label').getBoundingClientRect().toJSON(),document.querySelector('#card-hide-avatars').closest('label').getBoundingClientRect().toJSON()]")
        names.tap()
        state = page.evaluate('''() => ({names:$('card-hide-names').checked,avatars:$('card-hide-avatars').checked,
          disabled:$('card-hide-avatars').disabled,help:$('card-hide-avatars-help').textContent,
          reason:$('card-hide-avatars').closest('.setting-toggle').title,
          note:$('card-privacy-note').textContent,footer:$('card-export-privacy').textContent})''')
        assert state['names'] and state['avatars'] and state['disabled'], state
        assert 'скрыты' in state['help'] and 'Недоступно' in state['reason'], state
        assert 'заменены номерами' in state['note'] and state['footer'] == 'Имена и фото скрыты', state
        page.screenshot(path=str(OUT / f'touch-disabled-{theme}.png'))
        rects_after = page.evaluate("()=>[document.querySelector('#card-hide-names').closest('label').getBoundingClientRect().toJSON(),document.querySelector('#card-hide-avatars').closest('label').getBoundingClientRect().toJSON()]")
        for a, b in zip(rects_before, rects_after):
            for key in ('top', 'bottom', 'left', 'right'):
                assert abs(a[key] - b[key]) <= 1, (theme, key, a, b)
        avatars.evaluate('e=>e.click()')
        assert page.evaluate("document.querySelector('#card-hide-avatars').checked"), 'disabled switch changed'
        names.tap()
        restored = page.evaluate('''() => ({names:$('card-hide-names').checked,avatars:$('card-hide-avatars').checked,
          disabled:$('card-hide-avatars').disabled,help:$('card-hide-avatars-help').textContent})''')
        assert not restored['names'] and restored['avatars'] and not restored['disabled'], restored
        assert restored['help'] == 'Оставить имена и инициалы.', restored
        # A deliberate press layer is visible without moving the row.
        names.hover()
        page.mouse.down()
        page.wait_for_timeout(60)
        pressed = page.evaluate("getComputedStyle(document.querySelector('.card-privacy .setting-toggle')).backgroundColor")
        page.mouse.up()
        assert pressed not in ('rgba(0, 0, 0, 0)', 'transparent'), pressed
        results.append({'case': 'touch', 'theme': theme, 'state': state, 'restored': restored, 'pressed': pressed})
        ctx.close()


def card_case(browser):
    ctx, page = context(browser, 390, 844, 'light', avatars=False, safe=False)
    page.goto(BASE + '/#chats', wait_until='load')
    for template in ('top', 'summary'):
        for style in ('dark', 'light'):
            page.wait_for_timeout(1150)
            response = page.request.post(BASE + '/api/cards/preview?period=all&metric=messages', data={
                'template': template, 'style': style, 'palette': 'lavender', 'title': 'Мои переписки',
                'hide_names': True, 'hide_avatars': True}, headers={'Authorization': 'tma ' + AUTH})
            assert response.status == 200, (template, style, response.status, response.text())
            body = response.body()
            path = OUT / f'card-{template}-{style}.png'
            path.write_bytes(body)
            with Image.open(io.BytesIO(body)) as image:
                assert image.size == (1080, 1440), (template, style, image.size)
                footer = image.crop((0, 1330, 1080, 1440)).convert('RGB')
                from business_tools.m3_palette import CARD_COLORS
                bg = Image.new('RGB', footer.size, CARD_COLORS['lavender'][style]['surface'])
                box = ImageChops.difference(footer, bg).getbbox()
                assert box, (template, style)
                left, top, right, bottom = box
                assert top >= 0 and bottom <= 90 and right - left <= 200, (template, style, box)
                assert abs((left + right) / 2 - 540) <= 4, (template, style, box)
                image.resize((390, 520), Image.Resampling.LANCZOS).save(OUT / f'card-{template}-{style}-telegram.png')
    ctx.close()
    results.append({'case': 'card', 'images': 4})


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True)
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', choices=['all', 'nav', 'keyboard', 'touch', 'card'], default='all')
    args = parser.parse_args()
    chosen = ['nav', 'keyboard', 'touch', 'card'] if args.case == 'all' else [args.case]
    for name in chosen:
        {'nav': nav_case, 'keyboard': keyboard_case, 'touch': touch_case, 'card': card_case}[name](browser)
        print(f'PASS {name}', flush=True)
    browser.close()

assert not errors, errors
(OUT / 'browser-results.json').write_text(json.dumps({'checks': results, 'page_errors': errors}, ensure_ascii=False, indent=2), encoding='utf-8')
print(f'PASS: {", ".join(chosen)}; page errors: 0', flush=True)
