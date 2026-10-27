"""Synthetic Mini App preference checks."""
import hashlib, hmac, json, time, os, re
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect
fields={'auth_date':str(int(time.time())), 'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash']=hmac.new(secret, '\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
out=Path('outputs/browser');out.mkdir(parents=True,exist_ok=True)
errors=[]
def contrast(first, second):
    def luminance(color):
        if len(color)==4:color='#'+''.join(c*2 for c in color[1:])
        rgb=[int(color[i:i+2],16)/255 for i in (1,3,5)]
        linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb]
        return sum(a*b for a,b in zip(linear,[.2126,.7152,.0722]))
    a,b=sorted([luminance(first),luminance(second)])
    return (b+.05)/(a+.05)
def hex_rgb(value):
    return '#'+''.join(f'{int(n):02x}' for n in re.findall(r'\d+',value)[:3])

def pick(page,label,value):
    page.get_by_role('button',name=label,exact=True).click()
    page.get_by_role('option',name=value,exact=True).click()

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,height in [(320,712),(375,812),(812,375)]:
        context=browser.new_context(viewport={'width':width,'height':height})
        context.add_init_script('window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(os.getenv('UX_TEST_URL','http://127.0.0.1:8765'));page.wait_for_load_state('networkidle')
        page.locator('#navigation [data-screen=settings]').click()
        page.locator('#settings-segments').get_by_role('button',name='Оформление',exact=True).click()
        for mode in ['light','dark']:
            pick(page,'Тема','Светлая' if mode=='light' else 'Тёмная')
            for palette,label in [('lavender','Сирень'),('ocean','Океан'),('mint','Мята'),('rose','Роза'),('amber','Янтарь'),('graphite','Графит')]:
                page.get_by_role('radio',name=label,exact=True).check()
                assert page.evaluate('document.documentElement.dataset.palette')==palette
                assert page.get_by_role('radio',name=label,exact=True).is_checked()
                page.evaluate("() => Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{})))")
                colors=page.evaluate('''() => {
                  const s=getComputedStyle(document.documentElement);
                  return Object.fromEntries(['bg','surface','subtle','soft','text','muted','accent','peer-soft','peer-text'].map(k=>[k,s.getPropertyValue('--'+k).trim()]));
                }''')
                for foreground,background in [('text','bg'),('muted','bg'),('text','surface'),('muted','surface'),('text','subtle'),('muted','subtle'),('muted','soft'),('accent','soft'),('peer-text','peer-soft'),('bg','accent')]:
                    assert contrast(colors[foreground],colors[background])>=4.5,(mode,palette,foreground,background)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert page.locator('meta[name=theme-color]').get_attribute('content')==colors['bg']
                for item in page.locator('.settings-group .choice-trigger').evaluate_all("els=>els.map(e=>{const s=getComputedStyle(e);return [s.color,s.backgroundColor]})"):
                    assert contrast(hex_rgb(item[0]),hex_rgb(item[1]))>=4.5,(mode,palette,item)
                if palette=='ocean':
                    page.get_by_role('button',name='Форма аватарок',exact=True).click()
                    expect(page.locator('#choices-sheet')).to_be_visible()
                    page.evaluate("() => Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{})))")
                    assert page.locator('#choices-sheet').evaluate("e=>getComputedStyle(e,'::backdrop').backgroundColor")=='rgba(0, 0, 0, 0.32)'
                    selected=page.locator('#choices-sheet [aria-selected=true]')
                    fg,bg=selected.evaluate("e=>{const s=getComputedStyle(e);return [s.color,s.backgroundColor]}")
                    assert contrast(hex_rgb(fg),hex_rgb(bg))>=4.5
                    page.screenshot(path=str(out/f'settings-choice-ocean-{mode}-{width}.png'))
                    page.keyboard.press('Escape')

        page.get_by_role('radio',name='Мята',exact=True).check()
        pick(page,'Форма аватарок','Круглая')
        assert page.locator('.appearance-preview .avatar').evaluate('(el)=>getComputedStyle(el).borderRadius')=='50%'
        page.evaluate('scrollTo(0,0)')
        page.screenshot(path=str(out/f'appearance-{width}.png'))
        pick(page,'Тема','Тёмная')
        pick(page,'Плотность списка чатов','Компактная')
        pick(page,'Анимации','Выключены')
        page.locator('#setting-avatars').uncheck()
        for key,value in [('theme','dark'),('motion','off'),('density','compact')]:
            assert page.evaluate(f'document.documentElement.dataset.{key}')==value
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.keyboard.press('Tab')
        page.get_by_role('button',name='Тема',exact=True).focus()
        assert page.get_by_role('button',name='Тема',exact=True).evaluate('(el)=>getComputedStyle(el).outlineStyle')!='none'
        page.screenshot(path=str(out/f'preferences-{width}.png'))
        avatar_requests=[]
        page.on('request',lambda request:avatar_requests.append(request.url) if '/api/avatars/' in request.url else None)
        page.reload();page.wait_for_load_state('networkidle')
        assert not avatar_requests
        assert page.evaluate('document.documentElement.dataset.theme')=='dark'
        assert page.evaluate('document.documentElement.dataset.palette')=='mint'
        assert page.evaluate('document.documentElement.dataset.avatarShape')=='round'
        page.locator('#navigation [data-screen=chats]').click()
        expect(page.locator('.chat-row').first).to_be_visible()
        assert page.locator('.chat-row').first.evaluate('(el)=>el.getBoundingClientRect().height')>=48
        page.locator('#navigation [data-screen=settings]').click()
        page.locator('#settings-segments').get_by_role('button',name='Оформление',exact=True).click()
        assert not page.locator('#setting-avatars').is_checked()
        page.locator('#setting-avatars').check()
        pick(page,'Анимации','С учётом настроек устройства')
        page.emulate_media(reduced_motion='reduce')
        assert page.locator('#settings-sheet').evaluate('(el)=>getComputedStyle(el).animationName')=='none'
        pick(page,'Тема','Как в Telegram или системе')
        page.emulate_media(color_scheme='light');page.wait_for_function("() => document.documentElement.dataset.theme==='light'")
        page.emulate_media(color_scheme='dark');page.wait_for_function("() => document.documentElement.dataset.theme==='dark'")
        with page.expect_response(lambda response:'/api/avatars/refresh' in response.url) as refreshed:
            page.get_by_role('button',name='Обновить аватарки',exact=True).click()
        assert refreshed.value.status in (200,429)
        expect(page.locator('#settings-status')).to_contain_text('Серверный кеш обновлён' if refreshed.value.status==200 else 'Фото уже обновляются')
        page.get_by_role('button',name='Сбросить настройки интерфейса',exact=True).click()
        assert page.evaluate('document.documentElement.dataset.palette')=='lavender'
        assert page.get_by_role('radio',name='Сирень',exact=True).is_checked()
        assert page.get_by_role('button',name='Форма аватарок',exact=True).inner_text()=='Выразительная'
        page.reload();page.wait_for_load_state('networkidle')
        assert page.evaluate('document.documentElement.dataset.palette')=='lavender'
        context.close()
    browser.close()
assert not errors,errors
print('Preferences checks passed: 3 viewports, persistence, avatar opt-out, auto theme, reduced motion, focus; JS errors: 0')
