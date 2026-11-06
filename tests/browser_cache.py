"""Cold/warm loads with Chromium cache enabled; only the Telegram SDK is mocked."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright, expect

fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 100})}
secret = hmac.new(b'WebAppData', b'test-token', hashlib.sha256).digest()
fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
url = os.getenv('UX_TEST_URL', 'http://127.0.0.1:8769')
out = Path('outputs/cache')
out.mkdir(parents=True, exist_ok=True)
errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
    context = browser.new_context(viewport={'width': 360, 'height': 800}, color_scheme='dark')
    context.add_init_script('''
      window.Telegram={WebApp:{initData:INIT_DATA,initDataUnsafe:{user:{id:100}},colorScheme:'dark',
      ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};
      window.appearanceFrames=[];
      function sample(){if(document.body && getComputedStyle(document.documentElement).getPropertyValue('--bg')){
        appearanceFrames.push({theme:document.documentElement.dataset.theme,plan:document.documentElement.dataset.plan,
          background:getComputedStyle(document.body).backgroundColor});
      }requestAnimationFrame(sample);}requestAnimationFrame(sample);
    '''.replace('INIT_DATA', json.dumps(urlencode(fields))))
    page = context.new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    cdp = context.new_cdp_session(page)
    cdp.send('Network.enable')
    # Playwright routing disables the cache: block only this external script via CDP.
    cdp.send('Network.setBlockedURLs', {'urls': ['https://telegram.org/*']})
    cdp.send('Network.emulateNetworkConditions', {'offline': False, 'latency': 150,
        'downloadThroughput': 200 * 1024, 'uploadThroughput': 100 * 1024})

    def measure(suffix):
        page.goto(url + '/' + suffix)
        expect(page.locator('#title')).to_have_text('Статистика за 7 дней', timeout=30000)
        page.wait_for_load_state('networkidle')
        return page.evaluate('''() => ({
          bytes:performance.getEntriesByType('navigation').reduce((n,e)=>n+e.transferSize,0)+
            performance.getEntriesByType('resource').reduce((n,e)=>n+e.transferSize,0),
          resources:performance.getEntriesByType('resource').map(e=>({url:e.name,bytes:e.transferSize,size:e.decodedBodySize})),
          frames:appearanceFrames
        })''')

    cold = measure('')
    warm = measure('?reopen=1')
    assert warm['bytes'] < 200000, warm['bytes']
    assert warm['frames'] and all(f['theme'] == 'dark' and f['plan'] == 'free' for f in warm['frames']), warm['frames']
    assert all(f['background'] == 'rgb(20, 18, 24)' for f in warm['frames']), warm['frames']
    fonts = [r for r in cold['resources'] if '.woff2' in r['url']]
    assert fonts and not any('.ttf' in r['url'] for r in cold['resources'])
    assert all(r['bytes'] == 0 for r in warm['resources'] if '?v=' in r['url']), warm['resources']
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.screenshot(path=str(out / 'dark-free-360.png'), full_page=True)
    # Stored Pro belongs only to the matching Telegram actor and expires locally.
    page.evaluate("localStorage.setItem('nyan-plan:100',JSON.stringify({plan:'pro',until:Date.now()+60000}))")
    page.goto(url + '/?cached-pro=1', wait_until='domcontentloaded')
    # Server Free response must correct a stale Pro hint.
    expect(page.locator('html')).to_have_attribute('data-plan', 'free')
    page.evaluate("localStorage.setItem('nyan-plan:200',JSON.stringify({plan:'pro',until:Date.now()+60000}));localStorage.removeItem('nyan-plan:100')")
    page.goto(url + '/?other-actor=1')
    expect(page.locator('html')).to_have_attribute('data-plan', 'free')
    assert not errors, errors
    result = {'cold_bytes': cold['bytes'], 'warm_bytes': warm['bytes'],
              'network': '150ms latency, 200 KiB/s down', 'viewport': '360x800',
              'telegram_sdk': 'synthetic SDK; external script blocked via CDP',
              'cold': cold, 'warm': warm}
    (out / 'measurements.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('cold', 'warm')}))
    context.close()
    browser.close()
