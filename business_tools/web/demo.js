/* Synthetic, local-only Pro demo. It never reads or changes the real account. */
(() => {
  const chats = [
    {id:1,name:'Аня',tag:'anya_demo',messages:1840,own:980,peer:860,days:18,response:'6 мин',rank:2,base:1840,
      deleted:12,edits:9,examples:[['Удалено','давай встретимся в субботу'],['Правка','Я уже выехала, буду через десять минут'],['Удалено','скинь адрес ещё раз']]},
    {id:2,name:'Максим',tag:'max_demo',messages:960,own:310,peer:650,days:14,response:'19 мин',rank:4,base:960,
      deleted:4,edits:17,examples:[['Правка','созвон перенесли на четыре'],['Удалено','не забудь документы'],['Правка','встречаемся у входа']]},
    {id:3,name:'Книжный клуб',tag:'book_demo',messages:610,own:240,peer:370,days:21,response:'42 мин',rank:6,base:610,
      deleted:7,edits:3,examples:[['Удалено','список на лето готов'],['Правка','обсуждение в среду в восемь'],['Удалено','пришлите цитаты']]}
  ];
  const demo = {chat:null,period:'7',tab:'overview',card:false,hideNames:false,hideAvatars:false};
  const periodFactor = { '7': 0.22, '30': 1, all: 1.8 };
  const periodLabel = { '7':'7 дней', '30':'30 дней', all:'Всё время' };

  function sample(chat){
    const factor = periodFactor[demo.period] || 1;
    const messages = Math.max(1, Math.round(chat.messages * factor));
    const own = Math.max(1, Math.round(chat.own * factor));
    const peer = Math.max(0, messages - own);
    return {
      messages, own, peer,
      days: Math.max(1, Math.round(chat.days * (demo.period==='all'?1:demo.period==='30'?0.7:0.35))),
      deleted: Math.max(0, Math.round(chat.deleted * factor)),
      edits: Math.max(0, Math.round(chat.edits * factor)),
      response: chat.response, rank: chat.rank
    };
  }

  function banner(){
    return node('p','Демо · вымышленные данные. Ничего не меняется в твоём аккаунте.','demo-banner');
  }

  function avatar(chat){
    return node('span',chat.name.charAt(0).toUpperCase(),'avatar tone-1');
  }

  function chatRow(chat){
    const sampleData = sample(chat);
    const row = button('',()=>{demo.chat=chat;demo.card=false;render();},'chat-row demo-chat-row');
    const copy = node('span',undefined,'chat-copy');
    copy.append(node('span',chat.name,'chat-name'),node('span',fmt(sampleData.messages)+' '+plural(sampleData.messages,'сообщение','сообщения','сообщений')+' · '+fmt(sampleData.deleted)+' '+plural(sampleData.deleted,'удаление','удаления','удалений'),'chat-meta'));
    const amount = node('span',undefined,'chat-value');
    amount.append(node('strong',fmt(sampleData.messages)),node('small',plural(sampleData.messages,'сообщение','сообщения','сообщений')));
    row.append(avatar(chat),copy,amount);
    row.setAttribute('aria-label',chat.name+': открыть демо-чат');
    return row;
  }

  function list(){
    const box = node('div',undefined,'demo-list');
    box.append(banner(),node('h2','Демо-чаты',''),node('p','Выбери чат и потренируйся на вымышленных данных.','note'));
    const periods = segments([['7','7 дней'],['30','30 дней'],['all','Всё время']],demo.period,key=>{demo.period=key;render();},'Период демо');
    box.append(periods);
    const panelBox = panel('Твои чаты','Только пример. Реальные чаты не открываются.');
    for(const chat of chats)panelBox.append(chatRow(chat));
    box.append(panelBox,node('p','Это демонстрация Pro. Подписка и оплата здесь не запускаются.','note'));
    return box;
  }

  function eventCards(chat){
    const data = sample(chat);
    const box = node('div',undefined,'demo-events');
    box.append(panel('Удалённые сообщения и правки','Примеры событий за выбранный период'));
    const listBox = node('div',undefined,'archive-list');
    chat.examples.forEach(([kind,text],index)=>{
      const card = node('article',undefined,'archive-message');
      const meta = node('div',undefined,'archive-meta');
      meta.append(node('strong',demo.hideNames?'Собеседник':chat.name),node('span',index===0?'сегодня в 21:07':index===1?'вчера в 18:42':'3 дня назад'));
      card.append(meta,node('div',undefined,'archive-labels'),node('span',kind+' · '+(kind==='Удалено'?'сообщение удалено':'сообщение изменено'),'archive-label'),node('p',demo.hideNames?'Текст скрыт в демо':text,'note'));
      listBox.append(card);
    });
    box.append(listBox);
    box.append(node('p','Данные согласованы с периодом: '+periodLabel[demo.period]+' · '+data.messages+' сообщений.','note'));
    return box;
  }

  function fakeCard(chat){
    const data = sample(chat);
    const card = node('div',undefined,'demo-card');
    card.append(node('p','ДЕМО · НЕ НАСТОЯЩАЯ КАРТОЧКА','demo-card-kicker'));
    const head = node('div',undefined,'demo-card-head');
    head.append(demo.hideAvatars?node('span','?','avatar demo-card-avatar demo-card-avatar-hidden'):avatar(chat));
    const title = node('div',undefined,'demo-card-title');
    title.append(node('h3','Итоги: '+(demo.hideNames?'Собеседник':chat.name)),node('p',demo.hideAvatars?'Фото скрыто · инициал вместо фото':'Фото собеседника · вымышленный профиль'));
    head.append(title);card.append(head);
    card.append(node('strong',fmt(data.messages)+' '+plural(data.messages,'сообщение','сообщения','сообщений')),
      node('p',`Ты ${fmt(data.own)} · Собеседник ${fmt(data.peer)}`),node('p',`Правок: ${fmt(data.edits)} · удалений: ${fmt(data.deleted)}`),
      node('p',`Период: ${periodLabel[demo.period]}`));
    return card;
  }

  function cardPanel(chat){
    const box = node('div',undefined,'demo-card-panel');
    box.append(panel('Собрать карточку','Настройки применяются только к этому демо-превью'));
    const names = node('label',undefined,'setting-toggle');
    const nameInput=node('input');nameInput.type='checkbox';nameInput.role='switch';nameInput.checked=demo.hideNames;nameInput.setAttribute('aria-label','Скрыть собеседников');
    names.append(node('span','Скрыть собеседников'),nameInput);
    const photos=node('label',undefined,'setting-toggle');
    const photoInput=node('input');photoInput.type='checkbox';photoInput.role='switch';photoInput.checked=demo.hideAvatars;photoInput.setAttribute('aria-label','Без фотографий');
    photos.append(node('span','Без фотографий'),photoInput);
    const update=()=>{demo.hideNames=nameInput.checked;demo.hideAvatars=photoInput.checked;preview.replaceChildren(fakeCard(chat));};
    nameInput.onchange=update;photoInput.onchange=update;
    const preview=node('div',undefined,'demo-card-preview');preview.append(fakeCard(chat));
    box.append(names,photos,preview,button('Отправить в бота · недоступно в демо',()=>{},'demo-disabled'));
    box.querySelector('.demo-disabled').disabled=true;
    return box;
  }

  function detail(chat){
    const data = sample(chat);
    const box = node('div',undefined,'demo-detail');
    box.append(banner(),button('← К демо-чатам',()=>{demo.chat=null;demo.card=false;render();},'demo-back'));
    const head = node('div',undefined,'demo-chat-head');
    head.append(avatar(chat),node('h2',chat.name),node('p',periodLabel[demo.period]+' · вымышленный чат','note'));
    box.append(head);
    box.append(segments([['7','7 дней'],['30','30 дней'],['all','Всё время']],demo.period,key=>{demo.period=key;render();},'Период демо'));
    box.append(segments([['overview','Обзор'],['events','Правки и удаления']],demo.tab,key=>{demo.tab=key;render();},'Раздел демо'));
    if(demo.tab==='overview'){
      box.append(kpis([[data.messages,'Сообщений'],[data.days,'Дней общения']]),rows([
        ['Ты',fmt(data.own)+' '+plural(data.own,'сообщение','сообщения','сообщений')],['Собеседник',fmt(data.peer)+' '+plural(data.peer,'сообщение','сообщения','сообщений')],
        ['Обычное время ответа',data.response],['Правок',fmt(data.edits)],['Удалений',fmt(data.deleted)],['Место по сообщениям','#'+data.rank]
      ]));
      box.append(button(demo.card?'Скрыть настройки карточки':'Собрать карточку',()=>{demo.card=!demo.card;render();},'journey-primary'));
      if(demo.card)box.append(cardPanel(chat));
    }else{
      box.append(eventCards(chat));
    }
    box.append(node('p','Демонстрация использует только вымышленные данные и не меняет твой аккаунт.','note'));
    return box;
  }

  function render(){
    const content = demo.chat?detail(demo.chat):list();
    $('data-title').textContent = demo.chat?'Демо Pro · '+demo.chat.name:'Демо Pro';
    $('data-body').replaceChildren(content);
    if(!$('data-sheet').open)showSheet('data-sheet');
  }

  window.nyanProDemo = () => { demo.chat=null;demo.card=false;demo.tab='overview';render(); };
})();
