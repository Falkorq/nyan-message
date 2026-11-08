"""Three-hub M3 regression checks, using synthetic data and no Telegram calls."""
import hashlib,hmac,json,time,os,re
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

base=os.getenv('UX_TEST_URL','http://127.0.0.1:8768')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/redesign');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,height,theme in [(390,844,'light'),(375,812,'dark'),(320,712,'light'),(812,375,'light'),(1100,900,'dark')]:
        ctx=browser.new_context(viewport={'width':width,'height':height},accept_downloads=True,reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.botExits=0;window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},openTelegramLink(){window.botExits++},close(){window.botExits++},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(base+'/#analytics');expect(page.locator('.analytics-hero')).to_be_visible(timeout=15000)
        expect(page.locator('#status')).not_to_be_visible()
        expect(page.locator('#card-action')).to_be_visible()
        assert page.locator('#card-fab').count()==0
        assert page.locator('.topbar').is_hidden()
        assert page.locator('.analytics-hero + .panel').get_by_role('heading').inner_text()=='Общение по дням'
        if width==390:
            assert page.locator('.analytics-hero + .panel').evaluate('e=>e.getBoundingClientRect().top')<=700
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert page.locator('#navigation button').count()==3
        assert page.get_by_role('button',name='Настройки',exact=True).count()==1
        assert page.locator('#navigation [aria-current=page]').get_attribute('data-screen')=='analytics'
        assert page.locator('#navigation').evaluate('e=>e.getBoundingClientRect().height')==64
        page.screenshot(path=str(out/f'analytics-{width}.png'),full_page=True)
        page.screenshot(path=str(out/f'analytics-screen-{width}.png'))
        if width>=1000:
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            ctx.close();continue
        if width==375:
            page.get_by_role('button',name='Таблица по дням',exact=True).click()
            expect(page.locator('#data-body table')).to_be_visible()
            assert not page.locator('#data-body details').count()
            page.keyboard.press('Escape')
        group=page.get_by_role('group',name='Раздел аналитики')
        group.get_by_role('button',name='Твои цифры',exact=True).click()
        expect(page.locator('#content')).to_contain_text('Средняя длина')
        assert page.url.endswith('#analytics')
        group.get_by_role('button',name='Рейтинги',exact=True).click()
        expect(page.locator('.ranked-row').first).to_be_visible()
        page.get_by_role('button',name='Выбрать период').click()
        page.locator('#period-options button').filter(has_text='Последние 7 календарных дней').click()
        expect(page.locator('.rank-movement.up').first).to_be_visible(timeout=10000)
        expect(page.locator('.rank-movement.down').first).to_be_visible()
        page.screenshot(path=str(out/f'rankings-{width}.png'),full_page=True)
        page.locator('#card-action').click();expect(page.locator('#cards-sheet')).to_be_visible()
        expect(page.locator('#card-preview')).to_be_visible(timeout=20000)
        assert page.url.endswith('#analytics')
        assert page.locator('#card-send').evaluate('e=>{const r=e.getBoundingClientRect();return r.top>=0 && r.bottom<=innerHeight}')
        assert page.locator('.card-more summary').evaluate("e=>{const r=e.getBoundingClientRect(),b=document.querySelector('#card-send').getBoundingClientRect();return Math.abs((r.top+r.height/2)-(b.top+b.height/2))<1 && r.width===48 && r.height===48}")
        assert page.locator('#card-preview').evaluate('e=>e.getBoundingClientRect().top') < page.locator('.card-privacy').evaluate('e=>e.getBoundingClientRect().top')
        assert page.locator('#card-template').input_value()=='top'
        expect(page.locator('#card-export-privacy')).to_be_visible()
        page.locator('.card-more summary').click()
        expect(page.locator('#card-download')).to_be_visible()
        page.locator('.card-more summary').click()
        page.locator('#card-send').click()
        expect(page.locator('#card-status')).to_contain_text('Карточка в твоём чате с ботом',timeout=15000)
        page.screenshot(path=str(out/f'cards-{width}.png'))
        page.keyboard.press('Escape');expect(page.locator('#cards-sheet')).not_to_be_visible()
        page.locator('#navigation [data-screen=chats]').click()
        expect(page.locator('.chat-row').first).to_be_visible(timeout=10000)
        assert page.get_by_role('button',name='Выбрать аккаунт',exact=True).count()==0
        page.locator('.chat-row').first.evaluate("e=>{e.querySelector('.chat-name').textContent='Очень длинное имя собеседника с символами 🌸';e.querySelector('.chat-value strong').textContent='10 355';}")
        assert page.locator('.chat-row').first.evaluate('e=>e.getBoundingClientRect().height<=104')
        assert page.locator('.chat-row .chat-value').first.evaluate("e=>getComputedStyle(e).backgroundColor==='rgba(0, 0, 0, 0)'")
        page.screenshot(path=str(out/f'chats-screen-{width}.png'))
        def large_detail(route):
            response=route.fetch();data=response.json();data.update(own=66922,peer=67379,active_days=391)
            route.fulfill(response=response,json=data)
        page.route('**/api/chats/**',large_detail)
        page.locator('.chat-row').first.click()
        expect(page.locator('.detail-navigation button')).to_have_count(2)
        expect(page.locator('#content')).to_contain_text('Медиа')
        assert page.locator('.conversation-total strong').evaluate("e=>{const r=e.getBoundingClientRect(),p=e.parentElement.getBoundingClientRect();return e.scrollWidth<=e.clientWidth+1 && r.height<parseFloat(getComputedStyle(e).fontSize)*1.5 && r.right<=p.right+1}")
        assert page.locator('.conversation-total strong').inner_text().replace(' ','').replace('\u00a0','').replace('\u202f','')=='134301'
        page.screenshot(path=str(out/f'detail-large-{width}.png'))

        expect(page.locator('.word-chip').first).to_be_visible()
        page.locator('.word-chip').first.click();expect(page.locator('#data-sheet')).to_be_visible()
        expect(page.locator('#data-body .word-item').first).to_be_visible()
        if page.get_by_role('button',name='Загрузить ещё 50',exact=True).count():
            page.get_by_role('button',name='Загрузить ещё 50',exact=True).click()
            page.wait_for_function("() => document.querySelectorAll('#data-body .word-item').length>50")
        page.keyboard.press('Escape')
        page.get_by_role('button',name='Действия с чатом',exact=True).click()
        with page.expect_download() as download:page.get_by_role('button',name='Скачать CSV',exact=True).click()
        assert download.value.suggested_filename.endswith('.csv')
        page.get_by_role('button',name='Действия с чатом',exact=True).click()
        page.get_by_role('button',name='Карточка этого чата',exact=True).click()
        expect(page.locator('#card-preview')).to_be_visible(timeout=20000)
        assert page.locator('#card-account').is_disabled()
        page.keyboard.press('Escape')
        if width==375:
            page.route('**/api/chats/**',lambda route:route.fulfill(status=500,content_type='application/json',body=json.dumps({'error':'Synthetic detail failure','code':'server_error'})))
            page.evaluate("() => {document.getElementById('period-picker').value='today';document.getElementById('period-picker').dispatchEvent(new Event('change'));}")
            expect(page.locator('#status')).to_contain_text('Synthetic detail failure')
            assert page.locator('#content').evaluate('e=>e.childElementCount')==0
            page.unroute('**/api/chats/**')
            page.locator('#status').get_by_role('button',name='Повторить',exact=True).click()
            expect(page.locator('.word-chip').first).to_be_visible(timeout=15000)
        page.get_by_role('tab',name='Ритм и события',exact=True).click()
        expect(page.locator('.reply-panel').first).to_be_visible(timeout=10000)
        assert 'До обнаружения' not in page.locator('#content').inner_text()
        page.get_by_role('button',name='Все показатели ответов').first.click()
        expect(page.locator('#data-sheet')).to_be_visible();page.keyboard.press('Escape')
        page.get_by_role('button',name='Вернуться к чатам',exact=True).click()
        page.locator('#navigation [data-screen=settings]').click()
        expect(page.locator('#settings-services')).to_be_visible()
        expect(page.locator('#notify-enabled')).to_be_enabled(timeout=10000)
        page.locator('#notify-enabled').check();expect(page.locator('#notify-enabled')).to_be_enabled()
        page.locator('#notify-enabled').uncheck();expect(page.locator('#notification-status')).to_have_text('Сохранено')
        expect(page.locator('#notification-delivery-note')).to_be_visible()
        expect(page.locator('#notify-own')).to_be_enabled()
        assert page.locator('#notification-controls').get_attribute('class')=='delivery-paused'
        page.locator('#notify-enabled').check();expect(page.locator('#notification-status')).to_have_text('Сохранено')
        page.locator('#notify-own').check();expect(page.locator('#notification-status')).to_have_text('Сохранено')
        page.locator('#notify-peers').uncheck();expect(page.locator('#notification-status')).to_have_text('Сохранено')
        page.locator('#notify-peers').check();expect(page.locator('#notification-status')).to_have_text('Сохранено')
        expect(page.locator('#notification-delivery-note')).not_to_be_visible()
        page.screenshot(path=str(out/f'settings-{width}.png'),full_page=True)
        page.locator('#settings-segments').get_by_role('button',name='Данные',exact=True).click()
        expect(page.locator('#saving-status')).to_contain_text(re.compile('Сохранение:|Активных подключений:|Часть аккаунтов на паузе'))
        expect(page.locator('#manage-data')).to_be_visible()
        expect(page.locator('#notification-controls')).not_to_be_visible()
        page.locator('#settings-segments').get_by_role('button',name='Оформление',exact=True).click()
        expect(page.get_by_role('button',name='Тема',exact=True)).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert page.evaluate('window.botExits')==2  # Sent card opens the bot and closes the app.
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        assert not errors,errors
        if width==375:
            page.evaluate("() => navigate('mine')")
            expect(page.get_by_role('button',name='Твои цифры',exact=True)).to_have_attribute('aria-pressed','true')
            assert page.url.endswith('#analytics')
            page.evaluate("() => navigate('cards')")
            expect(page.locator('#cards-sheet')).to_be_visible()
            expect(page.locator('#card-preview')).to_be_visible(timeout=20000)
            assert page.url.endswith('#analytics')
            page.keyboard.press('Escape')
        ctx.close()
    browser.close()
print('M3 hubs: 5 viewports, 3 destinations, 64px floating dock, inline analytics, global/chat cards, CSV, 2 chat tabs, paged word sheets, notifications, no exits/overflow/JS errors')
