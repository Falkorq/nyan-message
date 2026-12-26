"""Server-rendered SEO landing page, /login, /pay, robots.txt and sitemap.xml."""
from html import escape
import json
import os
import re

from memberships import TERMS_VERSION
from public_pages import PROJECT_CHANNEL_URL, bot_link, support_url
from site_urls import public_site_url

ASSET_VERSION = '20261217-v3'
LANDING_VERSION = '20261217-v7'


def _site_origin(request_origin=''):
    explicit = os.getenv('PUBLIC_SITE_URL', '').strip().rstrip('/')
    if explicit:
        return explicit
    origin = (request_origin or '').strip().rstrip('/')
    return origin or public_site_url()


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
    bot_href = bot_link() or '/help#connect'
    pay_bot_href = _payment_bot_href('pay')
    sup_href = support_url() or ''
    price_rub = os.getenv('PRO_PRICE_RUB', '149').strip() or '149'
    price_stars = os.getenv('PRO_PRICE_STARS', '199').strip() or '199'
    bonus_channel = escape(os.getenv('PRO_BONUS_CHANNEL', '@nyanPJ').strip())
    retention_days = os.getenv('RETENTION_DAYS', '30').strip() or '30'
    archive_days = os.getenv('ARCHIVE_RETENTION_DAYS', '20').strip() or '20'

    title = 'Nyan message — уведомления об удалениях, правках и статистика Telegram Business'
    desc = (
        'Nyan message показывает удалённые и изменённые сообщения в личных чатах Telegram Business, '
        'собирает подробную статистику, рейтинги, архив правок и работает прямо в браузере и Mini App.'
    )

    faq_items = [
        (
            'Какие чаты видит Nyan?',
            'Только личные чаты, которые ты разрешаешь в настройках Telegram Business. '
            'Список можно изменить в любой момент. Чтобы получать уведомления, боту не нужно право удалять сообщения.'
        ),
        (
            'Можно ли увидеть сообщения, удалённые до подключения?',
            'Нет. Nyan может показать только те сообщения, которые получил и сохранил после подключения. '
            'Telegram не сообщает, кто удалил сообщение. Импорт старых чатов в Pro дополняет только статистику.'
        ),
        (
            'Как открыть статистику на компьютере?',
            'Нажми «Войти» и подтверди вход через Telegram. Если привяжешь почту в настройках, '
            'в следующий раз сможешь войти по одноразовому коду из письма.'
        ),
        (
            'Как оплатить Pro?',
            f'На сайте можно купить 30 дней Pro за {price_rub} ₽. Выбери один из доступных способов оплаты, например СБП. '
            f'В Telegram подписка за {price_stars} Stars продлевается каждые 30 дней. Автопродление можно отключить в Telegram.'
        ),
        (
            'Как долго Nyan хранит переписку?',
            f'Nyan хранит тексты сообщений {retention_days} дн., а версии из архива {archive_days} дн. '
            'Тексты зашифрованы. Сводная статистика остаётся до удаления данных. '
            'В разделе «Мои данные» можно остановить сохранение или удалить историю и статистику.'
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

    trial_note = (
        f' За подписку на {bonus_channel} можно один раз получить 7 дней Pro.'
        if bonus_channel else ''
    )
    support_footer = (
        f'<a href="{escape(sup_href, quote=True)}" rel="noopener">Поддержка</a>'
        if sup_href else ''
    )
    navigation = """
        <a href="#story">Как это работает</a>
        <a href="#features">Возможности</a>
        <a href="#more">Как подключить</a>
        <a href="#pricing">Тарифы</a>
        <a href="#faq">Вопросы</a>
    """
    logo = f'<img class="logo" src="/nyan-message-logo.svg?v={ASSET_VERSION}" width="102" height="67" alt="Nyan message">'
    star = '<svg viewBox="0 0 64 64" width="40" height="40" fill="currentColor" aria-hidden="true"><use href="#spark"/></svg>'
    spark = """<svg width="0" height="0" class="sr-only" aria-hidden="true">
      <path id="spark" fill="currentColor" d="M29.6 3.1q2.4-6.1 4.8 0C38 21.3 42.7 26 60.9 29.6q6.1 2.4 0 4.8C42.7 38 38 42.7 34.4 60.9q-2.4 6.1-4.8 0C26 42.7 21.3 38 3.1 34.4q-6.1-2.4 0-4.8C21.3 26 26 21.3 29.6 3.1Z"/>
    </svg>"""
    ribbon = '<div>' + ''.join(
        f'<span>{label}</span><svg viewBox="0 0 64 64"><use href="#spark"/></svg>'
        for label in ('Удаления', 'Правки', 'Статистика', 'Архив', 'Итоги переписки') * 3
    ) + '</div>'
    days = ''.join(
        f'<button type="button" aria-pressed="false" data-count="{count}" aria-label="{day}, {count}"><i></i>{day}</button>'
        for day, count in zip(('Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'), (116, 203, 151, 227, 134, 299, 154))
    )
    plane = """<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M2 10.7 20.3 3c1.3-.54 2.1.17 1.78 1.85l-3.05 14.63c-.22 1.14-.95 1.46-1.9.9l-5.53-4.14c-.74-.53-.65-.97-.12-1.46l6.55-6.32c.34-.34.21-.71-.28-.41l-8.8 5.58c-.5.3-1 .39-1.67.18L2 12.12c-1.08-.33-1.05-.98 0-1.42Z"/>
    </svg>"""
    edit_icon = """<svg class="line-icon" width="24" height="24" viewBox="0 0 24 24" aria-hidden="true">
      <path d="m4 16-.9 4.9L8 20 20.2 7.8a2 2 0 0 0 0-2.8L19 3.8a2 2 0 0 0-2.8 0ZM14.5 5.5l4 4"/>
    </svg>"""
    trash_icon = """<svg class="line-icon" width="24" height="24" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M3.5 6h17M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M5.5 6l.9 13a2 2 0 0 0 2 2h7.2a2 2 0 0 0 2-2l.9-13M10 10.5v6M14 10.5v6"/>
    </svg>"""
    chevron = """<svg class="line-icon" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3 5 5-5 5"/></svg>"""

    return f'''<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="color-scheme" content="dark light">
  <meta name="theme-color" content="#181123">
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
  <link rel="preload" href="/nunito-cyrillic.woff2?v={LANDING_VERSION}" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="/inter-400.woff2?v={ASSET_VERSION}" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="/landing.css?v={LANDING_VERSION}">
  <script type="application/ld+json">{ld_software_json}</script>
  <script type="application/ld+json">{ld_faq_json}</script>
  <script defer src="/landing.js?v={LANDING_VERSION}"></script>
</head>
<body class="landing-body home" id="top">
  {spark}
  <a class="skip-link" href="#main">Перейти к содержимому</a>
  <header class="home-header wrap">
    <a href="#top" aria-label="Nyan message, в начало">{logo}</a>
    <nav class="desktop-links" aria-label="Разделы сайта">{navigation}</nav>
    <div class="nav-actions">
      <a class="sign-in" href="/login">Войти
        <svg class="line-icon" width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19 19 5M6 5h13v13"/></svg>
      </a>
      <button class="menu-toggle" id="menu-toggle" type="button" aria-label="Открыть меню"
              aria-expanded="false" aria-haspopup="dialog" aria-controls="mobile-drawer" hidden>
        <span></span><span></span>
      </button>
    </div>
  </header>
  <div class="page-progress" aria-hidden="true"><span></span></div>
  <nav class="scroll-rail" aria-label="Быстрый переход">
    <a href="#top" class="is-active" aria-current="location"><span>В начало</span></a>
    <a href="#story"><span>Как это работает</span></a>
    <a href="#features"><span>Возможности</span></a>
    <a href="#more"><span>Как подключить</span></a>
    <a href="#pricing"><span>Тарифы</span></a>
    <a href="#faq"><span>Вопросы</span></a>
    <a href="#start"><span>Открыть бота</span></a>
  </nav>
  <dialog class="mobile-drawer" id="mobile-drawer" aria-label="Меню">
    <div class="drawer-bar">
      {logo}
      <button class="drawer-close" type="button" aria-label="Закрыть меню"></button>
    </div>
    <nav aria-label="Мобильное меню">
      {navigation}
      <a href="/app">Статистика</a>
      <a href="/help">Справка</a>
    </nav>
    <a class="pill-cta pill-cta-primary" href="{escape(bot_href, quote=True)}">{plane}Открыть в Telegram</a>
  </dialog>

  <main id="main">
    <section class="intro" aria-labelledby="hero-title">
      <div class="hero wrap">
        <div class="intro-copy">
          <div class="eyebrow">{plane} Бот для Telegram Business</div>
          <h1 id="hero-title"><span class="sr-only">Nyan message — </span>Переписки<br><em>в деталях<svg class="flourish" viewBox="0 0 440 40" aria-hidden="true">
            <path pathLength="1" d="M6 33Q143 -7 427 14Q319 12 238 32"/>
          </svg></em><span class="dot">.</span></h1>
          <p>Nyan покажет, что изменили или удалили в&nbsp;чате, и&nbsp;соберёт статистику переписки.</p>
          <div class="intro-actions">
            <a class="pill-cta pill-cta-primary" href="{escape(bot_href, quote=True)}">{plane}Открыть бота</a>
            <a class="pill-cta watch" href="#features">
              <svg width="18" height="18" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M4.5 4.2c0-1.8 1.4-2.5 2.9-1.6l9.1 5.7c1.5 1 1.5 2.4 0 3.4l-9.1 5.7c-1.5.9-2.9.2-2.9-1.6Z"/></svg>
              Смотреть демо
            </a>
          </div>
        </div>
        <div class="art-stage" aria-hidden="true">
          <div class="glow"></div>
          <div class="screen-tone"></div>
          <svg class="orbit" viewBox="0 0 870 740" fill="none">
            <defs>
              <linearGradient id="silk" x1="0" x2="1" y1="0" y2="1">
                <stop stop-color="#885df4"/><stop offset=".5" stop-color="#dfbcff"/><stop offset="1" stop-color="#f5c5ef"/>
              </linearGradient>
            </defs>
            <path class="orbit-line" d="M-95 724C135 175 876 -63 908 98S499 721 65 689"/>
            <path class="silk-loop" pathLength="1" stroke="url(#silk)" stroke-width="57" d="M-97 739C164 181 968 9 948 205S219 811 166 660 616 108 1054 433"/>
            <path class="orbit-line" d="M63 276C257-65 1010 599 934 729M-87 765C-6 414 710-75 966 111"/>
          </svg>
          <span class="shine shine-a">{star}</span><span class="shine shine-b">{star}</span>
          <span class="shine shine-c">{star}</span><span class="shine shine-d">{star}</span>
          <div class="portrait">
            <img class="lead-art" fetchpriority="high" src="/nyan-menu.jpg?v={LANDING_VERSION}" width="736" height="736" alt="">
          </div>
          <svg class="emphasis" viewBox="0 0 80 80" fill="none" stroke="currentColor" stroke-linecap="round">
            <path d="m62 47 8-35M44 55 20 25M31 74 6 69" stroke-width="9"/>
          </svg>
          <div class="live-scene">
            <div class="message question"><span id="live-text">Я скучаю по тебе</span>
              <svg width="23" height="22" viewBox="0 0 24 24" fill="currentColor"><path d="M12 21C9 18.7 2 14 2 8.5c0-6.4 7.4-7.6 10-2.6 2.6-5 10-3.8 10 2.6C22 14 15 18.7 12 21Z"/></svg>
            </div>
            <div class="message alert">
              <span class="event-icon">{trash_icon}{edit_icon}</span>
              <span><b><span class="event-prefix">Сообщение </span><span id="event-title">удалено</span></b><span id="event-detail">Я скучаю по тебе</span></span>
            </div>
          </div>
          <span class="shine shine-e">{star}</span><span class="shine shine-f">{star}</span>
        </div>
        <button class="motion-toggle" type="button" aria-label="Приостановить анимацию" hidden>
          <svg width="19" height="19" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path class="pause-icon" d="M4 3h4v14H4zM12 3h4v14h-4z"/><path class="play-icon" d="M5 2v16l12-8Z"/>
          </svg>
        </button>
      </div>
      <div class="ribbon" aria-hidden="true"><div class="ribbon-run">{ribbon}{ribbon}</div></div>
      <a class="scroll-cue" href="#story">
        <span>Листай дальше</span><i></i>
      </a>
    </section>

    <section id="story" class="scroll-story" aria-labelledby="story-heading">
      <h2 class="sr-only" id="story-heading">Как работает Nyan message</h2>
      <div class="story-stage">
        <div class="story-halo" aria-hidden="true"></div>
        <div class="wrap story-shell">
          <div class="story-caption">
            <div class="story-track" aria-live="polite" aria-atomic="true">
              <article class="story-card">
                <p class="story-topic">{edit_icon} Правки</p>
                <h3>В семь<br><em>или в восемь?</em></h3>
                <p>Аня перенесла встречу на час. Nyan покажет, что было в сообщении до правки и что стало после.</p>
              </article>
              <article class="story-card">
                <p class="story-topic">{trash_icon} Удаления</p>
                <h3>А если<br><em>удалить?</em></h3>
                <p>Сообщение исчезнет из чата. Nyan пришлёт уведомление с текстом, который успел сохранить.</p>
              </article>
              <article class="story-card">
                <p class="story-topic"><svg class="line-icon" width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19v-6m7 6V4m7 15V9"/></svg> Статистика</p>
                <h3>Вся неделя<br><em>в цифрах.</em></h3>
                <p>Когда вы болтали больше всего? Выбери чат и посмотри, как менялось количество сообщений по дням.</p>
              </article>
            </div>
            <div class="story-controls" role="group" aria-label="Эпизоды переписки" hidden>
              <button type="button" aria-label="Правки" aria-pressed="true"><span></span></button>
              <button type="button" aria-label="Удаления" aria-pressed="false"><span></span></button>
              <button type="button" aria-label="Статистика" aria-pressed="false"><span></span></button>
            </div>
          </div>
          <div class="story-art" aria-hidden="true">
            <div class="story-orbits"><i></i><i></i><i></i>
              <span>{star}</span><span>{star}</span><span>{star}</span><span>{star}</span>
            </div>
            <div class="phone-rig">
              <div class="phone">
                <div class="phone-glass">
                  <div class="phone-system">
                    <b>18:42</b><i></i>
                    <svg width="48" height="14" viewBox="0 0 48 14" fill="currentColor">
                      <path d="M0 12V9h2v3zm3 0V7h2v5zm3 0V5h2v7zm3 0V3h2v9zm7-7q6-6 13 0l-1.4 1.6q-5.1-4.4-10.2 0zm2.5 3q4-4 8 0L25 9.5q-2.5-2.3-5 0zm2.4 2.6q1.6-1.6 3.2 0L22.5 13z"/>
                      <rect x="33" y="4" width="13" height="7" rx="2" fill="none" stroke="currentColor"/><rect x="34.5" y="5.5" width="10" height="4" rx="1"/><path d="M47 6h1v3h-1z"/>
                    </svg>
                  </div>
                  <div class="phone-chat">
                    <div class="chat-bar">{chevron}<b>Аня<small>в сети</small></b><span>А</span></div>
                    <div class="chat-log">
                      <small>Сегодня</small>
                      <p>Всё в силе? <time>18:36</time></p>
                      <p>Конечно! <time>18:37</time></p>
                      <p>Во сколько встречаемся? <time>18:40</time></p>
                      <p class="last-bubble">Давай в <b>20:00</b>? <time>изм. 18:42</time></p>
                    </div>
                    <div class="phone-field">Сообщение <span>{plane}</span></div>
                  </div>
                  <div class="phone-stats">
                    <div class="stat-profile"><span>А</span>Аня<small>Последние 7 дней</small></div>
                    <div class="stat-chart">
                      <strong>1 284</strong>сообщения за неделю
                      <div class="stat-bars">{''.join(f'<div><i></i>{day}</div>' for day in ('Пн','Вт','Ср','Чт','Пт','Сб','Вс'))}</div>
                    </div>
                    <div class="stat-details"><span>Больше всего <b>в субботу</b></span><strong>299</strong></div>
                  </div>
                  <div class="home-line"></div>
                </div>
              </div>
              <div class="float-note note-edit">
                <div class="note-symbol">{edit_icon}</div>
                <div><b>Время изменилось</b><span><s>19:00</s> {chevron} <strong>20:00</strong></span></div>
              </div>
              <div class="float-note note-delete">
                <img width="48" height="48" src="/nyan-icon.webp?v={ASSET_VERSION}" alt="">
                <div><b>Nyan message</b><span>Аня · Сообщение удалено</span><strong>Давай в 20:00?</strong></div>
              </div>
              <div class="float-note note-stats">
                <div class="note-symbol">{star}</div>
                <div><b>Самый активный день</b><strong>Суббота</strong></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section class="studio" id="features" aria-labelledby="features-title">
      <div class="wrap">
        <h2 id="features-title">Попробуй <em>сам</em><span class="title-spark" aria-hidden="true">{star}</span></h2>
        <div class="carousel-tabs" role="tablist" aria-label="Возможности Nyan" hidden>
          <button role="tab" id="tab-0" aria-controls="slide-0" aria-selected="true">Уведомления</button>
          <button role="tab" id="tab-1" aria-controls="slide-1" aria-selected="false">Статистика</button>
          <button role="tab" id="tab-2" aria-controls="slide-2" aria-selected="false">Архив</button>
          <button role="tab" id="tab-3" aria-controls="slide-3" aria-selected="false">Итоги</button>
        </div>
        <div class="feature-deck light">
          <article role="tabpanel" id="slide-0" class="feature" aria-labelledby="tab-0" tabindex="0">
            <div class="feature-copy">
              <h3>Что там было?</h3>
              <p>Если собеседник исправит сообщение, бот покажет обе версии. Если удалит, пришлёт сохранённый текст.</p>
              <p class="try">Измени или удали сообщение Ани в&nbsp;примере.</p>
            </div>
            <div class="example chat-demo">
              <div class="demo-chat">
                <div class="bubble-wrap">
                  <b>Аня</b>
                  <p class="bubble">Встретимся в <span id="meeting">19:00</span>?</p>
                  <p class="deleted-label" hidden>Сообщение удалено</p>
                </div>
                <div class="demo-actions">
                  <button type="button" id="demo-edit">{edit_icon}Изменить</button>
                  <button type="button" id="demo-delete">{trash_icon}Удалить</button>
                </div>
              </div>
              <div class="demo-feedback" aria-live="polite" aria-atomic="true">
                <img src="/nyan-icon.webp?v={ASSET_VERSION}" alt="" width="42" height="42">
                <div><strong>Nyan message</strong><p id="demo-result">Здесь появится уведомление от бота.</p></div>
              </div>
              <button type="button" class="restart" id="demo-reset" disabled>
                <svg class="line-icon" width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4v6h6M3 10a9 9 0 1 1 1 7"/></svg>Начать заново
              </button>
            </div>
          </article>
          <article role="tabpanel" id="slide-1" class="feature" aria-labelledby="tab-1" tabindex="0">
            <div class="feature-copy">
              <h3>Как прошла неделя?</h3>
              <p>Сколько сообщений вы отправили, изменили и удалили за семь дней? В Pro ещё видно, кто чаще пишет первым и как быстро вы отвечаете друг другу.</p>
              <a class="text-link" href="/app">Открыть статистику {chevron}</a>
            </div>
            <div class="example graph">
              <div class="graph-count" aria-live="polite"><strong>1 284</strong><span>сообщения за неделю</span></div>
              <div class="week" aria-label="Сообщения по дням">{days}</div>
              <button class="restart" type="button" id="week-reset">Вся неделя</button>
            </div>
          </article>
          <article role="tabpanel" id="slide-2" class="feature" aria-labelledby="tab-2" tabindex="0">
            <div class="feature-copy">
              <h3>Где встречаемся?</h3>
              <p>В архиве Pro можно найти нужное слово в удалённых сообщениях и прошлых версиях. Записи можно выгрузить в файл JSONL.</p>
              <p class="try">Попробуй найти «метро» или «Лесная».</p>
            </div>
            <div class="example archive-demo">
              <label class="demo-search">
                <svg class="line-icon" width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 6 6"/></svg>
                <input type="search" placeholder="Поиск в архиве" aria-label="Поиск в примере архива" maxlength="80" autocomplete="off">
              </label>
              <div class="search-results" aria-live="polite">
                <p><b>Аня · сегодня</b><span>Встречаемся у метро «Лесная»</span></p>
                <p><b>Макс · вчера</b><span>Улица Лесная, 12</span></p>
                <p><b>Аня · вчера</b><span>Я уже в кафе, жду тебя</span></p>
                <div hidden>Ничего не нашлось. Попробуй другое слово.</div>
              </div>
            </div>
          </article>
          <article role="tabpanel" id="slide-3" class="feature" aria-labelledby="tab-3" tabindex="0">
            <div class="feature-copy">
              <h3>Ваш месяц в&nbsp;цифрах</h3>
              <p>Собери в Pro карточку с итогами переписки за выбранный период. Сохрани её в PNG и поделись с друзьями.</p>
              <p class="try">Проверь, как выглядит карточка без&nbsp;имён.</p>
            </div>
            <div class="example highlights">
              <div class="recap">
                <span aria-hidden="true">{star}</span>
                <b id="recap-names">Аня и Макс</b><strong>8 420</strong>сообщений за сентябрь
              </div>
              <label class="privacy-switch"><input type="checkbox" id="hide-names"><span></span>Скрыть имена</label>
            </div>
          </article>
        </div>
      </div>
    </section>

    <section id="more" class="connect light" aria-labelledby="connect-heading">
      <div class="wrap split">
        <div class="connect-copy">
          <h2 id="connect-heading">Как подключить <em>Nyan?</em></h2>
          <a class="text-link" href="/help#connect">Инструкция с картинками {chevron}</a>
          <div class="flight" aria-hidden="true">
            <svg viewBox="0 0 390 144" fill="none">
              <path id="flight-path" pathLength="1" d="M6 106C61 142 176 134 191 68C204 8 136 24 151 71C168 124 266 112 363 24"/>
              <g class="airplane" transform="translate(363 24)">
                <circle r="29" fill="#8758cc"/>
                <g transform="translate(-17 -16) scale(1.45)">{plane}</g>
              </g>
            </svg>
          </div>
        </div>
        <ol>
          <li><h3>Открой <a href="{escape(bot_href, quote=True)}">бота в Telegram</a></h3>
            <p>Нажми «Подключить аккаунт» и скопируй имя бота.</p></li>
          <li><h3>Выбери личные чаты</h3>
            <p>В настройках Telegram открой «Автоматизация чатов» или «Чат-боты» в Telegram Business. Вставь имя бота и выбери, к каким чатам дать доступ.</p></li>
          <li><h3>Проверь уведомления</h3>
            <p>Вернись в Nyan и нажми «Проверить сообщения». Бот подскажет, как провести тест.</p></li>
        </ol>
      </div>
    </section>

    <section id="pricing" class="plans" aria-labelledby="pricing-heading">
      <div class="wrap">
        <h2 id="pricing-heading">Тарифы</h2>
        <div class="plan-grid">
          <article class="plan">
            <h3>Free</h3>
            <p class="price"><strong>0 ₽</strong> навсегда</p>
            <ul>
              <li>Уведомления о правках и удалениях</li>
              <li>Фильтры для своих и чужих сообщений, пауза уведомлений</li>
              <li>Счётчики сообщений, правок и удалений за последние 7 дней</li>
            </ul>
            <a class="pill-cta" href="{escape(bot_href, quote=True)}">Подключить бесплатно</a>
          </article>
          <article class="plan pro">
            <h3>Pro <span aria-hidden="true">{star}</span></h3>
            <div class="pro-spark" aria-hidden="true">{star}{star}{star}</div>
            <p class="price"><strong>{escape(price_rub)} ₽</strong> за 30 дней</p>
            <ul>
              <li>Все возможности Free</li>
              <li>Архив с поиском и выгрузкой</li>
              <li>Подробная статистика, рейтинги и частые слова</li>
              <li>Карточки итогов и импорт переписки</li>
            </ul>
            <a class="pill-cta" href="/pay">Оформить Pro {chevron}</a>
          </article>
        </div>
        <p class="payment-note">На сайте оплата разовая. <a href="{escape(pay_bot_href, quote=True)}">В Telegram</a> подписка за {escape(price_stars)} Stars продлевается каждые 30 дней.{trial_note}</p>
      </div>
    </section>
    <section class="faq light" id="faq" aria-labelledby="faq-heading">
      <div class="wrap split">
        <h2 id="faq-heading">Частые <br><em>вопросы</em></h2>
        <div class="faq-list">{faq_html}</div>
      </div>
    </section>
    <section class="start" id="start" aria-labelledby="start-heading">
      <div class="wrap">
        <div class="last-copy">
          <h2 id="start-heading">Открой <em>Nyan</em><br>в Telegram</h2>
          <a class="pill-cta pill-cta-primary" href="{escape(bot_href, quote=True)}">{plane}Подключить бесплатно</a>
        </div>
        <div class="farewell" aria-hidden="true">
          <span class="shine shine-a">{star}</span><span class="shine shine-d">{star}</span>
          <img class="pro-art" loading="lazy" src="/nyan-pro.jpg?v={LANDING_VERSION}" width="736" height="736" alt="">
        </div>
      </div>
    </section>
  </main>
  <footer class="home-footer">
    <div class="wrap">
      <div class="footer-row">
        <a href="#top" aria-label="Nyan message, в начало">{logo}</a>
        <nav aria-label="Ссылки в подвале">
          <a href="/app">Статистика</a><a href="/login">Вход</a><a href="/pay">Оплата Pro</a><a href="/help">Справка</a>
          <a href="/privacy">Приватность</a><a href="/terms">Условия</a>
          <a href="{escape(PROJECT_CHANNEL_URL, quote=True)}">Канал проекта</a>{support_footer}
        </nav>
      </div>
      <p>Nyan message работает независимо от Telegram FZ-LLC.</p>
    </div>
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
  <meta name="color-scheme" content="dark light">
  <meta name="theme-color" content="#5E3CE8">
  <title>Вход в статистику · Nyan message</title>
  <meta name="description" content="Войди в веб-кабинет Nyan message через Telegram или привязанную электронную почту, чтобы смотреть статистику чатов и архив в браузере.">
  <link rel="canonical" href="{escape(base + '/login', quote=True)}">
  <link rel="icon" href="/nyan-icon.webp?v={ASSET_VERSION}">
  <link rel="stylesheet" href="/landing.css?v={LANDING_VERSION}">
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
  <link rel="stylesheet" href="/landing.css?v={LANDING_VERSION}">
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
