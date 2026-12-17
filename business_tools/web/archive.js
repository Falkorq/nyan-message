/* Archive: owner-scoped logical conversation feed over saved messages and revisions. */
function openArchive(chat=null,mode=null){
  closeSheets();
  const hash=chat?`archive/${chat.account_id===0?'all':chat.account_id}/${chat.chat_id}${mode?'/'+mode:''}`:'archive';
  if(location.hash.slice(1)===hash)route();else location.hash=hash;
}
const archiveDateFormats={
  day:new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'long'}),
  dayYear:new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'long',year:'numeric'}),
  short:new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short'}),
  clock:new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}),
  key:new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}),
  year:new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',year:'numeric'})
};
const archiveMediaLabels={photo:'Фото',video:'Видео',voice:'Голосовое',video_note:'Кружочек',document:'Документ',sticker:'Стикер',animation:'Анимация',audio:'Аудио',paid_media:'Платное медиа',checklist:'Чек-лист',contact:'Контакт',location:'Геопозиция',venue:'Место',poll:'Опрос',dice:'Кубик'};
function archiveDateValue(value){
  const seconds=Number(value);
  return Number.isFinite(seconds) && seconds>0 ? new Date(seconds*1000) : null;
}
function archiveDatePart(value,kind,format=archiveDateFormats.key){
  const date=archiveDateValue(value);
  if(!date)return '';
  const part=format.formatToParts(date).find(item=>item.type===kind);
  return part?.value || '';
}
function archiveDayKey(value){
  const date=archiveDateValue(value);
  if(!date)return '';
  const parts=archiveDateFormats.key.formatToParts(date);
  const get=type=>parts.find(item=>item.type===type)?.value || '';
  return get('year') && get('month') && get('day') ? `${get('year')}-${get('month')}-${get('day')}` : '';
}
function archiveYear(value){return archiveDatePart(value,'year',archiveDateFormats.year);}
function archiveClock(value){const date=archiveDateValue(value);return date?archiveDateFormats.clock.format(date):'';}
function archiveShortDate(value){const date=archiveDateValue(value);return date?archiveDateFormats.short.format(date):'';}
function archiveStamp(value){
  const day=archiveShortDate(value),clock=archiveClock(value);
  return day && clock ? `${day}, ${clock}` : day || clock || 'Дата неизвестна';
}
function archiveFullStamp(value){
  const day=archiveShortDate(value),clock=archiveClock(value);
  return day && clock ? `${day}, ${clock}` : day || clock || 'Дата неизвестна';
}
function archiveDayLabel(value,key){
  const today=archiveDayKey(Date.now()/1000),yesterday=archiveDayKey(Date.now()/1000-86400);
  if(key && key===today)return 'Сегодня';
  if(key && key===yesterday)return 'Вчера';
  const date=archiveDateValue(value);
  if(!date)return 'Дата неизвестна';
  const sameYear=archiveYear(value)===archiveYear(Date.now()/1000);
  return (sameYear?archiveDateFormats.day:archiveDateFormats.dayYear).format(date).replace(/\s*г\.$/,'');
}
function archiveMessageTime(item){
  const value=Number(item.sent_at ?? item.record?.sent_at ?? item.observed_at);
  return Number.isFinite(value) && value>0 ? value : 0;
}
function archiveItemKey(item){return `${item.account_id}:${item.chat_id}:${item.message_id}`;}
function archiveRecordName(record,fallback='Собеседник'){
  const value=String(record?.name || '').trim();
  return value && !/^\d+$/.test(value) && !/^(Пользователь|User)$/i.test(value) ? value : fallback;
}
function archiveDisplayName(value,fallback='Чат без названия'){
  const text=String(value || '').trim();
  return text && !/^\d+$/.test(text) ? text : fallback;
}
function archiveChatName(chat){
  const name=archiveDisplayName(chat.name || chat.display_name,'');
  if(name)return name;
  const username=String(chat.username || '').trim();
  return username ? '@'+username.replace(/^@/,'') : 'Чат без названия';
}
function archiveAccountName(id){
  if(id==='all')return 'Все твои аккаунты';
  const account=(state.overview?.accounts || []).find(row=>String(row.id)===String(id));
  const name=String(account?.name || '').trim();
  return name && !/^\d+$/.test(name) ? name : '';
}
function archiveIsOwn(item){
  const sender=Number(item.record?.sender_id);
  if(Number.isFinite(sender) && item.record?.sender_id!==null && item.record?.sender_id!==undefined)return sender===Number(item.account_id);
  return Number(item.record?.chat_id)===Number(item.account_id);
}
function archiveUnavailableCopy(state){
  return state==='unreadable' ? 'Не удалось прочитать сохранённый текст.' : state==='not_saved' ? 'Текст не сохранился.' : 'Текст недоступен.';
}
function archiveMediaLabel(type){return archiveMediaLabels[type] || (type && type!=='text' ? 'Вложение' : '');}
function archiveEntityText(record,bodyState){
  const box=node('div',undefined,'archive-body');
  if(!record){
    box.append(node('p',archiveUnavailableCopy(bodyState),'archive-unavailable'));
    return box;
  }
  const text=typeof record.text==='string' && record.text ? record.text : typeof record.caption==='string' ? record.caption : '';
  if(text)box.append(archiveEntityBody(text,record.entities));
  const media=archiveMediaLabel(record.type);
  if(media)box.append(node('span',media,'archive-attachment'));
  if(record.details)box.append(node('p',String(record.details),'archive-detail'));
  if(!text && !media && !record.details)box.append(node('p','Текст пуст.','archive-unavailable'));
  return box;
}
function archiveEventLabel(kind){return ({message:'Получено',edit:'Изменено',delete:'Удалено'})[kind] || 'Версия';}
function archiveDateSeparator(value,key){
  const row=node('div',archiveDayLabel(value,key),'archive-date');
  row.setAttribute('role','separator');
  row.setAttribute('aria-label',archiveDayLabel(value,key));
  return row;
}
function archiveMatch(match){
  const box=node('div',undefined,'archive-match');
  box.append(node('span',`Совпадение в истории · ${archiveEventLabel(match.kind)} · ${archiveStamp(match.observed_at)}`,'archive-match-label'));
  box.append(node('p',match.text || 'Текст без подписи','archive-match-text'));
  return box;
}
function archiveVersion(version){
  const box=node('section',undefined,'archive-version');
  box.append(node('h3',`${archiveEventLabel(version.kind)} · ${archiveStamp(version.observed_at)}`));
  box.append(archiveEntityText(version.record,version.record ? 'ready' : 'not_saved'));
  return box;
}
function archiveHistory(item,current,revision){
  const details=node('details',undefined,'archive-history');
  const summary=node('summary',`История · ${fmt(item.versions)} ${plural(item.versions,'версия','версии','версий')}`);
  const versions=node('div',undefined,'archive-versions');
  const historyMore=button('Показать ещё версии',fetchHistory,'archive-history-more');
  historyMore.hidden=true;versions.append(historyMore);
  let loading=false,loaded=false,next=null;
  async function fetchHistory(){
    if(loading)return;
    loading=true;historyMore.disabled=true;
    try{
      const query=new URLSearchParams();
      if(next)query.set('cursor',next);
      const data=await api(`/api/archive/${item.history_entry}/history`,query,state.controller.signal);
      if(!current() || revision!==state.archiveRevision || !details.isConnected)return;
      for(const version of data.items || []){
        if(!version || typeof version!=='object')continue;
        versions.insertBefore(archiveVersion(version),historyMore);
      }
      next=data.cursor || null;
      historyMore.hidden=!data.has_more;
      if(data.has_more)historyMore.textContent='Показать ещё версии';
      if(!data.has_more && !versions.querySelector('.archive-version'))versions.insertBefore(node('p','Сохранённых версий нет.','note'),historyMore);
    }catch(error){
      if(current() && revision===state.archiveRevision && error.name!=='AbortError'){
        historyMore.hidden=false;historyMore.textContent='Повторить загрузку';
      }
    }finally{
      loading=false;historyMore.disabled=false;
    }
  }
  details.ontoggle=()=>{if(details.open && !loaded){loaded=true;fetchHistory();}};
  details.append(summary,versions);
  return details;
}
function archiveStateLabels(item){
  const labels=node('div',undefined,'archive-labels');
  if(item.deleted_at)labels.append(node('span',`Удалено · ${archiveStamp(item.deleted_at)}`,'archive-label archive-label-deleted'));
  else if(item.edits>0 || item.kind==='edit')labels.append(node('span',`Изменено · ${archiveStamp(item.last_event_at || item.observed_at)}`,'archive-label archive-label-edited'));
  if(!item.body_is_current && item.state!=='deleted')labels.append(node('span','Сохранённая версия','archive-label'));
  return labels;
}
function archiveMessageRow(item,current,revision){
  const own=archiveIsOwn(item);
  const row=node('article',undefined,'archive-message '+(own?'archive-own':'archive-peer'));
  row.dataset.messageKey=archiveItemKey(item);
  if(!own){
    const name=archiveRecordName(item.record);
    const initial=Array.from(name)[0]?.toUpperCase() || '?';
    const avatar=node('span',initial,'archive-author-avatar');
    avatar.setAttribute('aria-hidden','true');
    row.append(avatar);
  }
  const bubble=node('div',undefined,'archive-bubble');
  const meta=node('div',undefined,'archive-meta');
  meta.append(node('span',own?'Ты':archiveRecordName(item.record),'archive-author'));
  const value=archiveMessageTime(item),time=node('time',archiveClock(value) || '—','archive-time');
  if(value){
    try{time.dateTime=new Date(value*1000).toISOString();}catch{}
    time.title=archiveFullStamp(value);
  }
  meta.append(time);
  bubble.append(meta,archiveEntityText(item.record,item.body_state));
  if(item.match?.in_history)bubble.append(archiveMatch(item.match));
  const labels=archiveStateLabels(item);
  if(labels.childElementCount)bubble.append(labels);
  if(item.history_available && item.history_entry)bubble.append(archiveHistory(item,current,revision));
  row.append(bubble);
  return row;
}
function archiveChatRow(chat,index,account,mode='all'){
  const name=archiveChatName(chat);
  const row=button('',()=>openArchive({account_id:chat.account_id,chat_id:chat.chat_id},mode!=='all'?mode:null),'chat-row archive-chat-row');
  const avatar=avatarElement({...chat,display_name:name,avatar_account_id:chat.account_id,account_ids:[chat.account_id]},index);
  const copy=node('span',undefined,'chat-copy');
  copy.append(node('span',name,'chat-name'));
  const parts=[];
  if(chat.last_at)parts.push(`Последнее · ${archiveStamp(chat.last_at)}`);
  if(account==='all'){
    const accountName=archiveAccountName(chat.account_id);
    if(accountName)parts.push(accountName);
  }
  copy.append(node('span',parts.join(' · ') || 'Сохранённые сообщения','chat-meta'));
  const amount=node('span',undefined,'chat-value');
  amount.append(node('strong',fmt(chat.messages)),node('small',plural(chat.messages,'сообщение','сообщения','сообщений')));
  row.append(avatar,copy,amount);
  const labelAccount=account==='all'?archiveAccountName(chat.account_id):'';
  row.setAttribute('aria-label',`${name}${labelAccount?', '+labelAccount:''}: ${fmt(chat.messages)} ${plural(chat.messages,'сообщение','сообщения','сообщений')}`);
  return row;
}
async function renderArchive(){
  const seq=state.sequence,scope=state.archiveChat;
  const current=()=>seq===state.sequence && state.screen==='archive';
  heading('Архив переписки',scope?'Переписка':'Сохранённые сообщения');
  $('settings-page').hidden=true;$('content').hidden=false;$('content').replaceChildren();
  const account=scope?String(scope.account_id):($('account').value || 'all');
  const top=node('div',undefined,'archive-toolbar');
  const topRow=node('div',undefined,'archive-toolbar-row');
  const backLabel=scope?'К архиву':'К чатам';
  const back=button('',()=>scope?openArchive():navigate('chats'),'archive-back');
  back.setAttribute('aria-label',backLabel);
  back.append(icon('arrow-left'),node('span',backLabel));
  topRow.append(back);
  const accountName=archiveAccountName(account);
  if(accountName)topRow.append(node('span',accountName,'archive-scope'));
  top.append(topRow);
  const filterKey=scope?account+':'+scope.chat_id:account;
  state.archiveFilters ||= {};
  const filters=state.archiveFilters[filterKey] ||= {q:'',mode:'all'};
  const linkedMode=location.hash.split('/')[3];
  if(scope){
    filters.mode=['all','deleted','edited'].includes(linkedMode)?linkedMode:'all';
  }else if(state.archiveMode && ['all','deleted','edited'].includes(state.archiveMode)){
    filters.mode=state.archiveMode;
    state.archiveMode=null;
  }
  let search=null,clearSearch=null,searchTimer=0,pageController=null;
  const filterButtons=[];
  {
    const searchBox=node('div',undefined,'archive-search');
    searchBox.append(icon('magnifying-glass'));
    search=document.createElement('input');search.type='search';search.maxLength=200;
    search.placeholder=scope?'Поиск по архиву':'Найти чат в архиве';
    search.setAttribute('aria-label',scope?'Поиск в архиве':'Поиск чатов в архиве');
    search.value=filters.q;
    clearSearch=iconButton('x','Очистить поиск',()=>{
      search.value='';filters.q='';clearSearch.hidden=true;restart();search.focus();
    },'archive-search-clear');
    clearSearch.hidden=!filters.q;
    search.oninput=()=>{
      clearSearch.hidden=!search.value;
      state.archiveRevision++;revision++;more.disabled=true;
      clearTimeout(searchTimer);
      searchTimer=setTimeout(()=>{filters.q=search.value.trim();restart();},250);
    };
    searchBox.append(search,clearSearch);
    const filter=node('div',undefined,'archive-filters');
    filter.setAttribute('role','group');filter.setAttribute('aria-label','Фильтр архива');
    for(const [mode,label] of [['all','Все'],['deleted','Удалённые'],['edited','Изменённые']]){
      const control=button(label,()=>{
        filters.q=search.value.trim();filters.mode=mode;
        if(scope){
          const base=`#archive/${account}/${scope.chat_id}`;
          history.replaceState(null,'',mode==='all'?base:`${base}/${mode}`);
        }
        restart();
      },'archive-filter');
      control.dataset.mode=mode;control.setAttribute('aria-pressed',String(filters.mode===mode));
      filterButtons.push(control);filter.append(control);
    }
    top.append(searchBox,filter);
  }
  state.archiveActions=()=>actionSheet('Архив переписки',[
    actionItem('download','Выгрузить JSONL · правки и удаления',()=>{closeSheets();exportArchive();})
  ]);
  const feedback=node('p','','note archive-feedback');feedback.setAttribute('role','status');feedback.setAttribute('aria-live','polite');
  const list=node('div',undefined,'archive-list'+(scope?'':' archive-chats'));
  const more=button('Показать ещё',()=>fetchPage(false),'archive-more');more.hidden=true;
  $('content').append(top,feedback,list,more);
  let cursor=null,hasMore=false,busy=false,revision=0,lastDateKey=null;
  const loadedKeys=new Set(),loadedChats=new Set(),loadedRows=new Map();
  state.archiveRevision=revision;
  function updatePressed(){
    state.archiveRevision=revision;
    for(const control of filterButtons)control.setAttribute('aria-pressed',String(control.dataset.mode===filters.mode));
  }
  function restart(){
    pageController?.abort();pageController=null;
    revision++;state.archiveRevision=revision;
    busy=false;cursor=null;hasMore=false;more.hidden=true;
    clearTimeout(searchTimer);updatePressed();
    fetchPage(true);
  }
  function emptyCopy(){
    if(!scope){
      if(filters.q)return 'Подходящих чатов в архиве не найдено.';
      if(filters.mode==='deleted')return 'Пока нет чатов с удалёнными сообщениями.';
      if(filters.mode==='edited')return 'Пока нет чатов с изменёнными сообщениями.';
      return 'Пока нет сохранённых сообщений.';
    }
    if(filters.q)return 'Совпадений нет. Измени запрос или выбери другой фильтр.';
    if(filters.mode==='deleted')return 'В этом чате пока нет архива удалённых сообщений.';
    if(filters.mode==='edited')return 'В этом чате пока нет архива изменённых сообщений.';
    return 'В этом чате пока нет архива сообщений.';
  }
  function updateHeading(items){
    const record=items.find(item=>item.record?.chat_name)?.record;
    if(!record)return;
    const name=archiveDisplayName(record.chat_name,'');
    if(name)heading(name,'Архив переписки');
  }
  function appendItems(items){
    const anchor=Array.from(list.querySelectorAll('.archive-message')).find(el=>el.getBoundingClientRect().bottom>0);
    const anchorTop=anchor?.getBoundingClientRect().top;
    for(const item of items){
      if(!item || typeof item!=='object')continue;
      const key=archiveItemKey(item);
      if(loadedKeys.has(key))continue;
      loadedKeys.add(key);
      loadedRows.set(key,{item,row:archiveMessageRow(item,current,revision)});
    }
    // Presentation follows message time, not the later edit/delete event time.
    // Keep existing bubbles so expanding history survives pagination.
    const fragment=document.createDocumentFragment();lastDateKey=null;
    const sorted=Array.from(loadedRows.values()).sort((a,b)=>archiveMessageTime(b.item)-archiveMessageTime(a.item) || b.item.account_id-a.item.account_id || b.item.message_id-a.item.message_id);
    for(const {item,row} of sorted){
      const value=archiveMessageTime(item),day=archiveDayKey(value);
      if(day && day!==lastDateKey){fragment.append(archiveDateSeparator(value,day));lastDateKey=day;}
      fragment.append(row);
    }
    list.replaceChildren(fragment);
    if(anchor?.isConnected && Number.isFinite(anchorTop))window.scrollBy(0,anchor.getBoundingClientRect().top-anchorTop);
  }
  function appendChats(chats){
    for(const chat of chats){
      if(!chat || typeof chat!=='object')continue;
      const key=`${chat.account_id}:${chat.chat_id}`;
      if(loadedChats.has(key))continue;
      loadedChats.add(key);
      list.append(archiveChatRow(chat,loadedChats.size-1,account,filters.mode));
    }
    observeAvatars();
  }
  async function fetchPage(reset){
    if(busy || !current())return;
    busy=true;const turn=revision;
    pageController?.abort();
    const localController=new AbortController();
    pageController=localController;
    const onParentAbort=()=>localController.abort();
    state.controller?.signal?.addEventListener('abort',onParentAbort,{once:true});
    list.classList.add('archive-loading');list.setAttribute('aria-busy','true');
    more.disabled=true;
    feedback.textContent=reset?'Загружаем…':'Показываем ещё…';
    feedback.classList.remove('archive-feedback-empty');
    let next=reset?null:cursor,received=0,pages=0;
    try{
      while(true){
        const query=new URLSearchParams({feed:'logical',account});
        if(scope){
          query.set('chat',scope.chat_id);
          if(filters.q)query.set('q',filters.q);
          if(filters.mode && filters.mode!=='all')query.set('mode',filters.mode);
        }else{
          if(filters.q)query.set('chat_q',filters.q);
          if(filters.mode && filters.mode!=='all')query.set('mode',filters.mode);
        }
        if(next)query.set('cursor',next);
        const data=await api('/api/archive',query,localController.signal);
        if(!current() || turn!==revision)return;
        const items=scope?(Array.isArray(data.items)?data.items:[]):(Array.isArray(data.chats)?data.chats:[]);
        if(reset && pages===0){
          list.replaceChildren();
          loadedKeys.clear();loadedChats.clear();loadedRows.clear();lastDateKey=null;
        }
        if(scope){appendItems(items);if(items.length)updateHeading(items);}
        else appendChats(items);
        received+=items.length;
        next=data.cursor || null;
        hasMore=Boolean(data.has_more && next);
        pages++;
        if(items.length || !hasMore || pages>=8)break;
      }
      cursor=next;
      more.hidden=!hasMore;
      more.textContent='Показать ещё';more.onclick=()=>fetchPage(false);
      if(!received && !list.childElementCount){
        feedback.textContent=hasMore?'Пока ничего не найдено. Можно показать ещё.':emptyCopy();
        feedback.classList.add('archive-feedback-empty');
      }else{
        feedback.textContent='';
      }
    }catch(error){
      if(current() && turn===revision && error.name!=='AbortError'){
        feedback.textContent=error.message+(list.childElementCount?' Показаны прежние результаты.':'');
        feedback.classList.toggle('archive-feedback-empty',!list.childElementCount);
        more.hidden=false;more.textContent='Повторить загрузку';more.onclick=()=>fetchPage(reset);
      }
    }finally{
      state.controller?.signal?.removeEventListener('abort',onParentAbort);
      if(pageController===localController)pageController=null;
      if(turn===revision){
        busy=false;more.disabled=false;
        list.classList.remove('archive-loading');list.removeAttribute('aria-busy');
      }
    }
  }
  async function exportArchive(){
    const exportRevision=state.archiveRevision;
    const exportQuery=scope && search ? search.value.trim() : filters.q;
    feedback.textContent='Готовим выгрузку…';
    feedback.classList.remove('archive-feedback-empty');
    try{
      const lines=[];let bytes=0,next=null;
      // The JSONL export stays the owner-scoped event journal, independent of the logical reader.
      do{
        const query=new URLSearchParams({account,events:'1',q:exportQuery,mode:filters.mode});
        if(scope)query.set('chat',scope.chat_id);
        if(next)query.set('cursor',next);
        const data=await api('/api/archive',query,state.controller.signal);
        if(!current() || exportRevision!==state.archiveRevision)return;
        for(const item of data.items || []){
          const line=JSON.stringify(item)+'\n';bytes+=new Blob([line]).size;
          if(bytes>32*1024*1024)throw Error('Выгрузка больше 32 МБ. Выбери один чат.');
          lines.push(line);
        }
        next=data.cursor;
      }while(next);
      if(!current() || exportRevision!==state.archiveRevision)return;
      if(!lines.length)throw Error('В архиве пока нет сообщений для выгрузки.');
      const blob=new Blob(lines,{type:'application/x-ndjson;charset=utf-8'}),url=URL.createObjectURL(blob),link=node('a');
      link.href=url;link.download='nyan-archive'+(scope?'-'+scope.chat_id:'')+'.jsonl';document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
      feedback.textContent='Выгрузка готова: '+fmt(lines.length)+' '+plural(lines.length,'событие','события','событий')+'.';
    }catch(error){if(current() && exportRevision===state.archiveRevision && error.name!=='AbortError')feedback.textContent=error.message;}
  }
  await fetchPage(true);
}

function archiveEntityBody(text,entities=[]){
  const root=node('div',undefined,'archive-text'),tags={bold:'strong',italic:'em',underline:'u',strikethrough:'s',code:'code',pre:'pre',blockquote:'blockquote',spoiler:'span',custom_emoji:'tg-emoji',text_link:'a'};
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
function syncArchiveEmojiMotion(){
  const allowed=!matchMedia('(prefers-reduced-motion: reduce)').matches && preferences.motion!=='off';
  for(const host of document.querySelectorAll('.archive-emoji-host')){
    const motion=archiveEmojiMotion.get(host);
    if(!motion)continue;
    if(!allowed)motion.pause();
    else{archiveEmojiMotionObserver.unobserve(host);archiveEmojiMotionObserver.observe(host);}
  }
}
document.addEventListener('nyan-motion-change',syncArchiveEmojiMotion);
matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change',syncArchiveEmojiMotion);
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
    const script=document.createElement('script');script.src='/lottie_light.min.js?v=20261217-v3';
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
    const response=await fetch('/api/archive/emoji/'+id+(poster?'?poster=1':''),{credentials:'same-origin',headers:authHeaders('GET'),signal:deadline.signal,cache:'no-store'});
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
