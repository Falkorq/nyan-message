"""Archive scope/search/pages/export/error smoke. Synthetic fixture only."""
import json
import os
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from playwright.sync_api import sync_playwright,expect
from test_webapp import signed

BASE=os.environ['FIX_TEST_URL']
OUT=Path('outputs/fix-goal-20261108/browser');OUT.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in (320,390,1100):
        ctx=browser.new_context(viewport={'width':width,'height':900},reduced_motion='reduce',accept_downloads=True)
        ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        requests=[];page.on('request',lambda r:requests.append(r.url) if '/api/archive?' in r.url else None)
        page.goto(BASE+'/#archive/101/1000',wait_until='networkidle')
        expect(page.locator('.archive-message')).to_have_count(1)
        expect(page.locator('.archive-message')).to_contain_text('Account 101 exclusive')
        assert all(parse_qs(urlsplit(url).query)['account']==['101'] for url in requests)
        page.goto(BASE+'/#archive/100/1000/deleted',wait_until='networkidle')
        expect(page.get_by_role('button',name='Удалённые',exact=True)).to_have_attribute('aria-pressed','true')
        expect(page.locator('.archive-message')).to_have_count(40)
        page.get_by_role('button',name='Показать ещё',exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(46)
        assert parse_qs(urlsplit(requests[-1]).query)['mode']==['deleted']
        search=page.get_by_role('searchbox',name='Поиск в архиве')
        search.fill('nothing matches synthetic')
        expect(page.locator('.archive-message')).to_have_count(0)
        expect(page.locator('.archive-feedback')).to_contain_text('пока нет архива')
        search.fill('Page marker')
        expect(page.locator('.archive-message')).to_have_count(40)
        page.get_by_role('button',name='Показать ещё',exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(45)
        query=parse_qs(urlsplit(requests[-1]).query)
        assert query['q']==['Page marker'] and query['mode']==['deleted']
        page.get_by_role('button',name='Изменённые',exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(40)
        page.get_by_role('button',name='Показать ещё',exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(45)
        assert all('Account 101' not in text for text in page.locator('.archive-message').all_text_contents())
        page.screenshot(path=str(OUT/f'filters-{width}.png'),full_page=True)
        # A held request proves loading is visible; a failed response can retry.
        held=[]
        page.route('**/api/archive?*',lambda route:held.append(route))
        search.fill('retry marker')
        expect(page.locator('.archive-feedback')).to_have_text('Загружаем…')
        page.wait_for_function("()=>document.querySelector('.archive-feedback').textContent==='Загружаем…'")
        # Let Playwright dispatch the route without timing sleeps.
        page.wait_for_timeout(30)
        assert held
        held.pop().fulfill(status=503,content_type='application/json',body=json.dumps({'error':'Synthetic request failure'}))
        expect(page.locator('.archive-feedback')).to_have_text('Synthetic request failure')
        page.unroute('**/api/archive?*')
        page.get_by_role('button',name='Показать ещё',exact=True).click()
        expect(page.locator('.archive-feedback')).to_contain_text('пока нет архива')
        # Explicit combined-account route remains within this owner.
        page.goto(BASE+'/#archive/all/1000',wait_until='networkidle')
        expect(page.get_by_text('Все твои аккаунты',exact=True)).to_be_visible()
        assert parse_qs(urlsplit(requests[-1]).query)['account']==['all']
        page.goto(BASE+'/#archive',wait_until='networkidle')
        expect(page.locator('.archive-chat-row')).to_have_count(200)
        page.get_by_role('button',name='Показать ещё',exact=True).click()
        expect(page.locator('.archive-chat-row')).to_have_count(203)
        if width==390:
            page.locator('#page-actions').click()
            with page.expect_download() as download:
                page.get_by_role('button',name='Выгрузить JSONL',exact=True).click()
            target=OUT/'synthetic-export.jsonl';download.value.save_as(target)
            records=[json.loads(line) for line in target.read_text(encoding='utf-8').splitlines()]
            assert len(records)==294,len(records)
            assert len({(r['account_id'],r['chat_id']) for r in records})==203
            assert {r['account_id'] for r in records}=={100,101}
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        ctx.close();print(str(width)+'px archive smoke passed',flush=True)
    browser.close()
assert not errors,errors
print('Archive scope, combined scope, search, both filters, pagination, export, empty/loading/error/retry passed')
