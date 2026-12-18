"""Checks for the 2026-11-07 M3/interface fixes on synthetic fixtures only."""
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect, TimeoutError as PlaywrightTimeoutError
from browser_common import launch_browser, artifact_dir

PRO = os.getenv('UI_PRO_URL', 'http://127.0.0.1:8789')
FREE = os.getenv('UI_FREE_URL', 'http://127.0.0.1:8790')
OUT = artifact_dir('m3-fixes')
WIDTHS = (320, 360, 390, 480, 1100)

fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
AUTH = urlencode(fields)
errors = []
checks = []

def init_script(avatars=False):
    return ('localStorage.setItem("nyan-interface",' + json.dumps(json.dumps({'avatars': avatars})) +
            ');window.calls=[];window.Telegram={WebApp:{initData:' + json.dumps(AUTH) +
            ',initDataUnsafe:{user:{id:100}},ready(){},expand(){},isVersionAtLeast(){return false;},'
            'BackButton:{onClick(){},show(){},hide(){}},openTelegramLink(url){calls.push(["open",url])},'
            'showAlert(t){calls.push(["alert",t])},close(){calls.push(["close"])}}};')

def open_page(browser, base, width, height=900, motion='no-preference', avatars=False, init=None):
    for attempt in range(2):
        context = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True, is_mobile=width < 600,
                                      reduced_motion=motion)
        context.add_init_script(init or init_script(avatars))
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://telegram.org/**', lambda route: route.abort())
        try:
            page.goto(base + '/app#chats', wait_until='domcontentloaded')
            page.wait_for_function("()=>$('content').children.length>0 && $('content').getAttribute('aria-busy')==='false'",
                                   timeout=20000)
            return context, page
        except PlaywrightTimeoutError:
            context.close()
            if attempt:
                raise
    raise RuntimeError('unreachable')

def rect(page, selector):
    return page.locator(selector).first.evaluate("e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}}")

def no_overflow(page):
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth+1')

def settle(page):
    page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")

with sync_playwright() as p:
    def launch():
        return launch_browser(p)

    browser = launch()
    for width in WIDTHS:
        browser.close(); browser = launch()
        context, page = open_page(browser, PRO, width)
        root = '#desktop-chat-list' if width >= 1024 else '#content'
        page.wait_for_selector(f'{root} .search-field')
        no_overflow(page)
        # Shared action geometry.
        assert rect(page, f'{root} .search-field')['h'] >= (42 if width >= 1024 else 56)
        min_btn_h = 34 if width >= 1024 else 44
        for selector in (f'{root} .chat-list-filter button', f'{root} .chat-sort .choice-trigger', f'{root} .list-period'):
            loc = page.locator(selector)
            if not loc.count():
                continue
            box = loc.first.bounding_box()
            assert box and box['height'] >= min_btn_h, (width, selector, box)
        assert page.locator('#desktop-navigation [data-screen=archive]' if width >= 1024 else '.archive-entry').is_visible()
        # Long labels and large counters cannot change row geometry.
        row = page.locator(f'{root} .chat-row').first
        before = row.bounding_box()
        row.evaluate("e=>{e.querySelector('.chat-name').textContent='Очень длинное имя собеседника с большим счётчиком';"
                     "const v=e.querySelector('.chat-value strong');if(v)v.textContent='10 355';}")
        after = row.bounding_box()
        assert round(before['width']) == round(after['width'])
        assert round(before['height']) == round(after['height'])
        no_overflow(page)
        # Pressed rows and chips keep geometry.
        row = page.locator(f'{root} .chat-row').first
        before = row.evaluate("e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]}")
        box = row.bounding_box()
        page.mouse.move(box['x'] + 30, box['y'] + box['height'] / 2)
        page.mouse.down()
        page.wait_for_timeout(180)
        during = row.evaluate("e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]}")
        page.mouse.move(2, 2)
        page.mouse.up()
        assert before == during, (width, before, during)
        page.screenshot(path=str(OUT / f'chats-{width}.png'), full_page=True)
        checks.append(f'chats/shared geometry/pressed: {width}px')
        context.close()

    # Archive: menu action, equal row width, reader width, download.
    browser.close(); browser = launch()
    for width in (320, 390, 480):
        browser.close(); browser = launch()
        context, page = open_page(browser, PRO, width)
        page.locator('#page-actions').click()
        page.locator('#action-sheet').get_by_role('button', name='Архив переписки', exact=True).click()
        page.wait_for_function("()=>document.querySelector('.archive-chat-row')")
        row = page.locator('.archive-chat-row').first
        before = row.bounding_box()
        row.evaluate("e=>{e.querySelector('.chat-name').textContent='Очень длинное имя архива с подписью';"
                     "const v=e.querySelector('.chat-value strong');if(v)v.textContent='999 999';}")
        after = row.bounding_box()
        assert round(before['width']) == round(after['width']), (width, before, after)
        no_overflow(page)
        page.locator('#page-actions').click()
        expect(page.locator('#action-sheet')).to_be_visible()
        expect(page.get_by_role('button', name='Выгрузить JSONL · правки и удаления', exact=True)).to_be_visible()
        page.screenshot(path=str(OUT / f'archive-menu-{width}.png'))
        with page.expect_download() as download:
            page.get_by_role('button', name='Выгрузить JSONL · правки и удаления', exact=True).click()
        assert download.value.suggested_filename.endswith('.jsonl')
        page.locator('.archive-chat-row').first.click()
        page.wait_for_function("()=>document.querySelector('.archive-message')")
        list_box = page.locator('.archive-list').first.bounding_box()
        message_box = page.locator('.archive-message').first.bounding_box()
        assert round(list_box['width']) == round(message_box['width']), (width, list_box, message_box)
        page.screenshot(path=str(OUT / f'archive-reader-{width}.png'), full_page=True)
        checks.append(f'archive ellipsis/width/reader: {width}px')
        context.close()

    # Detail tabs, author switch, sheet and stats cards.
    browser.close(); browser = launch()
    for width in (320, 390, 480):
        browser.close(); browser = launch()
        context, page = open_page(browser, PRO, width)
        page.locator('.chat-row').first.click()
        page.wait_for_selector('.detail-navigation')
        settle(page)
        no_overflow(page)
        tabs = page.locator('.detail-navigation button')
        assert tabs.count() == 2
        tab_boxes = [tabs.nth(i).bounding_box() for i in range(2)]
        assert round(tab_boxes[0]['height']) == round(tab_boxes[1]['height'])
        assert tab_boxes[0]['x'] + tab_boxes[0]['width'] <= tab_boxes[1]['x'] + 1
        assert page.locator('.detail-navigation').evaluate('e=>getComputedStyle(e).borderBottomWidth') == '0px'
        sides = page.locator('.side-selector button')
        assert sides.count() == 3
        side_boxes = [sides.nth(i).bounding_box() for i in range(3)]
        widths = [round(box['width']) for box in side_boxes]
        assert max(widths) - min(widths) <= 1, (width, widths)
        page.screenshot(path=str(OUT / f'detail-{width}.png'), full_page=True)
        # Summary disclosure uses a rotating chevron, not a triangle marker.
        summary = page.locator('#content details > summary').first
        closed = summary.evaluate("e=>getComputedStyle(e,'::before').transform")
        assert summary.evaluate('e=>getComputedStyle(e).listStyleType') == 'none'
        summary.click()
        page.wait_for_timeout(320)
        opened = summary.evaluate("e=>getComputedStyle(e,'::before').transform")
        assert closed != opened
        page.locator('.contact-menu').click()
        expect(page.locator('#action-sheet')).to_be_visible()
        sheet = page.locator('#action-sheet').bounding_box()
        assert sheet['height'] < 360, (width, sheet)
        assert page.locator('#action-sheet').evaluate('e=>getComputedStyle(e).borderTopLeftRadius') == '28px'
        action_boxes = page.locator('#contact-actions button').evaluate_all(
            "els=>els.map(e=>e.getBoundingClientRect()).map(r=>({w:r.width,h:r.height,t:r.top,b:r.bottom}))")
        assert len({round(b['w']) for b in action_boxes}) == 1
        assert len({round(b['h']) for b in action_boxes}) == 1
        assert all(round(action_boxes[i + 1]['t'] - action_boxes[i]['b']) == 8 for i in range(len(action_boxes) - 1))
        page.screenshot(path=str(OUT / f'action-sheet-{width}.png'))
        page.locator('#action-sheet .sheet-close').click()
        expect(page.locator('#action-sheet')).to_be_hidden()
        checks.append(f'detail tabs/author switch/chevron/sheet: {width}px')
        context.close()

    # Card template control: wrap without clipping, equal heights and moving indicator.
    browser.close(); browser = launch()
    for width in (320, 390, 480):
        browser.close(); browser = launch()
        context, page = open_page(browser, PRO, width)
        page.locator('#navigation [data-screen=analytics]').click()
        settle(page)
        page.locator('#card-action').click()
        page.wait_for_selector('#cards-sheet[open]')
        page.wait_for_timeout(700)
        group = page.locator('#cards-sheet .choice-segments').first
        buttons = group.locator('button')
        assert buttons.count() == 2
        assert buttons.evaluate_all('els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)')
        assert buttons.evaluate_all('els=>els.every(e=>e.scrollHeight<=e.clientHeight+1)')
        heights = buttons.evaluate_all('els=>els.map(e=>Math.round(e.getBoundingClientRect().height))')
        assert max(heights) - min(heights) <= 1, (width, heights)
        group.get_by_role('button', name='Топ собеседников', exact=True).click()
        page.wait_for_timeout(450)
        selected = group.locator('button[aria-pressed=true]')
        expect(selected).to_have_text('Топ собеседников')
        indicator = group.locator('.segment-indicator').bounding_box()
        target = selected.bounding_box()
        assert abs(indicator['x'] - target['x']) <= 1 and abs(indicator['width'] - target['width']) <= 1
        assert indicator['y'] >= target['y'] - 1 and indicator['y'] + indicator['height'] <= target['y'] + target['height'] + 1
        no_overflow(page)
        page.screenshot(path=str(OUT / f'card-settings-{width}.png'))
        page.get_by_role('button', name='Закрыть карточку', exact=True).click()
        checks.append(f'card template wrap/indicator: {width}px')
        context.close()

    # Reduced motion removes the segment transition.
    browser.close(); browser = launch()
    context, page = open_page(browser, PRO, 390, motion='reduce')
    page.locator('#navigation [data-screen=analytics]').click()
    page.wait_for_function("()=>state.screen==='analytics'")
    page.wait_for_selector('#content .hub-segments')
    transition = page.locator('#content .hub-segments .segment-indicator').evaluate('e=>getComputedStyle(e).transitionDuration')
    assert transition in ('0s', '0s, 0s, 0s'), transition
    context.close()
    checks.append('prefers-reduced-motion indicator')

    # Avatar status badge stays inside the avatar box and does not move the row.
    browser.close(); browser = launch()
    context = browser.new_context(viewport={'width': 320, 'height': 900}, has_touch=True, is_mobile=True)
    context.add_init_script(init_script(True))
    page = context.new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('https://telegram.org/**', lambda route: route.abort())
    page.route('**/api/avatars/*?**', lambda route: route.fulfill(status=202, headers={'X-Avatar-State': 'pending',
                                                                                      'Retry-After': '30'}, body=''))
    page.goto(PRO + '/app#chats')
    page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
    page.wait_for_function("()=>document.querySelector('.chat-row .avatar[data-avatar-state=pending]')", timeout=15000)
    avatar = page.locator('.chat-row .avatar').first
    before = avatar.bounding_box()
    badge = avatar.evaluate("e=>{const s=getComputedStyle(e,'::after');return {position:s.position,w:s.width,h:s.height}}")
    assert badge['position'] == 'absolute' and badge['w'] in ('16px', '20px'), badge
    avatar.evaluate("e=>e.dataset.avatarState='none'")
    after_none = avatar.bounding_box()
    avatar.evaluate("e=>e.dataset.avatarState='pending'")
    after_pending = avatar.bounding_box()
    assert before == after_none == after_pending
    no_overflow(page)
    page.screenshot(path=str(OUT / 'avatar-status-320.png'))
    context.close()
    checks.append('avatar status badge')

    # Free Pro demo and its local-only interactions.
    browser.close(); browser = launch()
    for width in (320, 390, 480):
        browser.close(); browser = launch()
        context, page = open_page(browser, FREE, width)
        real_before = page.evaluate("()=>({messages:state.overview.messages,hash:location.hash,selected:state.selected})")
        demo_requests = []
        page.on('request', lambda request: demo_requests.append(request.url) if '/api/' in request.url else None)
        page.get_by_role('button', name='Посмотреть пример Pro').click()
        expect(page.locator('#data-sheet')).to_be_visible()
        expect(page.locator('.demo-banner')).to_contain_text('вымышленные данные')
        assert page.locator('.demo-chat-row').count() == 3
        first = page.locator('.demo-chat-row').first.inner_text()
        page.get_by_role('button', name='30 дней', exact=True).click()
        page.wait_for_timeout(250)
        assert page.locator('.demo-chat-row').first.inner_text() != first
        page.locator('.demo-chat-row').first.click()
        expect(page.locator('.demo-chat-head')).to_be_visible()
        page.get_by_role('button', name='Правки и удаления', exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(3)
        page.get_by_role('button', name='Обзор', exact=True).click()
        page.get_by_role('button', name='Собрать карточку', exact=True).click()
        expect(page.locator('.demo-card')).to_be_visible()
        page.get_by_label('Скрыть собеседников').last.check()
        expect(page.locator('.demo-card')).to_contain_text('Итоги: Собеседник')
        page.get_by_label('Без фотографий').last.check()
        expect(page.locator('.demo-card-avatar-hidden')).to_have_count(1)
        expect(page.get_by_role('button', name='Отправить в бота · недоступно в демо')).to_be_disabled()
        assert page.evaluate('calls') == []
        assert all('/api/engagement' in url for url in demo_requests), demo_requests
        assert page.evaluate("()=>({messages:state.overview.messages,hash:location.hash,selected:state.selected})") == real_before
        no_overflow(page)
        page.screenshot(path=str(OUT / f'pro-demo-{width}.png'))
        checks.append(f'Pro demo local interactions: {width}px')
        context.close()

    browser.close()

assert not errors, errors
print('M3 fixes passed:', len(checks), 'checks; screenshots:', OUT)
for check in checks:
    print(' -', check)
