/* Archive reuses M3 surfaces, controls and navigation; bodies never enter storage. */
function openArchive(chat=null){
  closeSheets();
  const hash=chat?`archive/${chat.account_id}/${chat.chat_id}`:'archive';
  if(location.hash.slice(1)===hash)route();else location.hash=hash;
}
async function renderArchive(){
  const seq=state.sequence,scope=state.archiveChat;
  const current=()=>seq===state.sequence && state.screen==='archive';
  const qbase=()=>new URLSearchParams({account:scope?.account_id || $('account').value || 'all',
    ...(scope?{chat:scope.chat_id}:{}),q:search.value.trim(),mode:selectedMode});
  heading('Архив переписки',scope?'Сообщения выбранного чата':'Полученные сообщения из ваших чатов');
  $('settings-page').hidden=true;$('content').hidden=false;$('content').replaceChildren();
  const top=node('div',undefined,'archive-toolbar');
  top.append(actionItem('arrow-left',scope?'К статистике чата':'К чатам',()=>navigate('chats',scope)));
  const exportControl=actionItem('download','Выгрузить JSONL',()=>{closeSheets();exportArchive();});
  state.archiveActions=()=>actionSheet('Архив переписки',[exportControl]);
  const search=node('input');search.type='search';search.maxLength=200;search.placeholder='Поиск в переписке';
  search.setAttribute('aria-label','Поиск по архиву');search.autocomplete='off';search.value=state.archiveSearch || '';
  const form=node('form',undefined,'search-field archive-search');
  form.append(icon('magnifying-glass'),search,iconButton('x','Очистить поиск',()=>{search.value='';reload();search.focus();}));
  let selectedMode=state.archiveMode || 'all',cursor=null,revision=0,busy=false;
  const filters=node('div',undefined,'metric-chips archive-filters');filters.setAttribute('role','group');filters.setAttribute('aria-label','Сообщения в архиве');
  for(const [key,label] of [['all','Все сообщения'],['edited','С правками'],['deleted','Удалённые']]){
    const b=button(label,()=>{selectedMode=key;state.archiveMode=key;for(const item of filters.children)item.setAttribute('aria-pressed',String(item===b));reload();});
    b.setAttribute('aria-pressed',String(key===selectedMode));filters.append(b);
  }
  const hint=node('p','Сохраняются только полученные ботом сообщения. Файлы медиа в выгрузку не входят.','note');
  const feedback=node('p','','note archive-feedback');feedback.setAttribute('role','status');
  const list=node('div',undefined,'archive-list');
  const more=button('Показать ещё',()=>fetchPage(false),'archive-more');more.hidden=true;
  $('content').append(top,form,filters,hint,feedback,list,more);
  let timer;
  state.controller.signal.addEventListener('abort',()=>clearTimeout(timer),{once:true});
  search.oninput=()=>{clearTimeout(timer);timer=setTimeout(reload,350);};
  form.onsubmit=event=>{event.preventDefault();clearTimeout(timer);reload();};
  function reload(){if(!current())return;state.archiveSearch=search.value;revision++;cursor=null;busy=false;list.replaceChildren();more.hidden=true;fetchPage(true);}
  async function fetchPage(reset){
    if(busy || !current())return;busy=true;const turn=revision;
    feedback.textContent=reset?'Загружаем сообщения…':'Ищем дальше…';more.disabled=true;
    try{
      const query=qbase();if(cursor)query.set('cursor',cursor);
      const data=await api('/api/archive',query,state.controller.signal);
      if(!current() || turn!==revision)return;
      hint.textContent='Сохраняются только полученные ботом сообщения. Срок хранения — '+data.retention_days+' дней. Файлы медиа в выгрузку не входят.';
      cursor=data.cursor;
      for(const item of data.items)list.append(messageCard(item));
      more.hidden=!data.has_more;more.textContent=data.items.length?'Показать ещё':'Продолжить поиск';
      feedback.textContent=data.searches_revisions?'Поиск включает предыдущие редакции.':'';
      if(!list.children.length){
        feedback.textContent=data.has_more?'В этой части истории совпадений нет. Продолжите поиск.':search.value?'Совпадений нет. Попробуйте другое слово или уберите фильтр.':'Здесь появится полученная переписка. Уже удалённые до подключения сообщения восстановить нельзя.';
      }
    }catch(error){if(current() && turn===revision && error.name!=='AbortError'){feedback.textContent=error.message;more.hidden=false;more.textContent='Повторить';}}
    finally{if(turn===revision){busy=false;more.disabled=false;}}
  }
  function stamp(value){return value?new Date(value*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'Дата неизвестна';}
  function body(record){
    const box=node('div',undefined,'archive-body');
    if(!record){box.append(node('p','Текст не был получен ботом.'));return box;}
    const text=record.text || record.caption;
    if(text)box.append(node('p',text));
    if(record.type && record.type!=='text'){
      const names={photo:'Фото',video:'Видео',voice:'Голосовое',video_note:'Кружочек',document:'Документ',sticker:'Стикер',animation:'Анимация',audio:'Аудио'};
      box.append(node('p',names[record.type] || 'Вложение','archive-attachment'));
    }
    if(record.details)box.append(node('p',record.details,'note'));
    return box;
  }
  function messageCard(item){
    const card=node('article',undefined,'archive-message');
    card.classList.toggle('archive-own',item.record?.sender_id===item.account_id);
    const meta=node('div',undefined,'archive-meta');
    const name=item.record?.chat_name || 'Чат '+item.chat_id;
    const author=item.record?.sender_id===item.account_id?'Вы':item.record?.name || 'Собеседник';
    meta.append(node('strong',scope?author:name),node('span',stamp(item.record?.sent_at || item.observed_at)));
    card.append(meta);
    if(!scope)card.append(node('p',author,'note'));
    const labels=node('div',undefined,'archive-labels');
    if(item.deleted_at)labels.append(node('span','Удалено · '+stamp(item.deleted_at),'archive-label'));
    if(item.kind==='edit')labels.append(node('span','Редакция · '+stamp(item.observed_at),'archive-label'));
    if(labels.children.length)card.append(labels);
    card.append(body(item.record));
    if(item.revisions>1){
      const details=node('details',undefined,'archive-history'),summary=node('summary','История сообщения · '+item.revisions);
      const versions=node('div');details.append(summary,versions);let loaded=false,loadingHistory=false,next=null;
      const historyMore=button('Ещё редакции',fetchHistory);historyMore.hidden=true;versions.append(historyMore);
      async function fetchHistory(){
        if(loadingHistory)return;loadingHistory=true;
        historyMore.disabled=true;
        try{
          const query=new URLSearchParams();if(next)query.set('cursor',next);
          const data=await api(`/api/archive/${item.id}/history`,query,state.controller.signal);
          if(!current())return;
          for(const version of data.items){const box=node('section',undefined,'archive-version');box.append(node('h3',({message:'Получено',edit:'Изменено',delete:'Удалено'}[version.kind] || 'Редакция')+' · '+stamp(version.observed_at)),body(version.record));versions.insertBefore(box,historyMore);}
          next=data.cursor;historyMore.hidden=!data.has_more;loaded=true;
        }catch(error){if(error.name!=='AbortError'){historyMore.hidden=false;historyMore.textContent='Повторить загрузку';}}
        finally{loadingHistory=false;historyMore.disabled=false;}
      }
      details.ontoggle=()=>{if(details.open && !loaded)fetchHistory();};card.append(details);
    }
    if(!scope)card.append(button('Открыть переписку',()=>openArchive({account_id:item.account_id,chat_id:item.chat_id}),'archive-open-chat'));
    return card;
  }
  async function exportArchive(){
    const control=exportControl;control.disabled=true;
    const exportQuery=qbase();
    let next=null,bytes=0;const chunks=[];
    try{
      do{
        const query=new URLSearchParams(exportQuery);query.set('events','1');if(next)query.set('cursor',next);
        const data=await api('/api/archive',query,state.controller.signal);if(!current())return;
        for(const item of data.items){const line=JSON.stringify(item)+'\n';bytes+=new Blob([line]).size;if(bytes>32*1024*1024)throw Error('Выгрузка больше 32 МБ. Выберите один чат или уточните поиск.');chunks.push(line);}
        next=data.cursor;feedback.textContent='Готовим выгрузку: '+fmt(chunks.length)+' событий…';
      }while(next);
      const blob=new Blob(chunks,{type:'application/x-ndjson;charset=utf-8'}),url=URL.createObjectURL(blob),link=node('a');
      link.href=url;link.download='nyan-archive'+(scope?'-'+scope.chat_id:'')+'.jsonl';document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
      feedback.textContent='Выгрузка готова: '+fmt(chunks.length)+' событий. Сохраните файл в безопасном месте.';
    }catch(error){if(current() && error.name!=='AbortError')feedback.textContent=error.message;}
    finally{chunks.length=0;control.disabled=false;}
  }
  await fetchPage(true);
}
