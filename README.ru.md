<div align="center">

<p>
  <a href="README.md">English</a> · <b>Русский</b>
</p>

<h1>Nyan message</h1>

Бот для Telegram Business: история сообщений, правки, уведомления об удалениях и статистика чатов.
Работает с Telegram Mini App, браузерным кабинетом (`/app`) и шифрованием базы SQLite.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Storage](https://img.shields.io/badge/storage-AES--256--GCM-5B7EC2?style=flat-square)](#хранение-и-приватность)
[![Tests](https://img.shields.io/badge/tests-853_passed-2ea44f?style=flat-square)](#тесты)
[![License](https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square)](LICENSE)

<img src="docs/cover.png" alt="Обложка Nyan message" width="820" />

<sub><a href="#запуск">Запуск</a> · <a href="USER_GUIDE.md">Руководство</a> · <a href="docs/PRIVACY.md">Приватность</a> · <a href="docs/RELEASE_OPERATIONS.md">Эксплуатация</a></sub>

</div>

## О проекте

Nyan message подключается к аккаунту Telegram Business через обычный Bot API (пользовательская MTProto-сессия для основной работы не нужна). Когда собеседник меняет или удаляет сообщение в разрешённом чате, бот присылает разницу или сохранённый текст в личный чат.

Статистика, поиск по архиву и импорт JSON из Telegram Desktop доступны в Telegram Mini App и в обычном браузере на `/app` (вход через Telegram Login Widget, ссылку из бота или почту с OTP).

## Что умеет

| Раздел | Подробности |
|---|---|
| **Правки и удаления** | Сохраняет входящие Business-сообщения, показывает «было / стало» при правке, шлёт уведомления об удалениях, поддерживает фильтры и паузу доставки |
| **Mini App и `/app`** | Поиск по архиву, графики активности, время ответа, объединение по нескольким аккаунтам, мобильная и десктопная версии |
| **Карточки и импорт** | `/wrapped` рисует карточки с топом собеседников; импорт экспортов Telegram Desktop JSON до 95 МБ с защитой от дублей |
| **Биллинг Free / Pro** | Free (уведомления и счётчики за 7 дней) и Pro (полная статистика, архив, импорт), Telegram Stars с автопродлением и возвратами, Platega СБП, опциональные Crypto Bot / xRocket, веб-оплата (`/pay`) и отдельный `payment_bot.py` |
| **Шифрование и очистка** | Тексты сообщений и конверты шифруются AES-256-GCM (`NYANDB2`); автоочистка (`30д` сообщения, `20д` версии, `600д` статистика); удаление данных пользователя через `erasure-guard.aes` |
| **Очередь доставки** | Постоянные таблицы `incoming_updates` и `outbox`, повторы при 429, карантин битых событий, мягкая остановка по сигналам |
| **Админка** | `/admin` в боте и вебе: поиск пользователей, выдача и отзыв Pro, рассылки с предпросмотром, воронки закупов, когорты, выгрузка CSV |

## Запуск

Нужны Python 3.11+, токен от [@BotFather](https://t.me/BotFather) и аккаунт Telegram с поддержкой Business-ботов. Для Mini App нужен HTTPS.

```bash
git clone https://github.com/Falkorq/nyan-message.git
cd nyan-message
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cp .env.example .env
```

Заполните `BOT_TOKEN`, `MY_CHAT_ID`, `MY_ACCOUNT_IDS`, `BOT_USERNAME` и `SUPPORT_CONTACT` в `.env` (все параметры в [`.env.example`](.env.example)), создайте ключ шифрования и запустите:

```bash
python generate_encryption_key.py
python app.py
```

`generate_encryption_key.py` записывает `MESSAGE_ENCRYPTION_KEY` в `.env` и не печатает его в консоль. Храните копию ключа вне сервера: без него зашифрованную базу и бэкапы прочитать нельзя.

Настройка сервера и HTTPS: [docs/SETUP.md](docs/SETUP.md), [docs/MINI_APP.md](docs/MINI_APP.md).

## Команды

| Команда | Назначение |
|---|---|
| `/menu` | Главное меню и статус |
| `/connect` | Подключение Business-аккаунта |
| `/status` | Состояние подключения и сбора |
| `/chatstats` | Статистика и переход в Mini App |
| `/wrapped` | Карточка итогов по перепискам |
| `/subscription` | Подписка Free / Pro |
| `/notifications` | Настройка уведомлений и пауза |
| `/data` | Пауза сбора или удаление своих данных |
| `/admin`, `/ads`, `/users` | Панель владельца и аналитика закупов |
| `/help`, `/privacy`, `/paysupport` | Справка, приватность, помощь с оплатой |

## Хранение и приватность

- Входящие конверты и тексты сообщений шифруются на диске ключом AES-256-GCM (`message_crypto.py`).
- Очистка запускается по расписанию (`RETENTION_DAYS=30`, `ARCHIVE_RETENTION_DAYS=20`, `STATS_DETAIL_RETENTION_DAYS=600`). Полный список таблиц: [docs/STORAGE_RETENTION.md](docs/STORAGE_RETENTION.md).
- Опциональные суточные бэкапы в Telegram (`BACKUP_CHAT_ID`) отправляют только `database.sqlite3.aes` и `erasure-guard.aes` частями с SHA-256 манифестом. `.env`, токены и ключ не отправляются.

Восстановление копии в отдельный файл:

```bash
python storage_admin.py restore --source database.sqlite3.aes --target restored.sqlite3 --ledger erasure-guard.aes
```

## Тесты

```bash
python -B -m pip install -r requirements-dev.txt
python -B -W error::SyntaxWarning -m unittest discover -s tests
```

`unittest` прогоняет 853 юнит- и интеграционных теста без предупреждений (один shell-тест деплоя пропускается на Windows-хостах без `bash`). У React-воркспейса свой набор Vitest (`cd web && npm test`, 83 теста) и продакшн-сборка (`npm run build` → `business_tools/web_next/`). Браузерные проверки Playwright (`tests/smoke_archive_statistics.py`, `tests/browser_site_and_web_auth.py`, `tests/browser_web_workspace.py`) запускаются на синтетических фикстурах или в [GitHub Actions](.github/workflows/ci.yml).

## Домены

| URL | Назначение |
|---|---|
| `https://nyaaa.moe` | Лендинг, SEO и публичные страницы |
| `https://web.nyaaa.moe` | React-воркспейс (`web/` → `business_tools/web_next/`) |
| `https://stats.nyaaa.moe` | Telegram Mini App и админ-панель владельца (legacy-клиент) |

## Структура

```text
app.py, bot.py                         Точка входа, Business-обработчики, планировщики
reliable.py, handler_errors.py         incoming_updates, outbox, повторы, карантин
message_crypto.py, erasure_guard.py    AES-256-GCM хранилище и журнал удалений
billing*.py, payment_bot.py            Тарифы Free/Pro, Stars, Platega, веб-оплата
web_auth.py, site_pages.py             Telegram Login, email OTP, лендинг, /pay
web/                                   React + TypeScript воркспейс (Vite, CSS Modules, Vitest)
business_tools/web_next/               Собранный React-бандл для web.nyaaa.moe
business_tools/                        Статистика, архив, импорт JSON, карточки, API, Mini App
admin_*.py, growth*.py, referrals.py   Панель владельца, воронки, когорты, рефералы
storage_*.py, encrypted_backup.py      Очистка БД и зашифрованные бэкапы в Telegram
profile_monitor/                       Опциональный закрытый мониторинг профилей (Telethon)
scripts/, tests/, docs/                Утилиты, тесты, документация
```

## Документация

- [Руководство](USER_GUIDE.md) · [Настройка](docs/SETUP.md) · [Mini App](docs/MINI_APP.md)
- [Оплаты](docs/FREEMIUM_PAYMENTS.md) · [Шифрование](docs/MESSAGE_ENCRYPTION.md) · [Сроки хранения](docs/STORAGE_RETENTION.md)
- [Аналитика роста](docs/GROWTH_ANALYTICS.md) · [Приватность](docs/PRIVACY.md) · [Эксплуатация](docs/RELEASE_OPERATIONS.md)

## Лицензия

[MIT](LICENSE)
