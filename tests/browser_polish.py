"""Synthetic local UI checks. No live bot, credentials or working data."""
import os,json,time,hashlib,hmac
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

base=os.getenv('UX_TEST_URL','http://127.0.0.1:8865')
out=Path('outputs/ui-polish-20261109');out.mkdir(exist_ok=True,parents=True)
fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
errors=[];results=[];contrasts=[]
def contrast(a,b):
    def lum(rgb):
        v=[x/255 for x in rgb[:3]]
        v=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in v]
        return .2126*v[0]+.7152*v[1]+.0722*v[2]
    x,y=sorted((lum(a),lum(b)));return (y+.05)/(x+.05)
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    for width,theme in ((390,'dark'),(320,'light'),(1100,'light')):
        ctx=browser.new_context(viewport={'width':width,'height':844},reduced_motion='no-preference')
        ctx.add_init_script('localStorage.setItem("nyan-interface",'+json.dumps(json.dumps({'theme':theme,'avatars':False}))+');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('https://telegram.org/**',lambda r:r.abort())
        page.route('**/api/avatars/*?**',lambda r:r.fulfill(status=204,headers={'X-Avatar-State':'none'}))
        page.goto(base+'/#chats');page.wait_for_load_state('networkidle')
        expect(page.locator('.chat-row').first).to_be_visible()
        assert page.locator('#subtitle').text_content()==''
        if width==390:
            for palette in ('lavender','ocean','mint','rose','amber','graphite'):
                for color_theme in ('light','dark'):
                    page.evaluate('([p,t])=>{preferences.palette=p;preferences.theme=t;applyPreferences()}',[palette,color_theme]);page.wait_for_timeout(60)
                    pair=page.locator('.search-field').evaluate('''e=>{
                      const rgb=s=>s.match(/[\\d.]+/g).slice(0,3).map(Number),style=getComputedStyle(e);
                      return {fg:rgb(style.borderTopColor),bg:rgb(style.backgroundColor)};
                    }''')
                    ratio=contrast(pair['fg'],pair['bg']);assert ratio>=3,(palette,color_theme,pair,ratio)
                    contrasts.append(dict(label='search-outline',palette=palette,theme=color_theme,ratio=ratio,threshold=3,**pair))
            page.evaluate('([p,t])=>{preferences.palette=p;preferences.theme=t;applyPreferences()}',['lavender',theme])
        page.locator('#navigation [data-screen=analytics]').click();page.wait_for_load_state('networkidle')
        expect(page.locator('.hero-number')).to_be_visible()
        page.wait_for_timeout(400)
        page.screenshot(path=str(out/f'analytics-{width}-{theme}.png'),full_page=True)
        if width==390:
            for palette in ('lavender','ocean','mint','rose','amber','graphite'):
                for color_theme in ('light','dark'):
                    page.evaluate('([p,t])=>{preferences.palette=p;preferences.theme=t;applyPreferences()}',[palette,color_theme])
                    page.wait_for_timeout(60)
                    pairs=page.evaluate('''() => {
                      const rgb=s=>s.match(/[\\d.]+/g).slice(0,3).map(Number);
                      const style=s=>getComputedStyle(document.querySelector(s));
                      const pair=(label,fg,bg,threshold)=>({label,fg:rgb(fg),bg:rgb(bg),threshold});
                      const hero=style('.analytics-hero'),num=style('.hero-number'),kpi=style('.kpi'),label=style('.kpi-label');
                      const tab=style('.hub-segments button[aria-pressed=true]'),pill=style('.hub-segments .segment-indicator'),group=style('.hub-segments');
                      return [pair('hero',num.color,hero.backgroundColor,3),pair('metric-label',label.color,kpi.backgroundColor,4.5),
                        pair('selected-label',tab.color,pill.backgroundColor,4.5),pair('selected-fill',pill.backgroundColor,group.backgroundColor,3)];
                    }''')
                    for item in pairs:
                        ratio=contrast(item['fg'],item['bg']);assert ratio>=item['threshold'],(palette,color_theme,item,ratio)
                        contrasts.append(dict(palette=palette,theme=color_theme,ratio=ratio,**item))
            page.evaluate('([p,t])=>{preferences.palette=p;preferences.theme=t;applyPreferences()}',['lavender',theme])
        metrics=page.locator('.kpi strong').evaluate_all('(es)=>es.map(e=>({y:e.getBoundingClientRect().y,text:e.textContent,display:getComputedStyle(e.parentElement).display,rows:getComputedStyle(e.parentElement).gridTemplateRows,parentY:e.parentElement.getBoundingClientRect().y}))')
        if metrics and metrics[0]['display']!='grid':
            print('Styles:',page.evaluate('Array.from(document.styleSheets).map(s=>({href:s.href,disabled:s.disabled}))'))
            print('Polish asset:',page.request.get(base+'/polish.css').status)
        if len(metrics)>=4:
            assert abs(metrics[0]['y']-metrics[1]['y'])<1,metrics
            assert abs(metrics[2]['y']-metrics[3]['y'])<1,metrics
        page.screenshot(path=str(out/f'analytics-{width}-{theme}.png'),full_page=True)
        page.locator('#navigation [data-screen=chats]').click();page.wait_for_load_state('networkidle')
        page.locator('.chat-row').first.click();page.wait_for_load_state('networkidle')
        expect(page.locator('.detail-navigation')).to_be_visible()
        page.evaluate('window.savedNav=document.querySelector(".detail-navigation");window.detailRequests=0')
        page.on('request',lambda req:page.evaluate('window.detailRequests++') if '/api/chats/' in req.url else None)
        page.locator('#detail-tab-activity').click();page.wait_for_timeout(220)
        expect(page.locator('#detail-tab-activity')).to_have_attribute('aria-selected','true')
        assert page.evaluate('window.savedNav===document.querySelector(".detail-navigation")')
        assert page.evaluate('window.detailRequests')==0
        assert page.locator('.brand-loading').count()==0
        page.locator('#detail-tab-overview').click();page.wait_for_timeout(220)
        assert page.evaluate('window.savedNav===document.querySelector(".detail-navigation")')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
        if width==390:
            held=[]
            page.route('**/api/chats/**',lambda route:held.append(route))
            page.evaluate('window.savedSide=document.querySelector(".side-selector")')
            page.locator('.side-selector button').nth(2).click()
            page.wait_for_function('document.querySelector("#content").getAttribute("aria-busy")==="true"')
            expect(page.locator('.side-selector button').nth(2)).to_have_attribute('aria-pressed','true')
            assert page.evaluate('window.savedSide===document.querySelector(".side-selector")')
            page.locator('.side-selector button').nth(1).click()
            page.wait_for_function('state.side==="o"')
            assert len(held)==2,len(held)
            response=ctx.request.get(held[1].request.url,headers={'Authorization':'tma '+urlencode(fields)})
            assert response.status==200
            held[1].fulfill(response=response)
            page.wait_for_function('document.querySelector("#content").getAttribute("aria-busy")==="false"')
            try:held[0].fulfill(status=200,json={'name':'STALE RESPONSE'})
            except Exception:pass
            assert page.evaluate('state.detail.name')!='STALE RESPONSE'
            expect(page.locator('.side-selector button').nth(1)).to_have_attribute('aria-pressed','true')
            page.unroute('**/api/chats/**')
            page.locator('#detail-tab-overview').focus()
            page.keyboard.press('ArrowRight')
            expect(page.locator('#detail-tab-activity')).to_be_focused()
            page.keyboard.press('Enter');page.wait_for_timeout(180)
            expect(page.locator('#detail-tab-activity')).to_have_attribute('aria-selected','true')
            page.locator('#detail-tab-overview').click();page.wait_for_timeout(180)
        page.evaluate('scrollTo(0,0)');page.wait_for_timeout(100)
        page.screenshot(path=str(out/f'detail-{width}-{theme}.png'),full_page=True)
        if width in (320,390):
            page.route('**/api/cards/preview?**',lambda route:route.fulfill(status=503,json={'error':'Синтетический предпросмотр недоступен'}))
            page.locator('.contact-header .back').click()
            page.locator('#navigation [data-screen=analytics]').click();page.wait_for_load_state('networkidle')
            page.locator('#card-action').click()
            expect(page.locator('#cards-sheet')).to_be_visible()
            expect(page.locator('#card-period + .choice-trigger')).to_be_visible()
            assert page.locator('#card-period + .choice-segments').count()==0
            page.locator('#card-period + .choice-trigger').click()
            expect(page.locator('#choices-sheet [role=option]')).to_have_count(5)
            page.keyboard.press('End');page.keyboard.press('Enter')
            expect(page.locator('#card-period')).to_have_value('month')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.keyboard.press('Escape')
            (out/f'accessibility-{width}-{theme}.txt').write_text(page.locator('#content').aria_snapshot(),encoding='utf-8')
        page.goto(base+'/#archive/100/1000');page.wait_for_load_state('networkidle')
        expect(page.locator('.archive-bubble').first).to_be_visible()
        page.wait_for_timeout(350)
        dock=page.evaluate('''() => {
          const nav=document.querySelector('#navigation'),b=nav.querySelector('[aria-current=page]'),s=getComputedStyle(nav,'::before');
          const x=nav.getBoundingClientRect().left+parseFloat(s.left)+new DOMMatrix(s.transform).m41+parseFloat(s.width)/2;
          return Math.abs(x-(b.getBoundingClientRect().left+b.offsetWidth/2));
        }''')
        assert dock<2,(width,dock)
        page.evaluate('scrollTo(0,0)')
        page.screenshot(path=str(out/f'archive-{width}-{theme}.png'),full_page=True)
        if width==390:
            page.goto(base+'/#chat/100/1000');page.wait_for_load_state('networkidle')
            expect(page.locator('.detail-navigation')).to_be_visible()
            page.route('**/api/chats/**',lambda route:route.fulfill(status=403,json={'error':'Чат недоступен.','code':'chat_unavailable'}))
            page.evaluate('() => {state.overviewAt=0;load();}')
            expect(page.locator('#status')).to_have_attribute('data-error','true')
            assert page.evaluate('overviewMemory.size===0 && detailMemory.size===0 && avatarMemory.size===0')
            assert page.locator('#chat-context').inner_text()==''
            page.unroute('**/api/chats/**')
            page.get_by_role('button',name='Вернуться к чатам',exact=True).click()
            expect(page.locator('.chat-row').first).to_be_visible()
        results.append(dict(width=width,theme=theme,kpis=metrics,retained_tabs=True,tab_network_requests=0))
        ctx.close()
    browser.close()
assert not errors,errors
(out/'browser-results.json').write_text(json.dumps(dict(checks=results,contrasts=contrasts,pageerrors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
print('Polish browser checks passed:',len(results),'viewports; no pageerrors.')
