'use strict';
(() => {
  const page = document.body.dataset.sitePage;
  const $ = id => document.getElementById(id);
  let csrfToken = '';

  function safeNext() {
    const raw = new URLSearchParams(location.search).get('next') || '/app';
    return raw.startsWith('/') && !raw.startsWith('//') ? raw : '/app';
  }

  async function parseJson(response) {
    try { return await response.json(); }
    catch { throw Error(`Сервис вернул некорректный ответ (HTTP ${response.status}).`); }
  }

  async function apiFetch(url, options = {}) {
    const headers = Object.assign({ Accept: 'application/json' }, options.headers || {});
    if (options.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
    if (csrfToken && options.method && options.method !== 'GET') headers['X-CSRF-Token'] = csrfToken;
    const response = await fetch(url, Object.assign({ cache: 'no-store', credentials: 'same-origin' }, options, { headers }));
    const data = await parseJson(response);
    if (!response.ok) throw Object.assign(Error(data?.error || `Ошибка запроса (HTTP ${response.status}).`), { code: data?.code, status: response.status });
    return data;
  }

  function formatDate(ts) {
    if (!ts) return '';
    return new Date(ts * 1000).toLocaleDateString('ru-RU', {
      timeZone: 'Europe/Moscow', day: 'numeric', month: 'long', year: 'numeric',
    });
  }

  // ==================== /login ====================
  if (page === 'login') {
    const feedback = $('auth-feedback');
    const showError = msg => { feedback.textContent = msg || ''; feedback.hidden = !msg; };
    const tabs = Array.from(document.querySelectorAll('[data-auth-tab]'));
    let pollTimer = 0;

    function selectTab(name) {
      showError('');
      tabs.forEach(t => t.setAttribute('aria-selected', String(t.dataset.authTab === name)));
      $('auth-panel-telegram').hidden = name !== 'telegram';
      $('auth-panel-email').hidden = name !== 'email';
    }
    tabs.forEach(t => t.addEventListener('click', () => selectTab(t.dataset.authTab)));

    async function initLogin() {
      try {
        const me = await apiFetch('/api/auth/me');
        csrfToken = me.csrf_token || '';
        if (me.authenticated) {
          location.replace(safeNext());
          return;
        }
        if (!me.smtp_configured) $('email-smtp-note').hidden = false;
        if (me.telegram_login_enabled && me.bot_username) {
          window.onTelegramAuth = async user => {
            showError('');
            try {
              await apiFetch('/api/auth/telegram/widget', { method: 'POST', body: JSON.stringify(user) });
              location.replace(safeNext());
            } catch (err) { showError(err.message); }
          };
          const slot = $('tg-widget-slot');
          const script = document.createElement('script');
          script.async = true;
          script.src = 'https://telegram.org/js/telegram-widget.js?22';
          script.setAttribute('data-telegram-login', me.bot_username);
          script.setAttribute('data-size', 'large');
          script.setAttribute('data-radius', '14');
          script.setAttribute('data-onauth', 'onTelegramAuth(user)');
          script.setAttribute('data-request-access', 'write');
          slot.replaceChildren(script);
          $('tg-widget-wrap').hidden = false;
        }
      } catch (err) { showError(err.message); }
    }

    $('tg-bot-login-btn')?.addEventListener('click', async () => {
      clearTimeout(pollTimer);
      showError('');
      const btn = $('tg-bot-login-btn');
      btn.disabled = true;
      try {
        const data = await apiFetch('/api/auth/telegram/start', { method: 'POST' });
        if (!data.bot_url) throw Error('Имя бота не настроено на сервере (BOT_USERNAME).');
        $('tg-bot-open-link').href = data.bot_url;
        $('tg-bot-status').textContent = 'Открой бота и нажми «Подтвердить вход» — эта страница обновится сама.';
        $('tg-bot-challenge').hidden = false;
        window.open(data.bot_url, '_blank', 'noopener');
        const poll = async () => {
          try {
            const res = await apiFetch('/api/auth/telegram/poll?token=' + encodeURIComponent(data.token));
            if (res.status === 'authenticated') { location.replace(safeNext()); return; }
            if (res.status === 'denied') { $('tg-bot-status').textContent = 'Вход отменён в Telegram.'; btn.disabled = false; return; }
            if (res.status === 'expired' || res.status === 'consumed') { $('tg-bot-status').textContent = 'Ссылка устарела. Нажми кнопку выше для новой.'; btn.disabled = false; return; }
            pollTimer = setTimeout(poll, 2000);
          } catch (err) {
            showError(err.message);
            btn.disabled = false;
          }
        };
        pollTimer = setTimeout(poll, 2000);
      } catch (err) {
        showError(err.message);
        btn.disabled = false;
      }
    });

    let pendingEmail = '';
    $('email-login-start-form')?.addEventListener('submit', async e => {
      e.preventDefault();
      showError('');
      const email = $('login-email').value.trim();
      const btn = $('email-login-send');
      btn.disabled = true;
      try {
        await apiFetch('/api/auth/email/login/start', { method: 'POST', body: JSON.stringify({ email }) });
        pendingEmail = email;
        $('email-login-start-form').hidden = true;
        $('email-login-verify-form').hidden = false;
        $('login-code').focus();
      } catch (err) { showError(err.message); }
      finally { btn.disabled = false; }
    });

    $('email-login-back')?.addEventListener('click', () => {
      $('email-login-verify-form').hidden = true;
      $('email-login-start-form').hidden = false;
      $('login-email').focus();
    });

    $('email-login-verify-form')?.addEventListener('submit', async e => {
      e.preventDefault();
      showError('');
      const btn = $('email-login-confirm');
      btn.disabled = true;
      try {
        await apiFetch('/api/auth/email/login/verify', {
          method: 'POST',
          body: JSON.stringify({ email: pendingEmail, code: $('login-code').value.trim() }),
        });
        location.replace(safeNext());
      } catch (err) { showError(err.message); }
      finally { btn.disabled = false; }
    });

    initLogin();
  }

  // ==================== /pay ====================
  if (page === 'pay') {
    const errBox = $('pay-error');
    const showError = msg => { errBox.textContent = msg || ''; errBox.hidden = !msg; };
    let pollTimer = 0;
    let currentStatus = null;

    function renderMembership(m) {
      const pro = m.plan === 'pro';
      const statusText = m.complimentary
        ? 'Pro · по приглашению'
        : pro && m.pro_until
          ? 'Pro до ' + formatDate(m.pro_until)
          : pro ? 'Pro' : 'Free';
      $('pay-account-status').textContent = statusText + (m.test_mode ? ' · тест' : '');
      $('pay-account-note').textContent = m.complimentary
        ? 'У твоего аккаунта бессрочный Pro.'
        : pro ? 'При продлении 30 дней добавятся к оставшемуся сроку.'
          : 'После оплаты Pro откроется сразу в боте и на сайте.';
    }

    function renderOrder(order) {
      clearTimeout(pollTimer);
      $('pay-active-order').hidden = false;
      const done = Boolean(order.credited_at) || order.status === 'paid';
      const dead = ['expired', 'cancelled', 'failed'].includes(order.status);
      $('order-title').textContent = done ? 'Оплата подтверждена · Pro включён' : dead ? 'Счёт недействителен' : 'Счёт готов к оплате';
      $('order-meta').textContent = `${order.provider_label} · ${order.buyer_amount} ${order.currency} · заказ ${order.id}`;
      const payLink = $('order-pay-link');
      payLink.hidden = done || dead || !order.pay_url;
      if (order.pay_url) payLink.href = order.pay_url;
      $('order-check-btn').hidden = done || dead;
      $('order-check-btn').onclick = () => checkOrder(order.id);
      $('order-status-note').textContent = done
        ? 'Доступ Pro активен. Можешь сразу открыть статистику на сайте или вернуться в бота.'
        : dead ? 'Создай новый счёт, выбрав способ оплаты выше.'
          : 'Проверяем статус оплаты автоматически каждые 5 секунд…';
      if (!done && !dead) pollTimer = setTimeout(() => checkOrder(order.id, true), 5000);
    }

    async function checkOrder(orderId, auto = false) {
      try {
        const res = await apiFetch(`/api/billing/orders/${encodeURIComponent(orderId)}/check`, { method: 'POST' });
        if (res.membership) renderMembership(res.membership);
        if (res.order) renderOrder(res.order);
      } catch (err) {
        if (!auto) showError(err.message);
      }
    }

    function renderRecent(orders) {
      const wrap = $('pay-orders-wrap');
      const list = $('pay-orders-list');
      list.replaceChildren();
      if (!orders || !orders.length) { wrap.hidden = true; return; }
      wrap.hidden = false;
      for (const o of orders) {
        const row = document.createElement('div');
        row.className = 'order-row';
        const info = document.createElement('div');
        const strong = document.createElement('strong');
        strong.textContent = `${o.provider_label} · ${o.buyer_amount} ${o.currency} · ${o.status}`;
        const code = document.createElement('code');
        code.textContent = ' ' + o.id;
        info.append(strong, code);
        row.append(info);
        if (!o.credited_at && ['active', 'creating'].includes(o.status)) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'plan-btn plan-btn-outline';
          btn.textContent = 'Проверить';
          btn.onclick = () => checkOrder(o.id);
          row.append(btn);
        }
        list.append(row);
      }
    }

    async function initPay() {
      try {
        const me = await apiFetch('/api/auth/me');
        csrfToken = me.csrf_token || '';
        $('pay-loading').hidden = true;
        if (!me.authenticated) {
          $('pay-guest').hidden = false;
          return;
        }
        const status = await apiFetch('/api/billing/status');
        currentStatus = status;
        $('pay-price-rub').textContent = String(status.price_rub).replace(/\.00$/, '') + ' ₽';
        if (status.payment_bot_url) $('pay-bot-link').href = status.payment_bot_url;
        renderMembership(status.membership);
        renderRecent(status.recent_orders);

        const list = $('pay-providers');
        list.replaceChildren();
        if (!status.providers.length) {
          $('pay-no-web-providers').hidden = false;
        } else {
          $('pay-no-web-providers').hidden = true;
          for (const prov of status.providers) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'provider-btn';
            const title = document.createElement('strong');
            title.textContent = prov.label;
            const sub = document.createElement('span');
            sub.textContent = prov.buyer_amount !== prov.amount
              ? `К оплате ${prov.buyer_amount} ₽ (с комиссией) · 30 дней`
              : `К оплате ${String(prov.amount).replace(/\.00$/, '')} ₽ · 30 дней`;
            btn.append(title, sub);
            btn.onclick = async () => {
              showError('');
              if (!$('pay-terms-accept').checked) {
                showError('Подтверди согласие с условиями покупки и политикой приватности.');
                return;
              }
              btn.disabled = true;
              try {
                const res = await apiFetch('/api/billing/orders', {
                  method: 'POST',
                  body: JSON.stringify({ provider: prov.id, terms_version: currentStatus.terms_version }),
                });
                if (res.membership) renderMembership(res.membership);
                if (res.order) {
                  renderOrder(res.order);
                  if (res.order.pay_url) window.open(res.order.pay_url, '_blank', 'noopener');
                }
              } catch (err) { showError(err.message); }
              finally { btn.disabled = false; }
            };
            list.append(btn);
          }
        }
        $('pay-member').hidden = false;
      } catch (err) {
        $('pay-loading').hidden = true;
        showError(err.message);
      }
    }

    initPay();
  }
})();
