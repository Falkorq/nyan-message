<div align="center">

<p>
  <b>English</b> · <a href="README.ru.md">Русский</a>
</p>

<h1>Nyan message</h1>

**Telegram Business messages → encrypted history, edit diffs & chat analytics.**

Self-hosted Telegram Business bot with a Mini App and standalone web workspace
(`/app`), AES-256-GCM encrypted SQLite archive, deletion & edit notifications,
chat statistics & wrapped cards, SEO landing & web checkout (`/pay`), and
encrypted Telegram offsite backups.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Crypto](https://img.shields.io/badge/storage-AES--256--GCM-5B7EC2?style=flat-square)](#encryption--privacy)
[![UI](https://img.shields.io/badge/UI-Mini_App_%2B_Web-2CA5E0?style=flat-square)](#what-it-does)
[![Tests](https://img.shields.io/badge/tests-752_passed-2ea44f?style=flat-square)](#tests)
[![Playwright](https://img.shields.io/badge/Playwright-smoke_QA-2ea44f?style=flat-square)](#tests)
[![License](https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square)](LICENSE)

<img src="docs/cover.svg" alt="Nyan message — Telegram Business message history, edits, and analytics" width="820" />

<sub><a href="#quick-start">Quick start</a> · <a href="USER_GUIDE.md">User guide</a> · <a href="docs/PROJECT_REVIEW_2026-12-17.md">Readiness audit</a> · <a href="docs/PRIVACY.md">Privacy &amp; retention</a></sub>

</div>

> [!NOTE]
> Core Telegram Business tracking, notifications, analytics, Mini App, and web
> access run on standard Bot API without requiring a personal MTProto user
> session. Message texts and envelopes are encrypted at rest with
> `AES-256-GCM` (`Storage v2`) and paired with a durable `erasure-guard.aes`
> deletion ledger.

## Contents

- [What it does](#what-it-does)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Telegram commands](#telegram-commands)
- [Encryption, privacy & offsite backups](#encryption--privacy)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Documentation](#documentation)
- [License](#license)

## What it does

| Capability | What it gives you |
|---|---|
| **Edit & deletion alerts** | Captures incoming Telegram Business messages, shows before/after diffs on edits, and notifies on deletions with per-chat & quiet-mode filters |
| **Mini App + Browser workspace** | Searchable archive, chat timelines, activity charts, response-time analytics, and multi-account unified views in Telegram Mini App or any browser (`/app` via Telegram Login Widget, bot one-tap, or email OTP) |
| **Wrapped cards & JSON import** | Generates shareable top-contacts / chat summary image cards (`/wrapped`) and imports Telegram Desktop JSON chat exports (up to 128 MB) with deduplication |
| **Free / Pro & web checkout** | Tiered Free & Pro plans, dedicated payment bot (`payment_bot.py`), web checkout (`/pay`), native Telegram Stars auto-renew + refunds, Platega SBP, optional Crypto Bot / xRocket, and referral wallet |
| **Encrypted storage & erasure** | `AES-256-GCM` message storage (`NYANDB2`), explicit retention TTLs (`30d` messages / `20d` versions / `600d` stats), user self-deletion with `erasure-guard.aes`, and encrypted multi-part offsite backups |
| **Durable delivery pipeline** | Persistent `incoming_updates` + `outbox` queues, rate-limit backoff, error quarantine, and graceful `SIGTERM`/`SIGINT` shutdown |
| **Owner console & growth** | `/admin` bot & web dashboard: user lookup, Pro grants/revokes, segmented broadcasts with preview & progress, ad-campaign funnels, cohort retention, and CSV exports |

## Architecture

```mermaid
flowchart LR
    subgraph Telegram
        BIZ["Telegram Business Chats"]
        USR["Users · Mini App &amp; Bot"]
        PAY["Dedicated Payment Bot"]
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
    BKP -.->|encrypted ZIP chunks| USR
```

## Quick start

Requires **Python 3.11+**, a bot token from [@BotFather](https://t.me/BotFather),
and a Telegram account supporting Business bots (HTTPS required for Mini App).

```bash
git clone https://github.com/Falkorq/nyan-message.git
cd nyan-message
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cp .env.example .env
```

Fill the core variables in `.env` (`BOT_TOKEN`, `MY_CHAT_ID`, `MY_ACCOUNT_IDS`,
`BOT_USERNAME`, `SUPPORT_CONTACT` — full list in [`.env.example`](.env.example)),
then generate the storage key and start:

```bash
python generate_encryption_key.py
python app.py
```

`generate_encryption_key.py` writes `MESSAGE_ENCRYPTION_KEY` directly into
`.env` without printing it to stdout. Keep a safe offline backup of this key —
encrypted archives and offsite backups cannot be decrypted without it.

See [docs/SETUP.md](docs/SETUP.md), [docs/MINI_APP.md](docs/MINI_APP.md), and
[docs/PTERODACTYL_UPDATE.md](docs/PTERODACTYL_UPDATE.md) for production HTTPS
and hosting deployment.

## Telegram commands

| Command | Purpose |
|---|---|
| `/menu` | Open main menu & status |
| `/connect` | Step-by-step Telegram Business connection guide |
| `/status` | Check connection & collection health |
| `/chatstats` | Open statistics summary & Mini App |
| `/wrapped` | Render top-contacts / chat recap image card |
| `/subscription` | Manage Free / Pro plan |
| `/notifications` | Configure edit/delete alerts or pause delivery |
| `/data` | Pause/resume collection or erase personal data |
| `/admin`, `/ads`, `/users` | Owner console, campaign analytics & user management |
| `/help`, `/privacy`, `/paysupport` | Help, privacy details & billing support |

## Encryption & privacy

- Message texts and raw incoming envelopes are encrypted with `AES-256-GCM`
  (`message_crypto.py`, `NYANDB2`).
- Automatic retention cleanup runs on schedule (`RETENTION_DAYS=30`,
  `ARCHIVE_RETENTION_DAYS=20`, `STATS_DETAIL_RETENTION_DAYS=600`; details in
  [docs/STORAGE_RETENTION.md](docs/STORAGE_RETENTION.md)).
- Daily encrypted offsite backups (`BACKUP_CHAT_ID`) send only
  `database.sqlite3.aes` + `erasure-guard.aes` (chunked ≤ 45 MiB with SHA-256
  manifests), never `.env`, tokens, or encryption keys. Restore safely via:

```bash
python storage_admin.py restore --source database.sqlite3.aes --target restored.sqlite3 --ledger erasure-guard.aes
```

## Tests

```bash
python -B -m pip install -r requirements-dev.txt
python -B -W error::SyntaxWarning -m unittest discover -s tests
python -B scripts/build_hosting.py --release-date 2026-12-17 --output /tmp/nyan-check.zip
```

**752 unit & integration tests** pass with zero warnings (`-W error::SyntaxWarning`),
alongside Playwright browser suites (`tests/smoke_archive_statistics.py`,
`tests/browser_site_and_web_auth.py`) wired into [GitHub Actions CI](.github/workflows/ci.yml).

## Project layout

```text
app.py · bot.py                        # Entrypoint, Business event handlers & schedulers
reliable.py · handler_errors.py        # Durable incoming_updates, outbox & quarantine
message_crypto.py · erasure_guard.py   # AES-256-GCM Storage v2 & deletion ledger
billing*.py · payment_bot.py           # Free/Pro plans, Stars, Platega & web checkout
web_auth.py · site_pages.py            # Telegram Login, email OTP, SEO landing & /pay
business_tools/                        # Analytics, archive, JSON import, cards, API & Mini App
admin_*.py · growth*.py · referrals.py # Owner console, funnels, cohorts & referral wallet
storage_*.py · encrypted_backup.py     # Retention jobs, encrypted & offsite Telegram backups
profile_monitor/                       # Optional restricted Telethon MTProto watcher
scripts/ · tests/ · docs/              # Maintenance scripts, 752+ tests & full docs
```

## Documentation

- [User guide](USER_GUIDE.md) · [Setup](docs/SETUP.md) · [Mini App](docs/MINI_APP.md)
- [Freemium & payments](docs/FREEMIUM_PAYMENTS.md) · [Encryption](docs/MESSAGE_ENCRYPTION.md) · [Storage retention](docs/STORAGE_RETENTION.md)
- [Growth analytics](docs/GROWTH_ANALYTICS.md) · [Privacy](docs/PRIVACY.md) · [Hosting update](docs/PTERODACTYL_UPDATE.md)
- [Project audit & readiness (2026-12-17)](docs/PROJECT_REVIEW_2026-12-17.md)

## License

[MIT](LICENSE)
