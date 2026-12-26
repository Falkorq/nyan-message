<div align="center">

<p>
  <b>English</b> · <a href="README.ru.md">Русский</a>
</p>

<h1>Nyan message</h1>

Telegram Business bot for message history, edit diffs, deletion alerts, and chat statistics.
Includes a Telegram Mini App, browser workspace (`/app`), and encrypted SQLite storage.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Storage](https://img.shields.io/badge/storage-AES--256--GCM-5B7EC2?style=flat-square)](#storage-and-privacy)
[![Tests](https://img.shields.io/badge/tests-853_passed-2ea44f?style=flat-square)](#tests)
[![License](https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square)](LICENSE)

<img src="docs/cover.png" alt="Nyan message cover card" width="820" />

<sub><a href="#setup">Setup</a> · <a href="USER_GUIDE.md">User guide</a> · <a href="docs/PRIVACY.md">Privacy</a> · <a href="docs/RELEASE_OPERATIONS.md">Operations</a></sub>

</div>

## Overview

Nyan message connects to a Telegram Business account through the standard Bot API (no user MTProto session needed for core tracking). When a contact edits or deletes a message in an allowed chat, the bot sends the diff or saved copy to your private chat.

Statistics, archive search, and Telegram Desktop JSON import work in both the Telegram Mini App and a regular browser at `/app` (login via Telegram Login Widget, one-tap bot link, or email OTP).

## Features

| Area | Details |
|---|---|
| **Edit and delete alerts** | Saves incoming Business messages, shows before/after text on edits, notifies on deletions, supports quiet mode and per-chat filters |
| **Mini App and `/app`** | Searchable archive, activity charts, response-time stats, multi-account view, and desktop/mobile layouts |
| **Wrapped cards and import** | `/wrapped` generates top-contact summary cards; imports Telegram Desktop JSON exports up to 95 MB with deduplication |
| **Billing and Free/Pro** | Free tier (alerts + 7-day counters) and Pro tier (full stats, archive, import), Telegram Stars auto-renew and refunds, Platega SBP, optional Crypto Bot / xRocket, web checkout (`/pay`), and dedicated `payment_bot.py` |
| **Encryption and retention** | Message bodies and raw updates encrypted with AES-256-GCM (`NYANDB2`); scheduled cleanup (`30d` messages, `20d` versions, `600d` stats); user erasure backed by `erasure-guard.aes` |
| **Delivery queue** | Persistent `incoming_updates` and `outbox` SQLite tables, 429 retry backoff, quarantine for malformed events, graceful shutdown |
| **Admin console** | `/admin` in bot and web: user lookup, Pro grants/revokes, broadcasts with preview, ad-campaign funnels, cohorts, CSV export |

## Setup

Requires Python 3.11+, a token from [@BotFather](https://t.me/BotFather), and a Telegram account with Business bot support. HTTPS is required for the Mini App.

```bash
git clone https://github.com/Falkorq/nyan-message.git
cd nyan-message
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `BOT_TOKEN`, `MY_CHAT_ID`, `MY_ACCOUNT_IDS`, `BOT_USERNAME`, and `SUPPORT_CONTACT` in `.env` (full reference in [`.env.example`](.env.example)), generate the storage encryption key, and run:

```bash
python generate_encryption_key.py
python app.py
```

`generate_encryption_key.py` writes `MESSAGE_ENCRYPTION_KEY` directly to `.env` without printing it. Store a copy of that key off the server: encrypted databases and backups cannot be read without it.

Full server and HTTPS setup: [docs/SETUP.md](docs/SETUP.md), [docs/MINI_APP.md](docs/MINI_APP.md).

## Commands

| Command | Action |
|---|---|
| `/menu` | Main menu and current status |
| `/connect` | Business account connection steps |
| `/status` | Connection and collection status |
| `/chatstats` | Chat stats summary and Mini App link |
| `/wrapped` | Render top-contacts recap card |
| `/subscription` | Free / Pro status and billing |
| `/notifications` | Edit/delete filters and delivery pause |
| `/data` | Pause collection or delete stored data |
| `/admin`, `/ads`, `/users` | Owner panel and campaign stats |
| `/help`, `/privacy`, `/paysupport` | Help, privacy info, payment support |

## Storage and privacy

- Incoming envelopes and message text are encrypted at rest with AES-256-GCM (`message_crypto.py`).
- Cleanup runs automatically on schedule (`RETENTION_DAYS=30`, `ARCHIVE_RETENTION_DAYS=20`, `STATS_DETAIL_RETENTION_DAYS=600`). Full table list in [docs/STORAGE_RETENTION.md](docs/STORAGE_RETENTION.md).
- Optional daily Telegram backups (`BACKUP_CHAT_ID`) send `database.sqlite3.aes` and `erasure-guard.aes` in encrypted chunks with SHA-256 manifests. `.env`, tokens, and keys are never included.

Restore from a backup into a fresh file:

```bash
python storage_admin.py restore --source database.sqlite3.aes --target restored.sqlite3 --ledger erasure-guard.aes
```

## Tests

```bash
python -B -m pip install -r requirements-dev.txt
python -B -W error::SyntaxWarning -m unittest discover -s tests
```

`unittest` runs 853 unit and integration tests with warnings treated as errors (one shell deploy test is skipped on Windows hosts without `bash`). The React web workspace has its own Vitest suite (`cd web && npm test`, 83 tests) and production build (`npm run build` → `business_tools/web_next/`). End-to-end Playwright checks (`tests/smoke_archive_statistics.py`, `tests/browser_site_and_web_auth.py`, `tests/browser_web_workspace.py`) run against synthetic fixtures or in [GitHub Actions](.github/workflows/ci.yml).

## Domains

| URL | Role |
|---|---|
| `https://nyaaa.moe` | Landing, SEO and public pages |
| `https://web.nyaaa.moe` | React web workspace (`web/` → `business_tools/web_next/`) |
| `https://stats.nyaaa.moe` | Telegram Mini App and owner admin console (legacy client) |

## Project layout

```text
app.py, bot.py                         Entrypoint, Business handlers, schedulers
reliable.py, handler_errors.py         incoming_updates, outbox, retry, quarantine
message_crypto.py, erasure_guard.py    AES-256-GCM storage and deletion ledger
billing*.py, payment_bot.py            Free/Pro plans, Stars, Platega, web checkout
web_auth.py, site_pages.py             Telegram Login, email OTP, landing, /pay
web/                                   React + TypeScript workspace (Vite, CSS Modules, Vitest)
business_tools/web_next/               Built React bundle served on web.nyaaa.moe
business_tools/                        Analytics, archive, JSON import, cards, web API, Mini App
admin_*.py, growth*.py, referrals.py   Owner console, funnels, cohorts, referrals
storage_*.py, encrypted_backup.py      Retention cleanup and encrypted offsite backups
profile_monitor/                       Optional restricted Telethon profile watcher
scripts/, tests/, docs/                Utilities, tests, operator docs
```

## Documentation

- [User guide](USER_GUIDE.md) · [Setup](docs/SETUP.md) · [Mini App](docs/MINI_APP.md)
- [Payments](docs/FREEMIUM_PAYMENTS.md) · [Encryption](docs/MESSAGE_ENCRYPTION.md) · [Storage retention](docs/STORAGE_RETENTION.md)
- [Growth analytics](docs/GROWTH_ANALYTICS.md) · [Privacy](docs/PRIVACY.md) · [Operations](docs/RELEASE_OPERATIONS.md)

## License

[MIT](LICENSE)
