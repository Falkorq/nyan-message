"""Server-rendered SEO landing page (exteragram.app aesthetic), /login, /pay, robots.txt and sitemap.xml."""
from html import escape
import json
import os
import re

from memberships import TERMS_VERSION
from public_pages import PROJECT_CHANNEL_URL, bot_link, public_url, support_contact, support_url

ASSET_VERSION = '20261217-v3'


def _site_origin(request_origin=''):
    base = (os.getenv('PUBLIC_SITE_URL') or os.getenv('WEBAPP_URL') or request_origin or 'https://stats.nyaaa.moe').strip().rstrip('/')
    return base


def _bot_username():
    name = os.getenv('BOT_USERNAME', '').strip().lstrip('@')
    return name if re.fullmatch(r'[A-Za-z0-9_]{5,32}', name) else ''


def _payment_bot_username():
    name = os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@')
    return name if re.fullmatch(r'[A-Za-z0-9_]{5,32}', name) else ''


def _payment_bot_href(start='pay'):
    name = _payment_bot_username()
    if name:
        return f'https://t.me/{name}?start={start}'
    main = _bot_username()
    return f'https://t.me/{main}?start=subscription' if main else '/pay'


def render_robots(origin=''):
    base = _site_origin(origin)
    return (
        'User-agent: *\n'
        'Allow: /\n'
        'Allow: /help\n'
        'Allow: /privacy\n'
        'Allow: /terms\n'
        'Allow: /pay\n'
        'Allow: /login\n'
        'Disallow: /api/\n'
        'Disallow: /admin\n'
        'Disallow: /payments/\n'
        f'Sitemap: {base}/sitemap.xml\n'
    )


def render_sitemap(origin=''):
    base = _site_origin(origin)
    urls = [
        ('/', '1.0', 'weekly'),
        ('/pay', '0.9', 'weekly'),
        ('/help', '0.8', 'monthly'),
        ('/privacy', '0.5', 'monthly'),
        ('/terms', '0.5', 'monthly'),
        ('/login', '0.6', 'monthly'),
    ]
    items = '\n'.join(
        f'  <url><loc>{escape(base + path)}</loc><changefreq>{freq}</changefreq><priority>{prio}</priority></url>'
        for path, prio, freq in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f'{items}\n'
        '</urlset>\n'
    )


def render_landing_page(origin=''):
    base = _site_origin(origin)
    bot_href = bot_link() or 'https://t.me/'
    pay_bot_href = _payment_bot_href('pay')
    pay_bot_name = _payment_bot_username()
    sup_href = support_url() or ''
    sup_label = support_contact()
    price_rub = escape(os.getenv('PRO_PRICE_RUB', '149').strip() or '149')
    price_stars = escape(os.getenv('PRO_PRICE_STARS', '199').strip() or '199')
    bonus_channel = escape(os.getenv('PRO_BONUS_CHANNEL', '@nyanPJ').strip() or '@nyanPJ')
    retention_days = escape(os.getenv('RETENTION_DAYS', '30').strip() or '30')
    archive_days = escape(os.getenv('ARCHIVE_RETENTION_DAYS', '20').strip() or '20')

    title = 'Nyan message — уведомления об удалениях, правках и статистика Telegram Business'
    desc = (
        'Nyan message показывает удалённые и изменённые сообщения в личных чатах Telegram Business, '
        'собирает подробную статистику, рейтинги, архив правок и работает прямо в браузере и Mini App.'
    )

    faq_items = [
        (
            'Как подключить Nyan message к Telegram?',
            'Открой бота, нажми «Подключить аккаунт», затем в Telegram перейди в Настройки → Telegram для бизнеса → Чат-боты '
            '(или «Автоматизация чатов»), добавь Nyan и выбери нужные личные чаты. Права на удаление сообщений боту не требуются.'
        ),
        (
            'Можно ли смотреть статистику в обычном браузере без Telegram?',
            'Да. Открой раздел «Статистика» (/app) с компьютера или телефона, войди через Telegram в одно нажатие '
            'и при желании привяжи электронную почту в настройках — после этого сможешь входить по одноразовому коду на email.'
        ),
        (
            'Что бесплатно, а что входит в Pro?',
            f'На тарифе Free уведомления об удалениях и правках и три общих счётчика за 7 дней бесплатны навсегда. '
            f'Pro ({price_rub} ₽ или {price_stars} ⭐ за 30 дней) открывает архив версий с поиском и экспортом, подробную статистику, '
            f'рейтинги, частые слова, карточки итогов и импорт старой переписки из Telegram Desktop. Есть разовый пробник 7 дней за подписку на {bonus_channel}.'
        ),
        (
            'Как оплатить подписку Pro?',
            'Подписку можно оформить прямо на сайте (/pay) через СБП или криптовалюту, а также через отдельного платёжного бота '
            '(Telegram Stars, СБП и крипто). После подтверждения оплаты Pro включается автоматически в основном боте и в веб-кабинете.'
        ),
        (
            'Как защищены данные и можно ли удалить свою историю?',
            f'Тексты сообщений ({retention_days} дн.) и архив версий ({archive_days} дн.) шифруются алгоритмом AES-256-GCM. '
            'Ты сам выбираешь чаты при подключении, можешь поставить сбор на паузу или безвозвратно удалить все свои данные '
            '(включая привязанную почту и браузерные сессии) через «Мои данные».'
        ),
    ]

    ld_software = {
        '@context': 'https://schema.org',
        '@type': 'SoftwareApplication',
        'name': 'Nyan message',
        'applicationCategory': 'CommunicationApplication',
        'operatingSystem': 'Telegram, Web, iOS, Android, Windows, macOS',
        'url': base + '/',
        'description': desc,
        'inLanguage': 'ru',
        'offers': [
            {'@type': 'Offer', 'name': 'Free', 'price': '0', 'priceCurrency': 'RUB'},
            {'@type': 'Offer', 'name': 'Pro (30 дней)', 'price': price_rub, 'priceCurrency': 'RUB'},
        ],
    }
    ld_faq = {
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': [
            {
                '@type': 'Question',
                'name': q,
                'acceptedAnswer': {'@type': 'Answer', 'text': a},
            }
            for q, a in faq_items
        ],
    }
    ld_software_json = json.dumps(ld_software, ensure_ascii=False).replace('</', '<\\/')
    ld_faq_json = json.dumps(ld_faq, ensure_ascii=False).replace('</', '<\\/')

    faq_html = '\n'.join(
        f'<details class="faq-item"><summary>{escape(q)}</summary><p>{escape(a)}</p></details>'
        for q, a in faq_items
    )

    pay_bot_badge = f'@{escape(pay_bot_name)}' if pay_bot_name else 'Платёжный бот Telegram'
    support_footer = (
        f'<a class="ul-link" href="{escape(sup_href, quote=True)}" rel="noopener">Поддержка ({escape(sup_label)})</a>'
        if sup_href else ''
    )

    return f'''<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="color-scheme" content="light">
  <meta name="theme-color" content="#5E3CE8">
  <title>{escape(title)}</title>
  <meta name="description" content="{escape(desc)}">
  <link rel="canonical" href="{escape(base + '/', quote=True)}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="Nyan message">
  <meta property="og:locale" content="ru_RU">
  <meta property="og:url" content="{escape(base + '/', quote=True)}">
  <meta property="og:title" content="{escape(title)}">
  <meta property="og:description" content="{escape(desc)}">
  <meta property="og:image" content="{escape(base + '/nyan-icon.webp', quote=True)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{escape(title)}">
  <meta name="twitter:description" content="{escape(desc)}">
  <meta name="twitter:image" content="{escape(base + '/nyan-icon.webp', quote=True)}">
  <link rel="icon" href="/nyan-icon.webp?v={ASSET_VERSION}">
  <link rel="preload" href="/inter-700.woff2?v={ASSET_VERSION}" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="/inter-400.woff2?v={ASSET_VERSION}" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="/landing.css?v={ASSET_VERSION}">
  <script type="application/ld+json">{ld_software_json}</script>
  <script type="application/ld+json">{ld_faq_json}</script>
  <script defer src="/landing.js?v={ASSET_VERSION}"></script>
</head>
<body class="landing-body">
  <a class="skip-link" href="#main">Перейти к содержимому</a>

  <header class="site-header" id="top">
    <div class="site-header-inner">
      <div class="header-left">
        <a class="brand-mark" href="/" aria-label="Nyan message — на главную">
          <img src="/nyan-icon.webp?v={ASSET_VERSION}" alt="" width="40" height="40">
          <span>Nyan message</span>
        </a>
        <span class="header-divider" aria-hidden="true"></span>
        <a class="header-sublink" href="/help">Справка</a>
      </div>

      <nav class="header-nav" aria-label="Навигация по сайту">
        <a href="#features">Возможности</a>
        <a href="#pricing">Тарифы</a>
        <a href="#faq">Вопросы</a>
        <a href="/app">Статистика</a>
        <a class="pill-cta pill-cta-nav" href="/pay"><span>Оформить Pro</span></a>
      </nav>

      <button type="button" class="menu-toggle" id="menu-toggle" aria-label="Открыть меню" aria-expanded="false" aria-controls="mobile-drawer">
        <span></span><span></span>
      </button>
    </div>
  </header>

  <div class="mobile-drawer" id="mobile-drawer" hidden>
    <div class="mobile-drawer-top">
      <span class="brand-mark"><span>Nyan message</span></span>
      <button type="button" class="drawer-close" id="drawer-close" aria-label="Закрыть меню">×</button>
    </div>
    <nav class="mobile-drawer-nav" aria-label="Мобильное меню">
      <a href="#features">Возможности</a>
      <a href="#more">Подробнее</a>
      <a href="#pricing">Тарифы</a>
      <a href="#faq">Вопросы</a>
      <a href="/app">Веб-статистика</a>
      <a href="/pay">Оплатить Pro</a>
      <a href="/help">Справка</a>
    </nav>
  </div>

  <main id="main">
    <section class="hero" aria-labelledby="hero-title">
      <canvas class="hero-canvas" id="hero-canvas" aria-hidden="true"></canvas>
      <div class="hero-copy">
        <h1 id="hero-title">Nyan message</h1>
        <p class="hero-subtitle">Уведомления об удалениях и правках, архив версий и подробная статистика личных чатов Telegram Business — в боте и в браузере.</p>
        <div class="hero-actions">
          <a class="pill-cta pill-cta-primary" href="{escape(bot_href, quote=True)}" rel="noopener">Открыть в Telegram</a>
          <a class="pill-cta pill-cta-soft" href="/app">Войти в статистику</a>
        </div>
      </div>

      <div class="hero-stage">
        <div class="float-card float-tl" aria-hidden="true">
          <span class="float-dot float-dot-del"></span>
          <div>
            <strong>Удалено сообщение</strong>
            <p>Алиса · 21:07 МСК — «Забери ключи до восьми»</p>
          </div>
        </div>
        <div class="float-card float-tr" aria-hidden="true">
          <span class="float-dot float-dot-ok"></span>
          <div>
            <strong>4 280 сообщений</strong>
            <p>За 30 дней · ответ за 4 мин</p>
          </div>
        </div>

        <div class="phone-frame" role="img" aria-label="Превью интерфейса Nyan message: уведомления, аналитика и архив">
          <div class="phone-notch" aria-hidden="true"></div>
          <div class="phone-screen">
            <div class="mock-topbar">
              <span class="mock-brand">Nyan message</span>
              <span class="mock-pill">30 дней</span>
            </div>
            <div class="mock-hero-card">
              <span class="mock-kicker">Всего в диалогах</span>
              <strong class="mock-big">12 490</strong>
              <div class="mock-bar"><span style="width:58%"></span></div>
              <div class="mock-split"><span>Ты · 58%</span><span>Собеседники · 42%</span></div>
            </div>
            <div class="mock-event-list">
              <div class="mock-event">
                <span class="mock-badge mock-badge-del">Удалено</span>
                <div>
                  <strong>Максим</strong>
                  <p>«Встречаемся у метро в 19:30»</p>
                </div>
              </div>
              <div class="mock-event">
                <span class="mock-badge mock-badge-edit">Правка</span>
                <div>
                  <strong>Даша</strong>
                  <p><s>завтра</s> → сегодня в 18:00</p>
                </div>
              </div>
              <div class="mock-event">
                <span class="mock-badge mock-badge-pro">Архив</span>
                <div>
                  <strong>Поиск и экспорт JSONL</strong>
                  <p>Доступно в Mini App и браузере</p>
                </div>
              </div>
            </div>
            <div class="mock-dock" aria-hidden="true">
              <span class="active">Чаты</span><span>Аналитика</span><span>Настройки</span>
            </div>
          </div>
        </div>

        <div class="float-card float-bl" aria-hidden="true">
          <span class="float-dot float-dot-edit"></span>
          <div>
            <strong>История правок</strong>
            <p>Исходный и новый текст рядом</p>
          </div>
        </div>
        <div class="float-card float-br" aria-hidden="true">
          <span class="float-dot float-dot-sec"></span>
          <div>
            <strong>AES-256-GCM</strong>
            <p>Шифрование текстов и контроль удаления</p>
          </div>
        </div>
      </div>
    </section>

    <section class="showcase-wrap" id="features" aria-labelledby="features-heading">
      <div class="showcase-banner">
        <div class="showcase-left">
          <h2 id="features-heading">Возможности</h2>
          <p>Всё нужное для контроля переписок и понимания ритма общения — без лишнего шума и сложных настроек.</p>
          <a class="showcase-more-link" href="#more">Смотреть все разделы</a>
        </div>

        <div class="showcase-card">
          <div class="carousel-tabs" role="tablist" aria-label="Ключевые функции Nyan message">
            <button type="button" role="tab" aria-selected="true" aria-controls="slide-0" id="tab-0" data-slide="0">Правки и<br>удаления</button>
            <button type="button" role="tab" aria-selected="false" aria-controls="slide-1" id="tab-1" data-slide="1">Аналитика<br>и рейтинги</button>
            <button type="button" role="tab" aria-selected="false" aria-controls="slide-2" id="tab-2" data-slide="2">Архив<br>и импорт</button>
            <button type="button" role="tab" aria-selected="false" aria-controls="slide-3" id="tab-3" data-slide="3">Браузер<br>и карточки</button>
          </div>

          <div class="carousel-viewport">
            <div class="carousel-track" id="carousel-track">
              <div class="carousel-slide" role="tabpanel" id="slide-0" aria-labelledby="tab-0">
                <div class="slide-visual">
                  <div class="slide-msg">
                    <span class="slide-tag tag-del">Удалено сообщение</span>
                    <strong>Софья · @sofya</strong>
                    <p>«Пришли, пожалуйста, ссылку до обеда»</p>
                    <small>Отправлено в 11:42 · удалено в 11:45 МСК</small>
                  </div>
                  <div class="slide-msg">
                    <span class="slide-tag tag-edit">Изменено сообщение</span>
                    <strong>Артём</strong>
                    <p>Было: «Перенесём на пятницу»<br>Стало: «Созвонимся в четверг в 16:00»</p>
                  </div>
                </div>
              </div>

              <div class="carousel-slide" role="tabpanel" id="slide-1" aria-labelledby="tab-1">
                <div class="slide-visual">
                  <div class="slide-chart">
                    <div class="slide-bars" aria-hidden="true">
                      <span style="height:42%"></span><span style="height:68%"></span><span style="height:54%"></span>
                      <span style="height:88%"></span><span style="height:76%"></span><span style="height:95%"></span>
                      <span style="height:64%"></span>
                    </div>
                    <div class="slide-metrics">
                      <div><span>Время ответа</span><strong>5 мин</strong></div>
                      <div><span>Голосовых</span><strong>48 · 1.2 ч</strong></div>
                      <div><span>Инициатива</span><strong>61%</strong></div>
                    </div>
                  </div>
                </div>
              </div>

              <div class="carousel-slide" role="tabpanel" id="slide-2" aria-labelledby="tab-2">
                <div class="slide-visual">
                  <div class="slide-msg">
                    <span class="slide-tag tag-ok">Архив версий</span>
                    <strong>Поиск по текстам и редакциям</strong>
                    <p>Фильтры «Все», «Удалённые», «Изменённые» и выгрузка в JSONL.</p>
                  </div>
                  <div class="slide-msg">
                    <span class="slide-tag tag-ok">Импорт Telegram Desktop</span>
                    <strong>Статистика за прошлые годы</strong>
                    <p>Загрузи JSON-экспорт чата до 128 МБ — повторы не считаются дважды.</p>
                  </div>
                </div>
              </div>

              <div class="carousel-slide" role="tabpanel" id="slide-3" aria-labelledby="tab-3">
                <div class="slide-visual slide-visual-center">
                  <p class="slide-lead">Открывай статистику на компьютере через браузер или собирай карточки итогов в PNG.</p>
                  <a class="slide-circle-btn" href="/app">Открыть</a>
                </div>
              </div>
            </div>
          </div>

          <div class="carousel-dots" aria-hidden="true">
            <button type="button" class="dot active" data-slide="0" tabindex="-1"></button>
            <button type="button" class="dot" data-slide="1" tabindex="-1"></button>
            <button type="button" class="dot" data-slide="2" tabindex="-1"></button>
            <button type="button" class="dot" data-slide="3" tabindex="-1"></button>
          </div>
        </div>
      </div>
    </section>

    <section class="features-sheet-wrap" id="more" aria-labelledby="more-heading">
      <div class="features-sheet">
        <h2 class="sr-only" id="more-heading">Подробно о возможностях Nyan message</h2>

        <article class="feature-row">
          <div class="feature-art">
            <div class="art-card">
              <div class="art-row"><span>Уведомления о правках</span><span class="art-switch on">Вкл</span></div>
              <div class="art-row"><span>Уведомления об удалениях</span><span class="art-switch on">Вкл</span></div>
              <div class="art-row"><span>Только чужие сообщения</span><span class="art-switch on">Вкл</span></div>
              <div class="art-row"><span>Пауза доставки без остановки сбора</span><span class="art-switch">Выкл</span></div>
            </div>
          </div>
          <div class="feature-copy">
            <div class="feature-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
            </div>
            <h3>Уведомления под твой контроль</h3>
            <p>Бот сохраняет сообщения только из тех личных чатов Telegram Business, которые ты выбрал сам. При правке приходит прежний и новый текст, при удалении — сохранённый оригинал и медиа. Пауза доставки не прерывает учёт статистики.</p>
          </div>
        </article>

        <article class="feature-row feature-row-rev">
          <div class="feature-art">
            <div class="art-card">
              <div class="art-kpi-grid">
                <div><small>Сообщений</small><strong>8 420</strong></div>
                <div><small>Активных дней</small><strong>29 / 30</strong></div>
                <div><small>Частых слов</small><strong>Топ-50+</strong></div>
                <div><small>Экспорт</small><strong>CSV · PNG</strong></div>
              </div>
              <p class="art-note">Несколько подключённых аккаунтов объединяются по собеседнику в одну карточку без потери отдельных диалогов.</p>
            </div>
          </div>
          <div class="feature-copy">
            <div class="feature-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 15l4-4 4 3 5-6"/></svg>
            </div>
            <h3>Глубокая статистика и карточки</h3>
            <p>Графики по дням до 90 суток, скорость ответа, инициатива, голосовые и медиа, рейтинги собеседников и сравнение с прошлым периодом. В один клик собираются аккуратные PNG-карточки итогов с опцией скрыть имена и фото.</p>
          </div>
        </article>

        <article class="feature-row">
          <div class="feature-art">
            <div class="art-card">
              <div class="art-auth-chips">
                <span class="art-chip active">Telegram Login</span>
                <span class="art-chip">Вход через бота</span>
                <span class="art-chip">Почта (OTP)</span>
              </div>
              <div class="art-browser-bar"><span>https://</span><strong>Веб-статистика · /app</strong></div>
              <p class="art-note">Открывай чаты, архив, графики и импорт с ноутбука или любого браузера — не ограничиваясь экраном Mini App.</p>
            </div>
          </div>
          <div class="feature-copy">
            <div class="feature-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 20h8"/><path d="M12 18v2"/></svg>
            </div>
            <h3>Полноценный доступ из браузера</h3>
            <p>Статистика и архив открываются не только внутри Telegram Mini App, но и прямо в обычном браузере. Авторизация работает через Telegram в один клик, а после привязки электронной почты — и по одноразовому 6-значному коду на email.</p>
          </div>
        </article>

        <article class="feature-row feature-row-rev">
          <div class="feature-art">
            <div class="art-card">
              <div class="art-row"><span>Шифрование текстов</span><strong>AES-256-GCM</strong></div>
              <div class="art-row"><span>Хранение текстов / архива</span><strong>{retention_days} / {archive_days} дн.</strong></div>
              <div class="art-row"><span>Удаление данных</span><strong>В один шаг (/data)</strong></div>
              <div class="art-row"><span>Защита от воскрешения</span><strong>erasure-guard</strong></div>
            </div>
          </div>
          <div class="feature-copy">
            <div class="feature-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
            </div>
            <h3>Приватность и контроль хранения</h3>
            <p>Сохраняются только события разрешённых чатов после подключения. Тексты и архивные версии зашифрованы AES-256-GCM. В любой момент ты можешь приостановить сбор или безвозвратно стереть всю историю, статистику и сессии.</p>
          </div>
        </article>

        <div class="features-closing">
          <h3>И ещё больше внутри</h3>
          <p>Импорт JSON-экспортов до 128 МБ, 6 цветовых палитр и тёмная тема, реферальная программа «Приглашай» и мгновенная синхронизация между ботом и сайтом.</p>
          <div class="hero-actions">
            <a class="pill-cta pill-cta-primary" href="/app">Открыть статистику</a>
            <a class="pill-cta pill-cta-soft" href="/pay">Выбрать Pro</a>
          </div>
        </div>
      </div>
    </section>

    <section class="marquee-band" aria-hidden="true">
      <div class="marquee-tilt">
        <div class="marquee-row marquee-solid">
          <span>Приватно &nbsp; Быстро &nbsp; Понятно &nbsp; Точно &nbsp; Удобно &nbsp; Приватно &nbsp; Быстро &nbsp; Понятно &nbsp; Точно &nbsp; Удобно</span>
        </div>
        <div class="marquee-row marquee-outline">
          <span>Архив &nbsp; Статистика &nbsp; Уведомления &nbsp; Карточки &nbsp; Браузер &nbsp; Архив &nbsp; Статистика &nbsp; Уведомления &nbsp; Карточки &nbsp; Браузер</span>
        </div>
      </div>
    </section>

    <section class="section-block" id="pricing" aria-labelledby="pricing-heading">
      <div class="section-head">
        <h2 id="pricing-heading">Прозрачные тарифы</h2>
        <p>Уведомления о правках и удалениях бесплатны всегда. Pro открывает архив, подробную аналитику, карточки и импорт.</p>
      </div>

      <div class="pricing-grid">
        <article class="plan-card">
          <div class="plan-top">
            <h3>Free</h3>
            <p class="plan-price"><strong>0 ₽</strong> <span>навсегда</span></p>
          </div>
          <ul class="plan-list">
            <li>Уведомления об удалениях и правках в выбранных чатах</li>
            <li>Гибкие фильтры своих/чужих сообщений и пауза доставки</li>
            <li>Три общих счётчика активности за последние 7 дней</li>
            <li>Полный контроль сбора и удаления данных</li>
          </ul>
          <a class="plan-btn plan-btn-outline" href="{escape(bot_href, quote=True)}" rel="noopener">Подключить бесплатно</a>
        </article>

        <article class="plan-card plan-card-pro">
          <div class="plan-top">
            <h3>Pro</h3>
            <p class="plan-price"><strong>{price_rub} ₽</strong> <span>/ 30 дней · или {price_stars} ⭐</span></p>
          </div>
          <ul class="plan-list">
            <li>Всё из тарифа Free + разовый пробник 7 дней за {bonus_channel}</li>
            <li>Архив сохранённых сообщений и правок с поиском и выгрузкой JSONL</li>
            <li>Подробная статистика, рейтинги, частые слова, CSV и PNG-карточки</li>
            <li>Импорт старой переписки из Telegram Desktop (JSON до 128 МБ)</li>
            <li>Доступ через Mini App и в обычном браузере (Telegram + email)</li>
          </ul>
          <div class="plan-actions">
            <a class="plan-btn plan-btn-primary" href="/pay">Оплатить на сайте · {price_rub} ₽</a>
            <a class="plan-btn plan-btn-soft" href="{escape(pay_bot_href, quote=True)}" rel="noopener">Оплатить в платёжном боте</a>
          </div>
          <p class="plan-footnote">Оплата на сайте разовая, без автосписаний. В платёжном боте ({pay_bot_badge}) доступны Telegram Stars с управлением автопродлением и внешние способы.</p>
        </article>
      </div>
    </section>

    <section class="section-block" id="faq" aria-labelledby="faq-heading">
      <div class="section-head">
        <h2 id="faq-heading">Частые вопросы</h2>
      </div>
      <div class="faq-list">
        {faq_html}
      </div>
    </section>

    <section class="section-block" id="start" aria-labelledby="start-heading">
      <div class="section-head">
        <h2 id="start-heading">Начать пользоваться</h2>
        <p>Выбери удобный вход: основной бот, статистика в браузере или отдельная оплата подписки.</p>
      </div>
      <div class="action-grid">
        <a class="action-card" href="{escape(bot_href, quote=True)}" rel="noopener">
          <span class="action-card-title">Основной бот</span>
          <span class="action-card-desc">Подключение Telegram Business и уведомления</span>
        </a>
        <a class="action-card" href="/app">
          <span class="action-card-title">Веб-статистика</span>
          <span class="action-card-desc">Вход через Telegram или привязанную почту</span>
        </a>
        <a class="action-card" href="/pay">
          <span class="action-card-title">Оплата Pro на сайте</span>
          <span class="action-card-desc">СБП и криптовалюта · {price_rub} ₽ за 30 дней</span>
        </a>
        <a class="action-card" href="{escape(pay_bot_href, quote=True)}" rel="noopener">
          <span class="action-card-title">Платёжный бот</span>
          <span class="action-card-desc">Отдельный бот для подписки и Telegram Stars</span>
        </a>
      </div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="footer-top">
      <div class="footer-brand">
        <img src="/nyan-icon.webp?v={ASSET_VERSION}" alt="" width="56" height="56">
        <div>
          <strong class="footer-title">Nyan message</strong>
          <p>статистика и история правок для Telegram Business</p>
        </div>
      </div>

      <nav class="footer-links" aria-label="Ссылки в подвале">
        <a class="ul-link" href="/app">Статистика</a>
        <a class="ul-link" href="/login">Вход в браузере</a>
        <a class="ul-link" href="/pay">Оплата Pro</a>
        <a class="ul-link" href="/help">Помощь</a>
        <a class="ul-link" href="/privacy">Приватность</a>
        <a class="ul-link" href="/terms">Условия</a>
        <a class="ul-link" href="{escape(PROJECT_CHANNEL_URL, quote=True)}" rel="noopener">Канал @nyanPJ</a>
        {support_footer}
      </nav>

      <a class="up-circle" href="#top" aria-label="Вернуться в начало страницы">
        <span class="up-text">вверх</span>
        <span class="up-arrow" aria-hidden="true">↑</span>
      </a>
    </div>
    <p class="footer-copy">Nyan message · Сервис независим и не аффилирован с Telegram FZ-LLC.</p>
  </footer>
</body>
</html>'''


def render_login_page(origin=''):
    base = _site_origin(origin)
    bot_name = _bot_username()
    bot_href = bot_link() or 'https://t.me/'
    return f'''<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="color-scheme" content="light">
  <meta name="theme-color" content="#5E3CE8">
  <title>Вход в статистику · Nyan message</title>
  <meta name="description" content="Войди в веб-кабинет Nyan message через Telegram или привязанную электронную почту, чтобы смотреть статистику чатов и архив в браузере.">
  <link rel="canonical" href="{escape(base + '/login', quote=True)}">
  <link rel="icon" href="/nyan-icon.webp?v={ASSET_VERSION}">
  <link rel="stylesheet" href="/landing.css?v={ASSET_VERSION}">
  <script defer src="/site_app.js?v={ASSET_VERSION}"></script>
</head>
<body class="landing-body subpage-body" data-site-page="login" data-bot-username="{escape(bot_name, quote=True)}">
  <a class="skip-link" href="#main">Перейти к входу</a>
  <header class="site-header">
    <div class="site-header-inner">
      <div class="header-left">
        <a class="brand-mark" href="/"><img src="/nyan-icon.webp?v={ASSET_VERSION}" alt="" width="40" height="40"><span>Nyan message</span></a>
      </div>
      <nav class="header-nav" aria-label="Навигация">
        <a href="/">О проекте</a>
        <a href="/pay">Оплата Pro</a>
        <a href="/help">Справка</a>
      </nav>
    </div>
  </header>

  <main id="main" class="subpage-main">
    <section class="auth-card" aria-labelledby="login-title">
      <h1 id="login-title">Вход в Nyan message</h1>
      <p class="subpage-lead">Открой статистику, архив и управление подпиской прямо в браузере.</p>

      <div class="auth-tabs" role="tablist" aria-label="Способ входа">
        <button type="button" role="tab" id="auth-tab-tg" aria-selected="true" data-auth-tab="telegram">Через Telegram</button>
        <button type="button" role="tab" id="auth-tab-email" aria-selected="false" data-auth-tab="email">По почте</button>
      </div>

      <div id="auth-panel-telegram" role="tabpanel" aria-labelledby="auth-tab-tg" class="auth-panel">
        <p class="auth-hint">Быстрый вход в одно нажатие через бота: не требует пароля и работает на любом устройстве.</p>
        <button type="button" id="tg-bot-login-btn" class="plan-btn plan-btn-primary">Войти через бота в Telegram</button>
        <div id="tg-bot-challenge" class="challenge-box" hidden>
          <p id="tg-bot-status" role="status" aria-live="polite">Открой бота и нажми «Подтвердить вход».</p>
          <a id="tg-bot-open-link" class="plan-btn plan-btn-soft" href="{escape(bot_href, quote=True)}" target="_blank" rel="noopener">Открыть Telegram</a>
        </div>

        <div id="tg-widget-wrap" class="widget-wrap" hidden>
          <div class="or-divider"><span>или через Telegram Login Widget</span></div>
          <div id="tg-widget-slot"></div>
        </div>
      </div>

      <div id="auth-panel-email" role="tabpanel" aria-labelledby="auth-tab-email" class="auth-panel" hidden>
        <p class="auth-hint">Введи электронную почту, привязанную к твоему аккаунту в разделе «Настройки → Аккаунт».</p>
        <form id="email-login-start-form" class="site-form">
          <label for="login-email">Электронная почта</label>
          <input id="login-email" name="email" type="email" autocomplete="email" required placeholder="you@example.com">
          <button type="submit" id="email-login-send" class="plan-btn plan-btn-primary">Получить код</button>
        </form>
        <form id="email-login-verify-form" class="site-form" hidden>
          <label for="login-code">6-значный код из письма</label>
          <input id="login-code" name="code" type="text" inputmode="numeric" pattern="[0-9]{{6}}" maxlength="6" autocomplete="one-time-code" required placeholder="000000">
          <button type="submit" id="email-login-confirm" class="plan-btn plan-btn-primary">Подтвердить и войти</button>
          <button type="button" id="email-login-back" class="plan-btn plan-btn-outline">Изменить почту</button>
        </form>
        <p id="email-smtp-note" class="auth-note" hidden>Отправка писем пока не настроена на сервере — используй вход через Telegram.</p>
      </div>

      <p id="auth-feedback" class="site-feedback" role="alert" hidden></p>
      <p class="auth-footer-note">Впервые в Nyan? Сначала отправь <code>/start</code> <a href="{escape(bot_href, quote=True)}" rel="noopener">основному боту</a>. <a href="/privacy">Политика приватности</a>.</p>
    </section>
  </main>
</body>
</html>'''


def render_pay_page(origin=''):
    base = _site_origin(origin)
    pay_bot_href = _payment_bot_href('pay')
    pay_bot_name = _payment_bot_username()
    price_rub = escape(os.getenv('PRO_PRICE_RUB', '149').strip() or '149')
    price_stars = escape(os.getenv('PRO_PRICE_STARS', '199').strip() or '199')
    sup_href = support_url()
    sup_html = f'<a href="{escape(sup_href, quote=True)}" rel="noopener">Написать в поддержку</a>' if sup_href else ''
    return f'''<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="color-scheme" content="light">
  <meta name="theme-color" content="#5E3CE8">
  <title>Оплата Pro · Nyan message</title>
  <meta name="description" content="Оформи подписку Nyan message Pro на 30 дней прямо на сайте или в отдельном платёжном боте Telegram.">
  <link rel="canonical" href="{escape(base + '/pay', quote=True)}">
  <link rel="icon" href="/nyan-icon.webp?v={ASSET_VERSION}">
  <link rel="stylesheet" href="/landing.css?v={ASSET_VERSION}">
  <script defer src="/site_app.js?v={ASSET_VERSION}"></script>
</head>
<body class="landing-body subpage-body" data-site-page="pay" data-terms-version="{escape(TERMS_VERSION, quote=True)}">
  <a class="skip-link" href="#main">Перейти к оплате</a>
  <header class="site-header">
    <div class="site-header-inner">
      <div class="header-left">
        <a class="brand-mark" href="/"><img src="/nyan-icon.webp?v={ASSET_VERSION}" alt="" width="40" height="40"><span>Nyan message</span></a>
      </div>
      <nav class="header-nav" aria-label="Навигация">
        <a href="/">О проекте</a>
        <a href="/app">Статистика</a>
        <a href="/help">Справка</a>
      </nav>
    </div>
  </header>

  <main id="main" class="subpage-main pay-main">
    <section class="pay-card" aria-labelledby="pay-title">
      <div class="pay-header">
        <div>
          <h1 id="pay-title">Nyan message Pro</h1>
          <p class="subpage-lead">30 дней расширенной статистики, архива удалённых сообщений, карточек и импорта.</p>
        </div>
        <div class="pay-price-pill">
          <strong id="pay-price-rub">{price_rub} ₽</strong>
          <span>за 30 дней · или {price_stars} ⭐</span>
        </div>
      </div>

      <div id="pay-loading" class="site-status" role="status" aria-live="polite">Загружаем состояние аккаунта…</div>

      <div id="pay-guest" class="pay-box" hidden>
        <h2>Войди, чтобы оформить Pro на свой аккаунт</h2>
        <p>После входа через Telegram или привязанную почту сможешь оплатить подписку прямо здесь — доступ включится автоматически в боте и на сайте.</p>
        <div class="hero-actions">
          <a class="plan-btn plan-btn-primary" href="/login?next=/pay">Войти для оплаты на сайте</a>
          <a class="plan-btn plan-btn-soft" href="{escape(pay_bot_href, quote=True)}" rel="noopener">Оплатить в платёжном боте</a>
        </div>
      </div>

      <div id="pay-member" class="pay-box" hidden>
        <div class="member-strip">
          <div>
            <span class="member-kicker">Твой аккаунт</span>
            <strong id="pay-account-status">Free</strong>
            <p id="pay-account-note"></p>
          </div>
          <div class="member-strip-actions">
            <a class="plan-btn plan-btn-outline" href="/app">Открыть статистику</a>
          </div>
        </div>

        <label class="terms-check" for="pay-terms-accept">
          <input type="checkbox" id="pay-terms-accept" checked>
          <span>Принимаю <a href="/terms" target="_blank" rel="noopener">условия покупки</a> и <a href="/privacy" target="_blank" rel="noopener">политику приватности</a>.</span>
        </label>

        <div id="pay-providers" class="provider-list"></div>
        <p id="pay-no-web-providers" class="auth-note" hidden>Прямая онлайн-оплата на сайте пока не активирована оператором — оформи Pro через отдельного платёжного бота ниже.</p>

        <div class="pay-bot-callout">
          <div>
            <strong>Оплата через платёжного бота{(' · @' + escape(pay_bot_name)) if pay_bot_name else ''}</strong>
            <p>Telegram Stars ({price_stars} ⭐ / 30 дн.) и другие способы доступны в выделенном платёжном боте.</p>
          </div>
          <a id="pay-bot-link" class="plan-btn plan-btn-soft" href="{escape(pay_bot_href, quote=True)}" target="_blank" rel="noopener">Открыть платёжного бота</a>
        </div>

        <div id="pay-active-order" class="order-box" hidden>
          <h2 id="order-title">Счёт создан</h2>
          <p id="order-meta"></p>
          <div class="hero-actions">
            <a id="order-pay-link" class="plan-btn plan-btn-primary" href="#" target="_blank" rel="noopener">Перейти к оплате</a>
            <button type="button" id="order-check-btn" class="plan-btn plan-btn-outline">Проверить оплату</button>
          </div>
          <p id="order-status-note" class="auth-note" role="status" aria-live="polite"></p>
        </div>

        <div id="pay-orders-wrap" hidden>
          <h2>Последние заказы</h2>
          <div id="pay-orders-list" class="orders-list"></div>
        </div>
      </div>

      <p id="pay-error" class="site-feedback" role="alert" hidden></p>
      <p class="auth-footer-note">Есть вопрос по оплате? {sup_html} · <a href="/terms">Условия</a> · <a href="/privacy">Приватность</a></p>
    </section>
  </main>
</body>
</html>'''
