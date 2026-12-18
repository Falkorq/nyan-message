<div align="center">

<p>
  <a href="README.md">English</a> · <b>Русский</b>
</p>

<h1>Nyan message</h1>

**Telegram Business → зашифрованная история сообщений, правки и аналитика чатов.**

Self-hosted бот для Telegram Business с Mini App и полноценным веб-кабинетом
(`/app`), шифрованием SQLite (`AES-256-GCM`), уведомлениями о правках и
удалениях, карточками итогов `/wrapped`, SEO-лендингом, веб-оплатой (`/pay`) и
зашифрованными offsite-бэкапами в Telegram.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Crypto](https://img.shields.io/badge/storage-AES--256--GCM-5B7EC2?style=flat-square)](#шифрование-приватность-и-бэкапы)
[![UI](https://img.shields.io/badge/UI-Mini_App_%2B_Web-2CA5E0?style=flat-square)](#возможности)
[![Tests](https://img.shields.io/badge/tests-752_passed-2ea44f?style=flat-square)](#тесты)
[![Playwright](https://img.shields.io/badge/Playwright-smoke_QA-2ea44f?style=flat-square)](#тесты)
[![License](https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square)](LICENSE)

<img src="docs/cover.svg" alt="Nyan message: история сообщений в Telegram Business" width="820" />

<sub><a href="#первый-запуск">Первый запуск</a> · <a href="USER_GUIDE.md">Руководство пользователя</a> · <a href="docs/PROJECT_REVIEW_2026-12-17.md">Аудит и готовность</a> · <a href="docs/PRIVACY.md">Данные и приватность</a></sub>

</div>

> [!NOTE]
> Основная работа (Telegram Business, уведомления, статистика, Mini App и
> браузерный доступ) не требует пользовательской MTProto-сессии. Тексты
> сообщений и входящие конверты шифруются на диске ключом `AES-256-GCM`
> (`Storage v2`) в связке с журналом удалений `erasure-guard.aes`.

## Содержание

- [Возможности](#возможности)
- [Архитектура](#архитектура)
- [Первый запуск](#первый-запуск)
- [Управление в Telegram](#управление-в-telegram)
- [Шифрование, приватность и бэкапы](#шифрование-приватность-и-бэкапы)
- [Тесты](#тесты)
- [Устройство проекта](#устройство-проекта)
- [Документация](#документация)
- [Лицензия](#лицензия)

## Возможности

| Возможность | Что доступно |
| --- | --- |
| **История правок и удалений** | Сохраняет полученные Business-сообщения, показывает «было / стало» при правке и присылает уведомления об удалениях с гибкими фильтрами и паузой доставки |
| **Mini App и браузер (`/app`)** | Архив с поиском и фильтрами, статистика активности, слова, время ответа, объединение по нескольким аккаунтам в Telegram Mini App и обычном браузере (вход через Telegram или email OTP) |
| **Карточки и импорт JSON** | Генерация карточек итогов `/wrapped` и импорт истории из Telegram Desktop JSON (до 128 МБ) с предпросмотром и защитой от дублей |
| **Free / Pro и веб-оплата** | Тарифы Free и Pro, выделенный платёжный бот (`payment_bot.py`), оплата на сайте (`/pay`), Telegram Stars с автопродлением и возвратами, Platega СБП, опциональные Crypto Bot / xRocket и реферальный кошелёк |
| **Шифрование и очистка** | `AES-256-GCM` (`NYANDB2`), сроки хранения (`30д` сообщения / `20д` версии / `600д` статистика), удаление данных пользователем с `erasure-guard.aes` и зашифрованные бэкапы |
| **Надёжная доставка** | Сохранение входящих событий (`incoming_updates`) и очереди `outbox`, повторы при временных сбоях, карантин и мягкое завершение по `SIGTERM`/`SIGINT` |
| **Панель владельца** | `/admin` в боте и вебе: поиск пользователей, выдача/отзыв Pro, рассылки с превью и прогрессом, воронки закупов, когорты и CSV-выгрузки |

## Архитектура

```mermaid
flowchart LR
    subgraph Telegram
        BIZ["Telegram Business чаты"]
        USR["Пользователи · Mini App и бот"]
        PAY["Выделенный платёжный бот"]
    end

    subgraph Core["Nyan message (Python 3.11+)"]
        APP["app.py · reliable.py<br/>incoming_updates · outbox"]
        WEB["business_tools/webapp.py<br/>SEO / · /app · /pay · /admin"]
        ENC["Storage v2 (AES-256-GCM)<br/>SQLite + erasure-guard.aes"]
        BKP["encrypted_backup.py<br/>offsite_backup.py"]
    end

    BIZ --> APP
    USR <--> APP
    USR <--> WEB
    PAY <--> ENC
    APP <--> ENC
    WEB <--> ENC
    ENC --> BKP
    BKP -.->|зашифрованные ZIP-части| USR
```

## Первый запуск

Нужны **Python 3.11+**, токен от [@BotFather](https://t.me/BotFather) и
Telegram-аккаунт с поддержкой Business-ботов (для Mini App нужен HTTPS).

```bash
git clone https://github.com/Falkorq/nyan-message.git
cd nyan-message
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cp .env.example .env
```

Заполните основные переменные в `.env` (`BOT_TOKEN`, `MY_CHAT_ID`,
`MY_ACCOUNT_IDS`, `BOT_USERNAME`, `SUPPORT_CONTACT` — полный список в
[`.env.example`](.env.example)), затем сгенерируйте ключ хранения и запустите:

```bash
python generate_encryption_key.py
python app.py
```

Генератор записывает `MESSAGE_ENCRYPTION_KEY` в `.env` без вывода в консоль.
Сохраните этот ключ отдельно от сервера — без него нельзя расшифровать архив и
резервные копии.

Подробные гайды по HTTPS, серверу и хостингу: [docs/SETUP.md](docs/SETUP.md),
[docs/MINI_APP.md](docs/MINI_APP.md) и
[docs/PTERODACTYL_UPDATE.md](docs/PTERODACTYL_UPDATE.md).

## Управление в Telegram

| Команда | Назначение |
| --- | --- |
| `/menu` | Главное меню и статус |
| `/connect` | Пошаговое подключение Business-аккаунта |
| `/status` | Состояние подключения и сбора |
| `/chatstats` | Открыть статистику и Mini App |
| `/wrapped` | Создать карточку с топом собеседников |
| `/subscription` | Управление подпиской Free / Pro |
| `/notifications` | Настройка уведомлений и пауза доставки |
| `/data` | Остановка/возобновление сбора или удаление данных |
| `/admin`, `/ads`, `/users` | Панель владельца, аналитика закупов и пользователи |
| `/help`, `/privacy`, `/paysupport` | Справка, приватность и помощь с оплатой |

Полный перечень команд и сценариев — в [руководстве пользователя](USER_GUIDE.md).

## Шифрование, приватность и бэкапы

- Тексты сообщений и входящие конверты шифруются `AES-256-GCM`
  (`message_crypto.py`, `NYANDB2`).
- Автоочистка БД по расписанию: `30` дней для сообщений, `20` дней для архивных
  версий, `600` дней для детальной статистики ([docs/STORAGE_RETENTION.md](docs/STORAGE_RETENTION.md)).
- Суточные зашифрованные бэкапы в Telegram (`BACKUP_CHAT_ID`) отправляют только
  `database.sqlite3.aes` и `erasure-guard.aes` (частями до 45 МиБ с SHA-256
  манифестом) — без `.env`, токенов и ключа. Безопасное восстановление:

```bash
python storage_admin.py restore --source database.sqlite3.aes --target restored.sqlite3 --ledger erasure-guard.aes
```

## Тесты

```bash
python -B -m pip install -r requirements-dev.txt
python -B -W error::SyntaxWarning -m unittest discover -s tests
python -B scripts/build_hosting.py --release-date 2026-12-17 --output /tmp/nyan-check.zip
```

**752 юнит- и интеграционных теста** проходят без предупреждений
(`-W error::SyntaxWarning`), плюс сквозные Playwright-проверки
(`tests/smoke_archive_statistics.py`, `tests/browser_site_and_web_auth.py`),
автоматически запускаемые в [GitHub Actions CI](.github/workflows/ci.yml).

## Устройство проекта

```text
app.py · bot.py                        # Точка входа, Business-обработчики и планировщики
reliable.py · handler_errors.py        # Очереди incoming_updates, outbox и карантин
message_crypto.py · erasure_guard.py   # Шифрование AES-256-GCM Storage v2 и журнал удалений
billing*.py · payment_bot.py           # Free/Pro, Stars, Platega, веб-оплата и платёжный бот
web_auth.py · site_pages.py            # Telegram Login, email OTP, SEO-лендинг и /pay
business_tools/                        # Статистика, архив, импорт JSON, карточки, API и Mini App
admin_*.py · growth*.py · referrals.py # Панель владельца, воронки, когорты и реферальный кошелёк
storage_*.py · encrypted_backup.py     # Очистка БД, зашифрованные и Telegram offsite-бэкапы
profile_monitor/                       # Опциональный закрытый мониторинг профилей (Telethon)
scripts/ · tests/ · docs/              # Сборка хостинга, 752+ тестов и документация
```

## Документация

- [Руководство пользователя](USER_GUIDE.md) · [Настройка](docs/SETUP.md) · [Mini App](docs/MINI_APP.md)
- [Free / Pro и оплаты](docs/FREEMIUM_PAYMENTS.md) · [Шифрование](docs/MESSAGE_ENCRYPTION.md) · [Сроки хранения](docs/STORAGE_RETENTION.md)
- [Аналитика роста](docs/GROWTH_ANALYTICS.md) · [Приватность](docs/PRIVACY.md) · [Обновление на хостинге](docs/PTERODACTYL_UPDATE.md)
- [Аудит и готовность (17.12.2026)](docs/PROJECT_REVIEW_2026-12-17.md)

## Лицензия

[MIT](LICENSE)
