'use strict';
(() => {
  if (window.Telegram?.WebApp?.initData) {
    location.replace('/app' + location.search + (location.hash || '#chats'));
    return;
  }

  const byId = id => document.getElementById(id);
  const drawer = byId('mobile-drawer');
  const toggle = byId('menu-toggle');
  if (typeof drawer.showModal === 'function') {
    toggle.hidden = false;
    toggle.addEventListener('click', () => {
      drawer.showModal();
      toggle.setAttribute('aria-expanded', 'true');
    });
    drawer.addEventListener('close', () => toggle.setAttribute('aria-expanded', 'false'));
    drawer.querySelector('.drawer-close').addEventListener('click', () => drawer.close());
    drawer.querySelectorAll('a').forEach(link => link.addEventListener('click', () => drawer.close()));
    drawer.addEventListener('click', event => {
      if (event.target !== drawer) return;
      const rect = drawer.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) drawer.close();
    });
    matchMedia('(min-width: 901px)').addEventListener('change', e => {
      if (e.matches) drawer.close();
    });
  }

  // The two captions change only between animation cycles. Pausing CSS freezes the whole scene.
  const scene = document.querySelector('.live-scene');
  const motion = document.querySelector('.motion-toggle');
  const prefersStill = matchMedia('(prefers-reduced-motion: reduce)');
  const setMotion = paused => {
    document.body.classList.toggle('paused', paused);
    motion.setAttribute('aria-label', paused ? 'Включить анимацию' : 'Приостановить анимацию');
  };
  motion.hidden = prefersStill.matches;
  prefersStill.addEventListener('change', e => {
    motion.hidden = e.matches;
    setMotion(false);
  });
  motion.addEventListener('click', () => setMotion(!document.body.classList.contains('paused')));
  scene.addEventListener('animationiteration', e => {
    if (e.animationName !== 'notify') return;
    const edited = scene.classList.toggle('edited');
    byId('live-text').textContent = edited ? 'Давай в 20:00?' : 'Я скучаю по тебе';
    byId('event-title').textContent = edited ? 'изменено' : 'удалено';
    byId('event-detail').textContent = edited ? 'Было в 19:00' : 'Я скучаю по тебе';
  });

  // Keep the decorative layers still when the introduction is off screen.
  const intro = document.querySelector('.intro');
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(([entry]) => {
      intro.classList.toggle('offscreen', !entry.isIntersecting);
    }).observe(intro);
  }
  if (matchMedia('(hover: hover) and (pointer: fine)').matches) {
    const stage = intro.querySelector('.art-stage');
    intro.addEventListener('pointermove', e => {
      if (prefersStill.matches || document.body.classList.contains('paused')) return;
      const rect = intro.getBoundingClientRect();
      stage.style.setProperty('--x', ((e.clientX / rect.width - .5) * 30) + 'px');
      stage.style.setProperty('--y', (((e.clientY - rect.top) / rect.height - .5) * 24) + 'px');
    });
    intro.addEventListener('pointerleave', () => {
      stage.style.removeProperty('--x');
      stage.style.removeProperty('--y');
    });
  }

  const reducedMotion = () => prefersStill.matches || document.body.classList.contains('paused');
  const tablist = document.querySelector('.carousel-tabs');
  const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
  const panels = tabs.map(tab => byId(tab.getAttribute('aria-controls')));
  const deck = document.querySelector('.feature-deck');
  let selectedTab = 0;
  let switching = [];
  function selectTab(index, direction = Math.sign(index - selectedTab)) {
    const before = panels[selectedTab];
    const after = panels[index];
    const animate = before !== after && !reducedMotion() && typeof after.animate === 'function';
    switching.forEach(animation => animation.cancel());
    switching = [];
    tabs.forEach((tab, i) => {
      tab.setAttribute('aria-selected', String(i === index));
      tab.tabIndex = i === index ? 0 : -1;
      panels[i].classList.remove('leaving');
      panels[i].inert = i !== index;
      panels[i].hidden = i !== index && !(animate && panels[i] === before);
    });
    selectedTab = index;
    if (!animate) return;
    before.classList.add('leaving');
    const timing = { duration: 470, easing: 'cubic-bezier(.2,.78,.2,1)' };
    const exit = before.animate([
      { transform: 'none', opacity: 1 },
      { transform: 'translateX(' + (-direction * 24) + '%) scale(.89)', opacity: 0 },
    ], { ...timing, fill: 'forwards' });
    const enter = after.animate([
      { transform: 'translateX(' + (direction * 94) + '%) scale(.97)', opacity: .55 },
      { transform: 'none', opacity: 1 },
    ], timing);
    switching = [exit, enter];
    exit.onfinish = () => {
      if (!switching.includes(exit)) return;
      before.hidden = true;
      before.classList.remove('leaving');
      exit.cancel();
      switching = [];
    };
  }
  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => selectTab(i));
    tab.addEventListener('keydown', event => {
      const destinations = {
        ArrowLeft: (i - 1 + tabs.length) % tabs.length,
        ArrowRight: (i + 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
      };
      const index = destinations[event.key];
      if (!Number.isInteger(index)) return;
      event.preventDefault();
      selectTab(index, event.key === 'ArrowLeft' ? -1 : 1);
      tabs[index].focus();
    });
  });
  selectTab(0);
  tablist.hidden = false;
  deck.classList.add('is-ready');

  // Vertical movement belongs to the browser. Swipes never take over form controls.
  let swipe;
  deck.addEventListener('pointerdown', event => {
    swipe = event.pointerType === 'touch' && event.isPrimary &&
      !event.target.closest('input,button,label,a') ? { x: event.clientX, y: event.clientY } : null;
  });
  deck.addEventListener('pointercancel', () => { swipe = null; });
  deck.addEventListener('pointerup', event => {
    if (!swipe) return;
    const dx = event.clientX - swipe.x;
    const dy = event.clientY - swipe.y;
    swipe = null;
    if (Math.abs(dx) < 45 || Math.abs(dx) < Math.abs(dy) * 1.6) return;
    const direction = dx < 0 ? 1 : -1;
    selectTab((selectedTab + direction + tabs.length) % tabs.length, direction);
  });

  const siteHeader = document.querySelector('.home-header');
  const progressBar = document.querySelector('.page-progress');
  const rail = document.querySelector('.scroll-rail');
  const railLinks = Array.from(rail.querySelectorAll('a'));
  const sections = railLinks.map(link => link.hash === '#top' ? intro : byId(link.hash.slice(1)));
  const studio = byId('features');
  const story = byId('story');
  const stage = story.querySelector('.story-stage');
  const shell = story.querySelector('.story-shell');
  const storyCards = Array.from(story.querySelectorAll('.story-card'));
  const chatTime = story.querySelector('.last-bubble b');
  const chatStamp = story.querySelector('.last-bubble time');
  const controls = story.querySelector('.story-controls');
  const buttons = Array.from(controls.querySelectorAll('button'));
  const number = story.querySelector('.stat-chart strong');
  const finalCount = number.textContent;
  const total = Number(finalCount.replace(/\D/g, ''));
  const formatter = new Intl.NumberFormat('ru-RU');
  const outro = byId('start');
  const route = byId('flight-path');
  const routeLength = route.getTotalLength();
  const airplane = document.querySelector('.airplane');
  let flightPosition = -1;
  function fly(progress) {
    if (flightPosition === progress) return;
    flightPosition = progress;
    const distance = routeLength * progress;
    const point = route.getPointAtLength(distance);
    const ahead = route.getPointAtLength(Math.min(routeLength, distance + 1));
    const angle = Math.atan2(ahead.y - point.y, ahead.x - point.x) * 180 / Math.PI;
    airplane.setAttribute('transform', 'translate(' + point.x + ' ' + point.y + ') rotate(' +
      (progress === 1 ? 0 : angle + 40) + ')');
    set(byId('more'), '--flight', progress);
  }
  const clamp = value => Math.max(0, Math.min(1, value));
  const smooth = t => t * t * (3 - 2 * t);
  const between = (p, start, end) => smooth(clamp((p - start) / (end - start)));
  const set = (node, prop, n) => {
    const value = n.toFixed(4);
    if (node.style.getPropertyValue(prop) !== value) node.style.setProperty(prop, value);
  };
  let chapter = -1;
  let currentAnchor = -1;
  let previousY = scrollY;
  let frame = 0;
  let pinned = false;

  function showChapter(index) {
    if (chapter === index) return;
    chapter = index;
    story.dataset.step = index;
    storyCards.forEach((card, i) => {
      card.classList.toggle('is-active', i === index);
      card.classList.toggle('past', i < index);
      card.setAttribute('aria-hidden', String(i !== index));
      buttons[i].setAttribute('aria-pressed', String(i === index));
    });
  }
  story.classList.add('enhanced');
  controls.hidden = false;
  showChapter(0);
  buttons.forEach((button, index) => button.addEventListener('click', () => {
    if (!pinned) {
      showChapter(index);
      return;
    }
    const range = story.offsetHeight - stage.offsetHeight;
    const target = scrollY + story.getBoundingClientRect().top + range * [.035, .5, .975][index];
    scrollTo({ top: target, behavior: 'smooth' });
  }));

  function paintScroll() {
    frame = 0;
    const y = Math.max(0, scrollY);
    const vh = innerHeight;
    const max = Math.max(1, document.documentElement.scrollHeight - vh);
    const boxes = sections.map(section => section.getBoundingClientRect());
    const [heroBox, storyBox, demoBox, connectBox, pricingBox] = boxes;
    const endBox = boxes[boxes.length - 1];
    const stageHeight = stage.offsetHeight;
    const still = reducedMotion();
    const anchor = y >= max - 2 ? sections.length - 1 :
      Math.max(0, boxes.reduce((last, rect, i) => rect.top <= vh * .48 ? i : last, 0));

    if (currentAnchor !== anchor) {
      currentAnchor = anchor;
      railLinks.forEach((link, i) => {
        link.classList.toggle('is-active', i === anchor);
        if (i === anchor) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
      rail.classList.toggle('on-light', sections[anchor].matches('.light,.scroll-story'));
    }
    document.body.classList.toggle('has-scroll-state', y > 24);
    siteHeader.classList.toggle('is-scrolled', y > 24);
    if (y < 140 || y < previousY - 6 || drawer.open || still) siteHeader.classList.remove('is-hidden');
    else if (y > previousY + 8) siteHeader.classList.add('is-hidden');
    if (Math.abs(y - previousY) > 8 || y === 0) previousY = y;
    set(progressBar, '--page-progress', clamp(y / max));
    intro.classList.toggle('scrolled', y > 80);
    if (still) return;
    if (pinned && storyBox.top <= 0 && storyBox.bottom >= stageHeight && innerWidth <= 760 && stageHeight < 720) {
      siteHeader.classList.add('is-hidden');
    }

    if (heroBox.bottom >= -40) set(intro, '--travel', clamp(y / (heroBox.height * .82)));
    if (demoBox.top < vh + 80 && demoBox.bottom > -80) {
      set(studio, '--unfold', between(1 - demoBox.top / vh, .07, .79));
    }
    if (pinned && storyBox.bottom >= -80 && storyBox.top <= vh + 80) {
      // Read the height of the stable small viewport so mobile toolbars cannot shift a chapter.
      const progress = clamp(-storyBox.top / Math.max(1, storyBox.height - stageHeight));
      const arrival = between(1 - storyBox.top / stageHeight, .08, .97);
      const growth = between(progress, .61, .88);
      const revised = arrival >= .88;
      const time = revised ? '20:00' : '19:00';
      if (chatTime.textContent !== time) {
        chatTime.textContent = time;
        chatStamp.textContent = revised ? 'изм. 18:42' : '18:41';
      }
      set(story, '--arrival', arrival);
      set(story, '--revision', between(arrival, .74, 1));
      set(story, '--story-progress', progress);
      set(story, '--edit', between(progress, .14, .39));
      set(story, '--stats', between(progress, .55, .79));
      set(story, '--grow', growth);
      showChapter(progress < .265 ? 0 : progress < .67 ? 1 : 2);
      const value = growth === 1 ? finalCount : formatter.format(Math.round(total * growth));
      if (number.textContent !== value) number.textContent = value;
    }
    if (connectBox.top < vh + 80 && connectBox.bottom > -80) {
      fly(between(1 - connectBox.top / vh, .16, .98));
    }
    if (pricingBox.top < vh + 80 && pricingBox.bottom > -80) {
      set(byId('pricing'), '--glint', between(1 - pricingBox.top / vh, .27, 1.13));
    }
    if (endBox.top <= vh + 80 && endBox.bottom > -80) {
      set(outro, '--goodbye', between(1 - endBox.top / vh, 0, Math.min(.56, endBox.height / vh)));
    }
  }
  function queueScroll() {
    if (!frame) frame = requestAnimationFrame(paintScroll);
  }
  function sizeStory() {
    // Keep short or zoomed windows navigable as a compact, manually switchable demo.
    const fits = matchMedia('(min-height: 560px) and (max-width: 760px), (min-width: 761px) and (min-height: 631px)').matches;
    pinned = !reducedMotion() && fits && CSS.supports('height', '100svh');
    story.classList.toggle('pinned', pinned);
    if (pinned && shell.offsetHeight > stage.offsetHeight - 16) {
      pinned = false;
      story.classList.remove('pinned');
    }
    if (!pinned) {
      number.textContent = finalCount;
      chatTime.textContent = '20:00';
      chatStamp.textContent = 'изм. 18:42';
    }
    queueScroll();
  }
  addEventListener('scroll', queueScroll, { passive: true });
  addEventListener('resize', sizeStory, { passive: true });
  addEventListener('pageshow', sizeStory);
  if ('ResizeObserver' in window) new ResizeObserver(queueScroll).observe(document.body);
  document.fonts.ready.then(sizeStory);
  sizeStory();

  const revealTargets = document.querySelectorAll('.connect li,.plan,.faq-item,.last-copy');
  if ('IntersectionObserver' in window && !reducedMotion()) {
    const reveal = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-ready-to-show');
        entry.target.classList.remove('is-waiting');
        reveal.unobserve(entry.target);
      }
    }, { rootMargin: '0px 0px -5% 0px' });
    for (const target of revealTargets) {
      target.classList.add('is-waiting');
      if (target.matches('.pro,.connect li:nth-child(2)')) target.style.setProperty('--delay', '.09s');
      reveal.observe(target);
    }
  }
  function syncMotion() {
    if (reducedMotion()) {
      fly(1);
      selectTab(selectedTab);
      revealTargets.forEach(target => target.classList.remove('is-waiting'));
    }
    sizeStory();
  }
  motion.addEventListener('click', syncMotion);
  prefersStill.addEventListener('change', syncMotion);


  // Examples use local sample data only, including the search field.
  const meeting = byId('meeting');
  const bubble = panels[0].querySelector('.bubble');
  const deleted = panels[0].querySelector('.deleted-label');
  const edit = byId('demo-edit');
  const remove = byId('demo-delete');
  const reset = byId('demo-reset');
  const result = byId('demo-result');
  const hint = result.textContent;

  const chatDemo = panels[0].querySelector('.chat-demo');
  function presentEvent() {
    chatDemo.classList.add('has-event');
    if (!reducedMotion() && typeof chatDemo.animate === 'function') {
      chatDemo.querySelector('.demo-feedback').animate([
        { transform: 'translateY(12px) scale(.94)' },
        { transform: 'translateY(-2px) scale(1.012)', offset: .68 },
        { transform: 'none' },
      ], { duration: 390, easing: 'ease-out' });
    }
  }
  function resetDemo() {
    chatDemo.classList.remove('has-event');
    meeting.textContent = '19:00';
    bubble.hidden = edit.disabled = remove.disabled = false;
    deleted.hidden = reset.disabled = true;
    result.textContent = hint;
  }
  document.querySelector('.watch').addEventListener('click', () => {
    selectTab(0);
    resetDemo();
  });
  edit.addEventListener('click', () => {
    const was = bubble.textContent;
    meeting.textContent = meeting.textContent === '19:00' ? '20:00' : '19:00';
    result.textContent = 'Было «' + was + '»\nСтало «' + bubble.textContent + '»';
    reset.disabled = false;
    presentEvent();
  });
  remove.addEventListener('click', () => {
    bubble.hidden = edit.disabled = remove.disabled = true;
    deleted.hidden = reset.disabled = false;
    result.textContent = 'Сообщение удалено.\nАня написала «' + bubble.textContent + '»';
    presentEvent();
    reset.focus({ preventScroll: true });
  });
  reset.addEventListener('click', () => {
    resetDemo();
    edit.focus({ preventScroll: true });
  });

  const bars = Array.from(document.querySelectorAll('.week button'));
  const graph = document.querySelector('.graph-count');
  const count = graph.querySelector('strong');
  const label = graph.querySelector('span');
  const weekTotal = count.textContent;
  const weekTitle = label.textContent;
  function showDay(selected) {
    bars.forEach(bar => bar.setAttribute('aria-pressed', String(bar === selected)));
    count.textContent = selected ? selected.dataset.count : weekTotal;
    label.textContent = selected ? 'за день · ' + selected.textContent : weekTitle;
  }
  const max = Math.max(...bars.map(bar => Number(bar.dataset.count)));
  const statBars = story.querySelectorAll('.stat-bars i');
  bars.forEach((bar, i) => {
    bar.style.setProperty('--height', bar.dataset.count / max);
    statBars[i].style.setProperty('--height', bar.dataset.count / max);
    statBars[i].style.setProperty('--offset', i / 12);
    bar.addEventListener('click', () => showDay(bar.getAttribute('aria-pressed') === 'true' ? null : bar));
  });
  byId('week-reset').addEventListener('click', () => showDay(null));

  const search = document.querySelector('.demo-search input');
  const rows = Array.from(document.querySelectorAll('.search-results p'), row => {
    const text = row.querySelector('span');
    return { row, text, original: text.textContent };
  });
  search.addEventListener('input', () => {
    const query = search.value.trim().toLowerCase();
    let matches = 0;
    rows.forEach(({ row, text, original }) => {
      const index = original.toLowerCase().indexOf(query);
      row.hidden = index === -1;
      if (row.hidden) return;
      matches++;
      if (!query) {
        text.textContent = original;
        return;
      }
      const mark = document.createElement('mark');
      mark.textContent = original.slice(index, index + query.length);
      text.replaceChildren(original.slice(0, index), mark, original.slice(index + query.length));
    });
    document.querySelector('.search-results div').hidden = matches !== 0;
  });
  byId('hide-names').addEventListener('change', e => {
    byId('recap-names').textContent = e.target.checked ? 'Моя переписка' : 'Аня и Макс';
  });
})();
