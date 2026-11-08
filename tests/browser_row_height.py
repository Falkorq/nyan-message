"""Regression: middle chat rows must not shrink through CSS :active specificity."""
import json
import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from test_webapp import signed

BASE=os.environ['UX_TEST_URL']
OUT=Path(os.getenv('BRAND_ARTIFACT_DIR','outputs/row-height-fix-20261108/browser'))
OUT.mkdir(parents=True,exist_ok=True)
checks=[];errors=[]
PHOTO=Path('business_tools/web/nyan-icon.jpg').read_bytes()


def snapshot(page,row):
    return row.evaluate('''e=>{
      const r=e.getBoundingClientRect(),s=getComputedStyle(e),a=e.querySelector('.avatar').getBoundingClientRect();
      return {width:r.width,height:r.height,padding:s.padding,gap:s.gap,radius:s.borderRadius,
        transform:s.transform,scale:s.scale,avatar:[a.x-r.x,a.y-r.y,a.width,a.height],
        siblings:Array.from(e.parentElement.children).map(n=>{
          const b=n.getBoundingClientRect();return [b.x-r.x,b.y-r.y,b.width,b.height];})};
    }''')


def hold(page,row,touch,label):
    row.evaluate('e=>e.scrollIntoView({block:"center",behavior:"instant"})');page.wait_for_timeout(250)
    before=snapshot(page,row);box=row.bounding_box();x=box['x']+25;y=box['y']+box['height']/2
    page.screenshot(path=str(OUT/f'{label}-idle.png')) if label=='390-comfortable-dark-middle-mouse' else None
    cdp=page.context.new_cdp_session(page) if touch else None
    if touch:cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x,'y':y}]})
    else:page.mouse.move(x,y);page.mouse.down()
    expect(row).to_have_class(re.compile(r'.*row-pressed.*'))
    samples=[]
    for delay in (16,120,500):
        page.wait_for_timeout(delay);samples.append(snapshot(page,row))
    if label=='390-comfortable-dark-middle-mouse':page.screenshot(path=str(OUT/f'{label}-pressed.png'))
    assert all(sample==before for sample in samples),(label,before,samples)
    # Gesture cancellation must not activate a row, including one with a photo.
    if touch:
        cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x+16,'y':y}]})
        cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]});cdp.detach()
    else:page.mouse.move(x+16,y);page.mouse.up()
    expect(row).not_to_have_class(re.compile(r'.*row-pressed.*'))
    assert snapshot(page,row)==before,label
    assert page.evaluate('state.selected===null'),label
    return dict(case=label,before=before,samples=samples)


with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for width in (320,390,1100):
        ctx=browser.new_context(viewport={'width':width,'height':1000},has_touch=True,reduced_motion='no-preference')
        prefs=json.dumps({'avatars':True,'theme':'dark','density':'comfortable','motion':'auto'})
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(prefs)+');window.Telegram={WebApp:{initData:'+json.dumps(signed())+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('https://telegram.org/**',lambda route:route.abort())
        page.route('**/api/avatars/**',lambda route:route.fulfill(body=PHOTO,content_type='image/jpeg'))
        page.goto(BASE+'/#chats');page.wait_for_function("()=>$('content').getAttribute('aria-busy')==='false'")
        page.evaluate('document.fonts.ready');page.wait_for_timeout(400)
        rows=page.locator('.mobile-list>.list>.chat-row');assert rows.count()>3
        # A clone within the real list class exercises :only-child separately.
        page.evaluate('''()=>{const list=document.querySelector('.mobile-list>.list'),solo=list.cloneNode(false);
          solo.id='single-row-regression';solo.append(list.children[1].cloneNode(true));list.after(solo);}''')
        positions=[('first',rows.first),('middle',rows.nth(1)),('last',rows.last),
                   ('only',page.locator('#single-row-regression>.chat-row'))]
        for density in ('comfortable','compact'):
            page.evaluate('d=>document.documentElement.dataset.density=d',density)
            for theme in ('dark','light'):
                page.evaluate('t=>document.documentElement.dataset.theme=t',theme)
                for name,row in positions:
                    # Loaded photos are fixed-size just like the user's screenshot.
                    row.scroll_into_view_if_needed();page.wait_for_timeout(150)
                    if not row.locator('.avatar img').count():
                        row.locator('.avatar').evaluate('''e=>{const img=document.createElement('img');
                          img.src='/nyan-icon.jpg';img.alt='';e.replaceChildren(img);e.classList.add('has-photo');}''')
                    page.wait_for_function('()=>Array.from(document.querySelectorAll(".avatar img")).every(e=>e.complete)')
                    for touch in (False,True):
                        label=f'{width}-{density}-{theme}-{name}-'+('touch' if touch else 'mouse')
                        checks.append(hold(page,row,touch,label))
                heights=[row.evaluate('e=>e.getBoundingClientRect().height') for _,row in positions]
                assert len(set(heights))==1,(width,density,theme,heights)
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        # Ordinary navigation must still work after the cancelled holds.
        rows.nth(1).click();expect(page.locator('.contact-header')).to_be_visible()
        ctx.close()
    browser.close()
assert not errors,errors
(OUT/'row-height-checks.json').write_text(json.dumps(dict(checks=checks,errors=errors),indent=2),encoding='utf-8')
print(f'Passed: {len(checks)} native holds; first/middle/last/only, 3 widths, both densities/themes, loaded photos; no row or sibling displacement.')
