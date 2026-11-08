"""Animated segmented controls: analytics, settings and card period."""
import hashlib
import hmac
import json
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

BASE = 'http://127.0.0.1:8789'
OUT = Path('outputs/m3-fixes-20261107')
OUT.mkdir(parents=True, exist_ok=True)
fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
AUTH = urlencode(fields)
INIT = ('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.calls=[];window.Telegram={WebApp:{initData:' +
        json.dumps(AUTH) + ',initDataUnsafe:{user:{id:100}},ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},'
        'openTelegramLink(){},showAlert(){},close(){},isVersionAtLeast(){return false;}}};')


def open_page(browser, width, motion='no-preference'):
    context = browser.new_context(viewport={'width': width, 'height': 900}, has_touch=True, is_mobile=width < 600,
                                  reduced_motion=motion)
    context.add_init_script(INIT)
    page = context.new_page()
    page.route('https://telegram.org/**', lambda route: route.abort())
    page.goto(BASE + '/#chats', wait_until='domcontentloaded')
    page.wait_for_function("()=>$('content').children.length>0 && $('content').getAttribute('aria-busy')==='false'")
    return context, page


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
    for width in (320, 360, 390, 480):
        context, page = open_page(browser, width)
        page.locator('#navigation [data-screen=analytics]').click()
        page.wait_for_function("()=>state.screen==='analytics'")
        group = page.locator('#content .hub-segments')
        group.wait_for()
        heights = group.locator('button').evaluate_all('els=>els.map(e=>Math.round(e.getBoundingClientRect().height))')
        page.get_by_role('button', name='Рейтинги', exact=True).click()
        page.wait_for_timeout(450)
        assert group.evaluate("e=>getComputedStyle(e).getPropertyValue('--segment-index').trim()") == '2'
        after = group.locator('button').evaluate_all('els=>els.map(e=>Math.round(e.getBoundingClientRect().height))')
        assert heights == after, (width, heights, after)
        indicator = group.locator('.segment-indicator').bounding_box()
        target = group.locator('button').nth(2).bounding_box()
        group_box = group.bounding_box()
        assert abs(indicator['x'] - target['x']) <= 1
        assert abs(indicator['width'] - target['width']) <= 1
        assert indicator['y'] >= group_box['y']
        assert indicator['y'] + indicator['height'] <= group_box['y'] + group_box['height'] + 1
        assert indicator['height'] <= group_box['height']
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(OUT / f'analytics-rankings-{width}.png'), full_page=True)
        if width == 390:
            page.locator('#navigation [data-screen=settings]').click()
            page.wait_for_function("()=>state.screen==='settings'")
            settings = page.locator('#settings-segments .hub-segments')
            settings.wait_for()
            page.get_by_role('button', name='Оформление', exact=True).click()
            page.wait_for_timeout(350)
            assert settings.evaluate("e=>getComputedStyle(e).getPropertyValue('--segment-index').trim()") == '2'
            settings_box = settings.bounding_box()
            settings_indicator = settings.locator('.segment-indicator').bounding_box()
            assert settings_indicator['y'] >= settings_box['y']
            assert settings_indicator['y'] + settings_indicator['height'] <= settings_box['y'] + settings_box['height'] + 1
            page.screenshot(path=str(OUT / 'settings-tabs-390.png'), full_page=True)
            # A non-positioned group must still contain the indicator (older WebViews).
            page.add_style_tag(content='.hub-segments{position:static!important}')
            page.wait_for_timeout(250)
            static_box = settings.bounding_box()
            static_indicator = settings.locator('.segment-indicator').bounding_box()
            assert static_indicator['y'] >= static_box['y']
            assert static_indicator['y'] + static_indicator['height'] <= static_box['y'] + static_box['height'] + 1
        context.close()

    context, page = open_page(browser, 390, motion='reduce')
    page.locator('#navigation [data-screen=analytics]').click()
    page.wait_for_function("()=>state.screen==='analytics'")
    page.locator('#content .hub-segments').wait_for()
    transition = page.locator('#content .hub-segments .segment-indicator').evaluate('e=>getComputedStyle(e).transitionDuration')
    assert transition in ('0s', '0s, 0s, 0s'), transition
    context.close()
    browser.close()

print('Tabs: analytics 4 widths, settings 390 and reduced motion passed')
