"""Sustained native pointer presses and single-layer selectors, synthetic data only."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from test_webapp import signed

BASE=os.environ['UX_TEST_URL']
OUT=Path(os.getenv('BRAND_ARTIFACT_DIR','outputs/ui-followup-20261108/browser'))
OUT.mkdir(parents=True,exist_ok=True)
checks=[];errors=[]


def ready(page):
    page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
    page.wait_for_timeout(400)


def geometry(row):
    return row.evaluate('''e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
      return {x:r.x,y:r.y,width:r.width,height:r.height,radius:s.borderRadius,
        transform:s.transform,scale:s.scale};}''')


def hold(page,row,touch=False):
    row.scroll_into_view_if_needed();page.wait_for_timeout(350)
    before=geometry(row);box=row.bounding_box();x=box['x']+25;y=box['y']+box['height']/2
    cdp=page.context.new_cdp_session(page) if touch else None
    if touch:cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x,'y':y}]})
    else:page.mouse.move(x,y);page.mouse.down()
    samples=[]
    expect(row).to_have_class(__import__('re').compile(r'.*row-pressed.*'))
    # Includes the start, transition midpoint and a genuine long press.
    for delay in (16,120,300,500):
        page.wait_for_timeout(delay);samples.append(geometry(row))
    assert all(s==before for s in samples),(touch,before,samples)
    assert before['transform']=='none' and before['scale']=='none',before
    # Cancel through a real pointer move; no accidental navigation after release.
    if touch:
        cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x+15,'y':y}]})
        cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]});cdp.detach()
    else:page.mouse.move(x+15,y);page.mouse.up()
    expect(row).not_to_have_class(__import__('re').compile(r'.*row-pressed.*'))
    assert page.evaluate('state.selected===null')
    return dict(input='touch' if touch else 'mouse',before=before,samples=samples)


def single_layer(page,group):
    expect(group.locator('.segment-indicator')).to_have_count(1)
    target=group.locator('button').nth(1);target.scroll_into_view_if_needed()
    target.hover();box=target.bounding_box();page.mouse.down()
    page.wait_for_timeout(180)
    assert target.evaluate("e=>getComputedStyle(e).backgroundColor")=='rgba(0, 0, 0, 0)'
    assert target.locator('md-ripple').evaluate_all("es=>es.every(e=>getComputedStyle(e).display==='none')")
    page.mouse.up();page.wait_for_timeout(400)
    selected=group.locator('button[aria-pressed=true]')
    a=selected.bounding_box();b=group.locator('.segment-indicator').bounding_box()
    assert all(abs(a[k]-b[k])<1 for k in ('x','y','width','height')),(a,b)
    selected.focus();page.keyboard.press('Shift+Tab');page.keyboard.press('Tab')
    assert selected.evaluate("e=>getComputedStyle(e).outlineStyle")!='none'
    selected.evaluate('e=>e.blur()')


with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in (320,390,1100):
        for motion in ('normal','reduced','off'):
            ctx=browser.new_context(viewport={'width':width,'height':1000},has_touch=True,
                                   reduced_motion='reduce' if motion=='reduced' else 'no-preference')
            prefs=json.dumps({'avatars':False,'theme':'dark','motion':'off' if motion=='off' else 'auto'})
            ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(prefs)+');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
            page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
            page.route('https://telegram.org/**',lambda route:route.abort())
            page.goto(BASE+'/#chats');ready(page)
            page.evaluate("document.documentElement.dataset.motion='off'" if motion=='off' else "delete document.documentElement.dataset.motion")
            row=page.locator('.chat-row').nth(1)
            samples=[hold(page,row),hold(page,row,True)]
            tools=page.locator('.contact-list-heading');a=tools.locator('.compact-choice').bounding_box();b=tools.locator('.list-period').bounding_box()
            assert abs(a['width']-b['width'])<1 and abs(b['x']-(a['x']+a['width'])-8)<1,(a,b)
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            page.screenshot(path=str(OUT/f'chats-hold-{width}-{motion}.png'))
            row.click();ready(page)
            expect(page.locator('.contact-header')).to_be_visible()
            expect(page.locator('.scope-bar #period-scope')).to_have_count(1)
            checks.append(dict(width=width,motion=motion,holds=samples,click_opens=True))
            ctx.close()
    # Real hover/down/up with motion enabled, including the wrapping card selector.
    ctx=browser.new_context(viewport={'width':390,'height':1000},reduced_motion='no-preference')
    ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false,"theme":"dark"}\');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
    page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
    page.route('https://telegram.org/**',lambda route:route.abort())
    page.goto(BASE+'/#analytics');ready(page)
    expect(page.locator('.page-actions-group #period-scope')).to_be_visible()
    assert page.locator('.scope-bar').is_hidden()
    single_layer(page,page.locator('#content .hub-segments'))
    page.screenshot(path=str(OUT/'analytics-390.png'))
    page.locator('#card-action').click();expect(page.locator('#cards-sheet')).to_be_visible()
    single_layer(page,page.locator('#cards-sheet .choice-segments').nth(1))
    page.screenshot(path=str(OUT/'card-period-390.png'))
    page.get_by_role('button',name='Закрыть карточку',exact=True).click()
    # Desktop and narrow heading must never leave a standalone period row.
    for width in (320,390,1100):
        page.set_viewport_size({'width':width,'height':1000});page.wait_for_timeout(350)
        group=page.locator('.page-actions-group');buttons=group.locator('button').all()
        boxes=[b.bounding_box() for b in buttons if b.is_visible()]
        assert all(abs(b['y']-boxes[0]['y'])<1 for b in boxes),boxes
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        page.screenshot(path=str(OUT/f'analytics-toolbar-{width}.png'))
    checks.append(dict(selectors='single layer, keyboard focus, three heading widths'))
    page.set_viewport_size({'width':390,'height':1000})
    page.evaluate("navigate('archive')");ready(page)
    archive=page.locator('.archive-chat-row').first
    expect(archive).to_be_visible()
    archive_samples=[hold(page,archive),hold(page,archive,True)]
    archive.click();ready(page)
    expect(page.locator('.archive-message').first).to_be_visible()
    checks.append(dict(archive_holds=archive_samples,archive_click_opens=True))
    assert not errors,errors
    browser.close()
(OUT/'ui-followup-checks.json').write_text(json.dumps({'checks':checks,'errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
print('Passed: 20 native sustained holds, 10 row navigations, single-layer selectors and responsive toolbars.')
