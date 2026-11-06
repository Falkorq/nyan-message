"""Archive UI, search, history, download, navigation, themes and narrow viewports."""
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

base=os.getenv('UX_TEST_URL','http://127.0.0.1:18880')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/archive');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,theme in [(320,'light'),(390,'dark'),(1100,'light')]:
        ctx=browser.new_context(viewport={'width':width,'height':900},accept_downloads=True,reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(base+'/#chats');expect(page.locator('.chat-row').first).to_be_visible();page.locator('#page-actions').click();page.locator('#action-sheet').get_by_role('button',name='Архив переписки',exact=True).click()
        expect(page.locator('#title')).to_have_text('Архив переписки')
        expect(page.locator('.archive-message').first).to_be_visible()
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        assert page.locator('#navigation [aria-current=page]').get_attribute('data-screen')=='chats'
        page.get_by_role('button',name='Удалённые',exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(1)
        expect(page.locator('.archive-message')).to_contain_text('Исправленный текст')
        page.locator('.archive-history summary').click()
        expect(page.locator('.archive-version')).to_have_count(3)
        expect(page.locator('.archive-history')).to_contain_text('Синтетический пример 0')
        page.screenshot(path=str(out/f'deleted-history-{width}.png'),full_page=True)
        page.get_by_role('button',name='Все сообщения',exact=True).click()
        search=page.get_by_role('searchbox',name='Поиск по архиву')
        search.fill('Синтетический пример 0')
        expect(page.locator('.archive-message')).to_have_count(1)
        expect(page.locator('.archive-message')).to_contain_text('Синтетический пример 0')
        search.fill('такого текста нет')
        expect(page.locator('.archive-feedback')).to_contain_text('Совпадений нет')
        search.fill('Своя переписка')
        expect(page.locator('.archive-message')).to_have_count(1)
        expect(page.locator('.archive-body')).to_contain_text('<script>')
        assert page.evaluate('window.archiveXss===undefined')
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(out/f'own-message-{width}.png'),full_page=True)
        page.locator('#page-actions').click()
        with page.expect_download() as download:
            page.get_by_role('button',name='Выгрузить JSONL',exact=True).click()
        path=download.value.path()
        rows=[json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines()]
        assert len(rows)==1 and rows[0]['record']['text'].startswith('Своя переписка')
        page.get_by_role('button',name='Открыть переписку',exact=True).click()
        expect(page.locator('.archive-message')).to_have_count(1)
        page.get_by_role('button',name='К статистике чата',exact=True).click()
        expect(page.locator('.contact-header')).to_be_visible()
        assert '/1000/' in page.url
        page.get_by_role('button',name='Вернуться к чатам',exact=True).click()
        page.locator('#navigation [data-screen=analytics]').click()
        expect(page.locator('.analytics-hero')).to_be_visible()
        ctx.close()
    browser.close()
assert not errors,errors
print('Archive: search, deleted history, escaped bodies, export, navigation, light/dark and 320/390/1100px passed')
