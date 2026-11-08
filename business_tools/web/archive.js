/* Archive: a simple chat list plus a reader for deleted messages and edits. */
function openArchive(chat=null,mode=null){
  closeSheets();
  const hash=chat?`archive/${chat.account_id===0?'all':chat.account_id}/${chat.chat_id}${mode?'/'+mode:''}`:'archive';
  if(location.hash.slice(1)===hash)route();else location.hash=hash;
}
async function renderArchive(){
  const seq=state.sequence,scope=state.archiveChat;
  const current=()=>seq===state.sequence && state.screen==='archive';
  heading('Архив переписки',scope?'Сообщения чата':'Удалённые сообщения и правки');
  $('settings-page').hidden=true;$('content').hidden=false;$('content').replaceChildren();
  const top=node('div',undefined,'archive-toolbar');
  top.append(actionItem('arrow-left',scope?'К архиву':'К чатам',()=>scope?openArchive():navigate('chats')));
  const account=scope?String(scope.account_id):($('account').value||'all');
  top.append(node('span',account==='all'?'Все твои аккаунты':'Аккаунт '+account,'note'));
  const filterKey=scope?account+':'+scope.chat_id:account;
  state.archiveFilters ||= {};
  const filters=state.archiveFilters[filterKey] ||= {q:'',mode:'all'};
  const linkedMode=location.hash.split('/')[3];
  if(['deleted','edited'].includes(linkedMode))filters.mode=linkedMode;
  if(scope){
    const search=document.createElement('input');search.type='search';search.maxLength=200;
    search.placeholder='Поиск в архиве';search.setAttribute('aria-label','Поиск в архиве');search.value=filters.q;
    let timer;
    search.oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>{filters.q=search.value.trim();restart();},250);};
    top.append(search);
    for(const [mode,label] of [['all','Все'],['deleted','Удалённые'],['edited','Изменённые']]){
      const control=button(label,()=>{filters.mode=mode;history.replaceState(null,'',`#archive/${account}/${scope.chat_id}`);restart();},'archive-filter');
      control.dataset.mode=mode;control.setAttribute('aria-pressed',String(filters.mode===mode));top.append(control);
    }
  }
  state.archiveActions=()=>actionSheet('Архив переписки',[
    actionItem('download','Выгрузить JSONL',()=>{closeSheets();exportArchive();})
  ]);
  const feedback=node('p','','note archive-feedback');feedback.setAttribute('role','status');
  const list=node('div',undefined,'archive-list'+(scope?'': ' archive-chats'));
  const more=button('Показать ещё',()=>fetchPage(false),'archive-more');more.hidden=true;
  $('content').append(top,feedback,list,more);
  let cursor=null,revision=0,busy=false;
  function restart(){
    revision++;busy=false;cursor=null;list.replaceChildren();
    for(const b of top.querySelectorAll('[data-mode]'))b.setAttribute('aria-pressed',String(b.dataset.mode===filters.mode));
    fetchPage(true);
  }
  function stamp(value){return value?new Date(value*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'Дата неизвестна';}
  function body(record){
    const box=node('div',undefined,'archive-body');
    if(!record){box.append(node('p','Текст не был получен ботом.'));return box;}
    const text=record.text || record.caption;
    if(text)box.append(archiveEntityBody(text,record.entities));
    if(record.type && record.type!=='text'){
      const names={photo:'Фото',video:'Видео',voice:'Голосовое',video_note:'Кружочек',document:'Документ',sticker:'Стикер',animation:'Анимация',audio:'Аудио'};
      box.append(node('p',names[record.type] || 'Вложение','archive-attachment'));
    }
    if(record.details)box.append(node('p',record.details,'note'));
    return box;
  }
  function chatRow(chat){
    const b=button('',()=>openArchive({account_id:chat.account_id,chat_id:chat.chat_id}),'chat-row archive-chat-row');
    const initial=String(chat.name || '?').trim().charAt(0).toUpperCase() || '?';
    const avatar=node('span',initial,'avatar tone-1');
    const copy=node('span',undefined,'chat-copy');
    copy.append(node('span',chat.name || ('Чат '+chat.chat_id),'chat-name'));
    const parts=[];
    if(chat.deleted)parts.push(`${fmt(chat.deleted)} ${plural(chat.deleted,'удаление','удаления','удалений')}`);
    if(chat.edited)parts.push(`${fmt(chat.edited)} ${plural(chat.edited,'правка','правки','правок')}`);
    copy.append(node('span',parts.join(' · ') || 'Архив пуст','chat-meta'));
    const amount=node('span',undefined,'chat-value');
    amount.append(node('strong',fmt(chat.revisions)),node('small',plural(chat.revisions,'событие','события','событий')));
    b.setAttribute('aria-label',`${chat.name || ('Чат '+chat.chat_id)}: ${fmt(chat.revisions)} событий архива`);
    b.append(avatar,copy,amount);
    return b;
  }
  function messageCard(item){
    const card=node('article',undefined,'archive-message');
    card.classList.toggle('archive-own',item.record?.sender_id===item.account_id);
    const meta=node('div',undefined,'archive-meta');
    const author=item.record?.sender_id===item.account_id?'Ты':item.record?.name || 'Собеседник';
    meta.append(node('strong',author),node('span',stamp(item.record?.sent_at || item.observed_at)));
    card.append(meta);
    const labels=node('div',undefined,'archive-labels');
    if(item.deleted_at)labels.append(node('span','Удалено · '+stamp(item.deleted_at),'archive-label'));
    if(item.kind==='edit')labels.append(node('span','Правка · '+stamp(item.observed_at),'archive-label'));
    if(labels.children.length)card.append(labels);
    card.append(body(item.record));
    if(item.revisions>1){
      const details=node('details',undefined,'archive-history'),summary=node('summary','История сообщения · '+item.revisions);
      const versions=node('div');details.append(summary,versions);let loadingHistory=false,loaded=false,next=null;
      const historyMore=button('Ещё правки',fetchHistory);historyMore.hidden=true;versions.append(historyMore);
      async function fetchHistory(){
        if(loadingHistory)return;loadingHistory=true;historyMore.disabled=true;
        try{
          const query=new URLSearchParams();if(next)query.set('cursor',next);
          const data=await api(`/api/archive/${item.id}/history`,query,state.controller.signal);
          if(!current())return;
          for(const version of data.items){const box=node('section',undefined,'archive-version');box.append(node('h3',({message:'Получено',edit:'Изменено',delete:'Удалено'}[version.kind] || 'Правка')+' · '+stamp(version.observed_at)),body(version.record));versions.insertBefore(box,historyMore);}
          next=data.cursor;historyMore.hidden=!data.has_more;
        }catch(error){if(error.name!=='AbortError'){historyMore.hidden=false;historyMore.textContent='Повторить загрузку';}}
        finally{loadingHistory=false;historyMore.disabled=false;}
      }
      details.ontoggle=()=>{if(details.open && !loaded){loaded=true;fetchHistory();}};card.append(details);
    }
    return card;
  }
  async function fetchPage(reset){
    if(busy || !current())return;busy=true;const turn=revision;
    feedback.textContent=reset?'Загружаем…':'Показываем ещё…';more.disabled=true;
    try{
      const query=new URLSearchParams({account,q:filters.q,mode:filters.mode});
      if(scope)query.set('chat',scope.chat_id);
      if(cursor)query.set('cursor',cursor);
      const data=await api('/api/archive',query,state.controller.signal);
      if(!current() || turn!==revision)return;
      cursor=data.cursor;
      if(!scope){
        for(const chat of data.chats || [])list.append(chatRow(chat));
        more.hidden=!data.has_more;
        feedback.textContent=list.children.length?'':'Пока нет удалённых сообщений или правок.';
      }else{
        for(const item of data.items || [])list.append(messageCard(item));
        more.hidden=!data.has_more;
        feedback.textContent=list.children.length?'':'В этом чате пока нет архива.';
      }
    }catch(error){if(current() && turn===revision && error.name!=='AbortError'){feedback.textContent=error.message;more.hidden=false;}}
    finally{if(turn===revision){busy=false;more.disabled=false;}}
  }
  async function exportArchive(){
    feedback.textContent='Готовим выгрузку…';
    try{
      const lines=[];let bytes=0,next=null;
      // All events use one owner-scoped cursor, independent of chat-list pages.
      do{
        const query=new URLSearchParams({account,events:'1',q:filters.q,mode:filters.mode});
        if(scope)query.set('chat',scope.chat_id);
        if(next)query.set('cursor',next);
        const data=await api('/api/archive',query,state.controller.signal);
        if(!current())return;
        for(const item of data.items || []){
          const line=JSON.stringify(item)+'\n';bytes+=new Blob([line]).size;
          if(bytes>32*1024*1024)throw Error('Выгрузка больше 32 МБ. Выбери один чат.');
          lines.push(line);
        }
        next=data.cursor;
      }while(next);
      if(!lines.length)throw Error('В архиве пока нет сообщений для выгрузки.');
      const blob=new Blob(lines,{type:'application/x-ndjson;charset=utf-8'}),url=URL.createObjectURL(blob),link=node('a');
      link.href=url;link.download='nyan-archive'+(scope?'-'+scope.chat_id:'')+'.jsonl';document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
      feedback.textContent='Выгрузка готова: '+fmt(lines.length)+' '+plural(lines.length,'событие','события','событий')+'.';
    }catch(error){if(current() && error.name!=='AbortError')feedback.textContent=error.message;}
  }
  await fetchPage(true);
}

function archiveEntityBody(text,entities=[]){
  const root=node('p'),tags={bold:'strong',italic:'em',underline:'u',strikethrough:'s',code:'code',pre:'pre',blockquote:'blockquote',spoiler:'span',custom_emoji:'tg-emoji',text_link:'a'};
  const spans=entities.filter(e=>tags[e.type] && Number.isInteger(e.offset) && Number.isInteger(e.length) && e.offset>=0 && e.length>0 && e.offset+e.length<=text.length)
    .sort((a,b)=>a.offset-b.offset || b.length-a.length);
  const stack=[];
  for(const e of spans){while(stack.length && e.offset>=stack.at(-1))stack.pop();if(stack.length && e.offset+e.length>stack.at(-1)){root.textContent=text;return root;}stack.push(e.offset+e.length);}
  function append(parent,start,end,items){
    let pos=start;
    for(let i=0;i<items.length;){
      const e=items[i],last=e.offset+e.length;let j=i+1;while(j<items.length && items[j].offset<last)j++;
      parent.append(document.createTextNode(text.slice(pos,e.offset)));
      let el=document.createElement(tags[e.type]);
      if(e.type==='text_link'){
        try{const url=new URL(e.url);if(!['https:','http:','tg:','mailto:'].includes(url.protocol))throw Error();el.href=url.href;el.rel='noopener noreferrer';el.target='_blank';}
        catch{el=document.createElement('span');}
      }
      if(e.type==='custom_emoji' && /^\d+$/.test(e.custom_emoji_id || '')){
        el.setAttribute('emoji-id',e.custom_emoji_id);
        archiveEmojiImage(el,e.custom_emoji_id,text.slice(e.offset,last));
      }
      if(e.type==='spoiler'){
        el.className='archive-spoiler';el.tabIndex=0;el.setAttribute('role','button');el.setAttribute('aria-label','Показать скрытый текст');el.setAttribute('aria-expanded','false');
        const reveal=()=>{el.classList.toggle('revealed');el.setAttribute('aria-expanded',String(el.classList.contains('revealed')));for(const emoji of el.querySelectorAll('.archive-emoji-host')){archiveEmojiMotionObserver.unobserve(emoji);archiveEmojiMotionObserver.observe(emoji);}};
        el.onclick=event=>{if(el.classList.contains('revealed') && event.target.closest('a'))return;event.preventDefault();reveal();};el.onkeydown=event=>{if(event.target===el && (event.key==='Enter' || event.key===' ')){event.preventDefault();reveal();}};
      }
      append(el,e.offset,last,items.slice(i+1,j));parent.append(el);pos=last;i=j;
    }
    parent.append(document.createTextNode(text.slice(pos,end)));
  }
  append(root,0,text.length,spans);return root;
}

const archiveEmojiJobs=[],archiveEmojiSources=new WeakMap(),archiveEmojiMotion=new WeakMap();
let archiveEmojiActive=0,archiveLottiePromise=null;
const archiveEmojiVisible=new IntersectionObserver(entries=>{
  for(const entry of entries){
    if(!entry.isIntersecting)continue;
    archiveEmojiVisible.unobserve(entry.target);
    const job=archiveEmojiSources.get(entry.target);if(job){archiveEmojiJobs.push(job);pumpArchiveEmoji();}
  }
},{rootMargin:'200px'});
const archiveEmojiMotionObserver=new IntersectionObserver(entries=>{
  for(const entry of entries){
    const motion=archiveEmojiMotion.get(entry.target);if(!motion)continue;
    if(!entry.target.isConnected){motion.dispose();continue;}
    const allowed=!matchMedia('(prefers-reduced-motion: reduce)').matches && preferences.motion!=='off' && getComputedStyle(entry.target).visibility!=='hidden';
    if(entry.isIntersecting && allowed)motion.play();else motion.pause();
  }
});
function archiveEmojiImage(el,id,alt){
  el.classList.add('archive-emoji-host');el.setAttribute('role','img');el.setAttribute('aria-label',alt);
  archiveEmojiSources.set(el,{el,id,alt,signal:state.controller?.signal});archiveEmojiVisible.observe(el);
}
function pumpArchiveEmoji(){
  while(archiveEmojiActive<4 && archiveEmojiJobs.length){
    const job=archiveEmojiJobs.shift();if(!job.el.isConnected || job.signal?.aborted)continue;
    archiveEmojiActive++;loadArchiveEmoji(job).finally(()=>{archiveEmojiActive--;pumpArchiveEmoji();});
  }
}
function archiveLottie(){
  if(window.lottie)return Promise.resolve(window.lottie);
  if(!archiveLottiePromise)archiveLottiePromise=new Promise((resolve,reject)=>{
    const script=document.createElement('script');script.src='/lottie_light.min.js?v=20261107-storage2';
    script.onload=()=>window.lottie?resolve(window.lottie):reject(Error('animation unavailable'));
    script.onerror=()=>{script.remove();archiveLottiePromise=null;reject(Error('animation unavailable'));};document.head.append(script);
  });
  return archiveLottiePromise;
}
function trackArchiveEmoji(job,play,pause,destroy){
  const {el,signal}=job;
  const dispose=()=>{archiveEmojiMotionObserver.unobserve(el);archiveEmojiMotion.delete(el);signal?.removeEventListener('abort',dispose);destroy();};
  archiveEmojiMotion.set(el,{play,pause,dispose});signal?.addEventListener('abort',dispose,{once:true});archiveEmojiMotionObserver.observe(el);
}
function tintArchiveEmoji(data,el){
  const rgb=(getComputedStyle(el.closest('.archive-body') || el).color.match(/[\d.]+/g) || []).slice(0,3).map(n=>Number(n)/255);
  if(rgb.length!==3)return data;
  const copy=JSON.parse(JSON.stringify(data));
  function paint(value){
    if(!value || typeof value!=='object')return;
    if(['fl','st'].includes(value.ty) && value.c){
      const color=k=>{if(!Array.isArray(k))return;if(typeof k[0]==='number'){k.splice(0,3,...rgb);}else for(const frame of k){if(frame.s)color(frame.s);if(frame.e)color(frame.e);}};
      color(value.c.k);
    }
    for(const child of Object.values(value))if(typeof child==='object')paint(child);
  }
  paint(copy);return copy;
}
async function loadArchiveEmoji(job,poster=false){
  const {el,id,alt,signal}=job,deadline=requestDeadline(signal,10000);
  try{
    const response=await fetch('/api/archive/emoji/'+id+(poster?'?poster=1':''),{headers:{Authorization:`tma ${tg?.initData || ''}`},signal:deadline.signal,cache:'no-store'});
    if(!response.ok)return;
    const blob=await response.blob();if(blob.size>1048576 || !el.isConnected || signal?.aborted)return;
    if(blob.type.startsWith('image/')){
      const image=document.createElement('img'),url=URL.createObjectURL(blob);image.alt=alt;image.className='archive-emoji';image.src=url;
      image.onload=()=>URL.revokeObjectURL(url);image.onerror=()=>{URL.revokeObjectURL(url);el.textContent=alt;};el.replaceChildren(image);
    }else if(blob.type==='application/json' && !poster){
      const data=JSON.parse(await blob.text());if(!Array.isArray(data.layers))return;
      const lottie=await archiveLottie();if(!el.isConnected || signal?.aborted)return;
      el.replaceChildren();
      const player=lottie.loadAnimation({container:el,renderer:'svg',loop:true,autoplay:false,
        animationData:response.headers.get('X-Emoji-Repaint')==='1'?tintArchiveEmoji(data,el):data,
        rendererSettings:{preserveAspectRatio:'xMidYMid meet'}});
      player.addEventListener('DOMLoaded',()=>{el.querySelector('svg')?.setAttribute('aria-hidden','true');});
      player.addEventListener('data_failed',()=>{archiveEmojiMotion.get(el)?.dispose();el.textContent=alt;});
      trackArchiveEmoji(job,()=>player.play(),()=>player.pause(),()=>player.destroy());
    }else if(blob.type==='video/webm' && !poster){
      const video=document.createElement('video');if(!video.canPlayType('video/webm'))return await loadArchiveEmoji(job,true);
      const url=URL.createObjectURL(blob);video.className='archive-emoji';video.muted=true;video.loop=true;video.playsInline=true;video.preload='auto';video.src=url;video.setAttribute('aria-hidden','true');
      video.onerror=()=>{video.pause();URL.revokeObjectURL(url);el.textContent=alt;if(el.isConnected && !signal?.aborted)loadArchiveEmoji(job,true);};
      el.replaceChildren(video);trackArchiveEmoji(job,()=>video.play().catch(()=>{}),()=>video.pause(),()=>{video.pause();video.removeAttribute('src');video.load();URL.revokeObjectURL(url);});
    }
  }catch{if(el.isConnected){archiveEmojiMotion.get(el)?.dispose();el.textContent=alt;}}finally{deadline.clear();}
}
