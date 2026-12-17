"""Regression: external SVG sprite icons must paint inside their SVG viewport.

A mismatched outer viewBox (the Material Symbols paths live in y=-960..0) put the
whole <use> shadow tree below the visible viewport, so every .ui-icon disappeared
in production even though the DOM node, size and fill were still present.
"""
import json
import os
from playwright.sync_api import sync_playwright
from test_webapp import signed
from browser_common import launch_browser, artifact_dir

BASE = os.environ['UX_TEST_URL']
OUT = artifact_dir('icons')
errors = []
checks = []


def icon_metrics(page, selector):
    return page.evaluate('''(selector) => Array.from(document.querySelectorAll(selector)).map(svg => {
        const r = svg.getBoundingClientRect();
        const use = svg.querySelector('use');
        if (!use) return {missing: true};
        const u = use.getBoundingClientRect();
        const ix = Math.max(0, Math.min(r.right, u.right) - Math.max(r.left, u.left));
        const iy = Math.max(0, Math.min(r.bottom, u.bottom) - Math.max(r.top, u.top));
        return {
            svg: [r.x, r.y, r.width, r.height],
            use: [u.x, u.y, u.width, u.height],
            visible_ratio: u.width && u.height ? (ix * iy) / (u.width * u.height) : 0,
            href: use.getAttribute('href') || '',
        };
    })''', selector)


def assert_icons(page, selector, minimum=1):
    metrics = icon_metrics(page, selector)
    assert len(metrics) >= minimum, (selector, len(metrics))
    for item in metrics:
        assert 'missing' not in item, (selector, item)
        assert item['use'][2] > 4 and item['use'][3] > 4, (selector, 'use rect collapsed', item)
        assert item['visible_ratio'] >= 0.6, (selector, 'icon painted outside its viewport', item)
    return metrics


with sync_playwright() as p:
    browser = launch_browser(p)
    for theme in ('dark', 'light'):
        ctx = browser.new_context(viewport={'width': 390, 'height': 900}, has_touch=True)
        prefs = json.dumps({'avatars': False, 'theme': theme, 'density': 'comfortable', 'motion': 'auto'})
        ctx.add_init_script('localStorage.setItem("nyan-interface",' + json.dumps(prefs) + ');window.Telegram={WebApp:{initData:' + json.dumps(signed()) + ',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page = ctx.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://telegram.org/**', lambda route: route.abort())
        page.goto(BASE + '/app#chats')
        page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
        page.wait_for_function("()=>Array.from(document.querySelectorAll('#navigation svg.ui-icon')).length===3")
        page.wait_for_timeout(500)
        checks += assert_icons(page, '#navigation .nav-indicator svg.ui-icon', 3)
        checks += assert_icons(page, '.archive-entry svg.ui-icon', 1)
        page.locator('#navigation [data-screen=analytics]').click()
        page.wait_for_timeout(500)
        checks += assert_icons(page, '#navigation .nav-indicator svg.ui-icon', 3)
        page.screenshot(path=str(OUT / f'icons-390-{theme}.png'))
        ctx.close()
    browser.close()

assert not errors, errors
(OUT / 'icons-checks.json').write_text(json.dumps(dict(checks=checks, errors=errors), indent=2), encoding='utf-8')
print(f'Passed: {len(checks)} icon boxes paint inside their SVG viewport (dark/light).')
