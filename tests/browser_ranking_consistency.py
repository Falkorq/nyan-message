"""Mobile M3 selector/ranking regressions; browser_fixture.py --rankings only."""
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright

base = os.getenv('UX_TEST_URL', 'http://127.0.0.1:18926')
fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
out = Path('outputs/ranking-consistency')
out.mkdir(parents=True, exist_ok=True)
errors = []
results = []


def settled(page):
    page.wait_for_load_state('networkidle')
    page.wait_for_function("() => state.overview && document.getElementById('content').getAttribute('aria-busy')==='false'")


def fits(page):
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
    assert page.locator('.ranked-row').evaluate_all('es=>es.every(e=>e.scrollWidth<=e.clientWidth+1)')


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
    for width, height, theme, scale in [(320, 812, 'light', 1), (375, 812, 'dark', 1), (390, 844, 'light', 1), (430, 932, 'dark', 1), (812, 375, 'light', 1), (320, 850, 'dark', 2)]:
        context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce')
        context.add_init_script('localStorage.setItem("nyan-interface",' + json.dumps(json.dumps({'theme': theme, 'avatars': False})) + ');window.Telegram={WebApp:{initData:' + json.dumps(urlencode(fields)) + ',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.route('https://telegram.org/**', lambda route: route.abort())
        page.goto(base + '/#chats')
        settled(page)
        if scale == 2:
            page.evaluate('document.documentElement.style.fontSize="32px"')
        sort = page.locator('.chat-sort .choice-trigger')
        sort.click()
        expect(sort).to_have_attribute('aria-expanded', 'true')
        page.screenshot(path=str(out / f'sort-menu-{width}-{theme}-x{scale}.png'))
        page.get_by_role('option', name='По количеству сообщений', exact=True).click()
        settled(page)
        expect(page.locator('.chat-sort .choice-trigger')).to_be_focused()
        page.locator('.list-period').click()
        expect(page.locator('.list-period')).to_have_attribute('aria-expanded', 'true')
        page.screenshot(path=str(out / f'period-menu-{width}-{theme}-x{scale}.png'))
        page.locator('#period-options').get_by_role('button', name='7 дней').click()
        settled(page)
        expect(page.locator('.list-period')).to_contain_text('7 дней')
        expect(page.locator('.chat-sort .choice-trigger')).to_contain_text('Сообщения ↓')
        assert page.evaluate("state.sort==='messages' && state.period==='7'")
        for selector in ['.chat-sort .choice-trigger', '.list-period']:
            assert page.locator(selector).evaluate('e=>getComputedStyle(e).borderTopWidth') == '0px'
        if scale == 1:
            assert page.locator('.chat-sort .choice-trigger').bounding_box()['height'] <= 48
            a, b = page.locator('.chat-sort').bounding_box(), page.locator('.list-period').bounding_box()
            assert abs(a['y'] - b['y']) <= 1
        fits(page)
        page.screenshot(path=str(out / f'chats-{width}-{theme}-x{scale}.png'))
        page.locator('#navigation [data-screen=analytics]').click()
        settled(page)
        assert page.locator('#period-scope').evaluate('e=>getComputedStyle(e).borderRadius') == page.locator('.hub-segments button').first.evaluate('e=>getComputedStyle(e).borderRadius') or page.locator('#period-scope').evaluate('e=>parseFloat(getComputedStyle(e).borderRadius)>=999')
        page.get_by_role('group', name='Раздел аналитики').get_by_role('button', name='Рейтинги', exact=True).click()
        expect(page.locator('.rank-movement.up').first).to_be_visible()
        expect(page.locator('.rank-movement.down').first).to_be_visible()
        expect(page.locator('.rank-movement.new').first).to_have_text('NEW')
        # Keep real API coverage above; then stress the display with long names,
        # all movement states, three-digit positions and large statistic values.
        page.evaluate('''() => {
            state.overview.chats.slice(0,10).forEach((chat,i)=>{
                chat.display_name=i===3?'Александра Очень Длинное Имя Собеседника':i===9?'ОченьДлинноеИмяБезПробеловДляПроверкиПереносов':chat.display_name;
                chat.rankings.total_messages={position:i===8?100:i+1,state:['up','down','same','new'][i%4],change:i===0?123:2};
                if(i===9)chat.total_messages=1234567;
            });render();
        }''')
        rows = page.locator('.ranked-row')
        assert rows.count() == 10
        assert page.locator('.ranking-list').evaluate('e=>parseFloat(getComputedStyle(e).gap)') >= 8
        expect(page.locator('.rank-movement.same').first).to_have_text('—')
        assert rows.evaluate_all('es=>es.every(e=>{const badge=e.querySelector(".rank-badge"),name=e.querySelector(".chat-name");return badge.scrollWidth<=badge.clientWidth+1&&name.scrollHeight<=name.clientHeight+1})'), rows.evaluate_all('es=>es.map(e=>({badge:e.querySelector(".rank-badge").textContent,w:e.querySelector(".rank-badge").clientWidth,scroll:e.querySelector(".rank-badge").scrollWidth}))')
        assert page.locator('.rank-movement.new').first.evaluate('e=>parseFloat(getComputedStyle(e).fontSize)<parseFloat(getComputedStyle(e.parentNode.querySelector(".rank-position")).fontSize)')
        fits(page)
        page.screenshot(path=str(out / f'ranking-{width}-{theme}-x{scale}.png'))
        more = page.get_by_role('button', name='Ещё собеседники', exact=True)
        more.scroll_into_view_if_needed()
        gap = more.bounding_box()['y'] - rows.last.bounding_box()['y'] - rows.last.bounding_box()['height']
        assert gap >= 20, gap
        assert more.evaluate('e=>getComputedStyle(e).backgroundColor') != rows.last.evaluate('e=>getComputedStyle(e).backgroundColor')
        page.screenshot(path=str(out / f'ranking-end-{width}-{theme}-x{scale}.png'))
        more.click()
        expect(rows).to_have_count(20)
        expect(rows.nth(10)).to_be_focused()
        # Pagination must append instead of duplicating the loaded cards.
        for count in (30, 40, 50, 60, 65):
            page.get_by_role('button', name='Ещё собеседники', exact=True).click()
            expect(rows).to_have_count(count)
        expect(page.get_by_role('button', name='Ещё собеседники', exact=True)).to_have_count(0)
        fits(page)
        page.locator('#period-scope').click()
        page.keyboard.press('Escape')
        expect(page.locator('#period-scope')).to_have_attribute('aria-expanded', 'false')
        results.append({'width': width, 'height': height, 'theme': theme, 'text_scale': scale, 'last_card_gap': round(gap), 'loaded': rows.count()})
        page.locator('.ranking-metric .choice-trigger').click()
        page.get_by_role('option', name='Голосовые', exact=True).click()
        settled(page)
        expect(page.locator('.rank-movement.up')).to_have_count(0)
        page.locator('#period-scope').click()
        page.locator('#period-options').get_by_role('button', name='Всё время').click()
        settled(page)
        expect(page.locator('.rank-comparison')).to_contain_text('нет предыдущего периода')
        expect(page.locator('.rank-movement')).to_have_count(0)
        context.close()
        print(f'PASS: {width}px, {theme}, text x{scale}', flush=True)
        # Respect the real API's shared 40 stats requests/minute budget.
        time.sleep(12)
    browser.close()
assert not errors, errors
(out / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
print('PASS: selectors, independent period/sort, modal states, ranking states, long names, 3-digit ranks, 20px action gap, pagination to 65, focus; 6 viewport/theme/text-scale combinations; no JS errors or overflow')
