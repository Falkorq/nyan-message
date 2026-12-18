/* Settings stay in the Mini App and browser app; no implicit jumps to the bot. */
(() => {
  let loading=false, saving=false, confirmed=null, saveError='', pendingBindEmail='';
  const changes=[],pending=new Map();
  function selectSettings(key){
    state.settingsPanel=key;
    document.querySelectorAll('[data-settings-panel]').forEach(el=>el.hidden=el.dataset.settingsPanel!==key);
    const tabs=$('settings-segments').querySelector('.hub-segments');
    const index=Math.max(0,['notifications','data','appearance'].indexOf(key));
    if(tabs)tabs.style.setProperty('--segment-index',index);
    document.querySelectorAll('#settings-segments button').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.settingsTab===key)));
  }
  const tabs=segments([['notifications','Уведомления'],['data','Данные'],['appearance','Оформление']],'notifications',selectSettings,'Раздел настроек');
  tabs.querySelectorAll('button').forEach((el,i)=>el.dataset.settingsTab=['notifications','data','appearance'][i]);
  $('settings-segments').append(tabs);selectSettings('notifications');
  $('manage-data').onclick=()=>botAction('data');
  $('app-reload').onclick=reloadApplication;
  $('app-version').textContent='Версия приложения: '+document.querySelector('meta[name=nyan-build]').content;
  $('settings-archive').onclick=()=>openArchive();
  $('membership-action').onclick=()=>openSubscriptionAction();
  $('notification-retry').onclick=()=>document.dispatchEvent(new CustomEvent('nyan-settings-page'));
  function membership(){
    const data=state.overview?.membership || {plan:document.documentElement.dataset.plan};
    const pricing=state.overview?.pricing || {};
    const until=Number(data.pro_until),pro=data.plan==='pro',expired=!pro && until>0;
    const priceCopy=pricing.price_rub?`${pricing.price_rub} ₽ / 30 дней · ${pricing.price_stars || 199} ⭐`:'';
    $('membership-status').textContent=pro?(data.complimentary?'Pro · по приглашению':until>0?'Pro до '+new Date(until*1000).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'long',year:'numeric'}):'Pro'):expired?'Free · Pro завершён':'Бесплатный тариф Free';
    $('membership-note').textContent=pro?(data.complimentary?'Все возможности доступны.':until>Date.now()/1000 && until-Date.now()/1000<=7*86400?'Продли заранее — оставшиеся дни сохранятся.':'Подробная статистика, архив и карточки.'):expired?`Уведомления работают бесплатно. ${priceCopy ? priceCopy + ' — верни доступ к архиву и статистике.' : 'Верни доступ к архиву и статистике.'}`:`Уведомления и общие счётчики доступны бесплатно.${priceCopy ? ' Pro: ' + priceCopy + '.' : ''}`;
    $('membership-action').textContent=pro?(data.complimentary || data.test_mode || !until?'Подписка':'Продлить Pro'):expired?'Вернуть Pro':'Выбрать Pro';
    if(data.test_mode){$('membership-status').textContent+=' · тест';$('membership-note').textContent='Тестовый тариф. Покупки открываются отдельно.';}
    $('settings-archive').textContent=pro?'Архив переписки':'Архив переписки · Pro';
    const sitePay=$('settings-site-pay'),siteHome=$('settings-site-home');
    if(sitePay)sitePay.hidden=!pricing.web_checkout_enabled;
    if(siteHome)siteHome.hidden=hasTelegramAuth();
  }
  async function request(method='GET',body){
    const deadline=requestDeadline(null,12000);
    try{
      const response=await fetch('/api/preferences',{method,cache:'no-store',credentials:'same-origin',signal:deadline.signal,
        headers:authHeaders(method,body?{'Content-Type':'application/json'}:{}),body:body?JSON.stringify(body):undefined});
      const data=await parseJsonResponse(response,'Настройки сейчас недоступны.');
      if(!response.ok)throw Error(data.error || 'Не удалось сохранить настройки.');
      return data;
    }catch(error){throw Error(deadline.expired()?(method==='GET'?'Настройки не загружены: ответ задерживается. Повтори загрузку.':'Сохранение не подтверждено: ответ задерживается. Открой настройки ещё раз для проверки.'):error.name==='TypeError'?'Нет связи. Проверь интернет и повтори изменение.':error.message);
    }finally{deadline.clear();}
  }
  function emailFeedback(text,isError=false){
    const el=$('bind-email-feedback');if(!el)return;
    el.textContent=text || '';
    el.hidden=!text;
    el.setAttribute('role',isError?'alert':'status');
    el.dataset.error=String(isError);
  }
  async function authApi(path,method='GET',body=null){
    const deadline=requestDeadline(null,12000);
    try{
      const response=await fetch(path,{method,cache:'no-store',credentials:'same-origin',signal:deadline.signal,
        headers:authHeaders(method,body?{'Content-Type':'application/json'}:{}),
        body:body?JSON.stringify(body):undefined});
      const data=await parseJsonResponse(response,'Сервис авторизации временно недоступен.');
      if(!response.ok)throw Error(data.error || 'Не удалось выполнить запрос.');
      return data;
    }finally{deadline.clear();}
  }
  async function loadAccountInfo(){
    const statusEl=$('account-email-status'),form=$('email-bind-form'),verify=$('email-verify-form'),removeBtn=$('bind-email-remove'),logoutBtn=$('web-logout'),logoutAllBtn=$('web-logout-all');
    if(!statusEl)return;
    try{
      const me=await authApi('/api/auth/me','GET');
      if(me.authenticated){
        Object.assign(state.auth,{checked:true,authenticated:true,actor:me.actor,owner:me.owner,method:me.method,email:me.email || null,csrfToken:me.csrf_token || state.auth.csrfToken,emailLoginEnabled:Boolean(me.email_login_enabled),telegramLoginEnabled:Boolean(me.telegram_login_enabled)});
      }
      const email=me.email || '';
      const smtpReady=Boolean(me.email_login_enabled);
      statusEl.textContent=email?`Привязана почта: ${email}. По ней можно входить в статистику с компьютера и телефона.`:smtpReady?'Почта не привязана. Привяжи её, чтобы входить в статистику в любом браузере без Telegram.':'Почта не привязана. Для входа по почте на сервере должен быть настроен SMTP; вход через Telegram в браузере уже доступен.';
      if(removeBtn)removeBtn.hidden=!email;
      if(form)form.hidden=!smtpReady;
      if($('bind-email-input') && email && !$('bind-email-input').value)$('bind-email-input').placeholder=email;
      if(verify && !pendingBindEmail)verify.hidden=true;
      const inBrowser=!hasTelegramAuth() && me.authenticated;
      if(logoutBtn)logoutBtn.hidden=!inBrowser;
      if(logoutAllBtn)logoutAllBtn.hidden=!me.authenticated;
    }catch(error){
      statusEl.textContent=error.message || 'Не удалось загрузить настройки браузерного входа.';
    }
  }
  const bindForm=$('email-bind-form'),verifyForm=$('email-verify-form');
  if(bindForm){
    bindForm.onsubmit=async event=>{
      event.preventDefault();
      const input=$('bind-email-input'),sendBtn=$('bind-email-send');
      const email=(input.value || '').trim();
      if(!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)){
        input.setAttribute('aria-invalid','true');
        emailFeedback('Введи корректный адрес почты.',true);
        input.focus();return;
      }
      input.removeAttribute('aria-invalid');
      sendBtn.disabled=true;emailFeedback('Отправляем код подтверждения…');
      try{
        await authApi('/api/auth/email/bind/start','POST',{email});
        pendingBindEmail=email;
        $('email-verify-form').hidden=false;
        $('bind-email-code').value='';
        emailFeedback(`Код отправлен на ${email}. Введи 6 цифр ниже.`);
        $('bind-email-code').focus();
      }catch(error){
        emailFeedback(error.message || 'Не удалось отправить код.',true);
      }finally{sendBtn.disabled=false;}
    };
  }
  if(verifyForm){
    verifyForm.onsubmit=async event=>{
      event.preventDefault();
      const codeInput=$('bind-email-code'),verifyBtn=$('bind-email-verify');
      const code=(codeInput.value || '').trim();
      if(!/^\d{6}$/.test(code)){
        codeInput.setAttribute('aria-invalid','true');
        emailFeedback('Код состоит из 6 цифр.',true);
        codeInput.focus();return;
      }
      codeInput.removeAttribute('aria-invalid');
      verifyBtn.disabled=true;emailFeedback('Проверяем код…');
      try{
        const res=await authApi('/api/auth/email/bind/verify','POST',{email:pendingBindEmail,code});
        pendingBindEmail='';
        $('bind-email-input').value='';$('bind-email-code').value='';
        verifyForm.hidden=true;
        emailFeedback(`Почта ${res.email} привязана.`);
        await loadAccountInfo();
      }catch(error){
        emailFeedback(error.message || 'Не удалось подтвердить код.',true);
      }finally{verifyBtn.disabled=false;}
    };
  }
  if($('bind-email-remove')){
    $('bind-email-remove').onclick=async()=>{
      $('bind-email-remove').disabled=true;emailFeedback('Отвязываем почту…');
      try{
        await authApi('/api/auth/email','DELETE');
        pendingBindEmail='';
        if(verifyForm)verifyForm.hidden=true;
        emailFeedback('Почта отвязана.');
        await loadAccountInfo();
      }catch(error){
        emailFeedback(error.message || 'Не удалось отвязать почту.',true);
      }finally{$('bind-email-remove').disabled=false;}
    };
  }
  if($('web-logout')){
    $('web-logout').onclick=async()=>{
      $('web-logout').disabled=true;
      try{await authApi('/api/auth/logout','POST');}catch{}
      location.href='/login';
    };
  }
  if($('web-logout-all')){
    $('web-logout-all').onclick=async()=>{
      $('web-logout-all').disabled=true;emailFeedback('Завершаем браузерные сессии…');
      try{
        await authApi('/api/auth/logout_all','POST');
        if(!hasTelegramAuth()){location.href='/login';return;}
        emailFeedback('Все браузерные сессии завершены.');
      }catch(error){
        emailFeedback(error.message || 'Не удалось завершить сессии.',true);
      }finally{$('web-logout-all').disabled=false;}
    };
  }
  function paint(preferences){
    $('notification-controls').classList.toggle('delivery-paused',preferences.paused);$('notification-delivery-note').hidden=!preferences.paused;
    $('notify-enabled').checked=!preferences.paused;$('notify-edits').checked=preferences.edits;$('notify-deletions').checked=preferences.deletions;$('notify-own').checked=preferences.own;$('notify-peers').checked=preferences.peers;
    const noEvents=!preferences.edits && !preferences.deletions,noAuthors=!preferences.own && !preferences.peers;
    const text=preferences.paused?'Уведомления на паузе. Это не меняет настройку сохранения сообщений в разделе «Данные».':noEvents && noAuthors?'Уведомления не придут: не выбраны события и авторы.':noEvents?'Уведомления не придут: не выбраны события.':noAuthors?'Уведомления не придут: не выбраны авторы.':'Будем сообщать о выбранных изменениях. Сохранение сообщений настраивается отдельно в разделе «Данные».';
    $('notification-summary').textContent=text;
    $('notification-summary').dataset.warning=String(!preferences.paused && (noEvents || noAuthors));
    $('notification-fix').hidden=preferences.paused || (!noEvents && !noAuthors);
    $('notification-fix').textContent=noEvents?'Выбрать события':'Выбрать авторов';
    $('notification-fix').onclick=()=>$(noEvents?'notify-edits':'notify-peers').focus();
  }
  function paintDesired(){
    const desired={...confirmed};for(const [key,change] of pending)desired[key]=change.value;paint(desired);
  }
  async function flush(){
    if(saving)return;saving=true;
    while(changes.length){
      const change=changes.shift();
      try{confirmed=await request('PATCH',{[change.key]:change.value});}
      catch(error){saveError=error.message || 'Не удалось сохранить изменение.';}
      if(pending.get(change.key)===change)pending.delete(change.key);
      paintDesired();
    }
    saving=false;$('notification-status').textContent=saveError || 'Сохранено';
  }
  document.addEventListener('nyan-settings-page',async()=>{
    selectSettings(state.settingsPanel || 'notifications');membership();loadAccountInfo();
    const box=$('connection-settings');box.replaceChildren();
    const labels={connected:'Подключён',waiting:'Ждём первое сообщение',paused:'Сбор приостановлен',disconnected:'Соединение отключено',not_connected:'Не подключён'};
    const states=state.overview?.connection_states || [];
    const accounts=new Map((state.overview?.accounts || []).map(account=>[Number(account.id),account.name]));
    for(const row of states){
      const item=node('div',undefined,'connection-account'),copy=node('div');
      copy.append(node('strong',accounts.get(Number(row.account_id)) || 'Аккаунт · '+String(row.account_id).slice(-4)),node('p',labels[row.state] || 'Состояние неизвестно','note'));
      if(['not_connected','disconnected'].includes(row.state))copy.append(node('p','Подключай Nyan из этого аккаунта Telegram.','note'));
      const action=row.state==='paused'?button('Управлять сохранением',()=>botAction('data')):['not_connected','disconnected'].includes(row.state)?button('Подключить в боте',()=>botAction('connect')):row.state==='waiting'?button('Проверить сообщения',()=>botAction('check')):null;
      item.append(copy);if(action)item.append(action);box.append(item);
    }
    const ready=states.filter(row=>['connected','waiting'].includes(row.state)).length,paused=states.filter(row=>row.state==='paused').length;
    $('saving-status').textContent=paused===states.length && paused?'Сохранение: приостановлено':paused?'Часть аккаунтов на паузе':ready?`Активных подключений: ${ready} из ${states.length}`:'Сохранение: нет активного подключения';
    if(!states.some(row=>['connected','waiting'].includes(row.state)))box.append(node('p','Подключение: Telegram → Настройки → Telegram для бизнеса → Чат-боты.','note'));
    if(loading || saving)return;loading=true;
    $('notification-status').textContent='Загружаем настройки…';$('notification-retry').hidden=true;$('notification-controls').setAttribute('aria-busy','true');
    document.querySelectorAll('[data-preference]').forEach(el=>el.disabled=true);
    try{confirmed=await request();paintDesired();$('notification-status').textContent='';document.querySelectorAll('[data-preference]').forEach(el=>el.disabled=false);}
    catch(error){$('notification-status').textContent=error.message || 'Настройки уведомлений сейчас недоступны.';$('notification-retry').hidden=false;}
    finally{loading=false;$('notification-controls').setAttribute('aria-busy','false');}
  });
  document.querySelectorAll('[data-preference]').forEach(control=>control.onchange=()=>{
    const key=control.dataset.preference,value=key==='paused'?!control.checked:control.checked;
    const change={key,value};changes.push(change);pending.set(key,change);saveError='';
    $('notification-status').textContent='Сохраняем…';paintDesired();flush();
  });
  // app.js is loaded first and can render #settings before this deferred
  // module registers its listener. Catch that first navigation as soon as the
  // settings module is ready.
  if(state.screen==='settings')queueMicrotask(()=>document.dispatchEvent(new CustomEvent('nyan-settings-page')));
})();
