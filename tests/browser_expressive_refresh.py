"""Compact M3 web scenarios against the synthetic fixture; never uses production data."""
import hashlib,hmac,json,time,os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

base=os.getenv('UX_TEST_URL','http://127.0.0.1:18921')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/expressive-refresh');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,height,theme in [(320,712,'light'),(390,844,'dark'),(812,375,'light'),(1100,900,'dark')]:
        ctx=browser.new_context(viewport={'width':width,'height':height},accept_downloads=True,reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(base+'/#chats');page.wait_for_load_state('networkidle')
        expect(page.locator('.chat-row').first).to_be_visible()
        assert 'Все аккаунты' not in page.locator('body').inner_text()
        assert 'Все ваши аккаунты' not in page.locator('body').inner_text()
        assert not page.get_by_role('button',name='Выбрать аккаунт').count()
        assert page.locator('#navigation button').count()==3
        assert page.locator('.chat-row').first.bounding_box()['y']<280
        page.locator('.chat-name').first.evaluate("e=>e.textContent='Очень длинное имя собеседника 🌸 с дополнительным текстом'")
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(out/f'chats-{width}.png'))
        page.locator('.list-period').click();page.locator('#period-options button').filter(has_text='Последние 7 календарных дней').click()
        expect(page.locator('.list-period')).to_contain_text('7 дней')
        page.locator('.chat-row').first.click();expect(page.locator('.contact-header')).to_be_visible()
        page.get_by_role('button',name='Действия с чатом',exact=True).click()
        expect(page.locator('#contact-actions button')).to_have_count(4)
        assert page.locator('#action-sheet').bounding_box()['height']<360
        page.screenshot(path=str(out/f'actions-{width}.png'))
        with page.expect_download() as download:page.get_by_role('button',name='Скачать CSV',exact=True).click()
        assert download.value.suggested_filename.endswith('.csv')
        page.get_by_role('button',name='Действия с чатом',exact=True).click()
        page.get_by_role('button',name='Карточка этого чата',exact=True).click()
        expect(page.locator('#card-preview')).to_be_visible(timeout=20000)
        assert not page.get_by_label('Аккаунт',exact=True).is_visible() if page.get_by_label('Аккаунт',exact=True).count() else True
        assert page.locator('#card-send').evaluate('e=>e.getBoundingClientRect().bottom<=innerHeight')
        with page.expect_download() as download:
            page.locator('.card-more summary').click();page.locator('#card-download').click()
        if width==390:download.value.save_as(str(out/'dialog-summary.png'))
        page.locator('#card-send').click();expect(page.locator('#card-status')).to_contain_text('Карточка в вашем чате с ботом',timeout=15000)
        page.screenshot(path=str(out/f'card-{width}.png'))
        page.keyboard.press('Escape');page.get_by_role('button',name='Вернуться к чатам',exact=True).click()
        page.locator('#page-actions').click();page.get_by_role('button',name='Архив переписки',exact=True).click()
        expect(page.locator('.archive-message').first).to_be_visible()
        assert 'Аккаунт' not in page.locator('#content').inner_text()
        search=page.get_by_role('searchbox',name='Поиск по архиву');search.fill('такого текста нет')
        expect(page.locator('.archive-feedback')).to_contain_text('Совпадений нет')
        assert search.evaluate('e=>getComputedStyle(e).outlineStyle')=='none'
        assert page.locator('.archive-search').evaluate('e=>getComputedStyle(e).outlineWidth')=='2px'
        page.screenshot(path=str(out/f'archive-search-{width}.png'))
        # A reduced viewport covers layout during keyboard resize; real IME needs device QA.
        page.set_viewport_size({'width':width,'height':max(320,height-300)})
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        search.fill('Своя переписка');expect(page.locator('.archive-message')).to_have_count(1)
        page.locator('#page-actions').click()
        with page.expect_download() as download:page.get_by_role('button',name='Выгрузить JSONL',exact=True).click()
        assert download.value.suggested_filename.endswith('.jsonl')
        page.set_viewport_size({'width':width,'height':height})
        page.locator('#navigation [data-screen=settings]').click();expect(page.locator('#settings-page')).to_be_visible()
        assert 'Аккаунт' not in page.locator('#connection-settings').inner_text()
        page.locator('#navigation [data-screen=analytics]').click();expect(page.locator('.analytics-hero')).to_be_visible()
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        assert not errors,errors
        ctx.close()
    browser.close()
print('PASS: 4 viewports, themes, no account UI, compact chats/actions, period, PNG/send, CSV/JSONL, archive search/empty/focus, resize, settings, analytics; no JS errors/overflow')
