/* The exact preview snapshot is downloaded, shared, or sent to the user's bot chat. */
(() => {
  const dialog=$('cards-sheet'),form=$('cards-form'),preview=$('card-preview');
  let file=null,token=null,url=null,busy=false,sequence=0,controller=null,initialized=false,timer=null,lastCreated=0,lastContext='',submitQueued=false;
  document.querySelector('.card-more summary').replaceChildren(icon('dots-three'));
  document.querySelector('.card-more')?.addEventListener('keydown',event=>{if(event.key==='Escape'){const m=event.currentTarget;if(m.open){event.stopPropagation();m.open=false;m.querySelector('summary')?.focus();}}});
  const shareSupported=Boolean(navigator.share && navigator.canShare);
  $('card-share').hidden=!shareSupported;

  function feedback(text,error=false){
    $(error?'card-error':'card-status').textContent=text;
    if(error)$('card-error').hidden=!text;
  }
  function pause(ms,signal){
    return new Promise((resolve,reject)=>{
      const abort=()=>{clearTimeout(timer);reject(signal.reason || new DOMException('Отменено','AbortError'));};
      const timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},ms);
      if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});
    });
  }
  function exportsEnabled(value){
    for(const id of ['card-download','card-send','card-share'])$(id).disabled=!value || busy;
  }
  function invalidatePreview(){
    sequence++;controller?.abort();file=null;token=null;exportsEnabled(false);
    preview.classList.toggle('updating',!preview.hidden);
    preview.setAttribute('aria-busy','true');
  }
  function privacyNote(){
    const names=$('card-hide-names').checked,avatars=$('card-hide-avatars');
    avatars.disabled=names;
    avatars.closest('.setting-toggle').classList.toggle('is-disabled',names);
    avatars.closest('.setting-toggle').title=names?'Недоступно: имена и фото уже скрыты.':'';
    $('card-hide-avatars-help').textContent=names?'Не нужно: имена и фото уже скрыты.':'Оставить имена и инициалы.';
    $('card-export-privacy').textContent=names?'Имена и фото скрыты':avatars.checked?'Имена видны · фото скрыты':'Имена и фото видны';
    $('card-privacy-note').textContent=names?'Имена и фото будут заменены номерами.':avatars.checked?'В карточке будут имена, без фотографий.':'В карточке будут имена и фото собеседников.';
  }
  function clearPreview(){
    sequence++;controller?.abort();file=null;token=null;
    if(url)URL.revokeObjectURL(url);url=null;
    preview.removeAttribute('src');preview.hidden=true;$('card-placeholder').hidden=false;
    exportsEnabled(false);
  }
  function lock(value){
    busy=value;
    // A preview request never disables the field being typed in: that would
    // drop focus, close the Android keyboard and make the sheet jump.
    $('card-create').disabled=value;
    $('card-account').disabled=Boolean(state.cardChat);
    $('card-create').textContent=value?'Обновляем…':'Обновить карточку';
    form.setAttribute('aria-busy',String(value));privacyNote();exportsEnabled(Boolean(file));
  }
  function schedule(){
    clearTimeout(timer);invalidatePreview();privacyNote();feedback('Обновляем карточку…');feedback('',true);
    timer=setTimeout(()=>{
      if(!dialog.open)return;
      if(busy){submitQueued=true;return;}
      form.requestSubmit();
    },Math.max(240,1100-(Date.now()-lastCreated)));
  }
  async function initialize(){
    initialized=true;feedback('');feedback('',true);
    const allAccounts=Boolean(state.cardAllAccounts);state.cardAllAccounts=false;
    const context=state.cardChat?`chat:${state.cardChat.account_id}:${state.cardChat.chat_id}`:'all';
    const newContext=context!==lastContext;lastContext=context;
    if(newContext){
      if(state.cardChat)$('card-title').value='Итоги диалога';else if($('card-title').value==='Итоги диалога')$('card-title').value='Мои переписки';
      if(allAccounts)$('card-title').value='Мой Nyan Wrapped';
      $('card-hide-avatars').checked=!preferences.avatars;
    }
    $('card-template').value=state.cardTemplate || 'summary';$('card-metric-field').hidden=$('card-template').value==='summary';
    $('card-metric').value=state.rank==='total_messages'?'messages':state.rank;
    $('card-period').value=state.cardPeriod || state.period;state.cardPeriod=null;$('card-palette').value=preferences.palette;
    $('card-style').value=document.documentElement.dataset.theme==='dark'?'dark':'light';
    const account=$('card-account');account.replaceChildren(new Option('Все аккаунты',''));
    for(const a of state.overview?.accounts || [])account.append(new Option(a.name,a.id));
    account.value=allAccounts?'':state.cardChat?(state.cardChat.account_id===0?'':String(state.cardChat.account_id)):$('account').value;if(account.selectedIndex<0)account.value='';account.disabled=Boolean(state.cardChat);
    privacyNote();window.NyanChoices?.refresh();schedule();
  }
  function openCards(template='summary'){
    if(!dialog.open){state.cardTemplate=template;showSheet('cards-sheet');initialized=false;initialize();}
    else if(!initialized)initialize();
    else if($('card-template').value!==template){$('card-template').value=template;window.NyanChoices?.refresh();schedule();}
  }
  $('card-action').onclick=()=>{state.cardChat=null;openCards(state.analyticsView==='rankings'?'top':'summary');};$('card-action').prepend(icon('card'));
  document.addEventListener('nyan-open-cards',event=>openCards(event.detail==='top'?'top':'summary'));
  dialog.addEventListener('close',()=>{clearTimeout(timer);controller?.abort();initialized=false;submitQueued=false;clearPreview();});
  dialog.addEventListener('input',()=>{
    $('card-metric-field').hidden=$('card-template').value==='summary';
    privacyNote();
    schedule();
  });
  form.onsubmit=async event=>{
    event.preventDefault();if(busy)return;
    clearTimeout(timer);invalidatePreview();const current=sequence;
    controller=new AbortController();
    const deadline=requestDeadline(controller.signal,180000);
    const config={template:$('card-template').value,title:$('card-title').value,
      style:$('card-style').value,palette:$('card-palette').value,
      hide_names:$('card-hide-names').checked,hide_avatars:$('card-hide-avatars').checked};
    const query=new URLSearchParams({period:$('card-period').value,account:state.cardChat?(state.cardChat.account_id===0?'all':state.cardChat.account_id):$('card-account').value,
      metric:config.template==='summary'?'messages':$('card-metric').value,chat:state.cardChat?.chat_id || ''});
    lock(true);feedback(config.hide_names || config.hide_avatars?'Создаём изображение…':'Загружаем все аватарки для карточки…');feedback('',true);
    try{
      let response;
      while(true){
        await pause(Math.max(0,1100-(Date.now()-lastCreated)),deadline.signal);
        lastCreated=Date.now();
        response=await fetch(`/api/cards/preview?${query}`,{method:'POST',cache:'no-store',credentials:'same-origin',
          headers:authHeaders('POST',{'Content-Type':'application/json'}),
          body:JSON.stringify(config),signal:deadline.signal});
        if(response.status===429){feedback('Обновляем карточку…');await pause(Math.max(1200,Number(response.headers.get('Retry-After') || 1)*1000),deadline.signal);continue;}
        if(!response.ok){const data=await parseJsonResponse(response,'Не удалось создать карточку.');if(data.code==='pro_required')window.nyanProGate?.();throw Error(data.error || 'Не удалось создать карточку.');}
        if(response.status!==202)break;
        const progress=await parseJsonResponse(response,'Не удалось подтвердить загрузку фотографий.');
        if(progress.state!=='loading_avatars')throw Error('Не удалось подтвердить загрузку фотографий.');
        feedback(`Проверены аватарки: ${progress.loaded} из ${progress.total}. Ждём остальные…`);
        await pause(2000,deadline.signal);
      }
      if(!(response.headers.get('content-type') || '').startsWith('image/png'))throw Error('Сервис вернул неверный формат изображения.');
      const blob=await response.blob();
      if(current!==sequence || !dialog.open)return;
      token=response.headers.get('X-Card-Token');
      file=new File([blob],`nyan-${config.template}-${$('card-period').value}.png`,{type:'image/png'});
      const previousUrl=url;url=URL.createObjectURL(blob);preview.src=url;if(previousUrl)URL.revokeObjectURL(previousUrl);preview.classList.remove('updating');preview.setAttribute('aria-busy','false');preview.hidden=false;$('card-placeholder').hidden=true;
      const missing=Number(response.headers.get('X-Card-Missing-Avatars') || 0);
      const failed=Number(response.headers.get('X-Card-Failed-Avatars') || 0);
      feedback(failed?`Не удалось загрузить ${failed} фото. Показаны инициалы; повтори создание карточки.`:missing?`У ${missing} ${plural(missing,"собеседника","собеседников","собеседников")} Telegram не открыл фото; показаны инициалы.`:'');$('card-create').hidden=true;
      $('card-share').hidden=!shareSupported || !navigator.canShare({files:[file]});

    }catch(error){
      if(current===sequence){$('card-create').hidden=false;feedback(preview.hidden?'':'Показан предыдущий вариант. Обнови карточку перед отправкой.');feedback(deadline.expired()?'Создание заняло слишком много времени. Попробуй ещё раз.':error.name==='AbortError'?'Создание отменено.':error.message,true);}
    }finally{
      deadline.clear();lock(false);$('card-send').textContent='Отправить в бота';
      if(submitQueued){submitQueued=false;schedule();}
    }
  };
  $('card-download').onclick=()=>{
    if(!file || !url)return;document.querySelector('.card-more').open=false;
    const a=document.createElement('a');a.href=url;a.download=file.name;document.body.append(a);a.click();a.remove();
    feedback('PNG подготовлен к сохранению. Если Telegram не начал загрузку, отправь карточку в бота.');
  };
  $('card-share').onclick=async()=>{
    if(!file || busy)return;
    try{await navigator.share({files:[file],title:'Мои итоги Nyan message'});}
    catch(error){if(error.name!=='AbortError')feedback('Поделиться здесь не удалось. Нажми «Отправить в бота» — карточка придёт в твой чат.',true);}
  };
  function openBotChat(){
    const name=state.overview?.bot_username;
    if(!name || !/^[A-Za-z0-9_]{5,32}$/.test(name) || typeof tg?.openTelegramLink!=='function'){feedback('Открой чат с Nyan в Telegram — карточка уже там.');return;}
    try{tg.openTelegramLink(`https://t.me/${name}`);tg.close?.();}catch{feedback('Открой чат с Nyan в Telegram — карточка уже там.');}
  }
  $('card-send').onclick=async()=>{
    if(!token || busy)return;document.querySelector('.card-more').open=false;
    lock(true);$('card-send').textContent='Отправляем…';
    feedback('Отправляем эту карточку в твой чат с ботом…');feedback('',true);
    const deadline=requestDeadline(null,40000);
    try{
      const response=await fetch('/api/cards/send',{method:'POST',cache:'no-store',credentials:'same-origin',
        headers:authHeaders('POST',{'Content-Type':'application/json'}),
        body:JSON.stringify({token}),signal:deadline.signal});
      const result=await parseJsonResponse(response,'Не удалось отправить карточку.');
      if(!response.ok && result.code==='pro_required')window.nyanProGate?.();
      if(!response.ok)throw Error(result.error || 'Не удалось отправить карточку.');
      feedback('Карточка в твоём чате с ботом.');
      const open=button('Открыть чат с ботом',openBotChat);$('card-status').append(open);
      if(typeof tg?.openTelegramLink==='function' && typeof tg?.close==='function')openBotChat();
    }catch(error){feedback('');feedback(error.name==='AbortError'?'Не удалось подтвердить отправку. Проверь чат с ботом перед повторной попыткой.':error.message,true);}
    finally{deadline.clear();lock(false);$('card-send').textContent='Отправить в бота';}
  };
})();
