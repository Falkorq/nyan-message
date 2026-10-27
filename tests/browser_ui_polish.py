"""UI polish scenarios on synthetic data: real ordering, tab keys, text scale and SDK back."""
import copy,hashlib,hmac,json,time,os,re
import urllib.request
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

base=os.getenv('UX_TEST_URL','http://127.0.0.1:18924')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=Path('outputs/ui-polish');out.mkdir(parents=True,exist_ok=True)
errors=[]
media=[('Фото',498),('Голосовые',466),('Видео',54),('Видеосообщения',27),('Файлы',9),('Аудио',5),('Закрепления сообщений',1),('Сообщения с оформлением',7)]
request=urllib.request.Request(base+'/api/chats/1000?period=30&account=all&side=both&section=words',headers={'Authorization':'tma '+urlencode(fields)})
with urllib.request.urlopen(request,timeout=15) as response:synthetic_detail=json.load(response)

def no_overflow(page):
    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),page.evaluate('({width:innerWidth,scroll:document.documentElement.scrollWidth})')

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,height,theme,scale,native in [(320,712,'light',1,False),(390,844,'dark',1,True),(812,375,'light',1,False),(1100,900,'dark',1,True),(320,850,'dark',2,False)]:
        ctx=browser.new_context(viewport={'width':width,'height':height},reduced_motion='reduce',accept_downloads=True)
        script='''localStorage.setItem('nyan-interface',JSON.stringify({theme:THEME,avatars:false}));window.backShown=false;window.backHandler=null;
        window.Telegram={WebApp:{initData:AUTH,ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},
        BackButton:{onClick(fn){window.backHandler=fn},show(){window.backShown=true},hide(){window.backShown=false}},isVersionAtLeast(){return NATIVE;}}};'''
        script=script.replace('THEME',json.dumps(theme)).replace('AUTH',json.dumps(urlencode(fields))).replace('NATIVE',str(native).lower())
        ctx.add_init_script(script)
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        def detail(route):
            data=copy.deepcopy(synthetic_detail)
            if 'media' in data:
                data['media']=[dict(name=name,own=count//2,peer=count-count//2,total=count) for name,count in media]
                data['imported_messages']=17
                for side in ('o','p'):data['replies'][side]['normal']['median']=11
            route.fulfill(status=200,content_type='application/json',body=json.dumps(data))
        page.route('**/api/chats/**',detail)
        sorts=[]
        page.on('request',lambda req:sorts.append(req.url) if '/api/overview?' in req.url else None)
        page.goto(base+'/#chats');page.wait_for_load_state('networkidle');expect(page.locator('.chat-row').first).to_be_visible()
        if scale>1:page.evaluate('document.documentElement.style.fontSize="32px"')
        chat_sort=page.locator('.chat-sort .choice-trigger')
        expect(chat_sort).to_contain_text('Недавние ↓')
        chat_sort.click();page.get_by_role('option',name='По количеству сообщений',exact=True).click()
        expect(page.locator('.chat-sort .choice-trigger')).to_contain_text('Сообщения ↓')
        page.wait_for_function("state.sort==='messages' && document.getElementById('content').getAttribute('aria-busy')==='false'")
        expect(page.locator('.chat-sort .choice-trigger')).to_be_focused()
        assert any('sort=messages' in url for url in sorts)
        counts=page.locator('.chat-row .chat-value strong').all_text_contents()
        numbers=[int(''.join(c for c in text if c.isdigit())) for text in counts]
        assert numbers==sorted(numbers,reverse=True)
        no_overflow(page)
        page.screenshot(path=str(out/f'chats-{width}-x{scale}.png'))
        if width==390:
            # Exercise Visual Viewport geometry separately from a desktop window resize.
            page.get_by_role('searchbox',name='Поиск по чатам').focus()
            page.evaluate('''() => {Object.defineProperty(visualViewport,'height',{configurable:true,value:innerHeight-280});visualViewport.dispatchEvent(new Event('resize'));}''')
            expect(page.locator('body')).to_have_class(re.compile('keyboard-open'))
            expect(page.locator('#navigation')).not_to_be_visible()
            page.locator('.list-period').click();expect(page.locator('#period-sheet')).to_be_visible()
            assert page.locator('#period-sheet').evaluate('e=>e.getBoundingClientRect().bottom<=visualViewport.height+1')
            page.keyboard.press('Escape')
            page.get_by_role('searchbox',name='Поиск по чатам').focus()
            page.evaluate('''() => {Object.defineProperty(visualViewport,'scale',{configurable:true,value:2});visualViewport.dispatchEvent(new Event('resize'));}''')
            expect(page.locator('#navigation')).to_be_visible()
            page.evaluate("delete visualViewport.height;delete visualViewport.scale;visualViewport.dispatchEvent(new Event('resize'))")
        page.locator('.chat-row').first.click();expect(page.get_by_role('tablist',name='Разделы статистики чата')).to_be_visible()
        expect(page.locator('.media-row')).to_have_count(len(media))
        counts=lambda:[int(value) for value in page.locator('.media-row').evaluate_all('es=>es.map(e=>e.dataset.count)')]
        assert counts()==sorted(counts(),reverse=True)
        if width==390:
            page.locator('.media-panel').scroll_into_view_if_needed();page.screenshot(path=str(out/'media-default-390.png'))
        media_sort=page.locator('.media-sort .choice-trigger')
        media_sort.click();page.get_by_role('option',name='По количеству — от меньшего к большему',exact=True).click()
        assert counts()==sorted(counts())
        expect(media_sort).to_be_focused()
        media_sort.click();page.get_by_role('option',name='По названию',exact=True).click()
        assert page.locator('.media-row').evaluate_all("es=>{const names=es.map(e=>e.dataset.name);return names.join('|')===[...names].sort((a,b)=>a.localeCompare(b,'ru')).join('|')}")
        assert page.get_by_role('progressbar').count()==len(media)
        assert page.locator('.media-label').first.evaluate("e=>getComputedStyle(e).wordBreak")=='normal'
        assert page.locator('.media-label').evaluate_all('es=>es.every(e=>e.scrollWidth<=e.clientWidth+1)')
        assert page.locator('.media-amount strong').evaluate_all('es=>es.every(e=>getComputedStyle(e).whiteSpace==="nowrap")')
        no_overflow(page)
        page.locator('.media-panel').scroll_into_view_if_needed();page.screenshot(path=str(out/f'media-{width}-x{scale}.png'))
        overview=page.get_by_role('tab',name='Обзор и медиа',exact=True)
        activity=page.get_by_role('tab',name='Ритм и события',exact=True)
        overview.focus();page.keyboard.press('ArrowRight');expect(activity).to_be_focused()
        expect(overview).to_have_attribute('aria-selected','true')
        page.keyboard.press('Enter');expect(activity).to_have_attribute('aria-selected','true');expect(activity).to_be_focused()
        expect(page.get_by_role('tabpanel',name='Ритм и события')).to_be_visible()
        expect(page.locator('.reply-values .reply-time')).to_have_count(2)
        assert page.get_by_role('button',name='Все показатели ответов',exact=True).count()==1
        reply_height=page.locator('.reply-comparison').bounding_box()['height']
        assert reply_height<(700 if scale>1 else 300),(width,scale,reply_height)
        page.get_by_role('button',name='Все показатели ответов',exact=True).click()
        expect(page.locator('#data-body')).to_contain_text('Медиана длинной паузы')
        assert page.locator('#data-body .detail-group').count()==2
        page.keyboard.press('Escape')
        expect(page.locator('.info-note').filter(has_text='Данные из экспорта могут быть неполными.')).to_be_visible()
        page.get_by_role('button',name='Подробнее: Об импортированной истории',exact=True).click()
        expect(page.locator('#data-body')).to_contain_text('удалённых сообщениях')
        page.keyboard.press('Escape')
        page.locator('.reply-comparison').scroll_into_view_if_needed();page.screenshot(path=str(out/f'replies-{width}-x{scale}.png'))
        # Sticky tabs and header remain clear of focused controls after scrolling.
        media_back=page.get_by_role('tab',name='Обзор и медиа',exact=True);media_back.click()
        expect(media_back).to_have_attribute('aria-selected','true')
        page.locator('.media-sort .choice-trigger').focus()
        geometry=page.locator('.media-sort .choice-trigger').evaluate('e=>({top:e.getBoundingClientRect().top,tabs:document.querySelector(".detail-navigation").getBoundingClientRect().bottom})')
        assert geometry['top']>=geometry['tabs']-1,geometry
        if native:
            expect(page.get_by_role('button',name='Вернуться к чатам',exact=True)).not_to_be_visible()
            assert page.evaluate('window.backShown')
            page.evaluate('window.backHandler()')
        else:page.get_by_role('button',name='Вернуться к чатам',exact=True).click()
        expect(page.locator('.chat-row').first).to_be_visible()
        page.locator('#navigation [data-screen=settings]').click()
        page.locator('#settings-segments').get_by_role('button',name='Оформление',exact=True).click();expect(page.locator('.form-field .choice-trigger')).to_have_count(4)
        for field in page.locator('.form-field').all():
            gap=field.evaluate('e=>{const l=e.querySelector("label").getBoundingClientRect(),b=e.querySelector(".choice-trigger").getBoundingClientRect();return b.top-l.bottom}')
            assert 8<=gap<=12,gap
        page.get_by_role('button',name='Тема',exact=True).click();page.get_by_role('option',name='Тёмная',exact=True).click()
        expect(page.get_by_role('button',name='Тема',exact=True)).to_contain_text('Тёмная')
        no_overflow(page)
        page.locator('.form-field').first.scroll_into_view_if_needed();page.screenshot(path=str(out/f'settings-{width}-x{scale}.png'))
        assert page.locator('#navigation').evaluate('e=>e.getBoundingClientRect().height')==64
        assert not errors,errors
        ctx.close()
    browser.close()
print('PASS: 5 viewport/theme/text-scale/native-back combinations; actual chat and 3-way media sorting; accessible progress; 200% text reflow; compact replies with both detail sets; warning disclosures; manual keyboard tabs/focus clearance; settings spacing/selectors; floating dock; no overflow/JS errors')
