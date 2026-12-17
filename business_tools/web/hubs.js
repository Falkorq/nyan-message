/* Three hubs, secondary views and bounded disclosures. No data leaves the Mini App. */
function smoothPath(points){
  return points.map(([x,y],i)=>{
    if(!i)return `M${x},${y}`;
    const [px,py]=points[i-1],mid=(px+x)/2;
    return `C${mid},${py} ${mid},${y} ${x},${y}`;
  }).join(' ');
}
function openData(title,content){
  $('data-title').textContent=title;$('data-body').replaceChildren(content);showSheet('data-sheet');
}
// Shared compact selector: native source, accessible existing choice dialog.
function compactChoice(label,items,value,onChange,extra=''){
  const field=node('div',undefined,'compact-choice '+extra),select=node('select');
  select.setAttribute('aria-label',label);select.dataset.leadingIcon='sort-descending';select.dataset.compact='true';
  for(const [key,text,short] of items){const option=node('option',text);option.value=key;if(short)option.dataset.shortLabel=short;select.append(option);}
  select.value=value;select.onchange=()=>onChange(select.value);field.append(select);return field;
}
function informationNote(text,title,explanation){
  const box=node('aside',undefined,'info-note');
  const copy=node('div',undefined,'info-copy');copy.append(node('p',text));
  const action=iconButton('info','Подробнее: '+title,()=>openData(title,node('p',explanation,'note')),'info-action');
  box.append(copy,action);return box;
}
function segments(items,value,onChange,label){
  const group=node('div',undefined,'hub-segments');group.setAttribute('role','group');group.setAttribute('aria-label',label);
  group.style.setProperty('--segment-count',items.length);
  const indicator=node('span',undefined,'segment-indicator');indicator.setAttribute('aria-hidden','true');group.append(indicator);
  const buttons=new Map();
  function select(key){
    const index=Math.max(0,items.findIndex(([itemKey])=>itemKey===key));
    group.style.setProperty('--segment-index',index);
    for(const [itemKey,b] of buttons)b.setAttribute('aria-pressed',String(itemKey===key));
  }
  for(const [key,text] of items){
    const b=button(text,()=>{select(key);onChange(key);});
    b.style.gridColumn=String(buttons.size+1);
    buttons.set(key,b);group.append(b);
  }
  select(value);return group;
}
function analyticsHub(){
  heading('Аналитика','');
  const group=segments([['summary','Общая сводка'],['mine','Твои цифры'],['rankings','Рейтинги']],state.analyticsView,key=>{
    state.analyticsView=key;paint();
  },'Раздел аналитики');
  const body=node('div',undefined,'analytics-content');
  body.setAttribute('role','region');body.setAttribute('aria-label','Общая сводка');
  function paint(){
    // render() wraps this hub in .view-body. Keep every section in this
    // owned container rather than appending beyond that wrapper on each click.
    body.replaceChildren();
    body.setAttribute('aria-label',group.querySelector('[aria-pressed=true]').textContent);
    if(state.analyticsView==='mine')personalAnalytics(body);
    else if(state.analyticsView==='rankings')rankingAnalytics(body);
    else generalAnalytics(body);
    observeAvatars();
  }
  $('content').append(group,body);paint();
}
function generalAnalytics(target){
  const d=state.overview,s=d.summary,m=d.media_summary || {};
  const hero=panel('Твоё общение');hero.classList.add('analytics-hero');
  hero.append(node('strong',fmt(s.messages),'hero-number'),node('p',plural(s.messages,'сообщение','сообщения','сообщений')+' за выбранный период','note'));
  const track=node('div',undefined,'split-track');const fill=node('span');fill.style.width=`${s.messages?100*s.own/s.messages:0}%`;track.append(fill);
  track.setAttribute('role','img');track.setAttribute('aria-label',`От тебя ${pct(s.own,s.messages)}, от собеседников ${pct(s.peer,s.messages)}`);
  const balance=node('div',undefined,'hero-balance');balance.append(node('p',`Ты ${pct(s.own,s.messages)} · Собеседники ${pct(s.peer,s.messages)}`,'balance-caption'));
  const create=button('Создать карточку',()=>{state.cardChat=null;document.dispatchEvent(new CustomEvent('nyan-open-cards'));},'hero-card-action');create.append(icon('caret-right'));balance.append(create);hero.append(track,balance);
  hero.append(overviewInsight(d,false));
  target.append(hero,activityChart(d.days,'Общение по дням'),kpis([[s.chats,'Активных чатов',''],[m.voice || 0,'Голосовых',duration(m.voice_seconds || 0)],
    [(m.video_note || 0)+(m.video || 0),'Кружочков и видео',`${fmt(m.video_note)} кружочков · ${fmt(m.video)} видео`],
    [(m.edits || 0)+(m.deleted || 0),'Правок и удалений',`${fmt(m.edits)} ${plural(m.edits,'правка','правки','правок')} · ${fmt(m.deleted)} ${plural(m.deleted,'удаление','удаления','удалений')}`]]),
    coverage(d.coverage),hoursPanel(d.hours));
  const week=Array(7).fill(0);for(const day of d.days){const i=(new Date(`${day.day}T12:00:00+03:00`).getUTCDay()+6)%7;week[i]+=(day.own || 0)+(day.peer || 0);}
  const rhythm=panel('По дням недели','Сообщения по дням недели · сохранённая история');rhythm.append(bars(week,['Пн','Вт','Ср','Чт','Пт','Сб','Вс']));target.append(rhythm);
}
function personalAnalytics(target){
  const d=state.overview,m=d.mine;
  target.append(overviewInsight(d,true));
  target.append(kpis([[d.summary.own,'Твоих сообщений',''],[m.starts,'Начатых разговоров','После паузы больше 4 часов'],
    [fmt(m.length_mean),'Средняя длина','Символов · подробная история'],[duration(m.voice_seconds),'Голосом',`${fmt(m.voice)} ${plural(m.voice,'голосовое','голосовых','голосовых')}`]]));
  const events=panel('Твои сообщения');events.append(rows([['Отредактировано',fmt(m.edits)],['Удалено',fmt(m.deleted)],['Голосовых без длительности',fmt(m.voice_missing)]]));
  target.append(events,coverage(d.coverage));
}
function rankingAnalytics(target){
  if(!state.overview)return;
  const items=[['total_messages','Все сообщения'],['peer_messages','От собеседника'],['voice','Голосовые'],['voice_seconds','Длительность'],['deleted','Удаления'],['own_deleted','Твои удаления']];
  const metric=compactChoice('Показатель рейтинга',items,state.rank,value=>{state.rank=value;state.overviewAt=0;load();},'ranking-metric');
  delete metric.querySelector('select').dataset.leadingIcon;
  metric.prepend(node('span','Показатель:','metric-label'));
  target.append(metric,node('p',rankComparisonNote(),'note rank-comparison'));
  if(state.period==='30' && !state.overview.rank_comparison?.available)target.append(button('Показать 7 дней',()=>{$('period-picker').value='7';$('period-picker').dispatchEvent(new Event('change'));},'comparison-action'));
  const chats=[...state.overview.chats].sort((a,b)=>(b[state.rank] || 0)-(a[state.rank] || 0));
  const visible=state.rankVisible || 10;
  const list=chatRows(chats,visible,state.rank,true);list.id='ranking-list';list.classList.add('ranking-list');target.append(list);
  for(const row of list.querySelectorAll('.ranked-row')){const position=row.querySelector('.rank-position')?.textContent;if(['#1','#2','#3'].includes(position))row.classList.add('podium-'+position.slice(1));}
  if(chats.length>visible || state.overview.pagination?.has_more){const more=button('Ещё собеседники',async()=>{
    more.disabled=true;more.setAttribute('aria-busy','true');more.firstChild.textContent='Загружаем…';const sequence=state.sequence;try{if(chats.length<=visible){const q=params();q.set('offset',state.overview.chats.length);const next=await api('/api/overview',q,state.controller.signal);if(sequence!==state.sequence)return;state.overview.chats.push(...next.chats);state.overview.pagination=next.pagination;}state.rankVisible=visible+10;render();document.querySelectorAll('.ranking-list .ranked-row')[visible]?.focus({preventScroll:true});}
    catch(error){more.disabled=false;more.removeAttribute('aria-busy');more.firstChild.textContent='Ещё собеседники';if(sequence===state.sequence && error.name!=='AbortError')status(error.message,true);}
  },'list-more');more.append(icon('caret-down'));more.setAttribute('aria-controls',list.id);target.append(more);}
}
function detailMedia(d){
  $('content').append(sideSelector());
  const media=panel('Медиа по типам','Количество и доля у выбранного автора');media.classList.add('media-panel');
  const value=m=>state.side==='o'?m.own:state.side==='p'?m.peer:m.total;
  const selected=d.media.filter(m=>value(m)>0),total=selected.reduce((sum,m)=>sum+value(m),0);
  const cards=node('div',undefined,'media-grid');cards.setAttribute('role','list');cards.setAttribute('aria-label','Типы медиа');
  const sort=compactChoice('Сортировка медиа',[
    ['desc','По количеству — от большего к меньшему','Количество ↓'],
    ['asc','По количеству — от меньшего к большему','Количество ↑'],
    ['name','По названию','Название А–Я']
  ],state.mediaSort || 'desc',value=>{state.mediaSort=value;paintMedia();},'media-sort');
  media.querySelector('.panel-head').append(sort);
  function paintMedia(){
    cards.replaceChildren();const sorted=[...selected].sort((a,b)=>{
      const byName=a.name.localeCompare(b.name,'ru');
      return state.mediaSort==='name'?byName:state.mediaSort==='asc'?value(a)-value(b) || byName:value(b)-value(a) || byName;
    });
    for(const m of sorted){
      const card=node('div',undefined,'media-row');card.setAttribute('role','listitem');card.dataset.count=value(m);card.dataset.name=m.name;
      // Only discretionary, linguistically meaningful hyphenation at enlarged text sizes.
      const label=node('span',m.name.replace('Видеосообщения','Видео\u00adсообщения'),'media-label');
      const amount=node('div',undefined,'media-amount');amount.append(node('strong',fmt(value(m))),node('small',pct(value(m),total)));
      const track=node('div',undefined,'media-track');const ratio=100*value(m)/Math.max(1,total);
      track.setAttribute('role','progressbar');track.setAttribute('aria-label',m.name);track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax','100');track.setAttribute('aria-valuenow',String(Math.round(ratio*10)/10));track.setAttribute('aria-valuetext',fmt(value(m))+' · '+pct(value(m),total));
      const fill=node('span');fill.style.width=ratio+'%';track.append(fill);card.append(label,amount,track);cards.append(card);
    }
    if(!selected.length)empty(cards,'Пока нет медиа','За этот период медиа не сохранены.');
  }
  paintMedia();media.append(cards);$('content').append(media);
  const durationPanel=panel('Голосовые и кружочки','Известная длительность · подробная история');
  for(const side of state.side==='both'?['o','p']:[state.side]){durationPanel.append(node('h3',side==='o'?'Ты':'Собеседник'),rows([
    ['Голосовые',duration(d.durations[side].voice.seconds)],['Кружочки',duration(d.durations[side].video_note.seconds)],
    ['Без длительности',fmt(d.durations[side].voice.missing+d.durations[side].video_note.missing)]]));}
  $('content').append(durationPanel);
  const words=panel('Частые слова',`${fmt(d.word_total)} слов · ${state.side==='both'?'оба автора':state.side==='o'?'твои слова':'слова собеседника'}`);
  const cloud=node('div',undefined,'word-chips');const max=Math.max(1,...d.words.map(w=>w.count));
  for(const w of d.words.slice(0,12)){const chip=button('',()=>showWords(w.word),'word-chip');chip.classList.toggle('frequent',w.count/max>.6);chip.append(node('span',w.word),node('strong',fmt(w.count)));chip.setAttribute('aria-label',`${w.word}: ${fmt(w.count)}. Открыть список слов`);cloud.append(chip);}
  if(!d.words.length)empty(cloud,'Пока нет слов','За этот период нет сохранённой статистики слов.');words.append(cloud);
  if(d.words.length)words.append(button(`Все слова · ${fmt(d.word_total)}`,()=>showWords()));
  $('content').append(words);
}
function showWords(highlight){
  const d=state.detail,area=node('div');const list=node('div',undefined,'word-list');
  for(const [i,w] of d.words.entries()){const row=node('div',undefined,'word-item');row.classList.toggle('word-highlight',w.word===highlight);row.append(node('span',String(i+1),'word-rank'),node('span',w.word),node('strong',fmt(w.count),'word-count'));list.append(row);}
  area.append(list,node('p',`Показано ${fmt(d.words.length)} из ${fmt(d.word_total)}`,'note'));
  if(d.words.length<d.word_total){const more=button('Загрузить ещё 50',async()=>{
    more.disabled=true;more.textContent='Загружаем…';
    try{const sequence=state.sequence,selected=state.selected,q=params();q.set('account',selected.account_id===0?'all':selected.account_id);q.set('side',state.side);q.set('section','words');q.set('page',state.wordPage+1);
      const next=await api(`/api/chats/${selected.chat_id}`,q,state.controller.signal);if(sequence!==state.sequence)return;state.wordPage++;d.words.push(...next.words);$('data-body').replaceChildren();populate();
    }catch(error){more.disabled=false;more.textContent='Повторить загрузку';area.append(node('p',error.message,'note'));}
  });area.append(more);}
  function populate(){if($('data-sheet').open){$('data-sheet').close();showWords(highlight);}}
  if($('data-sheet').open)$('data-sheet').close();openData('Все слова',area);
  if(highlight)area.querySelector('.word-highlight')?.scrollIntoView({block:'nearest'});
}

function overviewInsight(data,mine){
  const copy=node('p',undefined,'stat-insight'),c=mine?data.mine_comparison:data.comparison;
  const lines=[];
  if(c?.available && Number.isFinite(c.percent)){
    const period=state.period==='7'?'на прошлой неделе':'в прошлом периоде';
    lines.push(c.percent===0?(mine?'Ты пишешь столько же, сколько '+period+'.':'В чатах столько же сообщений, сколько '+period+'.'):(mine?'Ты пишешь':'В чатах сообщений')+` на ${Math.abs(c.percent).toLocaleString('ru-RU')}% ${c.percent>0?'больше':'меньше'}, чем ${period}.`);
  }
  if(mine){if(data.summary.messages)lines.push(`Твои сообщения — ${pct(data.summary.own,data.summary.messages)} всего общения.`);}
  else{
    const total=(data.hours || []).reduce((a,b)=>a+b,0),night=(data.hours || []).slice(0,6).reduce((a,b)=>a+b,0);
    if(total && night/total>=.25)lines.push(`Ночью чаты не спят: ${pct(night,total)} сообщений между 00:00 и 06:00.`);
    else if(total){const peak=Math.max(...data.hours);lines.push(`Самый активный час — ${String(data.hours.indexOf(peak)).padStart(2,'0')}:00.`);}
  }
  copy.textContent=lines.slice(0,2).join(' ');copy.hidden=!copy.textContent;return copy;
}
