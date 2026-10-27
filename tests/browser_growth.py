"""Run against browser_fixture.py --admin --port 8766."""
import json,hashlib,hmac,time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect


def auth(actor):
    f={'auth_date':str(int(time.time())),'user':json.dumps({'id':actor}),'query_id':'synthetic'}
    secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
    f['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(f.items())).encode(),hashlib.sha256).hexdigest()
    return urlencode(f)


out=Path('outputs/browser');out.mkdir(parents=True,exist_ok=True)
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width,theme in [(1280,'dark'),(390,'light'),(320,'dark')]:
        ctx=browser.new_context(viewport={'width':width,'height':900})
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda r:r.abort())
        page.add_init_script('window.Telegram={WebApp:{initData:'+json.dumps(auth(100))+',colorScheme:'+json.dumps(theme)+',ready(){},expand(){}}};')
        page.goto('http://127.0.0.1:8766/admin')
        def ready():
            expect(page.locator('#content')).to_have_attribute('aria-busy','false')
            expect(page.locator('#status')).to_be_hidden()
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),str(width)
        ready();expect(page.get_by_text('Платёжные провайдеры',exact=True)).to_be_visible()
        page.screenshot(path=str(out/f'growth-overview-{width}-{theme}.png'),full_page=True)
        for tab in ['Пользователи','Закупы','Оплаты','Удержание','Сервис']:
            page.get_by_role('button',name=tab,exact=True).click();ready()
            if tab=='Пользователи':
                page.get_by_role('button',name='Тестовый пользователь',exact=False).first.click()
                expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Закрыть',exact=True).click()
            if tab=='Закупы':
                page.get_by_role('button',name='Канал про Telegram',exact=True).click()
                expect(page.get_by_text('Когорта за всё время',exact=True)).to_be_visible()
                page.get_by_role('button',name='Закрыть',exact=True).click()
                if width==1280:
                    page.get_by_role('button',name='Новая кампания',exact=True).click()
                    page.get_by_label('Название размещения').fill('Browser campaign')
                    page.get_by_label('Источник / канал').fill('Synthetic')
                    page.get_by_role('button',name='Сохранить',exact=True).click();ready()
                    page.get_by_role('button',name='Browser campaign',exact=True).click()
                    page.get_by_role('button',name='Добавить расход',exact=True).click()
                    page.get_by_label('Фактически потрачено, ₽').fill('555')
                    page.get_by_label('Показы из отчёта площадки').fill('12000')
                    page.get_by_label('Клики из отчёта площадки').fill('300')
                    page.get_by_role('button',name='Сохранить',exact=True).click();ready()
                    page.get_by_role('button',name='Browser campaign',exact=True).click()
                    page.get_by_role('button',name='Изменить',exact=True).click()
                    expect(page.get_by_label('Фактически потрачено, ₽')).to_have_value('555.00')
                    page.get_by_label('Фактически потрачено, ₽').fill('600')
                    page.get_by_role('button',name='Сохранить',exact=True).click();ready()
            if tab=='Оплаты' and width==1280:
                page.get_by_role('button',name='Указать',exact=True).first.click()
                page.locator('[name=net_rub]').fill('123.45')
                page.get_by_role('button',name='Сохранить',exact=True).click();ready()
            page.screenshot(path=str(out/f'growth-{tab}-{width}.png'),full_page=True)
        page.get_by_role('button',name='Как считаем',exact=True).click()
        expect(page.get_by_role('dialog')).to_be_visible()
        page.get_by_role('button',name='Закрыть',exact=True).click()
        ctx.close()
    browser.close()
assert not errors,errors
print('Owner analytics: desktop + 390/320px, 6 screens, user/campaign details, create/edit expenses, settlement, definitions: OK')
