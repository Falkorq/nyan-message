"""Archive chat list, message reader, history, navigation, themes and narrow viewports."""
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect
from browser_common import launch_browser, artifact_dir

base=os.getenv('UX_TEST_URL','http://127.0.0.1:18880')
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
out=artifact_dir('archive')
errors=[]
with sync_playwright() as p:
    browser=launch_browser(p)
    for width,theme in [(320,'light'),(390,'dark'),(1100,'light')]:
        ctx=browser.new_context(viewport={'width':width,'height':900},reduced_motion='reduce')
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.goto(base+'/app#chats');expect(page.locator('.chat-row').first).to_be_visible()
        page.locator('#page-actions').click();page.locator('#action-sheet').get_by_role('button',name='Архив переписки',exact=True).click()
        expect(page.locator('#title')).to_have_text('Архив переписки')
        expect(page.locator('.archive-chat-row').first).to_be_visible()
        expect(page.locator('.archive-chat-row').first).to_have_class(re.compile(r'\bchat-row\b'))
        expect(page.locator('.archive-chat-row').first.locator('.avatar')).to_be_visible()
        expect(page.locator('.archive-feedback')).to_have_text('')
        page.screenshot(path=str(out/f'chat-list-{width}.png'),full_page=True)
        page.get_by_role('button',name='Удалённые',exact=True).click()
        expect(page.locator('.archive-chat-row')).to_have_count(1)
        page.get_by_role('button',name='Все',exact=True).click()
        expect(page.locator('.archive-chat-row',has_text='Synthetic').first).to_be_visible()
        page.locator('.archive-chat-row',has_text='Synthetic').first.click()
        expect(page.locator('.archive-message').first).to_be_visible()
        expect(page.locator('.archive-message')).to_have_count(2)
        edited_row=page.locator('.archive-message',has_text='Исправленный текст')
        expect(edited_row).to_have_count(1)
        expect(edited_row.locator('.archive-label').first).to_contain_text('Удалено')
        edited_row.locator('.archive-history summary').click()
        expect(edited_row.locator('.archive-version')).to_have_count(2)
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(out/f'deleted-history-{width}.png'),full_page=True)
        page.get_by_role('button',name='К архиву',exact=True).click()
        expect(page.locator('.archive-chat-row').first).to_be_visible()
        page.get_by_role('button',name='К чатам',exact=True).click()
        expect(page.locator('.chat-row').first).to_be_visible()
        nav_id='#desktop-navigation' if width>=1024 else '#navigation'
        expect(page.locator(f'{nav_id} [aria-current=page]')).to_have_attribute('data-screen','chats')
        page.locator(f'{nav_id} [data-screen=analytics]').click()
        expect(page.locator('.analytics-hero')).to_be_visible()
        ctx.close()
    browser.close()
assert not errors,errors
print('Archive: chat list, reader, history, navigation, light/dark and 320/390/1100px passed')
