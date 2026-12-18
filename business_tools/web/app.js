function currentActorId(){
  return tg?.initDataUnsafe?.user?.id || state.auth?.actor || null;
}
function hasTelegramAuth(){
  return Boolean(tg?.initData);
}
function authHeaders(method='GET', extra={}){
  const headers={Accept:'application/json',...extra};
  if(tg?.initData){
    headers.Authorization=`tma ${tg.initData}`;
  }else if(method!=='GET' && method!=='HEAD' && state.auth?.csrfToken){
    headers['X-CSRF-Token']=state.auth.csrfToken;
  }
  return headers;
}
async function parseJsonResponse(response, fallback='Сервис временно недоступен.'){
  const text=await response.text();
  if(!text)return {};
  try{return JSON.parse(text);}
  catch{throw Error(fallback);}
}
function syncBrowserChrome(){
  const inBrowser=!hasTelegramAuth();
  const siteLink=$('browser-site-link'),payLink=$('browser-pay-link');
  if(siteLink)siteLink.hidden=!inBrowser;
  if(payLink)payLink.hidden=!inBrowser || !state.overview?.pricing?.web_checkout_enabled;
}
function openSubscriptionAction(){
  trackJourney('pro_subscription_click');
  const pricing=state.overview?.pricing || {};
  if(!hasTelegramAuth() && pricing.web_checkout_enabled){
    location.href='/pay';
    return;
  }
  const payBot=pricing.payment_bot_username;
  if(payBot && /^[A-Za-z0-9_]{5,32}$/.test(payBot)){
    const url=`https://t.me/${payBot}?start=pay`;
    if(typeof tg?.openTelegramLink==='function'){
      try{tg.openTelegramLink(url);tg.close?.();return;}catch{}
    }
    window.open(url,'_blank','noopener');
    return;
  }
  if(pricing.web_checkout_enabled && !hasTelegramAuth()){
    location.href='/pay';
    return;
  }
  botAction('subscription');
}
function applyPlan(plan,membership={}){
  document.documentElement.dataset.plan=plan;
  const actor=currentActorId();
  if(!actor)return;
  const expires=Number(membership.pro_until)*1000;
  const until=plan==='pro' && expires>0?Math.min(Date.now()+3600000,expires):Date.now()+3600000;
  try{localStorage.setItem('nyan-plan:'+actor,JSON.stringify({plan,until}));}catch{}
  if(plan==='pro' && state.overview?.pro_onboarding_needed && !state.proGuideScheduled){state.proGuideScheduled=true;setTimeout(showProOnboarding,0);}
}
const tg = window.Telegram?.WebApp;
// System insets and Telegram controls occupy separate parts of the viewport.
function syncTelegramInsets(){
  for(const [property,prefix] of [['safeAreaInset','--tg-safe-area-inset-'],['contentSafeAreaInset','--tg-content-safe-area-inset-']]){
    const insets=tg?.[property];
    if(!insets)continue;
    for(const side of ['top','bottom','left','right']){
      const value=insets[side];
      if(Number.isFinite(value) && value>=0)document.documentElement.style.setProperty(prefix+side,`${value}px`);
    }
  }
  // Telegram reports viewport sizes through its SDK, not as CSS variables.
  for(const [property,variable] of [['viewportHeight','--tg-viewport-height'],['viewportStableHeight','--tg-viewport-stable-height']]){
    const value=tg?.[property];
    if(Number.isFinite(value) && value>0)document.documentElement.style.setProperty(variable,`${value}px`);
  }
}
syncTelegramInsets();
if(tg?.onEvent)for(const event of ['safeAreaChanged','contentSafeAreaChanged','viewportChanged','fullscreenChanged'])tg.onEvent(event,syncTelegramInsets);
const $ = id => document.getElementById(id);
const state = {screen:'chats', analyticsView:'summary', selected:null, section:'overview', period:'30', side:'both', wordPage:0, sequence:0, overview:null, detail:null, search:'', sort:'recent', rank:'total_messages', visible:50, controller:null, pendingAnchor:null, chatOrigin:null, auth:{checked:false,authenticated:false,actor:null,owner:null,method:null,email:null,csrfToken:'',emailLoginEnabled:false,telegramLoginEnabled:false}};
const screenNames = {archive:'Архив переписки',analytics:'Аналитика',chats:'Чаты',settings:'Настройки',info:'О данных'};
const sections = {overview:'Обзор и медиа',activity:'Ритм и события'};
const fmt = n => Number(n ?? 0).toLocaleString('ru-RU');
const plural = (n,one,few,many) => {const a=Math.abs(Number(n))%100,b=a%10;return a>=11 && a<=14?many:b===1?one:b>=2 && b<=4?few:many;};
const messages = n => `${fmt(n)} ${plural(n,'сообщение','сообщения','сообщений')}`;
const pct = (n,total) => total ? `${Math.round(100*n/total)}%` : '0%';
const date = value => value ? new Date(typeof value==='number' ? value*1000 : `${value}T12:00:00+03:00`).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short'}) : 'нет данных';
function duration(seconds) {if(seconds==null)return 'нет данных';if(seconds<60)return `${Math.round(seconds)} с`;if(seconds<3600)return `${Math.round(seconds/60)} мин`;if(seconds<86400)return `${(seconds/3600).toLocaleString('ru-RU',{maximumFractionDigits:1})} ч`;return `${(seconds/86400).toLocaleString('ru-RU',{maximumFractionDigits:1})} дн`;}
function node(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
function button(text,action,cls){const b=node('button',text,cls);b.type='button';b.onclick=action;return b;}
function status(text,error=false){
  const el=$('status');
  el.dataset.error=String(error);
  el.setAttribute('role',error?'alert':'status');
  el.setAttribute('aria-live',error?'assertive':'polite');
  el.hidden=!text;
  el.replaceChildren(node('span',text));
  if(error){
    const code=state.errorCode;
    if(code==='browser_login_required' || (!hasTelegramAuth() && code==='auth_expired')){
      const next=encodeURIComponent(location.pathname+location.search+location.hash);
      const loginBtn=button('Войти в браузере',()=>{location.href='/login?next='+next;},'journey-primary');
      const homeBtn=button('О проекте',()=>{location.href='/';});
      el.append(loginBtn,homeBtn);
    }else if(code==='auth_expired' || code==='invitation_required'){
      el.append(button(code==='auth_expired'?'Открыть заново из бота':'Получить приглашение',()=>botAction('start')));
    }else if(code==='chat_unavailable'){
      el.append(button('Вернуться к чатам',()=>navigate('chats')));
    }else{
      el.append(button('Повторить',()=>{state.overviewAt=0;load();}),button('Помощь',()=>navigate('info')));
    }
  }
}
function reloadApplication(){
  const target=new URL(location.href);
  target.searchParams.set('app_version',document.querySelector('meta[name=nyan-build]')?.content || 'current');
  target.searchParams.set('_reload',Date.now().toString(36));
  // Same origin and route; keep Telegram's session data and user preferences.
  location.replace(target.href);
}
function brandLogo(){
  const mark=node('span',undefined,'brand-logo');
  for(const [theme,file] of [['light','nyan-message-logo-light.svg'],['dark','nyan-message-logo.svg']]){
    const image=document.createElement('img');image.className='brand-logo-'+theme;
    image.src='/'+file+'?v=20261217-v3';image.alt='';image.width=1360;image.height=890;mark.append(image);
  }
  return mark;
}
function brandLoading(){
  const art=node('div',undefined,'brand-loading');art.setAttribute('role','status');art.setAttribute('aria-label','Загружаем данные');
  const mark=node('span',undefined,'loading-wordmark');mark.setAttribute('aria-hidden','true');
  const dots=node('span',undefined,'loading-dots');for(let i=0;i<3;i++)dots.append(node('span'));
  mark.append(brandLogo(),dots);art.append(mark);return art;
}
function botAction(command){
  const name=state.overview?.bot_username;
  const explain=text=>{try{if(typeof tg?.showAlert==='function'){tg.showAlert(text);return;}}catch{}window.alert(text);};
  const fallback=`Открой чат с Nyan и отправь /${command}.`;
  if(name && /^[A-Za-z0-9_]{5,32}$/.test(name)){
    const url=`https://t.me/${name}?start=${encodeURIComponent(command)}`;
    if(command==='subscription')trackJourney('pro_subscription_click');
    if(typeof tg?.openTelegramLink==='function'){
      try{
        tg.openTelegramLink(url);
      }catch{explain('Не удалось открыть бота. '+fallback);return;}
      try{if(typeof tg.close==='function')tg.close();else explain('Чат бота открыт. Закрой Mini App, чтобы увидеть ответ.');}
      catch{explain('Закрой Mini App, чтобы увидеть ответ бота.');}
      return;
    }
    window.open(url,'_blank','noopener');
    return;
  }
  explain('Автоматический переход недоступен. '+fallback);
}
function trackJourney(event){
  // Best-effort counts only; a slow analytics request never delays an action.
  const deadline=requestDeadline(null,4000);
  fetch('/api/engagement',{method:'POST',credentials:'same-origin',headers:authHeaders('POST',{'Content-Type':'application/json'}),body:JSON.stringify({event}),signal:deadline.signal,keepalive:true,cache:'no-store'}).catch(()=>{}).finally(()=>deadline.clear());
}


function theme(value){document.documentElement.classList.add('theme-switching');void document.documentElement.offsetWidth;document.documentElement.dataset.theme=value;requestAnimationFrame(()=>requestAnimationFrame(()=>document.documentElement.classList.remove('theme-switching')));const background=getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();document.querySelector('meta[name=theme-color]').content=background;if(tg?.isVersionAtLeast?.('6.1')){tg.setHeaderColor(background);tg.setBackgroundColor(background);}}
const defaultPreferences={theme:'auto',palette:'lavender',avatarShape:'expressive',density:'comfortable',motion:'auto',avatars:true};
const preferences={...defaultPreferences};
try{
  const saved=JSON.parse(localStorage.getItem('nyan-interface')||'{}');
  for(const key of ['theme','palette','avatarShape','density','motion']){
    const allowed={theme:['auto','light','dark'],palette:['lavender','ocean','mint','rose','amber','graphite'],avatarShape:['expressive','round','soft'],density:['comfortable','compact'],motion:['auto','off']};
    if(allowed[key].includes(saved[key]))preferences[key]=saved[key];
  }
  if(typeof saved.avatars==='boolean')preferences.avatars=saved.avatars;
  if(!saved.theme && ['light','dark'].includes(localStorage.getItem('stats-theme')))preferences.theme=localStorage.getItem('stats-theme');
}catch{}
const systemTheme=matchMedia('(prefers-color-scheme: dark)');
function applyPreferences(){
  document.documentElement.classList.add('theme-switching');void document.documentElement.offsetWidth;
  document.documentElement.dataset.palette=preferences.palette;
  document.documentElement.dataset.avatarShape=preferences.avatarShape;
  theme(preferences.theme==='auto'?(tg?.colorScheme || (systemTheme.matches?'dark':'light')):preferences.theme);
  document.documentElement.dataset.density=preferences.density;
  document.documentElement.dataset.motion=preferences.motion;
  $('avatar-refresh').disabled=!preferences.avatars;$('avatar-refresh-hint').hidden=preferences.avatars;
  if(preferences.motion==='off')stopMotion();
  document.dispatchEvent(new CustomEvent('nyan-motion-change'));
}
function savePreferences(){try{localStorage.setItem('nyan-interface',JSON.stringify(preferences));localStorage.removeItem('stats-theme');}catch{}}
// The motion controller is initialized later in this script.
document.documentElement.dataset.palette=preferences.palette;
document.documentElement.dataset.avatarShape=preferences.avatarShape;
theme(preferences.theme==='auto'?(tg?.colorScheme || (systemTheme.matches?'dark':'light')):preferences.theme);
document.documentElement.dataset.density=preferences.density;
document.documentElement.dataset.motion=preferences.motion;
systemTheme.addEventListener('change',()=>applyPreferences());
tg?.onEvent?.('themeChanged',()=>applyPreferences());

const nativeBack=Boolean(tg?.initData && tg?.BackButton && tg?.isVersionAtLeast?.('6.1'));
function backTargetLabel(){
  const origin=state.chatOrigin;
  if(origin?.screen==='analytics')return origin.analyticsView==='rankings'?'Вернуться к рейтингу':'Вернуться к аналитике';
  if(origin?.screen==='archive')return 'Вернуться к архиву';
  return 'Вернуться к чатам';
}
function leaveChat(){
  const origin=state.chatOrigin;
  state.chatOrigin=null;
  if(!origin){navigate('chats');return;}
  if(['summary','mine','rankings'].includes(origin.analyticsView))state.analyticsView=origin.analyticsView;
  if(origin.rank)state.rank=origin.rank;
  if(Number.isFinite(origin.rankVisible))state.rankVisible=origin.rankVisible;
  if(origin.period)state.period=origin.period;
  if(origin.account!==undefined)$('account').value=origin.account;
  if(origin.hash){
    screenScroll.set(origin.hash,origin.scrollY);
    if(location.hash!==origin.hash){location.hash=origin.hash.slice(1);return;}
  }
  navigate(['chats','analytics','archive','settings','info'].includes(origin.screen)?origin.screen:'chats');
}
function backInApp(){
  const open=Array.from(document.querySelectorAll('dialog[open]')).at(-1);
  if(open){open.close();return;}
  if(state.selected)leaveChat();
  else if(state.screen==='archive')navigate('chats',state.archiveChat);
  else if(state.screen==='info')navigate('settings');
  else navigate('chats');
}
function syncBackButton(){
  document.body.classList.toggle('native-back',nativeBack);
  const needed=state.selected || !['chats','analytics','settings'].includes(state.screen) || document.querySelector('dialog[open]');
  tg?.BackButton?.[needed?'show':'hide']();
}
if(tg){tg.ready();tg.expand();tg.BackButton?.onClick(backInApp);}
function params(){return new URLSearchParams({ranking:state.screen==='analytics'?'1':'0',period:state.period,account:$('account').value,q:state.screen==='chats'?state.search:'',sort:state.screen==='analytics'?(state.rank==='total_messages'?'messages':state.rank):state.sort,pins:state.screen==='chats'?pinned.slice(0,200).join(','):'',favorites:state.screen==='chats' && state.favoritesOnly?'1':'0'});}
function requestDeadline(parent, milliseconds=12000){
  // iOS 16 has AbortController, but not AbortSignal.any().
  const controller=new AbortController();
  let expired=false;
  const cancel=()=>controller.abort();
  if(parent?.aborted)cancel();
  else parent?.addEventListener('abort',cancel,{once:true});
  const timer=setTimeout(()=>{expired=true;controller.abort();},milliseconds);
  return {signal:controller.signal,expired:()=>expired,clear(){clearTimeout(timer);parent?.removeEventListener('abort',cancel);}};
}
async function ensureSession(signal){
  if(hasTelegramAuth())return true;
  if(state.auth.checked && state.auth.authenticated)return true;
  const deadline=requestDeadline(signal,10000);
  try{
    const response=await fetch('/api/auth/me',{credentials:'same-origin',headers:{Accept:'application/json'},cache:'no-store',signal:deadline.signal});
    const data=await parseJsonResponse(response,'Не удалось проверить сессию браузера.');
    state.auth.checked=true;
    if(response.ok && data.authenticated){
      Object.assign(state.auth,{authenticated:true,actor:data.actor,owner:data.owner,method:data.method,email:data.email || null,csrfToken:data.csrf_token || '',emailLoginEnabled:Boolean(data.email_login_enabled),telegramLoginEnabled:Boolean(data.telegram_login_enabled)});
      return true;
    }
    state.auth.authenticated=false;
    return false;
  }finally{deadline.clear();}
}
async function api(path,query,signal){
  const deadline=requestDeadline(signal);
  const timeout=()=>Error('Ответ задерживается. Последние загруженные данные сохранены; попробуй ещё раз.');
  try{
  let response;
  try{response=await fetch(`${path}?${query}`,{credentials:'same-origin',headers:authHeaders('GET'),cache:'no-store',signal:deadline.signal});}
  catch(error){if(deadline.expired())throw timeout();if(error.name==='AbortError')throw error;throw Error('Не удалось подключиться. Проверь интернет и попробуй ещё раз.');}
  const ray=response.headers.get('cf-ray');
  const reference=ray && /^[a-zA-Z0-9-]{1,80}$/.test(ray)?` Код проверки: ${ray}.`:'';
  if(response.headers.get('cf-mitigated')==='challenge')throw Error(`Статистика временно недоступна. Повтори позже или напиши в поддержку.${reference}`);
  let data;
  try{data=await response.json();}
  catch(error){
    if(deadline.expired())throw timeout();
    if(error.name==='AbortError')throw error;
    if(response.status===403 && ray)throw Error(`Сервис временно отклонил запрос. Повтори позже.${reference}`);
    if(response.status>=500)throw Error(`Ошибка сервера (${response.status}). Попробуй позже.${reference}`);
    throw Error(`Получен некорректный ответ статистики (HTTP ${response.status}).${reference}`);
  }
  if(!response.ok && data?.code==='pro_required')showProGate();
  if(!response.ok)throw Object.assign(Error(typeof data?.error==='string'?data.error:`Не удалось загрузить статистику (HTTP ${response.status}).`),{code:data.code,status:response.status});
  if(!data || typeof data!=='object' || Array.isArray(data))throw Error('Получен некорректный формат статистики.');
  return data;
  }finally{deadline.clear();}
}
const screenScroll=new Map();
function captureViewAnchor(selectors=[]){
  for(const selector of selectors){
    const el=document.querySelector(selector);if(!el)continue;
    const rect=el.getBoundingClientRect();
    if(rect.bottom>0 && rect.top<innerHeight)return {selector,top:rect.top,scrollY:window.scrollY};
  }
  return {selector:null,top:0,scrollY:window.scrollY};
}
function restoreViewAnchor(anchor){
  if(!anchor)return;
  if(anchor.selector){
    const el=document.querySelector(anchor.selector);
    if(el){const delta=el.getBoundingClientRect().top-anchor.top;if(Math.abs(delta)>=.5)window.scrollBy(0,delta);return;}
  }
  if(Number.isFinite(anchor.scrollY))window.scrollTo(0,anchor.scrollY);
}
// A restored small scroll can leave the page title half-hidden under Telegram's
// floating controls. Keep a deep, intentional scroll; only clear that partial state.
function protectPageHeading(){
  if(state.selected)return;
  const heading=document.querySelector('.page-heading'),main=document.querySelector('main');
  if(!heading || heading.hidden || !main)return;
  const safeTop=parseFloat(getComputedStyle(main).paddingTop)||0;
  const top=heading.getBoundingClientRect().top;
  if(window.scrollY>0 && top>=0 && top<safeTop+4)window.scrollTo(0,0);
}
function navigate(screen,selected=null,section='overview'){
  screenScroll.set(location.hash||'#chats',window.scrollY);
  if(selected && !state.selected)state.chatOrigin={screen:state.screen,hash:location.hash||'#chats',scrollY:window.scrollY,analyticsView:state.analyticsView,rank:state.rank,rankVisible:state.rankVisible,period:state.period,account:$('account').value};
  else if(!selected)state.chatOrigin=null;
  const target=selected?`chat/${selected.account_id}/${selected.chat_id}/${section}`:screen;
  if(location.hash.slice(1)===target){route();}else location.hash=target;
}
function route(){closeSheets();state.pendingAnchor=null;state.sideRollback=null;state.restoreScroll=screenScroll.get(location.hash||'#chats')||0;const parts=location.hash.slice(1).split('/');if(['replies','events'].includes(parts[3]))parts[3]='activity';if(['records','content'].includes(parts[3]))parts[3]='overview';state.archiveChat=parts[0]==='archive' && (parts[1]==='all' || /^\d+$/.test(parts[1])) && /^-?\d+$/.test(parts[2])?{account_id:parts[1]==='all'?'all':Number(parts[1]),chat_id:Number(parts[2])}:null;const previous=state.selected;state.selected=null;state.section='overview';if(parts[0]==='chat' && /^\d+$/.test(parts[1]) && /^-?\d+$/.test(parts[2]) && sections[parts[3] || 'overview']){state.selected={account_id:Number(parts[1]),chat_id:Number(parts[2])};state.section=parts[3] || 'overview';state.screen='chats';}else {const legacy={overview:'summary',mine:'mine',rankings:'rankings'};if(legacy[parts[0]]){state.analyticsView=legacy[parts[0]];state.screen='analytics';history.replaceState(null,'','#analytics');}else if(parts[0]==='cards'){state.screen='analytics';state.cardChat=null;state.cardPeriod=['month','all'].includes(parts[1])?parts[1]:null;state.cardAllAccounts=parts[1]==='all';state.cardRequested=true;history.replaceState(null,'','#analytics');}else state.screen=screenNames[parts[0]]?parts[0]:'chats';}if(!previous || !state.selected || previous.chat_id!==state.selected.chat_id || previous.account_id!==state.selected.account_id)$('chat-context').replaceChildren();if(!previous || !state.selected || previous.account_id!==state.selected.account_id || previous.chat_id!==state.selected.chat_id){state.side='both';state.wordPage=0;state.detail=null;}syncBackButton();load();}
window.addEventListener('hashchange',route);
const desktopViewport=matchMedia('(min-width: 1024px)');
desktopViewport.addEventListener('change',()=>{
  if(state.screen!=='chats')return;
  updateDesktopChats();
  if(state.overview && !state.selected)render();
});
document.querySelector('.skip-link').addEventListener('click',event=>{
  event.preventDefault();
  const target=$('settings-page').hidden?$('content'):$('settings-page');
  target.tabIndex=-1;target.focus({preventScroll:true});target.scrollIntoView({block:'start',behavior:'instant'});
});
document.querySelectorAll('[data-screen]').forEach(b=>b.onclick=()=>{closeSheets();navigate(b.dataset.screen);});
$('account').onchange=()=>{closeSheets();state.favoritesOnly=false;state.visible=50;state.overview=null;state.wordPage=0;if(state.screen==='archive')load();else navigate('chats');};
$('refresh').onclick=()=>{closeSheets();state.overviewAt=0;state.wordPage=0;load();};
function updateChrome(){
  const free=document.documentElement.dataset.plan==='free';
  let dockKey=state.screen==='info'?'settings':state.screen==='archive'?'chats':state.screen;
  if(free && dockKey==='chats')dockKey='analytics';
  const visible=Array.from($('navigation').querySelectorAll('[data-screen]')).filter(b=>getComputedStyle(b).display!=='none');
  const dockIndex=visible.findIndex(b=>b.dataset.screen===dockKey);
  $('navigation').style.setProperty('--dock-index',Math.max(0,dockIndex));
  const label=$('navigation').querySelector('[data-screen=analytics] .nav-indicator + span');
  label.textContent=free?'Сводка':'Аналитика';
  document.body.dataset.page=state.screen;document.body.classList.toggle('in-chat',Boolean(state.selected));
  document.documentElement.classList.toggle('chat-open',Boolean(state.selected));
  document.querySelector('.page-heading').hidden=Boolean(state.selected);$('chat-context').hidden=!state.selected;
  $('settings-page').hidden=state.screen!=='settings';$('content').hidden=state.screen==='settings';
  document.querySelectorAll('#navigation [data-screen],.app-footer [data-screen],#settings-page [data-screen]').forEach(b=>{
    if(b.dataset.screen===dockKey)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
  });
  const desktopKey=free && state.screen==='chats'?'analytics':state.screen;
  $('desktop-navigation').querySelector('[data-nav-label]').textContent=free?'Сводка':'Аналитика';
  document.querySelectorAll('#desktop-navigation [data-screen]').forEach(b=>{
    b.hidden=free && ['chats','archive'].includes(b.dataset.screen);
    if(b.dataset.screen===desktopKey)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
  });
  if(free || state.screen!=='chats')clearDesktopChats();
  $('period-picker').value=state.period;$('period-scope').replaceChildren(icon('calendar-blank'),node('span',periodLabels[state.period]),icon('caret-down'));
  const headingPeriod=state.screen==='analytics' && !state.selected && !free;
  const periodHost=document.querySelector(headingPeriod?'.page-actions-group':'.scope-bar');
  if($('period-scope').parentElement!==periodHost)periodHost.prepend($('period-scope'));
  document.querySelector('.scope-bar').hidden=headingPeriod;
  $('card-action').hidden=free || state.screen!=='analytics' || Boolean(state.selected);
  syncBrowserChrome();
}
const overviewMemory=new Map(),detailMemory=new Map();
function rememberView(cache,key,data){cache.delete(key);cache.set(key,{data,at:Date.now()});while(cache.size>18)cache.delete(cache.keys().next().value);}
function detailKey(){return JSON.stringify([state.selected?.account_id,state.selected?.chat_id,$('account').value,state.period,state.side]);}
function syncDetailSelection(nav){
  if(!nav)return;
  const tabs=Array.from(nav.querySelectorAll('[role=tab]'));
  tabs.forEach(b=>{const active=b.id==='detail-tab-'+state.section;b.setAttribute('aria-selected',String(active));b.tabIndex=active?0:-1;});
  selectionIndicator(nav,'aria-selected');
}
function selectionIndicator(group,attribute='aria-pressed'){
  const buttons=Array.from(group.children).filter(el=>el.tagName==='BUTTON');
  let indicator=group.querySelector(':scope > .segment-indicator');
  if(!indicator){indicator=node('span',undefined,'segment-indicator');indicator.setAttribute('aria-hidden','true');group.prepend(indicator);}
  group.style.setProperty('--segment-count',buttons.length);
  group.style.setProperty('--segment-index',Math.max(0,buttons.findIndex(b=>b.getAttribute(attribute)==='true')));
}
async function load(anchor){
  if(anchor!==undefined)state.pendingAnchor=anchor;
  if(document.documentElement.dataset.plan==='free' && state.overview?.membership?.plan==='free'){state.selected=null;state.detail=null;}
  const nextAvatarContext=avatarContextKey();
  if(avatarContext && nextAvatarContext!==avatarContext)abortAvatarJobs();
  avatarContext=nextAvatarContext;
  const viewKey=JSON.stringify([state.screen,state.archiveChat?.account_id,state.archiveChat?.chat_id,state.selected?.account_id,state.selected?.chat_id,$('account').value]);
  const changedShell=state.viewKey!==viewKey;
  if(changedShell){$('content').replaceChildren();state.viewKey=viewKey;if(state.selected){state.detail=null;$('chat-context').replaceChildren();}}
  stopMotion();const seq=++state.sequence;state.controller?.abort();state.controller=new AbortController();updateChrome();
  const overviewKey=params().toString(),cachedOverview=overviewMemory.get(overviewKey),cachedDetail=state.selected?detailMemory.get(detailKey()):null;
  const forceRefresh=state.overviewAt===0 && !changedShell && state.overviewKey===overviewKey;
  if(cachedOverview && (changedShell || state.overviewKey!==overviewKey || !state.overview)){state.overview=cachedOverview.data;state.overviewAt=cachedOverview.at;state.overviewKey=overviewKey;}
  if(cachedDetail)state.detail=cachedDetail.data;
  if(cachedOverview && state.overview && (!state.selected || cachedDetail) && !['archive','settings'].includes(state.screen))render();
  syncDetailSelection($('content').querySelector('.detail-navigation'));
  if(state.selected && !$('chat-context').childElementCount){const h=node('div',undefined,'contact-header');h.append(iconButton('arrow-left',backTargetLabel(),()=>leaveChat(),'back'),node('h1','Статистика чата'));$('chat-context').append(h);}
  if(!state.selected)heading(document.documentElement.dataset.plan==='free' && ['chats','analytics'].includes(state.screen)?'Статистика за 7 дней':screenNames[state.screen],'');
  $('content').setAttribute('aria-busy','true');$('content').classList.add('loading');
  $('status').classList.add('quiet-status');
  status($('content').childElementCount?'Обновляем показатели…':'');
  const pending=Boolean(state.selected && !cachedDetail && $('content').childElementCount);
  $('content').classList.toggle('pending-data',pending);
  if(!$('content').childElementCount && !['archive','settings'].includes(state.screen))$('content').append(brandLoading());
  // Settings have their own lightweight preferences request. Render the shell
  // before the overview query so a slow statistics calculation cannot make the
  // notification switches look dead.
  if(state.screen==='settings' && (changedShell || !state.overview))render();
  try{
    if(!hasTelegramAuth()){
      const ok=await ensureSession(state.controller.signal);
      if(seq!==state.sequence)return;
      if(!ok)throw Object.assign(Error('Войди через Telegram или привязанную почту, чтобы открыть статистику в браузере.'),{code:'browser_login_required',status:401});
    }
    if(!state.overview || Date.now()-(state.overviewAt||0)>20000 || state.overviewKey!==params().toString()){
      const data=await api('/api/overview',params(),state.controller.signal);if(seq!==state.sequence)return;
      state.overview=data;state.overviewAt=Date.now();state.overviewKey=params().toString();rememberView(overviewMemory,state.overviewKey,data);const current=$('account').value;const option=node('option','Все аккаунты');option.value='';
      $('account').replaceChildren(option,...data.accounts.map(a=>{const o=node('option',a.name);o.value=a.id;return o;}));
      $('account').value=current;syncBrowserChrome();
    }
    if(state.overview.membership?.plan==='free'){
      const requestedCard=state.cardRequested;
      state.selected=null;state.detail=null;state.period='7';state.cardRequested=false;
      applyPlan('free');
      if(seq===state.sequence){renderFree();status('');if(requestedCard)showProGate();}
      return;
    }
    if(!state.periodInitialized){
      state.periodInitialized=true;
      const suggested=state.overview.recommended_period;
      if(!state.periodTouched && ['7','all','30'].includes(suggested) && suggested!==state.period){state.period=suggested;state.overview=null;return await load();}
    }
    applyPlan('pro',state.overview.membership);
    updateChrome();
    updateDesktopChats();
    if(state.selected){
      const q=params();q.set('account',state.selected.account_id===0?'all':state.selected.account_id);q.set('side',state.side);
      q.set('section',state.section==='overview'?'words':state.section);
      const key=detailKey(),cached=detailMemory.get(key);
      if(forceRefresh || !cached || Date.now()-cached.at>20000){
        const data=await api(`/api/chats/${state.selected.chat_id}`,q,state.controller.signal);if(seq!==state.sequence)return;
        rememberView(detailMemory,key,data);state.detail=data;
      }else state.detail=cached.data;
      state.wordPage=0;
    }
    if(seq===state.sequence){render();state.sideRollback=null;status('');if(state.restoreScroll!=null){window.scrollTo(0,state.restoreScroll);state.restoreScroll=null;requestAnimationFrame(protectPageHeading);}}
  }catch(error){
    if(seq===state.sequence && error.code==='pro_required'){
      // Subscription may expire while a previously loaded Pro overview is cached.
      applyPlan('free');state.selected=null;state.detail=null;state.overview=null;state.overviewAt=0;
      overviewMemory.clear();detailMemory.clear();
      abortAvatarJobs();clearAvatarMemory();
      updateChrome();await load();showProGate();return;
    }
    if(error.name!=='AbortError' && seq===state.sequence){
      state.errorCode=error.code;
      const denied=[401,403,404,409].includes(error.status);
      const rollback=state.sideRollback;
      if(rollback && !denied){
        // A failed author switch keeps the previous author and its data together.
        state.side=rollback.side;state.detail=rollback.detail;state.sideRollback=null;
        if(state.overview && state.selected)render();
        restoreViewAnchor(state.pendingAnchor);
      }else{
        state.sideRollback=null;
        if(denied){
          overviewMemory.clear();detailMemory.clear();state.overview=null;state.detail=null;
          closeSheets();clearDesktopChats();abortAvatarJobs();document.querySelectorAll('.avatar img').forEach(img=>img.remove());clearAvatarMemory();$('chat-context').replaceChildren();
        }
        if(!state.overview || denied)$('content').replaceChildren();
        else if(state.selected && pending){const body=$('content').querySelector('.view-body');if(body){body.replaceChildren();empty(body,'Не удалось загрузить раздел','Повтори загрузку или выбери другой раздел.');}}
        restoreViewAnchor(state.pendingAnchor);
      }
      status(`${error.message} ${state.overview && $('content').childElementCount ? 'Показаны ранее загруженные данные.' : ''}`,true);
    }
  }finally{
    if(seq===state.sequence){state.initialViewFinished=true;$('content').querySelector('.brand-loading')?.remove();$('content').setAttribute('aria-busy','false');$('content').classList.remove('loading','pending-data');if($('status').dataset.error==='true')$('status').classList.remove('quiet-status');restoreViewAnchor(state.pendingAnchor);state.pendingAnchor=null;}
  }
}
function heading(title,subtitle){$('title').textContent=title;$('subtitle').textContent=subtitle || '';}
function panel(title,subtitle,action){const box=node('article',undefined,'panel');const head=node('div',undefined,'panel-head');const copy=node('div');copy.append(node('h2',title));if(subtitle)copy.append(node('p',subtitle));head.append(copy);if(action)head.append(button(action[0],action[1]));box.append(head);return box;}
function kpis(items){const grid=node('div',undefined,'kpis');items.forEach(([value,label,note],i)=>{const card=node('div',undefined,`kpi${i===0?' featured':''}`);card.append(node('p',label,'kpi-label'),node('strong',typeof value==='number'?fmt(value):value),node('small',note || '\u00a0'));grid.append(card);});return grid;}
function rows(items){const box=node('div',undefined,'stat-rows');items.forEach(([label,value])=>{const row=node('div',undefined,'stat-row');row.append(node('span',label),node('strong',value));box.append(row);});return box;}
function grid(...items){const box=node('div',undefined,'grid');box.append(...items);return box;}
function empty(target,title,text){const el=node('div',undefined,'empty');const mark=node('span',undefined,'empty-mark');mark.append(icon('chats'));el.append(mark,node('h2',title),node('p',text));target.append(el);}
function coverage(data){
  const box=node('details',undefined,'coverage-hint');
  box.append(node('summary','Показаны сохранённые данные · что это?'));
  const copy=node('div',undefined,'coverage-copy');
  copy.append(node('p',`В итогах: ${fmt(data.total??data.detailed)}. Подробно сохранено: ${fmt(data.detailed)}.`),node('p','Графики и время ответа используют подробную историю. Пропуск данных отличается от нулевой активности.'));
  if(data.partial_period || data.undetailed)copy.append(node('p','Часть старых сообщений сохранилась только в общих итогах. Точно распределить их по датам нельзя.'));
  if(data.recovering)copy.append(node('p','История ещё восстанавливается. Обнови показатели чуть позже.'));
  const seeds=state.detail?.history_seed || state.overview?.history_seed || [];
  if(seeds.some(s=>s.state==='partial' || s.state==='pending'))copy.append(node('p','История собеседника перенесена частично: старых подробных данных недостаточно для точного объединения. Сохранённые итоги остаются в учёте.'));
  if(seeds.length)copy.append(node('p','Частоты слов из истории собеседника могут быть неполными.'));
  box.append(copy);return box;
}

function legend(){const box=node('div',undefined,'legend');[['own','Ты'],['peer','Собеседник']].forEach(([cls,text])=>{const entry=node('span',undefined,cls);entry.append(node('i'),node('span',text));box.append(entry);});return box;}
function svgEl(tag,attrs){const el=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,String(v)));return el;}
function activityChart(days,title='Динамика общения'){const box=panel(title,state.period==='all'?'До 90 дней с подробными данными':null);box.classList.add('activity-chart');box.append(legend());if(!days.length || days.every(d=>d.own==null && d.peer==null)){empty(box,'Пока нет подробной истории','Сохранённые общие итоги могут быть доступны выше.');return box;}
const chartWidth=Math.max(240,Math.min(640,$('content').clientWidth));const svg=svgEl('svg',{viewBox:`0 0 ${chartWidth} 220`,class:'chart-svg',role:'img','aria-label':'График сообщений от тебя и собеседника по дням. Точные значения доступны под графиком.'});const max=Math.max(1,...days.flatMap(d=>[d.own||0,d.peer||0]));const left=Math.max(34,fmt(max).length*7.5),width=chartWidth-left-16,base=190,top=14;const x=i=>left+(days.length===1?width/2:i*width/(days.length-1));const y=n=>base-(base-top)*n/max;
[0,.5,1].forEach(f=>{svg.append(svgEl('line',{x1:left,x2:chartWidth-16,y1:y(max*f),y2:y(max*f),class:'chart-grid'}));const text=svgEl('text',{x:0,y:y(max*f)+4,fill:'var(--muted)','font-size':12});text.textContent=fmt(Math.round(max*f));svg.append(text);});
for(const side of ['own','peer']){let segments=[],current=[];days.forEach((d,i)=>{if(d[side]==null){if(current.length)segments.push(current);current=[];}else current.push([x(i),y(d[side])]);});if(current.length)segments.push(current);segments.forEach(points=>{const path=smoothPath(points);if(side==='own')svg.append(svgEl('path',{d:`${path} L${points.at(-1)[0]},${base} L${points[0][0]},${base} Z`,class:'chart-area'}));svg.append(svgEl('path',{d:path,fill:'none',class:`chart-${side}`,'stroke-width':2.5,'stroke-linecap':'round','stroke-linejoin':'round','vector-effect':'non-scaling-stroke'}));if(points.length===1)svg.append(svgEl('circle',{cx:points[0][0],cy:points[0][1],r:3,fill:side==='own'?'var(--chart-own)':'var(--chart-peer)'}));});}
box.append(svg);const axis=node('div',undefined,'chart-axis');axis.append(node('span',date(days[0].day)),node('span',date(days[Math.floor(days.length/2)].day)),node('span',date(days.at(-1).day)));box.append(axis);
const marker=svgEl('line',{x1:0,x2:0,y1:top,y2:base,stroke:'var(--muted)','stroke-width':1,'stroke-dasharray':'4 4',opacity:.5});svg.append(marker);const selectedDots={};for(const side of ['own','peer']){const dot=svgEl('circle',{r:5,fill:side==='own'?'var(--chart-own)':'var(--chart-peer)',stroke:'var(--bg)','stroke-width':2,'pointer-events':'none'});selectedDots[side]=dot;svg.append(dot);}
const control=node('label',undefined,'chart-control');const text=node('span',undefined,'chart-detail');const input=node('input');input.type='range';input.min='0';input.max=days.length-1;input.value=days.length-1;input.setAttribute('aria-label','Выбрать день на графике');function selected(){const i=Number(input.value),d=days[i];marker.setAttribute('x1',x(i));marker.setAttribute('x2',x(i));for(const side of ['own','peer']){selectedDots[side].setAttribute('visibility',d[side]==null?'hidden':'visible');selectedDots[side].setAttribute('cx',x(i));selectedDots[side].setAttribute('cy',y(d[side] || 0));}input.setAttribute('aria-valuetext',`${date(d.day)}: ${d.own==null?'нет сохранённых данных':messages(d.own+d.peer)}`);text.textContent=`${date(d.day)} · ${d.own==null?'нет сохранённых данных':`ты: ${fmt(d.own)} · собеседник: ${fmt(d.peer)} · всего: ${fmt(d.own+d.peer)}`}`;}input.oninput=selected;svg.addEventListener('pointermove',event=>{const rect=svg.getBoundingClientRect();const coordinate=(event.clientX-rect.left)*chartWidth/rect.width;input.value=Math.min(days.length-1,Math.max(0,Math.round((coordinate-left)*(days.length-1)/width)));selected();});selected();control.append(text,input);box.append(control);
const disclosure=node('div');disclosure.append(table(['Дата','Ты','Собеседник','Всего'],[...days].reverse().map(d=>[date(d.day),d.own==null?'—':fmt(d.own),d.peer==null?'—':fmt(d.peer),d.own==null?'нет данных':fmt(d.own+d.peer)])));box.append(button('Таблица по дням',()=>openData('По дням',disclosure),'data-table-action'));return box;}
function balance(own,peer){const box=panel('Баланс общения','Количество сообщений от каждой стороны');const total=own+peer;box.append(legend());const track=node('div',undefined,'split-track');const fill=node('span');fill.style.width=`${total?100*own/total:0}%`;track.append(fill);box.append(track);const nums=node('div',undefined,'split-numbers');[[own,'От тебя'],[peer,'От собеседника']].forEach(([value,label])=>{const el=node('div');el.append(node('strong',fmt(value)),node('p',`${label} · ${pct(value,total)}`));nums.append(el);});box.append(nums,node('p',total?'Доли показывают количество сообщений, а не длительность разговоров.':'За выбранный период нет сообщений.','note'));return box;}
function table(headers,items){const wrap=node('div',undefined,'table-wrap');const t=node('table');const head=node('thead');const tr=node('tr');headers.forEach((h,i)=>{const cell=node('th',h,i?'numeric':'');cell.scope='col';tr.append(cell);});head.append(tr);const body=node('tbody');items.forEach(row=>{const r=node('tr');row.forEach((v,i)=>{const td=node('td',undefined,i?'numeric':'');td.append(v instanceof Node?v:node('span',v));r.append(td);});body.append(r);});t.append(head,body);wrap.append(t);return wrap;}
function chatName(r){return r.display_name || (r.username?`@${r.username}`:String(r.chat_id));}
function chatLink(r,i){const b=button('',()=>navigate('chats',r),'table-open');const copy=node('span');copy.append(node('span',(isPinned(r)?'• ':'')+chatName(r),'chat-name'),node('span',r.last_at?`Общались ${date(r.last_at)}`:'Нет даты последнего сообщения','chat-meta'));b.append(node('span',Array.from(chatName(r))[0].toUpperCase(),`avatar tone-${i%4}`),copy);return b;}
function chatRows(chats,limit=5,metric='total_messages',ranked=false){const box=node('div',undefined,'list');chats.slice(0,limit).forEach((r,i)=>{const b=button('',()=>ranked && ['deleted','own_deleted'].includes(metric)?openArchive(r,'deleted'):navigate('chats',r),'chat-row');const copy=node('span',undefined,'chat-copy');const name=node('span',chatName(r),'chat-name');if(isPinned(r)){name.append(icon('push-pin'));}const meta=node('span',r.last_at?`Общались ${date(r.last_at)}`:'Нет даты последнего сообщения','chat-meta');copy.append(name);if(!ranked)copy.append(meta);const amount=node('span',undefined,'chat-value');amount.append(node('strong',metric==='voice_seconds'?duration(r[metric]):fmt(r[metric])),node('small',['total_messages','peer_messages'].includes(metric)?plural(r[metric],'сообщение','сообщения','сообщений'):metric==='voice'?plural(r[metric],'голосовое','голосовых','голосовых'):metric==='voice_seconds'?'длительность':plural(r[metric],'удаление','удаления','удалений')));if(ranked){b.classList.add('ranked-row');b.append(rankBadge(r,metric));}b.append(avatarElement(r,i),copy,amount);box.append(b);});if(!chats.length)empty(box,'Здесь появятся твои чаты','За выбранный период нет сохранённых сообщений.');return box;}
// Only a state-layer colour changes while pressing a row. All gesture listeners
// are passive: the WebView retains native scrolling and emits pointercancel.
let rowPress=null, cancelledRow=null;
function cancelRowPress(){
  if(!rowPress)return;
  rowPress.row.classList.remove('row-pressed');
  cancelledRow=rowPress.row;rowPress=null;
}
document.addEventListener('pointerdown',event=>{
  cancelRowPress();cancelledRow=null;
  const row=event.target.closest('.chat-row');
  if(!row || !event.isPrimary || event.button!==0)return;
  rowPress={row,id:event.pointerId,x:event.clientX,y:event.clientY};row.classList.add('row-pressed');
},{passive:true});
document.addEventListener('pointermove',event=>{
  if(rowPress?.id===event.pointerId && Math.hypot(event.clientX-rowPress.x,event.clientY-rowPress.y)>8)cancelRowPress();
},{passive:true});
document.addEventListener('pointercancel',cancelRowPress,{passive:true});
document.addEventListener('scroll',cancelRowPress,{passive:true,capture:true});
document.addEventListener('pointerup',()=>{if(rowPress){rowPress.row.classList.remove('row-pressed');rowPress=null;}},{passive:true});
document.addEventListener('click',event=>{
  if(event.detail && cancelledRow && cancelledRow===event.target.closest('.chat-row')){event.preventDefault();event.stopImmediatePropagation();}
},true);
window.addEventListener('blur',cancelRowPress);
function rankBadge(chat,metric){
  const rank=chat.rankings?.[metric];
  const box=node('span',undefined,'rank-badge');
  const change=node('span',undefined,`rank-movement ${rank?.state || 'unavailable'}`);
  const labels={up:`Выше на ${rank?.change}`,down:`Ниже на ${Math.abs(rank?.change || 0)}`,same:'Место не изменилось',new:'В прошлом периоде не входил в рейтинг',unavailable:'Недостаточно данных для сравнения',unranked:'Нет значения для этого показателя'};
  change.textContent=rank?.state==='up'?`↑${rank.change}`:rank?.state==='down'?`↓${Math.abs(rank.change)}`:rank?.state==='new'?'NEW':'—';
  change.setAttribute('aria-label',labels[rank?.state] || labels.unavailable);
  box.append(node('span',rank?.position?`#${rank.position}`:'—','rank-position'));
  if(['up','down','same','new'].includes(rank?.state))box.append(change);
  if(rank?.position && state.overview.chats.filter(r=>r.rankings?.[metric]?.position===rank.position).length>1){box.append(node('small','делят','rank-tied'));box.title=`Делят ${rank.position}-е место: одинаковое значение показателя`;}return box;
}
function rankComparisonNote(){
  const c=state.overview.rank_comparison;
  if(state.period==='all')return 'За всё время нет предыдущего периода для сравнения.';
  if(!c?.available)return `За прошлый период (${date(c?.previous_start)} — ${date(c?.previous_end)}) нет сохранённых сообщений.`;
  if(state.rank==='voice_seconds' && c.incomplete_voice)return 'У части голосовых нет длительности, поэтому изменение мест не рассчитано.';
  if(!c.comparable_metrics?.includes(state.rank))return 'За прошлый период нет сохранённых значений этого показателя для сравнения.';
  return `Места относительно ${date(c.previous_start)} — ${date(c.previous_end).replace(/\.$/,'')}. Сегодняшний день ещё идёт.${c.partial?' По сохранённой истории.':''}`;
}
function bars(values,labels){const chart=node('div',undefined,'bars');const max=Math.max(1,...values);values.forEach((value,i)=>{const col=node('div',undefined,'bar');const fill=node('div',undefined,'bar-fill');fill.style.height=`${Math.max(2,106*value/max)}px`;col.title=`${labels[i]}: ${fmt(value)}`;col.setAttribute('aria-label',col.title);col.append(node('span',fmt(value),'bar-value'),fill,node('span',labels[i],'bar-label'));chart.append(col);});return chart;}
function hoursPanel(hours){const box=panel('Время общения','Сообщения по времени суток · МСК');const groups=[0,1,2,3].map(i=>hours.slice(i*6,i*6+6).reduce((a,b)=>a+b,0));box.append(bars(groups,['00–06','06–12','12–18','18–24']));const peak=Math.max(...hours);box.append(node('p',peak?`Самый активный час: ${String(hours.indexOf(peak)).padStart(2,'0')}:00 · ${messages(peak)}`:'Пока нет данных об активности по часам.','note'));return box;}
function connectionEmpty(){const states=(state.overview.connection_states||[]).filter(r=>!$('account').value || String(r.account_id)===$('account').value);if(states.some(r=>r.state==='paused'))return {text:'Сбор остановлен. Сохранённая история доступна; новые сообщения не учитываются.',action:'Управление сбором в боте',command:'data'};if(!states.length || states.every(r=>r.state==='not_connected'))return {text:'Аккаунт ещё не подключён. Проверь подключение в настройках.',action:'Подключить аккаунт',command:'connect'};if(states.every(r=>r.state==='disconnected'))return {text:'Соединение отключено. Подключи Nyan повторно в настройках Telegram.',action:'Подключить повторно',command:'connect'};if(states.every(r=>r.state==='waiting'))return {text:'Аккаунт подключён. Ждём первое событие: отправь тестовое сообщение в чате, который ты выбрал при подключении Nyan.',action:'Проверить сообщения',command:'check'};return {text:'За выбранный период сообщений нет. Выбери другой период; «Всё время» показывает доступную историю Nyan.',action:'Проверить состояние',command:'status'};}
function chats(target=$('content')){
  const desktop=target.id==='desktop-chat-list';
  const search=node('input');
  search.type='search';search.placeholder='Найти собеседника';search.value=state.search;
  search.setAttribute('aria-label','Поиск по чатам');
  const searchBox=node('div',undefined,'search-field');
  const clear=iconButton('x','Очистить поиск',()=>{
    clearTimeout(state.searchTimer);
    search.value='';state.search='';state.visible=50;state.overviewAt=0;load();
    if(desktop)search.focus();
  });
  searchBox.append(icon('magnifying-glass'),search,clear);
  const filter=node('div',undefined,'chat-list-filter');
  function filterChats(favoritesOnly){
    state.favoritesOnly=favoritesOnly;state.overviewAt=0;load();
  }
  const all=button('Все',()=>filterChats(false));
  const pinnedOnly=button('Закреплённые',()=>filterChats(true));
  pinnedOnly.prepend(icon('push-pin'));
  const count=node('span',undefined,'list-count');
  const row=node('div',undefined,'contact-list-heading');
  const sort=compactChoice('Сортировка чатов',[
    ['recent','По недавней активности',desktop?'Недавние':'Недавние ↓'],
    ['messages','По количеству сообщений',desktop?'Сообщения':'Сообщения ↓']
  ],state.sort,value=>{
    state.sort=value;state.visible=50;state.overviewAt=0;
    load().then(()=>{
      if(state.screen==='chats' && (desktop || !state.selected)){
        window.NyanChoices?.refresh();
        document.querySelector('.chat-sort .choice-trigger')?.focus({preventScroll:true});
      }
    });
  },'chat-sort');
  const period=button(periodLabels[state.period],()=>choiceSheet('period'),'period-control list-period');
  period.setAttribute('aria-label','Период статистики сообщений: '+periodLabels[state.period]);
  period.setAttribute('aria-haspopup','dialog');
  period.setAttribute('aria-expanded','false');
  period.setAttribute('aria-controls','period-sheet');
  period.prepend(icon('calendar-blank'));
  period.append(icon('caret-down'));
  row.append(sort,period);
  const list=node('div',undefined,'mobile-list');
  const more=button('Ещё чаты',async()=>{
    if(!state.overview)return;
    more.disabled=true;
    const sequence=state.sequence;
    try{
      const q=params();
      q.set('offset',state.overview.chats.length);
      const next=await api('/api/overview',q,state.controller.signal);
      if(sequence!==state.sequence)return;
      state.overview.chats.push(...next.chats);state.overview.pagination=next.pagination;state.visible+=50;
      paint();
    }catch(error){
      if(sequence===state.sequence && error.name!=='AbortError')status(error.message,true);
    }finally{more.disabled=false;}
  },desktop?'desktop-chats-more':'');
  function paint(){
    if(!state.overview)return;
    const favoritesOnly=Boolean(state.favoritesOnly);
    all.setAttribute('aria-pressed',String(!favoritesOnly));
    pinnedOnly.setAttribute('aria-pressed',String(favoritesOnly));
    const query=state.search.toLocaleLowerCase('ru');
    const found=state.overview.chats.filter(r=>(!favoritesOnly || isPinned(r)) &&
      `${chatName(r)} ${r.username || ''} ${r.chat_id}`.toLocaleLowerCase('ru').includes(query));
    found.sort(state.sort==='messages'?(a,b)=>b.total_messages-a.total_messages:(a,b)=>(b.last_at||0)-(a.last_at||0));
    found.sort((a,b)=>Number(isPinned(b))-Number(isPinned(a)));
    clear.hidden=!state.search;
    const total=state.overview.pagination?.total??found.length;
    count.textContent=`${fmt(total)} ${plural(total,'чат','чата','чатов')}`;
    list.replaceChildren();
    if(found.length){
      const rows=chatRows(found,state.visible);
      if(desktop)Array.from(rows.children).forEach((el,i)=>{
        el.dataset.chatKey=`${found[i].account_id}:${found[i].chat_id}`;
      });
      list.append(rows);
    }else{
      empty(list,favoritesOnly?'Пока ничего не закреплено':state.search?'Не нашли собеседника':'Пока нет чатов',
        favoritesOnly?'Открой чат, нажми «Ещё» и выбери «Закрепить чат».':state.search?'Попробуй имя или username.':connectionEmpty().text);
      if(!state.search && !favoritesOnly)list.append(button('Подключение и данные',()=>navigate('settings')));
    }
    more.hidden=!state.overview.pagination?.has_more && found.length<=state.visible;
    if(desktop)syncDesktopSelection();
    observeAvatars();
  }
  search.oninput=()=>{
    state.search=search.value;state.visible=50;paint();
    clearTimeout(state.searchTimer);
    state.searchTimer=setTimeout(()=>{
      if(state.screen==='chats'){state.overviewAt=0;load();}
    },300);
  };
  filter.append(all,pinnedOnly);
  if(desktop){
    const controls=node('div',undefined,'desktop-list-controls');
    const title=node('div',undefined,'desktop-list-title');
    title.append(node('h2','Чаты'),count);
    controls.append(title,searchBox,filter,row);
    const scroll=node('div',undefined,'desktop-list-scroll');
    scroll.append(list,more);
    target.append(controls,scroll);
  }else{
    filter.append(count);
    target.append(searchBox,filter,row,list,more);
  }
  paint();
  return paint;
}

let desktopList=null;
function clearDesktopChats(){
  const target=$('desktop-chat-list');
  if(desktopList){target.replaceChildren();desktopList=null;}
  target.hidden=true;
}
function syncDesktopSelection(){
  const key=state.selected?`${state.selected.account_id}:${state.selected.chat_id}`:null;
  $('desktop-chat-list').querySelectorAll('[data-chat-key]').forEach(row=>{
    if(row.dataset.chatKey===key)row.setAttribute('aria-current','true');
    else row.removeAttribute('aria-current');
  });
}
function updateDesktopChats(){
  if(!desktopViewport.matches || state.screen!=='chats' || document.documentElement.dataset.plan!=='pro'){
    clearDesktopChats();return false;
  }
  if(!state.overview || state.overview.membership?.plan==='free')return false;
  const target=$('desktop-chat-list');
  const controlsKey=`${state.period}:${state.sort}`;
  const dataKey=`${state.visible}:${state.search}:${Boolean(state.favoritesOnly)}:${pinned.join(',')}`;
  target.hidden=false;
  if(desktopList?.controlsKey!==controlsKey){
    const scroll=target.querySelector('.desktop-list-scroll')?.scrollTop || 0;
    target.replaceChildren();
    desktopList={controlsKey,paint:chats(target)};
    target.querySelector('.desktop-list-scroll').scrollTop=scroll;
  }else if(desktopList.overview!==state.overview || desktopList.dataKey!==dataKey){
    desktopList.paint();
  }
  Object.assign(desktopList,{overview:state.overview,dataKey});
  syncDesktopSelection();
  return true;
}
function desktopChatOverview(){
  heading('Сводка по чатам','');
  const {summary,days,media_summary:media}=state.overview;
  const hero=node('article',undefined,'workspace-summary');
  const total=node('div',undefined,'workspace-total');
  total.append(node('h2','Сообщения за период'),node('strong',fmt(summary.messages)));
  const split=node('div',undefined,'workspace-split');
  split.append(rows([['От тебя',fmt(summary.own)],['От собеседников',fmt(summary.peer)]]));
  const track=node('div',undefined,'workspace-track');
  track.setAttribute('aria-hidden','true');
  const fill=node('span');fill.style.width=pct(summary.own,summary.messages);track.append(fill);
  split.append(track);
  hero.append(total,split);
  const chart=activityChart(days,'Активность по дням');
  chart.classList.add('workspace-chart');
  const insights=node('div',undefined,'workspace-insights');
  const metrics=kpis([[summary.chats,'Активные чаты'],[media?.voice || 0,'Голосовые'],[(media?.edits || 0)+(media?.deleted || 0),'Правки и удаления']]);
  const hint=node('p','Выбери чат слева, чтобы открыть его статистику.','workspace-hint');
  hint.prepend(icon('chats'));
  insights.append(metrics,hint);
  const columns=node('div',undefined,'workspace-columns');columns.append(chart,insights);
  $('content').append(hero,columns);
}
function info(){heading('О данных','Показываю только то, что успел сохранить.');const brand=node('div',undefined,'brand-wordmark');brand.setAttribute('aria-hidden','true');brand.append(brandLogo());$('content').append(brand);const box=panel('Правила расчёта');const items=[['Доступная история','Бот учитывает полученные и сохранённые сообщения. Старую переписку можно добавить через «Настройки → Данные → Импорт переписки»: нужен JSON-экспорт чата. Уже удалённые сообщения и прошлые версии правок из него восстановить нельзя. Когда период охватывает весь известный срок чата, итог включает накопленные счётчики. Для более короткого периода доступны только сообщения с датами; приложение отмечает неполноту.'],['Периоды по Москве','Сообщения, правки и удаления относятся к дате отправки исходного сообщения в МСК. Сегодня включает текущий неполный день.'],['Ответы и разговоры','Ответ считается от последнего сообщения серии до первого сообщения другой стороны. Паузы больше четырёх часов показаны отдельно. Первый доступный разговор не считается инициативой.'],['Удаления и правки','Telegram не сообщает, кто именно удалил сообщение. «Твои» и «собеседника» означают автора сообщения. Время удаления означает время обнаружения ботом.'],['Медиа и слова','Длительность доступна только при наличии метаданных. Общие итоги медиа за всё время могут включать старые данные без разделения по авторам. Частые слова показываются без текстов сообщений.'],['Графики и сравнения','График показывает до 90 календарных дней доступной истории выбранного периода. Пропуск данных отличается от нулевой активности. Места в рейтинге сравниваются по сохранённым значениям обоих периодов; неполная история отмечается отдельно.']];const content=node('div',undefined,'info-grid');items.forEach(([title,text])=>{const card=node('div',undefined,'info-item');card.append(node('h3',title),node('p',text));content.append(card);});box.append(content);$('content').append(box,coverage(state.overview.coverage));}
const detailTabObserver=new ResizeObserver(entries=>{
  const height=entries[0]?.target.getBoundingClientRect().height;
  if(height)document.documentElement.style.setProperty('--detail-tabs-height',height+'px');
});
function chatDetail(){
  const d=state.detail,header=node('div',undefined,'contact-header');
  const avatar=avatarElement({...state.selected,display_name:d.name,avatar_account_id:d.avatar_account_id},0,'contact-avatar');
  const identity=node('div',undefined,'contact-identity');identity.append(node('h1',d.name));
  header.append(iconButton('arrow-left',backTargetLabel(),()=>leaveChat(),'back'),avatar,identity,iconButton('dots-three','Действия с чатом',()=>openActions(),'contact-menu'));
  $('chat-context').replaceChildren(header);
  const nav=node('div',undefined,'detail-navigation');nav.setAttribute('role','tablist');nav.setAttribute('aria-label','Разделы статистики чата');
  Object.entries(sections).forEach(([key,label])=>{
    const b=button(label,()=>{state.tabFocus=key;navigate('chats',state.selected,key);});
    b.id='detail-tab-'+key;b.setAttribute('role','tab');b.setAttribute('aria-controls','detail-panel-'+key);
    b.setAttribute('aria-selected',String(key===state.section));b.tabIndex=key===state.section?0:-1;nav.append(b);
  });
  nav.onkeydown=event=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();const tabs=Array.from(nav.querySelectorAll('[role=tab]')),index=tabs.indexOf(document.activeElement);
    const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
    tabs.forEach((tab,i)=>tab.tabIndex=i===next?0:-1);tabs[next]?.focus();
  };
  selectionIndicator(nav,'aria-selected');
  $('content').append(nav);detailTabObserver.disconnect();detailTabObserver.observe(nav);
  if(state.section==='overview'){detailOverview(d);detailMedia(d);}else{detailActivity(d);detailEvents(d);}
}
function detailOverview(d){const hero=node('article',undefined,'conversation-summary');const total=node('div',undefined,'conversation-total');total.append(node('span','Сообщений'),node('strong',fmt(d.own+d.peer)));total.style.setProperty('--number-length',fmt(d.own+d.peer).length);const days=node('div',undefined,'conversation-days');days.append(node('strong',fmt(d.active_days)),node('span','дней общения'));const split=node('div',undefined,'conversation-sides');[['Ты',d.own,'own'],['Собеседник',d.peer,'peer']].forEach(([label,value,cls])=>{const item=node('div',undefined,cls);item.style.setProperty('--number-length',fmt(value).length);item.append(node('span',label),node('strong',fmt(value)),node('small',pct(value,d.own+d.peer)));split.append(item);});const head=node('div',undefined,'conversation-head');head.append(total,days);const track=node('div',undefined,'conversation-track');track.setAttribute('role','img');track.setAttribute('aria-label',`Ты: ${pct(d.own,d.own+d.peer)}, собеседник: ${pct(d.peer,d.own+d.peer)}`);const ownFill=node('span');ownFill.style.width=`${d.own+d.peer?100*d.own/(d.own+d.peer):0}%`;track.append(ownFill);hero.append(head,split,track);$('content').append(hero,coverage(d.coverage),activityChart(d.series,'По дням'));const last=node('div',undefined,'last-message');last.append(node('span',d.last?`Последним написал ${d.last.side==='o'?'ты':'собеседник'}`:'Нет полного контекста последнего сообщения'),node('strong',d.last?new Date(d.last.sent_at*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'—'));$('content').append(last);const notes=panel('Что запомнилось');notes.append(rows([['Самый активный день',d.records.day?`${date(d.records.day)}: ${fmt(d.records.day_messages)}`:'Нет данных'],['Дней подряд',fmt(d.records.streak)],['Твоя средняя длина',`${fmt(d.lengths.o.mean)} символов`],['Длина собеседника',`${fmt(d.lengths.p.mean)} символов`]]));$('content').append(notes);}
function detailActivity(d){
  const replies=panel('Время ответа','Обычно · без пауз дольше 4 часов');replies.classList.add('reply-panel','reply-comparison');
  const values=node('div',undefined,'reply-values'),details=node('div',undefined,'reply-details');
  for(const [side,label] of [['o','Ты'],['p','Собеседник']]){
    const r=d.replies[side],metric=node('div');metric.append(node('span',label,'reply-label'),node('strong',duration(r.normal.median),'reply-time'));values.append(metric);
    const section=node('section',undefined,'detail-group');section.append(node('h3',label),rows([
      ['Среднее время',duration(r.normal.mean)],['Ответов до 4 часов',fmt(r.normal.count)],['Длинных пауз',fmt(r.long.count)],['Медиана длинной паузы',duration(r.long.median)],['Начатых разговоров',fmt(r.starts)]
    ]));details.append(section);
  }
  details.append(node('p','Считаем от последнего сообщения серии внутри каждого диалога. Обычное время — медиана ответов в пределах четырёх часов.','note'));
  const more=button('Все показатели ответов',()=>openData('Показатели ответов',details),'text-action');more.append(icon('caret-right'));
  replies.append(values,more);$('content').append(replies,coverage(d.coverage));
  const week=panel('По дням недели','Сообщения в каждый день недели · подробная история');week.append(bars(d.weekdays,['Пн','Вт','Ср','Чт','Пт','Сб','Вс']));
  $('content').append(grid(week,hoursPanel(d.hours)));
  const comparison=panel('По сравнению с прошлым периодом','Равные интервалы до текущего времени');
  if(d.comparison?.available){const c=d.comparison;comparison.append(rows([['Раньше',fmt(c.previous)],['Сейчас',fmt(c.current)],['Изменение',c.percent==null?'База равна нулю':`${c.percent>0?'+':''}${c.percent}%`]]));}
  else comparison.append(node('p',state.period==='all'?'Выбери 7 или 30 дней для сравнения.':'Не хватает подробной истории за предыдущий период.','note'));
  $('content').append(comparison);
}
function detailEvents(d){if(d.imported_messages)$('content').append(informationNote('Данные из экспорта могут быть неполными.','Об импортированной истории','В экспорте нет сведений об удалённых сообщениях и всех версиях правок. Показатели удалений и изменений могут быть неполными. Импорт добавляет статистику, но не восстанавливает архив текстов.'));const panels=['o','p'].map(side=>{const e=d.events[side],n=side==='o'?d.own:d.peer;const box=panel(side==='o'?'Твои сообщения':'Сообщения собеседника','По дате отправки исходного сообщения');box.append(rows([['Удалено',`${fmt(e.deleted)} · ${pct(e.deleted,n)}`],['Сообщений с правками',fmt(e.edited)],['Всего правок',fmt(e.edits)]]));return box;});const pair=grid(...panels);pair.classList.add('equal');$('content').append(pair);const note=informationNote('Telegram не сообщает, кто удалил сообщение.','Что означает удаление','Автор сообщения и тот, кто его удалил, могут быть разными людьми. Удаление отображается по исходному автору сообщения; действие другого участника определить нельзя.');if(d.coverage.unknown)note.querySelector('.info-copy').append(node('p',`${messages(d.coverage.unknown)} без исходного контекста. Такие события не распределяются по авторам.`,'note'));$('content').append(note);}
function sideSelector(){const box=node('div',undefined,'side-selector');[['both','Оба автора'],['o','Ты'],['p','Собеседник']].forEach(([key,label])=>{const b=button(label,()=>{const anchor=captureViewAnchor(['.side-selector']);const original=state.sideRollback || {side:state.side,detail:state.detail};state.sideRollback={side:original.side,detail:original.detail,anchor};state.side=key;Array.from(box.querySelectorAll('button')).forEach((b,i)=>b.setAttribute('aria-pressed',String(['both','o','p'][i]===key)));selectionIndicator(box);state.wordPage=0;load(anchor);});b.setAttribute('aria-pressed',String(state.side===key));box.append(b);});box.setAttribute('role','group');box.setAttribute('aria-label','Автор сообщений');selectionIndicator(box);return box;}
const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
let motionView=null;
const motionAnimations=new Set();
function stopMotion(){motionAnimations.forEach(a=>a.cancel());motionAnimations.clear();}
reducedMotion.addEventListener('change',()=>{if(reducedMotion.matches)stopMotion();});
function animateUI(element,frames,duration=220,delay=0){
  if(!element || reducedMotion.matches || preferences.motion==='off' || !element.animate)return;
  const animation=element.animate(frames,{duration,delay,easing:'cubic-bezier(.2,.8,.2,1)'});
  motionAnimations.add(animation);
  animation.finished.then(()=>motionAnimations.delete(animation),()=>motionAnimations.delete(animation));
}
function render(){
  const pendingAnchor=state.pendingAnchor;
  if(state.overview?.membership?.plan==='free'){renderFree();restoreViewAnchor(pendingAnchor);return;}
  stopMotion();
  const page=state.selected?null:state.screen;
  const desktopChats=updateDesktopChats();
  $('settings-page').hidden=page!=='settings';
  $('content').hidden=page==='settings';
  if(page==='archive'){renderArchive();return;}
  if(page==='settings'){heading('Настройки','');document.dispatchEvent(new CustomEvent('nyan-settings-page'));return;}

  const current={screen:state.screen,chat:state.selected?`${state.selected.account_id}:${state.selected.chat_id}`:null,section:state.section};
  const retained=state.renderedShell===state.viewKey;
  const retainedNav=retained?$('content').querySelector('.detail-navigation'):null;
  const retainedSide=retained?$('content').querySelector('.side-selector'):null;
  const retainedHeader=retained?$('chat-context').firstElementChild:null;
  $('content').replaceChildren();
  if(state.selected){chatDetail();chatDetailContext();}
  else if(page==='chats'){if(desktopChats)desktopChatOverview();else{heading('Чаты','');chats();}}
  else ({analytics:analyticsHub,info})[state.screen]();
  if(page==='chats' && !desktopChats){
    const entry=button('Архив переписки',()=>openArchive(),'archive-entry');entry.prepend(icon('archive'));
    $('content').querySelector('.search-field')?.after(entry);
  }
  if(['chats','analytics'].includes(page)){
    const membership=state.overview?.membership;
    if(membership?.plan==='pro' && !membership.complimentary && !membership.test_mode && Number(membership.pro_until)>Date.now()/1000 && Number(membership.pro_until)<Date.now()/1000+7*86400){
      const renewal=button(`Pro до ${date(membership.pro_until)} · Продлить`,()=>openSubscriptionAction(),'renewal-note');
      $('content').prepend(renewal);
    }
  }
  // Animate the screen once; keep the sticky tabs and contact header still.
  const body=node('div',undefined,'view-body');
  Array.from($('content').children).filter(el=>!el.classList.contains('detail-navigation')).forEach(el=>body.append(el));
  if(state.selected){
    body.id='detail-panel-'+state.section;body.setAttribute('role','tabpanel');body.setAttribute('aria-labelledby','detail-tab-'+state.section);body.tabIndex=0;
    for(const key of Object.keys(sections).filter(key=>key!==state.section)){
      const hidden=node('div');hidden.id='detail-panel-'+key;hidden.hidden=true;hidden.setAttribute('role','tabpanel');hidden.setAttribute('aria-labelledby','detail-tab-'+key);$('content').append(hidden);
    }
  }
  $('content').append(body);
  if(retainedNav && state.selected){$('content').querySelector('.detail-navigation')?.replaceWith(retainedNav);syncDetailSelection(retainedNav);detailTabObserver.disconnect();detailTabObserver.observe(retainedNav);}
  if(retainedSide && state.selected){const fresh=body.querySelector('.side-selector');if(fresh){fresh.replaceWith(retainedSide);Array.from(retainedSide.querySelectorAll('button')).forEach((b,i)=>b.setAttribute('aria-pressed',String(['both','o','p'][i]===state.side)));selectionIndicator(retainedSide);}}
  if(retainedHeader && state.selected && $('chat-context').firstElementChild?.querySelector('h1')?.textContent===retainedHeader.querySelector('h1')?.textContent)$('chat-context').replaceChildren(retainedHeader);
  state.renderedShell=state.viewKey;
  if(state.tabFocus && state.selected){$('detail-tab-'+state.tabFocus)?.focus({preventScroll:true});state.tabFocus=null;}
  if(state.cardRequested){state.cardRequested=false;document.dispatchEvent(new CustomEvent('nyan-open-cards'));}
  if(motionView && !retained){
    let x=0,y=0;
    if(current.chat && current.chat===motionView.chat && current.section!==motionView.section){
      const order=Object.keys(sections);x=order.indexOf(current.section)>order.indexOf(motionView.section)?10:-10;
    }else if(current.chat!==motionView.chat)x=current.chat?12:-12;
    else if(current.screen!==motionView.screen)y=6;
    animateUI(body,[{opacity:.45,transform:`translate(${x}px,${y}px)`},{opacity:1,transform:'translate(0,0)'}],200);
    animateUI(body.querySelector('.chart-svg'),[{opacity:.25},{opacity:1}],240);
    animateUI(body.querySelector('.conversation-track span'),[{transform:'scaleX(.9)'},{transform:'scaleX(1)'}],260);
    if(current.section!==motionView.section)animateUI($('content').querySelector('.detail-navigation [aria-selected=true]'),[{transform:'scale(.96)'},{transform:'scale(1)'}],220);
  }
  motionView=current;observeAvatars();restoreViewAnchor(pendingAnchor);
}

function openSettings(panel='notifications'){state.settingsPanel=panel;navigate('settings');}
function connectionStep(states){
  const ready=states.filter(row=>row.state==='connected').length;
  if(states.some(row=>row.state==='paused'))return {title:ready?'Часть аккаунтов на паузе':'Сохранение на паузе',copy:'История сохранена. Новые сообщения за время паузы не загрузятся.',label:'Управлять сохранением в боте',action:()=>botAction('data'),attention:true};
  if(!states.length || states.every(row=>['not_connected','disconnected'].includes(row.state)))return {title:states.some(row=>row.state==='disconnected')?'Подключи Nyan повторно':'Шаг 1 из 2 · Подключи Nyan',copy:'Выбери чаты в настройках Telegram — начнём учитывать новые сообщения.',label:'Подключить аккаунт в боте',action:()=>botAction('connect'),attention:true};
  if(!ready)return {title:'Шаг 2 из 2 · Первое сообщение',copy:'Подключение есть. Выбери чат в Telegram и попроси собеседника отправить → изменить → удалить сообщение.',label:'Проверить первое сообщение',action:()=>botAction('check'),attention:true};
  if(ready<states.length)return {title:`Работает ${ready} из ${states.length} аккаунтов`,copy:'Проверь остальные подключения в настройках.',label:'Посмотреть подключения',action:()=>openSettings('data'),attention:true};
  return {title:'Сообщения поступают',copy:'Правки и удаления доступны бесплатно. Выбери, о чём тебя уведомлять.',label:'Настроить уведомления',action:()=>openSettings('notifications'),attention:false};
}
function renderFree(){
  stopMotion();closeSheets();state.selected=null;state.detail=null;
  abortAvatarJobs();clearAvatarMemory();$('chat-context').replaceChildren();
  applyPlan('free');
  const settings=state.screen==='settings';
  updateChrome();
  $('settings-page').hidden=!settings;$('content').hidden=settings;
  $('card-action').hidden=true;$('chat-context').hidden=true;
  document.querySelector('.page-heading').hidden=false;
  heading(settings?'Настройки':state.screen==='info'?'О данных':state.screen==='archive'?'Архив переписки':'Статистика за 7 дней','Бесплатный тариф Free');
  if(settings){document.dispatchEvent(new CustomEvent('nyan-settings-page'));return;}
  $('content').replaceChildren();
  if(state.screen==='info'){
    const box=panel('О данных','Сообщения, правки и удаления за последние 7 дней. Только то, что бот успел сохранить.');
    const details=node('details'),summary=node('summary','Как считаются цифры');
    details.append(summary,node('p','Период включает сегодня, время — московское. Правки и удаления относятся к дате отправки исходного сообщения. До подключения и во время паузы сохранения могут быть пропуски. Telegram не сообщает, кто удалил сообщение.','note'));box.append(details);
    $('content').append(box,proFeatures());return;
  }
  if(state.screen==='archive'){
    const box=panel('Архив доступен в Pro','Находи сохранённые сообщения по тексту, смотри версии правок и выгружай переписку. Доступна только история, которую бот успел сохранить.');
    box.append(button('Выбрать Pro',()=>openSubscriptionAction()));$('content').append(box,proFeatures());return;
  }
  const data=state.overview;
  const states=(data.connection_states||[]).filter(r=>!$('account').value || String(r.account_id)===$('account').value);
  const next=connectionStep(states),setup=panel(next.title,next.copy);setup.classList.add('connection-step');
  setup.append(button(next.label,next.action,next.attention?'journey-primary':''));
  const summary=kpis([[data.messages,'Сообщений'],[data.edits,'Правок'],[data.deleted,'Удалений']]);summary.classList.add('free-summary');
  const period=node('p','Последние 7 календарных дней · МСК. Только полученные ботом данные.','note free-period');
  const features=proFeatures();
  const emptySetup=next.attention && !data.messages && !data.edits && !data.deleted;
  $('content').replaceChildren(...[summary,period,setup,features],button('Архив переписки · Pro',()=>openArchive(),'archive-entry'));
}
async function showProOnboarding(){
  const actor=currentActorId(),key='nyan-pro-onboarding:'+actor;
  let localSeen=false;try{localSeen=!!localStorage.getItem(key);}catch{}
  if(!state.overview?.pro_onboarding_needed)return;
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),5000);
  let show=false;
  try{
    const response=await fetch('/api/pro-onboarding',{method:'POST',credentials:'same-origin',headers:authHeaders('POST'),cache:'no-store',signal:controller.signal});
    if(!response.ok)return;
    show=(await parseJsonResponse(response)).show;
  }catch{return;}finally{clearTimeout(timeout);}
  try{localStorage.setItem(key,'1');}catch{}
  state.overview.pro_onboarding_needed=false;
  if(localSeen || !show)return;
  const box=node('div',undefined,'pro-activated');
  box.append(node('p','Архив, подробная статистика, карточки и импорт теперь доступны. С чего начнём?','pro-activated-copy'));
  const actions=node('div',undefined,'pro-activated-actions');
  const choose=action=>{closeSheets();action();};
  actions.append(button('Найти удалённые',()=>choose(()=>{state.archiveMode='deleted';openArchive();})),
    button('Собрать карточку',()=>choose(()=>{state.cardChat=null;document.dispatchEvent(new CustomEvent('nyan-open-cards'));})),
    button('Обзор статистики',()=>choose(()=>{state.analyticsView='summary';navigate('analytics');})));
  box.append(actions);openData('Pro включён',box);
}
function showProGate(){closeSheets();openData('Что откроет Pro',proFeatures(false));}
window.nyanProGate=showProGate;
function proFeatures(withHeading=true){
  const pricing=state.overview?.pricing || {};
  const priceRub=pricing.price_rub || '149';
  const priceStars=pricing.price_stars || 199;
  const priceLine=`${priceRub} ₽ / 30 дней · ${priceStars} ⭐`+(pricing.trial_available?' · 7 дней пробника бесплатно':'');
  const box=withHeading?panel('Что откроет Pro','Найди удалённое сообщение и узнай больше о каждом чате.'):node('div');box.classList.add('pro-features');
  const list=node('ul');
  for(const text of ['Архив — поиск удалённых сообщений и сохранённых правок.','Статистика и рейтинги — с кем и как ты общаешься.','Карточки с итогами и импорт переписки из Telegram Desktop.'])list.append(node('li',text));
  const actions=node('div',undefined,'pro-feature-actions');
  const preview=button('Пример Pro',()=>{
    trackJourney('pro_example_view');
    if(window.nyanProDemo){window.nyanProDemo();return;}
    const example=node('div',undefined,'pro-example');example.append(node('p','Вымышленный чат · пример, не твои данные','note'),kpis([[1280,'Сообщений'],[18,'Дней общения']]),rows([['Ты','740 сообщений'],['Собеседник','540 сообщений'],['Обычное время ответа','6 мин'],['Место по сообщениям','2 · ↑ на 1']]));
    example.append(node('p','Импорт добавляет статистику. Удалённые сообщения и прежние версии правок из экспорта восстановить нельзя.','note'));openData('Пример статистики Pro',example);
  });preview.setAttribute('aria-label','Посмотреть пример Pro');
  const subscribe=button(pricing.web_checkout_enabled && !hasTelegramAuth()?'Оплатить Pro на сайте':'Выбрать Pro',()=>openSubscriptionAction(),'journey-primary');
  subscribe.setAttribute('aria-label','Оформить подписку Pro');
  actions.append(preview,subscribe);
  const purchaseNote=node('p',priceLine+(pricing.payment_bot_username?' · Оплата через @'+pricing.payment_bot_username+(pricing.web_checkout_enabled?' или на сайте':''):''),'note pro-purchase-note');
  const details=node('details',undefined,'pro-feature-details');details.append(node('summary','Подробнее'),list);
  box.append(actions,purchaseNote,details);
  if(pricing.web_checkout_enabled && hasTelegramAuth()){
    const webBtn=button('Оплатить на сайте',()=>{location.href='/pay';},'pro-web-pay');
    box.append(webBtn);
  }
  return box;
}

let pinned=[];
try{pinned=JSON.parse(localStorage.getItem('nyan-pins')||'[]');if(!Array.isArray(pinned))pinned=[];}catch{}
function pinKey(chat){return `${chat.account_id}:${chat.chat_id}`;}
function contactPinKeys(chat){const detail=state.selected && chat.chat_id===state.selected.chat_id && chat.account_id===state.selected.account_id?state.detail:null;return [...(chat.account_ids || detail?.account_ids || [chat.account_id]).map(a=>`${a}:${chat.chat_id}`),`0:${chat.chat_id}`];}
function isPinned(chat){return contactPinKeys(chat).some(key=>pinned.includes(key));}
function togglePin(chat){const key=pinKey(chat);const keys=contactPinKeys(chat);pinned=isPinned(chat)?pinned.filter(k=>!keys.includes(k)):[...pinned,key];try{localStorage.setItem('nyan-pins',JSON.stringify(pinned));}catch{}}
function chatDetailContext(){if(!$('action-sheet').open)return;const b=$('contact-actions').querySelector('.pin-button');if(b){b.textContent=isPinned(state.selected)?'Открепить чат':'Закрепить чат';b.setAttribute('aria-pressed',String(isPinned(state.selected)));}}
function exportChat(d){const quote=value=>{let content=String(value??'');if(typeof value==='string' && /^[=+@\-\t\r]/.test(content))content="'"+content;return '"'+content.replaceAll('"','""')+'"';};const data=[['Nyan message',d.name],['Период',state.period],['Основа итога',d.totals.basis==='retained'?'Накопленные итоги':d.totals.basis==='mixed'?'Подробные данные и накопленные итоги':'Подробная история'],['Всего сообщений',d.own+d.peer],['От тебя',d.own],['От собеседника',d.peer],['Подробно учтено',d.coverage.detailed],['Ряд по дням','Доступная подробная история, не более 90 дней'],[],['Дата','От тебя','От собеседника']];d.series.forEach(day=>data.push([day.day,day.own??'нет данных',day.peer??'нет данных']));const blob=new Blob(['\uFEFF'+data.map(row=>row.map(quote).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob);const link=node('a');link.href=url;link.download=`nyan-message-${state.selected.chat_id}-${state.period}.csv`;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}


function icon(name){const svg=svgEl('svg',{viewBox:'0 0 256 256',class:'ui-icon','aria-hidden':'true'});const use=svgEl('use',{href:`/icons.svg#${name}`});svg.append(use);return svg;}
function iconButton(name,label,action,cls=''){const b=button('',action,`icon-button ${cls}`);b.setAttribute('aria-label',label);b.append(icon(name));return b;}
const sheetTriggers=new WeakMap();
function showSheet(id){const dlg=$(id);if(document.activeElement instanceof HTMLElement && !dlg.contains(document.activeElement))sheetTriggers.set(dlg,document.activeElement);dlg.showModal();document.body.classList.add('sheet-open');tg?.BackButton?.show();}
function closeSheets(){document.querySelectorAll('dialog[open]').forEach(d=>d.close());}
function dismissSheetFromBackdrop(event){
  const {currentTarget:sheet,target,clientX:x,clientY:y}=event;
  if(target!==sheet)return;
  const {left,right,top,bottom}=sheet.getBoundingClientRect();
  if(x<left || x>right || y<top || y>bottom)sheet.close();
}
// Drag the sheet header down; scrolling and form controls keep native gestures.
function installSheetGestures(){
  let drag=null, suppressClickUntil=0;
  const reset=()=>{
    if(!drag)return;
    drag.sheet.style.removeProperty('transform');
    drag.sheet.classList.remove('sheet-dragging');
    drag=null;
  };
  document.addEventListener('touchstart',e=>{
    reset();
    const target=e.target instanceof Element?e.target:null;
    const sheet=target?.closest('dialog.sheet[open]');
    if(!sheet || e.touches.length!==1 || target.closest('button,a,input,select,textarea,summary'))return;
    const point=e.touches[0],box=sheet.getBoundingClientRect();
    if(!target.closest('.sheet-top') && !(target===sheet && point.clientY<box.top+24))return;
    drag={sheet,x:point.clientX,y:point.clientY,dy:0,started:performance.now(),active:false};
  },{passive:true});
  document.addEventListener('touchmove',e=>{
    if(!drag)return;
    if(e.touches.length!==1 || !drag.sheet.open){reset();return;}
    const dx=e.touches[0].clientX-drag.x,dy=e.touches[0].clientY-drag.y;
    if(!drag.active){
      if(Math.abs(dx)>10 && Math.abs(dx)>Math.abs(dy) || dy < -10){reset();return;}
      if(dy<10 || dy<Math.abs(dx))return;
      drag.active=true;drag.sheet.classList.add('sheet-dragging');
    }
    if(e.cancelable)e.preventDefault();
    drag.dy=Math.max(0,dy);
    drag.sheet.style.transform=`translateY(${drag.dy}px)`;
  },{passive:false});
  document.addEventListener('touchend',()=>{
    if(!drag)return;
    const {sheet,active,dy,started}=drag;
    const dismiss=active && (dy>=80 || dy>=36 && dy/(performance.now()-started)>.6);
    if(active)suppressClickUntil=performance.now()+400;
    reset();
    if(dismiss && sheet.open)sheet.close();
  });
  document.addEventListener('touchcancel',reset);
  document.addEventListener('close',reset,true);
  document.addEventListener('click',e=>{if(performance.now()<suppressClickUntil){e.preventDefault();e.stopPropagation();}},true);
}
installSheetGestures();
// One bounded action list for page and chat actions. Native dialog manages focus.
function actionItem(name,label,action){const b=button(label,action);b.prepend(icon(name));return b;}
function actionSheet(title,items){const area=$('contact-actions');area.hidden=false;area.replaceChildren(...items);$('sheet-title').textContent=title;showSheet('action-sheet');}
function openPageActions(){
  if(state.screen==='archive'){state.archiveActions?.();return;}
  actionSheet(screenNames[state.screen] || 'Действия',[
    actionItem('archive','Архив переписки',()=>openArchive()),
    actionItem('refresh','Обновить показатели',()=>{closeSheets();state.overviewAt=0;load();})
  ]);
}
function openActions(){
  if(!state.selected)return;
  const pin=actionItem('push-pin',isPinned(state.selected)?'Открепить чат':'Закрепить чат',()=>{
    togglePin(state.selected);
    closeSheets();
    updateDesktopChats();
  });
  pin.setAttribute('aria-pressed',String(isPinned(state.selected)));
  const csv=actionItem('download','Скачать CSV',()=>{exportChat(state.detail);closeSheets();});csv.disabled=!state.detail;
  const share=actionItem('card','Карточка этого чата',()=>{closeSheets();state.cardChat=state.selected;document.dispatchEvent(new CustomEvent('nyan-open-cards',{detail:'chat'}));});
  actionSheet('Этот чат',[pin,csv,share,actionItem('archive','Архив переписки',()=>openArchive(state.selected))]);
}
// Avatar requests carry Telegram auth in a header; tokens never enter image URLs.
const avatarMemory=new Map(),avatarJobs=new Map(),avatarRetryTimers=new Map(),avatarRetryRounds=new Map();
const AVATAR_RETRY_DELAYS=[5000,15000];
let avatarQueue=[],avatarActive=0;
let avatarRefreshAt=0,avatarRefreshMessage='',avatarContext='';
function avatarContextKey(){return [state.screen,state.period,$('account').value].join('|');}
function clearAvatarRetry(key){const timer=avatarRetryTimers.get(key);if(timer)clearTimeout(timer);avatarRetryTimers.delete(key);avatarRetryRounds.delete(key);}
function abortAvatarJobs(){avatarJobs.forEach(job=>job.controller.abort());avatarQueue=[];avatarRetryTimers.forEach(timer=>clearTimeout(timer));avatarRetryTimers.clear();avatarRetryRounds.clear();}
const avatarLabels={ready:'Фото загружено',pending:'Фото загружается',none:'Нет доступной фотографии',forbidden:'Фото недоступно по правам Telegram',retry:'Фото временно недоступно; повтори позже',busy:'Фото ожидает загрузки'};
function avatarState(job,value){job.targets.forEach(el=>{el.dataset.avatarState=value;el.title=avatarLabels[value]||avatarLabels.retry;el.setAttribute('role','img');el.setAttribute('aria-label',el.title);});}
function avatarReport(){
  if(!avatarRefreshMessage)return;
  const counts={};for(const item of avatarMemory.values())counts[item.state]=(counts[item.state]||0)+1;
  const parts=[['ready','загружено'],['none','нет фото'],['forbidden','нет доступа'],['retry','временный сбой']].filter(([key])=>counts[key]).map(([key,label])=>`${label}: ${counts[key]}`);
  $('settings-status').textContent=avatarRefreshMessage+(parts.length?' '+parts.join(' · ')+'.':'')+(avatarJobs.size?' Ожидают загрузки: '+avatarJobs.size+'.':'');
}
function avatarKey(el){return `${el.dataset.account}:${el.dataset.chat}`;}
function releaseAvatarEntry(entry){
  if(entry?.url){URL.revokeObjectURL(entry.url);entry.url=null;}
  if(entry)entry.image=null;
}
function clearAvatarMemory(){
  avatarMemory.forEach(releaseAvatarEntry);
  avatarMemory.clear();
}
// Keep a decoded image beside the blob. A clone paints in the same frame as the
// rebuilt list, so cached photos never flash back to initials or gray placeholders.
function decodedAvatar(blob){
  return new Promise((resolve,reject)=>{
    const url=URL.createObjectURL(blob),img=new Image();
    img.alt='';img.width=48;img.height=48;img.decoding='sync';
    img.onload=()=>resolve({image:img,url});
    img.onerror=()=>{URL.revokeObjectURL(url);reject(new Error('avatar image'));};
    img.src=url;
  });
}
function avatarElement(chat,index=0,extra=''){
  const el=node('span',Array.from(chatName(chat).replace(/^@/,''))[0]?.toUpperCase()||'?',`avatar tone-${index%4} ${extra}`);
  el.dataset.initial=el.textContent;el.dataset.account=chat.avatar_account_id || chat.account_id;el.dataset.chat=chat.chat_id;
  // A combined row may have the same contact under several owned accounts.
  // The server tries these in order and still verifies every account.
  el.dataset.accounts=(chat.account_ids || [el.dataset.account]).join(',');
  const cached=avatarMemory.get(avatarKey(el));
  if(cached && preferences.avatars)applyCachedAvatar(el,cached);
  return el;
}
function applyCachedAvatar(el,entry){
  if(!entry || !preferences.avatars)return false;
  avatarState({targets:[el]},entry.state);
  if(!entry.image)return false;
  const revision=Number(el.dataset.imageRevision||0)+1;el.dataset.imageRevision=revision;
  const img=entry.image.cloneNode(false);img.alt='';img.width=48;img.height=48;img.decoding='sync';
  el.replaceChildren(img);el.classList.add('has-photo');
  return true;
}
function avatarVisible(el){const r=el.getBoundingClientRect();return el.isConnected && r.width>0 && r.height>0 && r.bottom>0 && r.top<innerHeight;}
const avatarObserver=new IntersectionObserver(entries=>{
  entries.forEach(entry=>{if(entry.isIntersecting){queueAvatar(entry.target);avatarObserver.unobserve(entry.target);}});
},{threshold:.01});
function observeAvatars(){
  avatarObserver.disconnect();
  if(!preferences.avatars)return;
  document.querySelectorAll('.avatar[data-chat]').forEach(el=>{
    const cached=avatarMemory.get(avatarKey(el));
    if(!el.classList.contains('has-photo') || (cached && cached.until<=Date.now()))avatarObserver.observe(el);
  });
  // Work for screens that have gone away must not occupy the two browser slots.
  avatarJobs.forEach(job=>{if(!Array.from(job.targets).some(el=>el.isConnected))job.controller.abort();});
}
function avatarTargetsForKey(key){
  return Array.from(document.querySelectorAll('.avatar[data-chat]')).filter(el=>el.isConnected && avatarKey(el)===key);
}
function queueAvatar(el){
  if(!preferences.avatars)return;
  const key=avatarKey(el),cached=avatarMemory.get(key);
  if(cached){
    applyCachedAvatar(el,cached);
    if(cached.until>Date.now()){
      // A current node can join a retry that was scheduled for the same key
      // even when the old node has already been replaced by a repaint.
      if(cached.state==='retry')scheduleAvatarRetry(key,avatarContext);
      return;
    }
  }
  let job=avatarJobs.get(key);
  if(job?.controller.signal.aborted){avatarJobs.delete(key);job=null;}
  if(job){job.targets.add(el);avatarState(job,'pending');return;}
  job={key,account:el.dataset.account,chat:el.dataset.chat,accounts:el.dataset.accounts,initial:el.dataset.initial,context:avatarContext,targets:new Set([el]),controller:new AbortController()};
  avatarState(job,'pending');avatarJobs.set(key,job);avatarQueue.push(job);pumpAvatars();
}
function scheduleAvatarRetry(key,context){
  if(context!==avatarContext)return;
  const round=avatarRetryRounds.get(key)||0;
  if(round>=AVATAR_RETRY_DELAYS.length || avatarRetryTimers.has(key))return;
  avatarRetryRounds.set(key,round+1);
  const timer=setTimeout(()=>{
    avatarRetryTimers.delete(key);
    if(context!==avatarContext)return;
    // Own the retry by key, not by the nodes that existed when it was booked.
    const targets=avatarTargetsForKey(key);
    if(!targets.length){avatarRetryRounds.delete(key);return;}
    const cached=avatarMemory.get(key);if(cached)cached.until=0;
    const visible=targets.filter(avatarVisible);
    if(!visible.length){targets.forEach(el=>avatarObserver.observe(el));return;}
    visible.forEach(el=>queueAvatar(el));
  },AVATAR_RETRY_DELAYS[round]);
  avatarRetryTimers.set(key,timer);
}
function avatarPause(ms,signal){return new Promise((resolve,reject)=>{
  if(signal.aborted){reject(new DOMException('Aborted','AbortError'));return;}
  const stop=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};
  const timer=setTimeout(()=>{signal.removeEventListener('abort',stop);resolve();},ms);
  signal.addEventListener('abort',stop,{once:true});
});}
async function downloadAvatar(job){
  const signal=job.controller.signal;
  const started=Date.now();
  const remember=async(state,blob=avatarMemory.get(job.key)?.blob)=>{
    // Never publish a response for an account/period/screen that has already gone away.
    if(signal.aborted || job.context!==avatarContext || (avatarJobs.has(job.key) && avatarJobs.get(job.key)!==job))return;
    // An explicit absence/access denial removes stale photos; a transient error keeps them.
    if(state==='none' || state==='forbidden')blob=null;
    let decoded=null;
    if(blob && state!=='pending'){
      try{decoded=await decodedAvatar(blob);}catch{state='retry';blob=null;}
      if(signal.aborted || job.context!==avatarContext || (avatarJobs.has(job.key) && avatarJobs.get(job.key)!==job)){if(decoded)URL.revokeObjectURL(decoded.url);return;}
    }
    const previous=avatarMemory.get(job.key);
    let image=decoded?.image||null,url=decoded?.url||null;
    // Keep the last good photo visible while a refresh is pending or transiently
    // unavailable. Only an explicit none/forbidden response removes it.
    if(!image && previous?.image && state!=='none' && state!=='forbidden'){
      image=previous.image;url=previous.url;previous.image=null;previous.url=null;
    }
    if(previous && previous.image!==image)releaseAvatarEntry(previous);
    avatarMemory.delete(job.key);
    avatarMemory.set(job.key,{blob,state,image,url,until:Date.now()+(state==='pending'?0:state==='ready'?15*60*1000:state==='retry'?30000:60000)});
    avatarState(job,state);
    if(state==='retry')scheduleAvatarRetry(job.key,job.context);
    else if(state!=='pending')clearAvatarRetry(job.key);
    if(image)job.targets.forEach(el=>applyCachedAvatar(el,avatarMemory.get(job.key)));
    else if(state==='none' || state==='forbidden')job.targets.forEach(el=>{el.dataset.imageRevision=Number(el.dataset.imageRevision||0)+1;el.querySelector('img')?.remove();el.classList.remove('has-photo');el.textContent=job.initial;});
  };
  for(let attempt=0;attempt<8 && Date.now()-started<30000;attempt++){
    if(!Array.from(job.targets).some(avatarVisible))return;
    const deadline=requestDeadline(signal,6000);
    let response,blob;
    try{
      const query=new URLSearchParams({account:job.account});
      if(job.accounts)query.set('accounts',job.accounts);
      response=await fetch(`/api/avatars/${job.chat}?${query}`,{
        credentials:'same-origin',headers:authHeaders('GET'),cache:'no-store',signal:deadline.signal});
      if(response.status===200)blob=await response.blob();
    }catch(error){
      if(signal.aborted)throw error;
      if(attempt===0){await avatarPause(400,signal);continue;}
      await remember('retry');return;
    }
    finally{deadline.clear();}
    const result=response.headers.get('X-Avatar-State');
    if(response.status===200 && /^image\/(jpeg|png|webp)(;|$)/.test(response.headers.get('content-type')||'')){
      if(!blob.size || blob.size>128*1024){await remember('retry');return;}
      await remember(result==='pending'?'pending':result==='retry'?'retry':'ready',blob);
      if(result!=='pending')return;
    }else if(response.status===204){await remember(result==='forbidden'?'forbidden':result==='retry'?'retry':'none');return;}
    else if(response.status===401 || response.status===403){await remember('forbidden');return;}
    else if(response.status>=500 && attempt<2){await avatarPause(500*(attempt+1),signal);continue;}
    else if(response.status!==202 && response.status!==429){await remember('retry');return;}
    if(result==='retry' && attempt>=2){await remember('retry');return;}
    const delay=Math.min(10,Math.max(1,Number(response.headers.get('retry-after'))||3));
    await avatarPause(delay*1000,signal);
    }
  await remember('retry');
}
function pumpAvatars(){
  while(avatarActive<2 && avatarQueue.length){
    const job=avatarQueue.shift();
    if(job.controller.signal.aborted || !Array.from(job.targets).some(avatarVisible)){
      job.targets.forEach(el=>{if(el.isConnected && !avatarVisible(el))avatarObserver.observe(el);});
      if(avatarJobs.get(job.key)===job)avatarJobs.delete(job.key);continue;
    }
    avatarActive++;
    downloadAvatar(job).catch(()=>{}).finally(()=>{
      job.targets.forEach(el=>{if(el.isConnected && !el.classList.contains('has-photo') && !avatarVisible(el))avatarObserver.observe(el);});
      avatarActive--;if(avatarJobs.get(job.key)===job)avatarJobs.delete(job.key);
      while(avatarMemory.size>80){const key=avatarMemory.keys().next().value;releaseAvatarEntry(avatarMemory.get(key));avatarMemory.delete(key);}
      avatarReport();pumpAvatars();
    });
  }
}

const periodLabels={today:'Сегодня','7':'7 дней','30':'30 дней',all:'Всё время',month:'Прошлый месяц'};
function choiceSheet(kind){if(kind!=='period')return;closeSheets();const isPeriod=kind==='period';const select=$(isPeriod?'period-picker':'account');const container=$(isPeriod?'period-options':'account-options');container.replaceChildren();container.setAttribute('role','group');container.setAttribute('aria-label',isPeriod?'Период':'Аккаунт');Array.from(select.options).forEach(option=>{const b=button('',()=>{select.value=option.value;select.dispatchEvent(new Event('change'));});b.className='choice-option';b.setAttribute('aria-pressed',String(option.selected));const copy=node('span');copy.append(node('strong',option.textContent));if(isPeriod)copy.append(node('small',option.value==='all'?'Вся сохранённая история':option.value==='today'?'С начала дня, включая сейчас':option.value==='month'?'Предыдущий календарный месяц':`Последние ${option.value} календарных дней`));b.append(copy,icon(option.selected?'check':'caret-right'));container.append(b);});showSheet(isPeriod?'period-sheet':'account-sheet');document.querySelectorAll('.period-control').forEach(b=>b.setAttribute('aria-expanded','true'));}
// Keep the focused card field above the pinned export actions, without
// scrolling the page behind the dialog or rebuilding the form.
function keepCardFieldVisible(element){
  const sheet=$('cards-sheet'),scroll=sheet?.querySelector('.cards-scroll'),footer=sheet?.querySelector('.card-export');
  if(!sheet?.open || !element || !scroll?.contains(element) || !footer)return;
  requestAnimationFrame(()=>{
    if(!sheet.open || document.activeElement!==element)return;
    const scroller=scroll.getBoundingClientRect(),footerBox=footer.getBoundingClientRect(),field=element.getBoundingClientRect();
    const top=scroller.top+12,bottom=Math.min(footerBox.top,scroller.bottom)-12;
    if(field.bottom>bottom)scroll.scrollTop+=field.bottom-bottom;
    else if(field.top<top)scroll.scrollTop-=top-field.top;
  });
}
function setupMobile(){
  const viewport=window.visualViewport;
  function syncViewport(){
    const height=viewport?.height || innerHeight;
    document.documentElement.style.setProperty('--visual-height',height+'px');
    document.documentElement.style.setProperty('--keyboard-offset',Math.max(0,innerHeight-height-(viewport?.offsetTop || 0))+'px');
    const editing=/^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName);
    document.body.classList.toggle('keyboard-open',editing && innerHeight-height>120 && (viewport?.scale || 1)<1.1);
    if($('cards-sheet').open && document.activeElement?.closest?.('#cards-sheet'))keepCardFieldVisible(document.activeElement);
  }
  viewport?.addEventListener('resize',syncViewport);viewport?.addEventListener('scroll',syncViewport);
  window.addEventListener('resize',syncViewport);document.addEventListener('focusin',syncViewport);document.addEventListener('focusout',syncViewport);syncViewport();
  new ResizeObserver(entries=>{const height=entries[0].contentRect.height;if(height>0)document.documentElement.style.setProperty('--contact-header-height',height+'px');}).observe($('chat-context'));
  $('cards-sheet').addEventListener('focusin',event=>{if(event.target.matches('input,select,textarea'))keepCardFieldVisible(event.target);});
  for(const [screen,name,label] of [['chats','chats','Чаты'],['analytics','chart-bar','Аналитика'],['settings','gear','Настройки']]){
    document.querySelector(`#navigation [data-screen=${screen}]`).replaceChildren(Object.assign(node('span',undefined,'nav-indicator'),{}),node('span',label));document.querySelector(`#navigation [data-screen=${screen}] .nav-indicator`).append(icon(name));
  }
  for(const [screen,name] of Object.entries({chats:'chats',archive:'archive',analytics:'chart-bar',settings:'gear',info:'info'})){
    document.querySelector(`#desktop-navigation [data-screen=${screen}] [data-nav-icon]`).append(icon(name));
  }
  $('refresh').replaceChildren(icon('refresh'));
  $('page-actions').replaceChildren(icon('dots-three'));$('page-actions').onclick=()=>openPageActions();$('period-scope').onclick=()=>choiceSheet('period');
  $('period-picker').onchange=()=>{const anchor=captureViewAnchor(['.side-selector','.hub-segments','.scope-bar']);closeSheets();state.sideRollback=null;state.periodTouched=true;state.periodInitialized=true;state.period=$('period-picker').value;state.visible=50;state.wordPage=0;state.overview=null;load(anchor);};
  document.querySelectorAll('.sheet-close').forEach(b=>{b.replaceChildren(icon('x'));b.onclick=()=>b.closest('dialog').close();});
  document.querySelectorAll('dialog').forEach(d=>d.addEventListener('close',()=>{if(d.id==='period-sheet')document.querySelectorAll('.period-control').forEach(b=>b.setAttribute('aria-expanded','false'));const trigger=sheetTriggers.get(d);if(trigger && trigger.isConnected){sheetTriggers.delete(d);requestAnimationFrame(()=>{try{trigger.focus({preventScroll:true});}catch{}});}if(!document.querySelector('dialog[open]')){document.body.classList.remove('sheet-open');syncBackButton();}}));
  document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',dismissSheetFromBackdrop));
}
setupMobile();

$('avatar-refresh').disabled=!preferences.avatars;$('avatar-refresh-hint').hidden=preferences.avatars;
for(const key of ['theme','avatarShape','density','motion','avatars']){
  const control=$(`setting-${key}`);
  if(key==='avatars')control.checked=preferences[key];else control.value=preferences[key];
  control.onchange=()=>{
    preferences[key]=key==='avatars'?control.checked:control.value;
    savePreferences();applyPreferences();
    if(key==='avatars'){
      abortAvatarJobs();clearAvatarMemory();
      render();
    }
  };
}
document.querySelectorAll('input[name=palette]').forEach(control=>{
  control.checked=control.value===preferences.palette;
  control.onchange=()=>{if(control.checked){preferences.palette=control.value;savePreferences();applyPreferences();}};
});
$('appearance-reset').onclick=()=>{
  Object.assign(preferences,defaultPreferences);savePreferences();applyPreferences();
  for(const key of ['theme','avatarShape','density','motion'])$(`setting-${key}`).value=preferences[key];
  $('setting-avatars').checked=preferences.avatars;
  document.querySelectorAll('input[name=palette]').forEach(control=>control.checked=control.value===preferences.palette);
  observeAvatars();
  $('settings-status').textContent='Настройки интерфейса восстановлены.';
};
$('avatar-refresh').onclick=async()=>{
  if(Date.now()<avatarRefreshAt){$('settings-status').textContent='Фото уже обновлялись. Повтори через минуту.';return;}
  avatarRefreshMessage='';
  const control=$('avatar-refresh');control.disabled=true;$('settings-status').textContent='Обновляем серверный кеш…';
  const deadline=requestDeadline(null,12000);
  try{
    const response=await fetch('/api/avatars/refresh?'+new URLSearchParams({account:$('account').value}),{method:'POST',credentials:'same-origin',headers:authHeaders('POST'),cache:'no-store',signal:deadline.signal});
    const data=await parseJsonResponse(response,'Не удалось обновить фото.');
    if(!response.ok){if(response.status===429)avatarRefreshAt=Date.now()+1000*(Number(response.headers.get('Retry-After'))||60);throw Error(data.error);}
    avatarRefreshAt=Date.now()+60000;avatarRefreshMessage=data.message;
    abortAvatarJobs();
    avatarMemory.forEach(item=>{item.until=0;});render();avatarReport();
  }catch(error){$('settings-status').textContent=deadline.expired()?'Обновление не подтверждено: ответ задерживается. Попробуй позже.':error.message || 'Не удалось обновить фото.';}
  finally{deadline.clear();control.disabled=!preferences.avatars;}
};

route();

let backgroundAt=0;document.addEventListener('visibilitychange',()=>{if(document.hidden){backgroundAt=Date.now();return;}if(Date.now()-backgroundAt>20000 && state.screen!=='archive'){state.overviewAt=0;load();}});
for(const [id,command] of [['bot-notifications','notifications'],['bot-connection','connect'],['bot-data','data'],['bot-help','help']]){const el=$(id);if(el)el.onclick=()=>{closeSheets();botAction(command);};}
