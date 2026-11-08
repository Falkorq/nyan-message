"""Original vector/video emoji, static images, fallback, links and reduced motion."""
import base64,hashlib,hmac,json,time,os
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect
from emoji_fixture import animation

fields={'auth_date':str(int(time.time())),'user':json.dumps({'id':100})}
secret=hmac.new(b'WebAppData',b'test-token',hashlib.sha256).digest()
fields['hash']=hmac.new(secret,'\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
image=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
errors=[];out=Path('outputs/archive-entities');out.mkdir(parents=True,exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
    for motion in ['no-preference','reduce']:
        ctx=browser.new_context(viewport={'width':390,'height':844},reduced_motion=motion)
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        ctx.add_init_script("window.emojiMediaErrors=[];document.addEventListener('error',e=>{if(e.target.tagName==='VIDEO')emojiMediaErrors.push({code:e.target.error?.code,message:e.target.error?.message});},true);")
        video=bytes(page.evaluate('''async()=>{
          const canvas=document.createElement('canvas');canvas.width=64;canvas.height=64;document.body.append(canvas);const c=canvas.getContext('2d'),stream=canvas.captureStream(0),track=stream.getVideoTracks()[0];
          let frame=0;const paint=()=>{c.clearRect(0,0,64,64);c.fillStyle=frame++%2?'#7052a3':'#b04b7c';c.fillRect(8,8,48,48);track.requestFrame();};paint();
          const chunks=[],recorder=new MediaRecorder(stream,{mimeType:'video/webm;codecs=vp8'});
          return await new Promise(resolve=>{recorder.ondataavailable=e=>chunks.push(e.data);recorder.onstop=async()=>{clearInterval(timer);stream.getTracks().forEach(t=>t.stop());canvas.remove();resolve(Array.from(new Uint8Array(await new Blob(chunks).arrayBuffer())));};const timer=setInterval(paint,50);recorder.start();paint();setTimeout(()=>recorder.stop(),1000);});
        }'''))
        assert len(video)>100,('recording missing',len(video))
        ctx.add_init_script('localStorage.setItem("nyan-interface",\'{"avatars":false}\');window.Telegram={WebApp:{initData:'+json.dumps(urlencode(fields))+',ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},isVersionAtLeast(){return false;}}};')
        page.route('https://telegram.org/**',lambda r:r.abort())
        entities=[dict(type='custom_emoji',offset=i*3,length=2,custom_emoji_id=str(111+i)) for i in range(4)]
        entities += [dict(type='bold',offset=12,length=6),dict(type='text_link',offset=12,length=6,url='https://example.test/hello'),dict(type='spoiler',offset=19,length=6)]
        item=dict(id=1,version_id=1,account_id=100,chat_id=200,message_id=1,kind='delete',observed_at=int(time.time()),deleted_at=int(time.time()),revisions=1,
                  record=dict(name='Собеседник',chat_name='Чат',sender_id=200,sent_at=int(time.time()),type='text',text='😀 😀 😀 😀 ссылка секрет',entities=entities))
        page.route('**/api/archive?*',lambda r:r.fulfill(json=dict(items=[item],cursor=None,has_more=False,retention_days=20)))
        def emoji(route):
            identity=route.request.url.split('/emoji/')[1].split('?')[0]
            if identity=='111':route.fulfill(json=animation(),headers={'X-Emoji-Repaint':'0'})
            elif identity=='112':route.fulfill(body=video,content_type='video/webm')
            elif identity=='113':route.fulfill(body=image,content_type='image/png')
            else:route.fulfill(status=404)
        page.route('**/api/archive/emoji/*',emoji)
        page.goto(os.environ['UX_TEST_URL']+'/#archive/100/200')
        expect(page.locator('tg-emoji[emoji-id="111"] svg')).to_be_visible()
        try:expect(page.locator('tg-emoji[emoji-id="112"] video')).to_be_visible()
        except AssertionError:
            print('Video errors:',page.evaluate('emojiMediaErrors'));raise
        expect(page.locator('tg-emoji[emoji-id="113"] img')).to_be_visible()
        expect(page.locator('tg-emoji[emoji-id="114"]')).to_have_text('😀')
        expect(page.locator('.archive-body a')).to_have_attribute('href','https://example.test/hello')
        expect(page.locator('.archive-body a').locator('..')).to_have_css('font-weight','700')
        spoiler=page.locator('.archive-spoiler');expect(spoiler).to_have_attribute('aria-expanded','false')
        spoiler.focus();page.keyboard.press('Space');expect(spoiler).to_have_attribute('aria-expanded','true')
        if motion=='no-preference':
            page.wait_for_function("() => document.querySelector('video').currentTime>0 && !lottie.getRegisteredAnimations()[0].isPaused")
        else:
            assert page.locator('video').evaluate('v=>v.paused')
            assert page.evaluate('lottie.getRegisteredAnimations()[0].isPaused')
        page.screenshot(path=str(out/f'entities-{motion}.png'))
        page.evaluate("navigate('chats')")
        page.wait_for_function('() => lottie.getRegisteredAnimations().length===0')
        ctx.close()
    browser.close()
assert not errors,errors
print('Archive entities: vector/video animation, static/fallback, links, spoiler, reduced motion and cleanup passed')
