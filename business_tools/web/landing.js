'use strict';
(() => {
  // If opened inside Telegram Mini App with live initData, hand off immediately to /app.
  if (window.Telegram?.WebApp?.initData) {
    location.replace('/app' + (location.search || '') + (location.hash || '#chats'));
    return;
  }

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');

  // Mobile fullscreen drawer with focus management.
  const toggle = document.getElementById('menu-toggle');
  const drawer = document.getElementById('mobile-drawer');
  const closeBtn = document.getElementById('drawer-close');
  let lastFocus = null;

  function openDrawer() {
    if (!drawer) return;
    lastFocus = document.activeElement;
    drawer.hidden = false;
    toggle?.setAttribute('aria-expanded', 'true');
    document.body.style.overflow = 'hidden';
    closeBtn?.focus();
  }
  function closeDrawer() {
    if (!drawer || drawer.hidden) return;
    drawer.hidden = true;
    toggle?.setAttribute('aria-expanded', 'false');
    document.body.style.overflow = '';
    if (lastFocus instanceof HTMLElement) lastFocus.focus();
  }
  toggle?.addEventListener('click', openDrawer);
  closeBtn?.addEventListener('click', closeDrawer);
  drawer?.querySelectorAll('a').forEach(link => link.addEventListener('click', closeDrawer));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });

  // Showcase interactive carousel with keyboard tab navigation.
  const tabs = Array.from(document.querySelectorAll('.carousel-tabs [role=tab]'));
  const dots = Array.from(document.querySelectorAll('.carousel-dots .dot'));
  const track = document.getElementById('carousel-track');
  let active = 0;

  function selectSlide(index) {
    active = (index + tabs.length) % tabs.length;
    if (track) track.style.transform = `translateX(-${active * 100}%)`;
    tabs.forEach((tab, i) => {
      tab.setAttribute('aria-selected', String(i === active));
      tab.tabIndex = i === active ? 0 : -1;
    });
    dots.forEach((dot, i) => dot.classList.toggle('active', i === active));
  }
  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => selectSlide(i));
    tab.addEventListener('keydown', e => {
      if (e.key === 'ArrowRight') { e.preventDefault(); selectSlide(i + 1); tabs[active].focus(); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); selectSlide(i - 1); tabs[active].focus(); }
    });
  });
  dots.forEach((dot, i) => dot.addEventListener('click', () => selectSlide(i)));
  if (tabs.length) selectSlide(0);

  // Floating subtle pastel icons on hero canvas (single static frame when reduced-motion).
  const canvas = document.getElementById('hero-canvas');
  if (canvas && canvas.getContext) {
    const ctx = canvas.getContext('2d');
    const items = Array.from({ length: 14 }, (_, i) => ({
      x: (i * 0.173 + 0.07) % 1,
      y: (i * 0.291 + 0.09) % 1,
      r: 16 + (i % 4) * 7,
      dx: ((i % 2 ? 1 : -1) * (0.00012 + (i % 3) * 0.00005)),
      dy: ((i % 3 ? -1 : 1) * (0.0001 + (i % 4) * 0.00004)),
      kind: i % 3,
      angle: (i * 0.7) % (Math.PI * 2),
    }));
    let raf = 0;
    function resize() {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.floor(rect.width * dpr));
      canvas.height = Math.max(1, Math.floor(rect.height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function drawIcon(x, y, r, kind, angle) {
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(angle);
      ctx.fillStyle = '#F3EEFF';
      if (kind === 0) {
        ctx.beginPath();
        ctx.roundRect(-r, -r * 0.75, r * 2, r * 1.5, r * 0.45);
        ctx.fill();
      } else if (kind === 1) {
        ctx.beginPath();
        ctx.arc(0, 0, r * 0.82, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.beginPath();
        ctx.roundRect(-r * 0.85, -r * 0.85, r * 1.7, r * 1.7, r * 0.4);
        ctx.fill();
      }
      ctx.restore();
    }
    function frame(step) {
      const w = canvas.clientWidth, h = canvas.clientHeight;
      ctx.clearRect(0, 0, w, h);
      for (const it of items) {
        if (step) {
          it.x = (it.x + it.dx + 1) % 1;
          it.y = (it.y + it.dy + 1) % 1;
          it.angle += 0.0012;
        }
        drawIcon(it.x * w, it.y * h, it.r, it.kind, it.angle);
      }
      if (step && !reduced.matches) raf = requestAnimationFrame(() => frame(true));
    }
    resize();
    frame(!reduced.matches);
    window.addEventListener('resize', () => { resize(); frame(false); });
    reduced.addEventListener('change', () => {
      cancelAnimationFrame(raf);
      frame(!reduced.matches);
    });
  }
})();
