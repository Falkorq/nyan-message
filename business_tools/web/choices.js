/* In-app choices keep touch, focus, and colors inside the Mini App. */
(() => {
  const widgets=new Map();let source=null;
  const sheet=node('dialog',undefined,'sheet choices-sheet');sheet.id='choices-sheet';
  const title=node('h2');title.id='choices-title';sheet.setAttribute('aria-labelledby',title.id);
  const head=node('div',undefined,'sheet-top');const close=iconButton('x','Закрыть выбор',()=>sheet.close());
  const list=node('div',undefined,'choice-list');list.setAttribute('role','listbox');head.append(title,close);sheet.append(head,list);document.body.append(sheet);
  function label(select){
    const copy=select.labels?.[0]?.cloneNode(true);copy?.querySelectorAll('select,small,.choice-trigger,.choice-segments').forEach(el=>el.remove());
    return select.getAttribute('aria-label') || copy?.textContent.trim() || 'Выбери';
  }
  function choose(select,value){
    select.value=value;select.dispatchEvent(new Event('input',{bubbles:true}));select.dispatchEvent(new Event('change',{bubbles:true}));refresh();
  }
  function show(select,trigger){
    source=trigger;title.textContent=label(select);list.replaceChildren();list.setAttribute('aria-label',title.textContent);
    for(const option of select.options){
      if(option.hidden)continue;
      const b=button('',()=>{choose(select,option.value);sheet.close();},'choice-option');
      b.append(node('span',option.textContent),icon(option.selected?'check':'caret-right'));
      b.setAttribute('role','option');b.setAttribute('aria-selected',String(option.selected));b.disabled=option.disabled;
      list.append(b);
    }
    trigger.setAttribute('aria-expanded','true');sheet.showModal();syncBackButton();document.body.classList.add('sheet-open');
    (list.querySelector('[aria-selected=true]') || list.querySelector('button'))?.focus();
  }
  sheet.addEventListener('close',()=>{source?.setAttribute('aria-expanded','false');source?.focus();if(!document.querySelector('dialog[open]'))document.body.classList.remove('sheet-open');syncBackButton();});
  list.addEventListener('keydown',e=>{
    const buttons=Array.from(list.querySelectorAll('button:not(:disabled)'));let i=buttons.indexOf(document.activeElement);
    if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){e.preventDefault();i=e.key==='Home'?0:e.key==='End'?buttons.length-1:(i+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length;buttons[i]?.focus();}
  });
  sheet.addEventListener('click',e=>{if(e.target===sheet){const r=sheet.getBoundingClientRect();if(e.clientY<r.top || e.clientX<r.left || e.clientX>r.right)sheet.close();}});
  function refresh(){
    document.querySelectorAll('select:not([hidden])').forEach(select=>{
      if(!widgets.has(select)){
        const segmented=select.dataset.choiceLayout==='segments';
        const widget=node(segmented?'div':'button',undefined,segmented?'choice-segments':'choice-trigger');
        if(!segmented){widget.type='button';widget.setAttribute('aria-haspopup','listbox');widget.setAttribute('aria-expanded','false');widget.onclick=()=>show(select,widget);if(select.dataset.compact)widget.classList.add('compact-trigger');}
        select.classList.add('native-choice-source');select.tabIndex=-1;select.setAttribute('aria-hidden','true');select.after(widget);
        select.addEventListener('change',refresh);widgets.set(select,{widget,segmented,signature:null});
      }
      const item=widgets.get(select),signature=Array.from(select.options).map(o=>o.value+'|'+o.textContent+'|'+o.selected).join(';')+'|'+select.disabled;
      if(item.signature===signature)return;item.signature=signature;
      if(item.segmented){
        const options=Array.from(select.options),structure=options.map(o=>o.value+'|'+o.textContent).join(';');
        item.widget.setAttribute('role','group');item.widget.setAttribute('aria-label',label(select));
        if(item.structure!==structure){
          item.widget.replaceChildren();
          item.widget.style.setProperty('--segment-count',options.length);
          item.widget.append(node('span',undefined,'segment-indicator'));
          for(const o of options)item.widget.append(button(o.textContent,()=>choose(select,o.value)));
          item.structure=structure;
        }
        const buttons=Array.from(item.widget.querySelectorAll('button'));
        buttons.forEach((b,i)=>{b.disabled=select.disabled || options[i].disabled;b.setAttribute('aria-pressed',String(options[i].selected));});
        const index=Math.max(0,options.findIndex(o=>o.selected)),indicator=item.widget.querySelector('.segment-indicator'),active=buttons[index];
        if(indicator && active){
          item.place=()=>{
            if(!indicator.isConnected || !active.isConnected)return;
            indicator.style.width=active.offsetWidth+'px';indicator.style.height=active.offsetHeight+'px';
            indicator.style.transform=`translate(${active.offsetLeft}px,${active.offsetTop}px)`;
          };
          requestAnimationFrame(item.place);
          if(!item.observer){item.observer=new ResizeObserver(()=>item.place?.());item.observer.observe(item.widget);}
        }
      }else{
        item.widget.disabled=select.disabled;item.widget.setAttribute('aria-label',label(select));
        const option=select.selectedOptions[0];
        item.widget.replaceChildren(node('span',option?.dataset.shortLabel || option?.textContent || 'Выбери'),icon('caret-down'));
        if(select.dataset.leadingIcon)item.widget.prepend(icon(select.dataset.leadingIcon));
        if(select.dataset.compact)item.widget.setAttribute('aria-label',label(select)+': '+option?.textContent);
        if(select.getAttribute('aria-describedby'))item.widget.setAttribute('aria-describedby',select.getAttribute('aria-describedby'));
      }
    });
    for(const [select,{widget}] of widgets){if(!select.isConnected){widget.remove();widgets.delete(select);}}
  }
  window.NyanChoices={refresh};refresh();
  new MutationObserver(refresh).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['disabled','selected']});
})();
