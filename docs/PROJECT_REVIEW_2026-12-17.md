# Комплексный аудит, оценка готовности и план исправлений Nyan message

**Репозиторий:** `F:\projects\bots\business-message-watcher`  
**Дата аудита:** 17 декабря 2026 (Milestone 1–2)  
**Режим:** Аудит кода, UI/UX, тестов и документации (включая синхронизацию живой документации в `.md`; рабочий код, frontend-ресурсы, конфигурация, зависимости и тесты не изменялись)

---

## 1. Резюме и область аудита

### 1.1. Состояние рабочего дерева и окружения
- **Ветка и коммит:** `main` (`876b5b9`), с ~130 незафиксированными изменениями/неотслеживаемыми файлами в рабочем дереве (включая `bots.lnk`, 2 устаревших ZIP-архива, файлы `.sha256` и локальные каталоги `migration/` / `messages.sqlite3` / `.env`, исключённые `.gitignore`).
- **Инвентарь исходников и документации:**
  - Проверены **243** `.py`-файла проекта (исключая `.venv/` и `outputs/`), frontend-ресурсы Mini App (`business_tools/web/`), публичные страницы (`public_pages.py`, `legal_pages.py`) и скрипты `scripts/`.
  - Классифицированы все **114** существовавших до цикла `.md`-файлов: **22** активных живых документа и **92** исторических отчёта/журнала обновлений (сохранены без переписывания).
- **Примечание о локальном `.venv`:** встроенный в репозиторий `.venv\Scripts\python.exe` ссылается на отсутствующий путь `C:\Users\falkor\AppData\Local\Programs\Python\Python314\python.exe` и неработоспособен. Все изолированные прогоны выполнены в чистом временном venv на **Python 3.12.10** с `requirements-dev.txt` и `PYTHONDONTWRITEBYTECODE=1` (`python -B`).

### 1.2. Область аудита и критерии навыков
Аудит охватывает 5 подсистем (`C1`–`C5`) и 6 специализированных чек-листов:
1. **`C1` — Telegram Bot & Business/Profile Core:** `app.py`, `bot.py`, `runtime_version.py`, `startup_config.py`, `shutdown_signals.py`, `safe_logging.py`, `reliable.py`, `handler_errors.py`, `access_control.py`, `admin_*.py`, `business_notifications.py`, `notification_*.py`, `product_copy.py`, `product_status.py`, `basic_stats.py`, `profile_monitor/*.py`, `business_tools/*.py` (бизнес-ядро). Критерии: **`Telegram Bot Builder`** + надёжность и безопасность.
2. **`C2` — Backend, Billing, Crypto/Storage, Growth, Public Pages & Hygiene:** `billing*.py`, `payment_providers.py`, `stars_payments.py`, `subscription_lifecycle.py`, `memberships.py`, `test_subscription_ui.py`, `message_crypto.py`, `message_archive.py`, `*backup*.py`, `erasure_guard.py`, `product_state.py`, `storage_*.py`, `referrals.py`, `referral_wallet.py`, `growth*.py`, `lifecycle_*.py`, `legal_pages.py`, `public_pages.py`, `scripts/*.py`, а также гигиена репозитория (`migration/`, `messages.sqlite3`, `.env`, `*.zip`/`*.sha256`, `bots.lnk`).
3. **`C3` — Mini App Web UI, Admin UI, Public Pages & Bot UI:** `business_tools/web/*`, `business_tools/webapp.py`, `web_*.py`, `archive_feed.py`, `mini_app_links.py`, `public_ui.py`, `billing_ui.py`, `billing_icons.py`, `referral_ui.py`, `business_tools/ui.py`, `profile_monitor/ui.py`, `profile_monitor/style.py`, `bot_design.py`, `ui_*.py`. Критерии: **`audit-ai-design-slop`**, **`accessibility` (WCAG 2.2 AA)**, **`better-ui`**, **`ui-ux-pro-max`**, **`frontend-design`** + безопасность Web API.
4. **`C4` — Test Suite & Verification Infrastructure:** `tests/test_*.py` (79 модулей), `tests/smoke_archive_statistics.py`, `tests/browser_*.py` (43 скрипта), `tests/benchmark_*.py` (3), `requirements*.txt`.
5. **`C5` — Documentation & Operational Readiness:** все 22 живых документа, ссылки/якори/пути и эксплуатационные инструкции.

### 1.3. Краткий итог
- В изолированном окружении Python 3.12 (`requirements-dev.txt`) все **716** модульных и интеграционных тестов (`unittest discover -s tests`) **проходят (0 ошибок, 0 провалов)**, подтверждая работоспособность ключевых защитных механизмов (Storage v2 AES-GCM, `ErasureGuard`, `SafeLogging`, `ReferralWallet`, `AdminConsole`, `Billing`, `ProfileMonitor` и Web API).
- Однако сквозной браузерный smoke-набор `tests/smoke_archive_statistics.py` **падает на сценарии 1/11** (`tests/browser_archive.py:35`), а аудит выявил **2 блокирующих дефекта P0** (`PAY-01` — небезопасные значения по умолчанию `CRYPTOPAY_TESTNET=1` / `XROCKET_TESTNET=1` без startup-защиты; `HYG-01` — хранение ключа `migration/new2.key` рядом с 357 МиБ базой `migration/messages.v2c.sqlite3` и живыми секретами в нерабочем без ключа `.env`), **16 дефектов P1**, **23 дефекта P2** и **7 дефектов P3** в коде/UI/тестах (плюс **12** несоответствий документации `DOC-01`..`DOC-12`, закрытых в рамках Milestone 2).
- **Итоговая оценка готовности:** **`52.05%`** до обновления документации → **`57.78%`** после синхронизации документации (при **функциональной полноте кода `86.30%`**). Выпуск на платный трафик заблокирован до закрытия P0/P1 и прохождения живых проверок (раздел 4.3).

---

## 2. Результаты проверки тестов и дымовых сценариев

### 2.1. Базовый прогон на хосте (без установки зависимостей в системный Python)
Поскольку `.venv` указывает на отсутствующий Python 3.14, а системные Python 3.12.10 и Python 3.15 не содержат полного `requirements.txt`, базовый запуск зафиксировал состояние окружения «из коробки»:

| Проверка | Интерпретатор | Команда | Код выхода | Результат |
|---|---|---|---|---|
| `unittest discover -s tests` | Python 3.12.10 | `python -B -m unittest discover -s tests -v` | `1` | **118 запущено**: `45 passed`, **73 ошибки импорта** (`aiohttp`: 34, `telebot`: 33, `cryptography`: 3, `regex`: 3) |
| `unittest discover -s tests` | Python 3.15 | `py -B -m unittest discover -s tests -v` | `1` | **98 запущено**: `23 passed`, **75 ошибок импорта** (`aiohttp`: 34, `telebot`: 25, `telethon`: 10, `regex`: 6) |
| `smoke_archive_statistics.py` | Python 3.12 / 3.15 | `python -B tests/smoke_archive_statistics.py --output-dir <scratch>\smoke` | `1` | **Провал**: `RuntimeError: Synthetic fixture exited: UX_TEST_URL` (`tests/browser_fixture.py` → `No module named 'aiohttp'`) |
| Проверка синтаксиса (`compile()`) | Python 3.12 / 3.15 | Инспекция всех 243 `.py` (без `.venv`, `outputs/`) | `0` | **243 файла, 0 `SyntaxError`**; 1 `SyntaxWarning` в `tests/test_bot_design.py:91` |
| Импорт 40 корневых модулей | Python 3.12 / 3.15 | `importlib.import_module(...)` | `0` | **17 OK / 23 FAIL** (`ModuleNotFoundError`: `telebot`, `aiohttp`, `dotenv`, `regex`, `cryptography`) |

*Примечание о скрытой связности:* на голом Python 3.12 модули `tests/test_html_caption.py` (3 теста) и `tests/test_profile_monitor.py` (19 тестов) проходили только в общем `discover` из-за побочного эффекта `sys.modules` после предшествующего падения импорта `profile_monitor/__init__.py` (`telebot`); при изолированном запуске без зависимостей они падали с `ModuleNotFoundError`.

### 2.2. Изолированный прогон (Python 3.12.10 + `requirements-dev.txt`)
Во временном чистом venv (`Python 3.12.10`, `pyTelegramBotAPI==4.37.0`, `python-dotenv==1.2.3`, `Telethon==1.42.0`, `aiohttp==3.14.5`, `cryptography==50.0.2`, `pillow==13.0.0`, `fonttools==4.69.1`, `regex==2026.12.10`, `uharfbuzz==0.57.0`, `playwright==1.64.0`) с `PYTHONDONTWRITEBYTECODE=1` и `--output-dir <scratch>`:

| Проверка | Команда | Код выхода | Время | Результат |
|---|---|---|---|---|
| Полный `unittest` | `python -B -m unittest discover -s tests -v` | **`0`** | `68.584s` (`70.935s` wall) | **716 passed, 0 failed, 0 errors, 0 skipped** (79/79 модулей `test_*.py`) |
| Изолированный `test_html_caption` | `python -B -m unittest tests.test_html_caption -v` | **`0`** | `0.002s` | **3 passed**, 0 failed, 0 errors |
| Изолированный `test_profile_monitor` | `python -B -m unittest tests.test_profile_monitor -v` | **`0`** | `0.121s` | **19 passed**, 0 failed, 0 errors |
| Браузерный smoke-набор | `python -B tests/smoke_archive_statistics.py --output-dir <scratch>\smoke` | **`1`** | `11.102s` | **ПРОВАЛ на сценарии 1/11 (`tests/browser_archive.py:35`)**; сценарии 2–11 не выполнялись |

**Детали сбоя `tests/smoke_archive_statistics.py`:**
- Фикстура `tests/browser_fixture.py --port <port> --archive --cards --combined` стартовала чисто.
- На шаге 1 (`tests/browser_archive.py:35`) проверка `expect(page.locator('.archive-message')).to_have_count(1)` упала: `Actual value: 2`. Причина: `browser_fixture.py --archive` добавляет в чат `1000` и изменённое сообщение (`mid=1`), и обычное своё сообщение (`mid=100`), и актуальный `archive.js` / `archive_feed.py` отображает оба элемента `.archive-message`. Дополнительно `browser_archive.py:16` игнорирует `--output-dir` и пишет скриншот в жёстко заданный `outputs/archive/chat-list-320.png`.
- **Предупреждения при полном прогоне (не привели к падению тестов):**
  - `tests/test_bot_design.py:91`: `SyntaxWarning: invalid escape sequence '\d'` (`'emoji-id="(\d+)"'`).
  - `business_tools/webapp.py:161,162,171` и `business_tools/web_cards.py:108`: `aiohttp.web.NotAppKeyWarning: It is recommended to use web.RequestKey instances for keys.`

### 2.3. Находки инфраструктуры тестирования (`C4`: `TEST-01` .. `TEST-04`)

| ID | Приоритет | Владелец | Доказательство (`файл:строка`) | Суть проблемы |
|---|---|---|---|---|
| `TEST-01` | `P1` | `C4` | `tests/smoke_archive_statistics.py:58-66`; `tests/browser_archive.py:16,35`; 39/43 `tests/browser_*.py` | `smoke_archive_statistics.py` падает на сценарии 1/11 (`expected 1, got 2`); 7 дочерних скриптов игнорируют `--output-dir` и пишут в `outputs/`; 39/43 скриптов жёстко задают `C:\Program Files\Google\Chrome\Application\chrome.exe`; 8/43 используют жёсткий `http://127.0.0.1:8765`. |
| `TEST-02` | `P1` | `C4` | `.venv/pyvenv.cfg`; `requirements.txt:1-9`; `.github/workflows` (отсутствует) | `.venv` указывает на несуществующий `C:\Users\falkor\...\Python314`; `requirements.txt` использует открытые диапазоны без привязки к lock-файлу в CI (`requirements-tested-311.txt` есть, но CI workflow отсутствует). |
| `TEST-03` | `P2` | `C4` | `profile_monitor/__init__.py:3`; `tests/test_html_caption.py`; `tests/test_profile_monitor.py`; `basic_stats.py`, `message_archive.py`, `legal_pages.py`, `create_telegram_session.py`, `prepare_encrypted_storage.py`, `scripts/build_hosting.py` | Побочный эффект импорта в `profile_monitor/__init__.py` маскирует падения зависимостей в общем прогоне; 43 `browser_*.py` не входят в `unittest discover`; отсутствуют прямые unit-тесты на указанные корневые модули и скрипты. |
| `TEST-04` | `P3` | `C4` | `tests/test_bot_design.py:91`; `business_tools/webapp.py:161,162,171`; `business_tools/web_cards.py:108`; `test_subscription_ui.py` | `SyntaxWarning` на `\d`; `NotAppKeyWarning` на строковых ключах `app[...]`; продуктовый модуль `test_subscription_ui.py` в корне назван как тестовый файл. |

---

## 3. Сводка ревью по компонентам и навыкам

### 3.1. Статус замечаний предыдущих аудитов (`CODE_REVIEW.md`, `BACKEND_AUDIT.md`, `LAUNCH_READINESS.md`, `UX_UI_REVIEW*.md`, `docs/FULL_REVIEW_20261108.md`)

| Прежний отчёт и ID | Краткое описание | Текущий статус | Доказательство в актуальном коде |
|---|---|---|---|
| `CODE_REVIEW` #1 / `LAUNCH` P0-4 | Жёстко зашитый fallback из 3 ID в `MTPROTO_ALLOWED_USER_IDS` | **ИСПРАВЛЕНО** | `app.py:225-226`, `storage_admin.py:99-101`, `.env.example:22` используют `""`; `profile_monitor/access.py:5-15` разрешает только операторов при пустом значении. |
| `CODE_REVIEW` #2 | Сбой ёмкости outbox прерывал архивирование | **ИСПРАВЛЕНО** | `app.py:479-484` фиксирует `notification_drops` без исключения внутрь `event_transaction()`. |
| `CODE_REVIEW` #3 | Отсутствие dead-letter, проверка ключа `incoming_updates`, индексы | **ЧАСТИЧНО** | В `reliable.py:59,81-82,118-134,246-248` добавлен карантин (`max_attempts=20`), индексы и `validate_database_key` для `incoming_updates` (`message_crypto.py:254-279`). **Остаток:** `BOT-03` (429 + head-of-line blocking в `control`). |
| `CODE_REVIEW` #4 | Утечка токена бота через `str(exc)` в логах | **ИСПРАВЛЕНО** | `safe_logging.py:6-30` подключён в `app.py:38-39`; в `business_tools/` и `payment_providers.py` логируются типы/коды ошибок. |
| `CODE_REVIEW` #5 | Запросы аватарок инвалидировали кэш статистики всех пользователей | **ИСПРАВЛЕНО** | `business_tools/cache_revision.py:4-20` + `avatars.py:49,124-125,229-234` + `webapp.py:94`. |
| `CODE_REVIEW` #6 | Смена владельца аккаунта молча ломала сбор | **ИСПРАВЛЕНО** | `product_state.py:39-49` падает на старте при несовпадении `owner_id`. |
| `CODE_REVIEW` #8 / `LAUNCH` P1-2 | Fail-open при отсутствии `erasure-guard.aes` | **ЧАСТИЧНО** | `erasure_guard.py:12-26` теперь fail-closed при наличии данных. **Остаток:** нет анти-откатного `seq`/хеша (`SEC-01`). |
| `CODE_REVIEW` #9 / `FULL_REVIEW` F11 | `erase()` расшифровывал все `incoming_updates`, удаление файлов до коммита | **ЧАСТИЧНО** | `F11` **ИСПРАВЛЕНО** (`product_state.py:144-156` удаляет по `scope_account`/`scope_connection`, `unlink` вынесен после `with self.db:`). **Остаток:** `STOR-03` (`guard.record` + `collection(False)` до транзакции, `unlink` без очереди повтора). |
| `CODE_REVIEW` #10 | Права `0600`/`0700` на `.env` и фото профилей | **ОТКРЫТО** | `profile_monitor/telegram_client.py:64,216-217` (`BOT-10`) и `.env`/WAL/SHM/`offsite-backup-state.json` в `app.py:128-131` (`SEC-02`). |
| `CODE_REVIEW` #11, #23 | Неиндексированная очистка, синхронный цикл, удаление активного фото | **ЧАСТИЧНО** | Введены пакеты 250 строк (`storage_maintenance.py:6-17`), сохраняется активное `profile_watchers.photo_id` (`profile_monitor/retention.py:10-12`). **Остаток:** 11 колонок без ведущих индексов и синхронный `Growth.prune()` (`STOR-02`). |
| `CODE_REVIEW` #12 | Барьер паузы/удаления сравнивал время приёма вместо времени сообщения | **ИСПРАВЛЕНО** | `app.py:799-861`, `product_state.py:60-69`. |
| `CODE_REVIEW` #13 | `refresh_saved_routes()` помечал `failed=1` чужие отложенные строки outbox | **ОТКРЫТО** | `app.py:302-344,621,643` (`BOT-06`). |
| `CODE_REVIEW` #14, #17, #22 | FloodWait в планировщике, `get_dialogs(limit=None)` под lock, обход бюджета в `download_photo` | **ЧАСТИЧНО / ОТКРЫТО** | Формат ошибки `FloodWait` исправлен (`profile_monitor/repository.py:170-178`), но 30с-прокрутка, отсутствие квоты, `get_dialogs(limit=None)` и обход `_request_budget` сохраняются (`BOT-08`). |
| `CODE_REVIEW` #15 | UI профилей недоступен с `MY_CHAT_ID` вне `MY_ACCOUNT_IDS` | **ОТКРЫТО** | `profile_monitor/access.py:16-18`, `profile_monitor/ui.py:280-286,521-522` (`BOT-05`). |
| `CODE_REVIEW` #16 | Мёртвый `/menu` в `ProfileUI` и перекрытие хендлеров | **ОТКРЫТО** | `profile_monitor/ui.py:103-106` (`BOT-13`) + перекрытие `/chatstats` из `PublicUI` (`BOT-04`). |
| `CODE_REVIEW` #20 | Повторный расчёт рейтингов и `OFFSET`/`COUNT(DISTINCT)` в словах | **ОТКРЫТО** | `business_tools/rankings.py:34`, `analytics.py:422-430`, `combined_chats.py:81-83` (`BOT-11`). |
| `CODE_REVIEW` #21 / `FULL_REVIEW` R3 | Импорт и `seed_history` блокируют event loop / держат транзакцию | **ОТКРЫТО** | `export_import.py:58-98` оставляет открытую транзакцию через `await asyncio.sleep(0)` (`BOT-02`). |
| `CODE_REVIEW` #25 | Предсказуемые `.tmp`-файлы (`O_TRUNC`) | **ОТКРЫТО** | `erasure_guard.py:41-46`, `offsite_backup.py:156-158` (`SEC-01`). |
| `CODE_REVIEW` #26 / `LAUNCH` P1-13 | Обработка `SIGTERM` | **ИСПРАВЛЕНО** | `shutdown_signals.py:6-34`, `app.py:1343-1344`. |
| `CODE_REVIEW` #30, #31 | `unwatch()` без `require_access()` и `pending_add` без TTL | **ОТКРЫТО** | `profile_monitor/service.py:78-83`, `profile_monitor/ui.py:118-132,159` (`BOT-09`). |
| `BACKEND_AUDIT` #2, #4 | Повторы `offsite_backup` и Unicode-слова в `text_metrics()` | **ИСПРАВЛЕНО** | `offsite_backup.py:106-114`; `message_crypto.py:62`. |
| `LAUNCH` P0-3, P0-5, P0-6, P0-7, P0-8 | Preflight `.env`, `*_TESTNET=1`, правовые тексты, plaintext-метаданные, гигиена дерева | **ЧАСТИЧНО / ОТКРЫТО** | `startup_config.py` и `DEFAULT_TEST_ACCOUNT=0` добавлены; но остаются `PAY-01`, `LEGAL-01`, `STOR-01`, `HYG-01`, `HYG-02`. |
| `FULL_REVIEW` F1 | Поддельный JSON-импорт подмешивает статистику другому владельцу | **ОТКРЫТО** | `business_tools/export_web.py:138-142`, `seed_history.py:57-192` (`BOT-01`). |
| `FULL_REVIEW` F2, F3, F4, R1 | Stars `refunded_payment`, устойчивость `reconcile()`, связка уведомления и `inbox.done`, внешние оплаты | **F3 ИСПРАВЛЕНО; F2/F4/R1 ОТКРЫТЫ** | `billing.py:237-265` устойчив; открыты `PAY-02`, `PAY-03` (+ `BOT-03`), `PAY-04`. |
| `FULL_REVIEW` F5, F6, F7, F8, F9, F10, F12 | Scope архива, поиск/фильтры, >200 чатов, гонки профилей, seed по сообщениям, Python 3.11+ | **F5/F8/F9/F10/F12 ИСПРАВЛЕНЫ; F6/F7 ЧАСТИЧНО** | Поиск внутри чата восстановлен, пагинация есть, но в общем списке `#archive` нет поиска/фильтра и сортировка идёт по `(account_id, chat_id)` (`WEBAPI-01`). |
| `UX_UI_REVIEW*.md` | 3 хаба, перенос FAB, графики до KPI, порядок превью карточек, последовательный PATCH настроек, skip-link | **БОЛЬШИНСТВО ИСПРАВЛЕНО** | Открыты: `.appearance-preview` + 5 слоёв CSS (`SLOP-01`, `SLOP-03`) и скрытая цена Pro (`SLOP-02`). |

---

### 3.2. Компонент 1 (`C1`): Telegram Bot & Business/Profile Core

#### Чек-лист навыка `Telegram Bot Builder`
- **Токен из окружения и маскировка логов — PASS:** `app.py:42-43`, `startup_config.py:14-22`, `safe_logging.py:6-30` (проверка placeholder и редакция `bot\d+:...` / `api.telegram.org/bot...`).
- **Приём обновлений и `allowed_updates` — PASS:** долгий polling `getUpdates` (`timeout=25, limit=100, request_timeout=35`), чекпоинт после записи в `incoming_updates`, строго 9 типов в `ALLOWED_UPDATES` (`app.py:921-925,1316`, `reliable.py:12-13,202-226`).
- **Защита от 409 Conflict (единый экземпляр) — FAIL (`BOT-07`):** нет блокировки `<db_path>.lock`, 409 ретраится каждые 5 секунд бесконечно.
- **Режим разбора, HTML-экранирование и лимиты длины — PASS (мелкий пробел `BOT-13`):** `html.escape`, UTF-16 `entity_html`, `media_caption <= 350`, `send_rich_text` (`1600/1800`), `PublicUI.send` (`<=900` для подписи к фото). Пробел: `admin_console.py:653` без `escape()` для `row['action']`/`row['result']`.
- **`callback_data <= 64` байт — PASS:** максимальные ключи (`refadmin:review:rejected:<32hex>` = 57 Б, `bill:cancel_confirm:<32hex>` = 52 Б) укладываются в 64 Б.
- **Закрытие `answerCallbackQuery` — PASS:** все интерактивные callback-обработчики подтверждают callback немедленно или в `finally` `guarded_callback`.
- **Порядок регистрации хендлеров — FAIL (`BOT-04`, `BOT-13`):** `public_ui.register()` (`app.py:590`) перехватывает `/chatstats` раньше `BusinessToolsModule` (`app.py:773`), делая `/chatstats @username` недостижимым; мёртвые `/menu` (`profile_monitor/ui.py:103`) и fallback `/status` (`app.py:725-748`).
- **Медиа и лимиты — PASS:** `file_id`, кэш баннеров, `seek(0)` при повторе, лимит аватара 48 КиБ, эмодзи 1 МиБ, части offsite backup до 45 МиБ.
- **Ошибки, 429/403/400/409 и карантин — PARTIAL (`BOT-03`):** `DurableInbox.work()` не учитывает 429 `retry_after`, а единая глобальная очередь `lane='control'` блокирует всех пользователей при сбое одного.
- **`setMyCommands` и области видимости — PARTIAL (`BOT-13`):** задаются 8 публичных команд для `default` и `AllPrivateChats` (`ru`), но без `BotCommandScopeChat` для операторов и без `/start`, `/notifications`, `/data`, `/privacy`.
- **Безопасность и конкурентность SQLite — PARTIAL (`BOT-01`, `BOT-02`, `BOT-05`, `BOT-09`, `BOT-10`):** см. находки ниже.

#### Открытые находки `C1` (`0 P0, 6 P1, 5 P2, 1 P3` — всего 12)
- **`BOT-01` (`P1`, владелец `C1`, также `C2`, `C3`):** Поддельный/неподтверждённый JSON-экспорт при загрузке (`business_tools/chat_export.py:190-220`, `export_web.py:138-142`) или открытии статистики жертвой (`webapp.py:121-123`, `analytics.py:132-147`) автоматически вызывает `seed_chat()` / `_copy_word_batch()` (`seed_history.py:47-192`) и подмешивает счётчики/слова в таблицы другого владельца без его согласия и отдельной атрибуции источника.
- **`BOT-02` (`P1`, владелец `C1`, также `C2`):** `import_batch()` (`business_tools/export_import.py:58-98`) открывает `SAVEPOINT export_batch` и вызывает `record_message(..., commit=False)`, затем `RELEASE SAVEPOINT` **без** `with db:`/`commit()`, оставляя на общем соединении `db` незафиксированную транзакцию (`in_transaction == True`) через `await asyncio.sleep(0)` (`export_web.py:131`). Любая параллельная корутина (в т.ч. `AvatarCache._run` с `self.db.rollback()` на `avatars.py:345` или `event_transaction()`) способна откатить или преждевременно закоммитить пакет импорта; синхронные записи также блокируют event loop.
- **`BOT-03` (`P1`, владелец `C1`, также `C2`):** `DurableInbox.work()` (`reliable.py:228-251`) не распознаёт `429 retry_after` и расходует `max_attempts=20`; все обновления команд, кнопок и платежей сидят в одной `lane='control'` (`reliable.py:137,150-151`), из-за чего падающее обновление одного пользователя (например, ошибка доставки `PRO_ACTIVATED` до `inbox.done`) тормозит всех остальных до ~16 минут.
- **`BOT-04` (`P1`, владелец `C1`, также `C3`):** `public_ui.register()` (`app.py:590`, `public_ui.py:584,608`) перехватывает `/chatstats` раньше `BusinessToolsUI.handle_command` (`app.py:773`, `business_tools/ui.py:110,288-334`), делая `/chatstats @username` и выбор аккаунта недоступными.
- **`BOT-05` (`P1`, владелец `C1`, также `C3`):** `profile_monitor/access.py:16-22` и `profile_monitor/ui.py:280-286,521-522` требуют вхождения `actor_id` в ключи `routes`, из-за чего `MY_CHAT_ID` (когда он отличается от `MY_ACCOUNT_IDS`) не видит кнопку и получает отказ в UI мониторинга профилей.
- **`BOT-06` (`P1`, владелец `C1`):** `refresh_saved_routes()` (`app.py:323-344`, вызывается на старте и в `/grant`/`/revoke` на `app.py:621,643`) помечает `failed=1` все строки `outbox`, для которых `notification_target()` вернул `None` — включая временно приостановленные (`paused=1`, `collecting=0`, `only_others=1`) уведомления других пользователей.
- **`BOT-07` (`P2`, владелец `C1`):** Нет блокировки единственного экземпляра (`<db_path>.lock`) и явной реакции на Telegram `409 Conflict` в `DurableInbox.poll()` (`reliable.py:202-226`, `app.py:921-931`).
- **`BOT-08` (`P2`, владелец `C1`):** `ProfileScheduler` (`profile_monitor/scheduler.py:20-59`) при `FloodWait` спит `30с` и портит `last_attempt_at` очередному наблюдателю без учёта `cooldown_until`; `run_cycle()` не ограничен по квоте; `watch(numeric_id)` держит `avatar_lock` во время `get_dialogs(limit=None)` и `GetContactsRequest` (`telegram_client.py:89-92,189-197`); `download_photo()` (`telegram_client.py:209-218`) обходит `avatar_lock` и `_request_budget()`.
- **`BOT-09` (`P2`, владелец `C1`, также `C3`):** `ProfileMonitorService.unwatch()` (`profile_monitor/service.py:78-83`) не вызывает `require_access(owner_id)`; `ProfileUI.pending_add` (`profile_monitor/ui.py:118-132,159`) не имеет TTL и не сбрасывается сторонними командами/кнопками.
- **`BOT-10` (`P2`, владелец `C1`, также `C2`):** `ProfileTelegramClient` (`profile_monitor/telegram_client.py:64,216-217`) создаёт `profile_data/photos` и `.jpg` с системным umask вместо `0700`/`0600`.
- **`BOT-11` (`P2`, владелец `C1`):** `enrich_rankings()` (`business_tools/rankings.py:34`) повторно сканирует `web_chats()` за прошлое окно; пагинация слов в `analytics.py:422-430` и `combined_chats.py:81-83` выполняет `OFFSET` и `COUNT(DISTINCT word)` на каждый запрос. *(Примечание: отсутствующие ведущие индексы очистки и неатомарный `ProductState.erase()` сведены в `C2`: `STOR-02` и `STOR-03` во избежание двойного счёта.)*
- **`BOT-13` (`P3`, владелец `C1`):** Пробелы `setMyCommands` (нет `BotCommandScopeChat` для операторов, `bot_design.py:89-95`), мёртвый `/menu` в `profile_monitor/ui.py:103-106`, мёртвая ветка `/status` в `app.py:725-748`, неэкранированные `row['action']`/`row['result']` в `admin_console.py:653`.

---

### 3.3. Компонент 2 (`C2`): Backend, Billing, Crypto/Storage, Growth, Public Pages & Hygiene

#### Открытые находки `C2` (`2 P0, 4 P1, 7 P2, 1 P3` — всего 14)
- **`PAY-01` (`P0`, владелец `C2`, также `C1`, `C5`):** `Billing.from_env()` (`billing.py:29-34`) и `.env.example:62-69` по умолчанию ставят `CRYPTO_PAYMENTS_ENABLED=1`, `CRYPTOPAY_TESTNET=1` и `XROCKET_TESTNET=1`. При настройке боевых ключей и `WEBAPP_URL` в `startup_config.py:9-26` отсутствует защита от запуска с тестовыми сетями провайдеров.
- **`HYG-01` (`P0`, владелец `C2`, также `C5`):** В рабочем каталоге `migration/` рядом с базой `migration/messages.v2c.sqlite3` (374,583,296 Б) и `migration/erasure-guard.aes` (221 Б) лежит ключ расшифровки `migration/new2.key` (46 Б), что обнуляет защиту данных в покое при утечке каталога или снимка диска. Одновременно в корне лежат `messages.sqlite3` (131,072 Б) и `.env` (859 Б) с живыми `BOT_TOKEN`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION`, `MTPROTO_ALLOWED_USER_IDS`, `SUBSCRIPTION_TEST_USER_ID`, но без `MESSAGE_ENCRYPTION_KEY` (из-за чего `startup_config.preflight()` блокирует запуск). *(Значения секретов в отчёте не приводятся.)*
- **`PAY-02` (`P1`, владелец `C2`, также `C1`, `C5`):** Отсутствует обработка возврата Telegram Stars (`Message.refunded_payment` в `pyTelegramBotAPI==4.37.0`) в `app.py:901-911`, `stars_payments.py:213-220` и `memberships.py:121-182`. Возвращённый платёж оставляет заказ `paid`, не пересчитывает `pro_until` и не корректирует начисленное реферальное вознаграждение.
- **`PAY-04` (`P1`, владелец `C2`, также `C3`, `C5`):** Риск несоответствия правилам Telegram Platform: `CRYPTO_PAYMENTS_ENABLED=1` по умолчанию (`billing.py:29-48`, `billing_ui.py:120`) и поддержка Platega СБП/Crypto предлагают внешние способы оплаты цифрового Pro внутри Telegram-бота.
- **`STOR-01` (`P1`, владелец `C2`, также `C1`, `C5`):** Шифрование на уровне приложения (`message_crypto.py:24,180-195`) закрывает тексты сообщений/конверты/архив, однако в открытом виде в SQLite и на диске остаются: названия/username чатов (`business_chat_stats`), словари слов (`business_stats_words`, `business_stats_side_words`), профили `growth_users`, снимки и диффы `profile_watchers`/`profile_changes`, фото `profile_data/`, BLOB аватарок `business_avatar_cache`, а `backup_database()` (`business_tools/backup.py:18-35`) создаёт временный незашифрованный `.sqlite3` перед шифрованием; ключ хранится рядом в `.env`.
- **`LEGAL-01` (`P1`, владелец `C2`, также `C3`, `C5`):** Расхождения `/privacy` и правовых шаблонов с кодом: (1) `SERVICE_OPERATOR_NAME` пуст (`.env.example:41`, `legal_pages.py:87-89`); (2) на публичном `/privacy` видна служебная заметка для оператора (`public_pages.py:91`); (3) `public_pages.py:84` обещает хранение аватарок «до суток», хотя `avatars.py:11` (`STALE_PHOTO_SECONDS = 7*86400`) + `app.py:1255` держат изображения до **8 дней**; (4) `public_pages.py:89` заявляет очистку резервных копий не позднее 7 дней, но `offsite_backup.py` отправляет копии в Telegram бессрочно, а `*-before-update-*`/`*-statistics-v2-*` и `encryption_backups/` не чистятся автоматически.
- **`PAY-03` (`P2`, владелец `C2`, также `C1`):** `StarsPayments.successful()` (`stars_payments.py:166-184`, `app.py:901-911`) не проверяет возвращаемое `changed` (повторяет отправку при дубле) и вызывает `await self.bot.send_message(..., PRO_ACTIVATED)` до `inbox.done(uid)`.
- **`PAY-05` (`P2`, владелец `C2`):** `Billing.accept()` (`billing.py:56-72`) вызывает `order()` и `validate_invoice()` при статусе `'paid'` только для `Platega`, минуя сверку суммы/валюты/заказа для `CryptoPay` и `XRocket` (неизвестный `order_id` возвращает `200 {'ok': True}`, а несоответствие суммы бросает `ValueError` → `'invalid_event_format'`); `CryptoPay.parse()`/`XRocket.parse()` (`payment_providers.py:248,336`) приводят `None` к `'None'`.
- **`STOR-02` (`P2`, владелец `C2`, также `C1`):** 11 колонок, по которым каждые 60с работает `maintain_storage()` (`app.py:1242-1274`) / очистка, не имеют ведущих индексов (`unseen_deletions(last_at)`, `business_stats_ui(updated_at)`, `business_avatar_cache(expires_at)`, `data_confirmations(expires_at)`, `referral_ui_requests(expires_at)`, `referral_day_grants(granted_at)`, `profile_changes(created_at)`, `profile_photos(created_at)`, `business_stats_side_words(day)`, `growth_events(at)`, `growth_visits(at)`), а `Growth.prune()` (`growth.py:257-262`) удаляет 3 таблицы целиком без пакетирования по 250 строк.
- **`STOR-03` (`P2`, владелец `C2`, также `C1`):** `ProductState.erase()` (`product_state.py:94-101,152-156`) записывает `erasure_guard.record()` и `self.collection(owner, False)` до входа в транзакцию `with self.db:`, а после коммита вызывает `path.unlink(missing_ok=True)` напрямую без постановки заблокированных на Windows фото в `profile_photo_cleanup`.
- **`SEC-01` (`P2`, владелец `C2`):** Предсказуемые временные файлы `.tmp` (`O_CREAT | O_TRUNC`, без `O_EXCL`/`O_NOFOLLOW`) в `erasure_guard.py:41-46` и `offsite_backup.py:156-158` + отсутствие монотонного счётчика/хеша `seq` против подмены старой валидной копией `erasure-guard.aes`.
- **`SEC-02` (`P2`, владелец `C2`, также `C1`):** `app.py:128-131` ставит `0o600` только на `db_path`, не ограничивая права на `.env`, `-wal`/`-shm` и `offsite-backup-state.json` (`offsite_backup.py:156-158`).
- **`HYG-02` (`P2`, владелец `C2`, также `C4`, `C5`):** Незафиксированное рабочее дерево (~130 строк в `git status`), `bots.lnk` (ярлык на `F:\projects\bots`, не внесён в `.gitignore:1-23`), 2 старых ZIP (`profile_monitor.zip`, `statistics_update.zip`) и 30+ `.sha256` в корне.
- **`BACK-01` (`P3`, владелец `C2`, также `C5`):** Неиспользуемый в рантайме `MessageArchive.prune()` (`message_archive.py:60-66`), отсутствие политики очистки `subscription_notices` (`subscription_lifecycle.py:45-48`) и неточность в `scripts/build_hosting.py:128-130,181` (описание отрицает включение скриптов миграции, хотя упаковываются все `ROOT.glob('*.py')`).

---

### 3.4. Компонент 3 (`C3`): Mini App Web UI, Admin UI, Public Pages & Bot UI

#### Применение навыков: `audit-ai-design-slop` (Removal Test), `accessibility` (WCAG 2.2 AA), `better-ui`, `ui-ux-pro-max`, `frontend-design`

**Тест на удаление (`audit-ai-design-slop`):**

| Кандидат на удаление | Заявленная роль | Улучшит ли удаление ясность? | Рекомендация |
|---|---|---|---|
| Устаревшие/переопределённые правила в `style.css` и `redesign.css` (`SLOP-01`) | Наследие прошлых итераций M3 | **Да** — убирает 3–5-кратные конфликты селекторов и ~50% лишнего CSS | Объединить `style.css` + `redesign.css` + `polish.css` в один базовый слой поверх `m3-palettes.css` |
| Блок `.appearance-preview` (`index.html:59-61`) | Предпросмотр темы | **Да** — настройки темы сразу применяются ко всей странице | Удалить `.appearance-preview` |
| Статичный `.eyebrow` «Аудитория и привлечение» (`admin.html:4`) | Контекст раздела | **Да** — дезинформирует на вкладках Платежи/Удержание/Операции | Удалить `.eyebrow` |
| Повторные дисклеймеры в демо-карточке (`demo.js:80,114,128`) | Пометка синтетических данных | **Да** — закреплённый `.demo-banner` уже предупреждает пользователя | Оставить `.demo-banner`; убрать капс-кикер `ДЕМО · НЕ НАСТОЯЩАЯ КАРТОЧКА` и дубли |
| Мёртвые `#scope-caption`, `#chat-count`, недостижимый fallback (`app.js:255,303,642-643`) | Старый каркас | **Да** — всегда скрыты или недостижимы | Удалить |
| Дубль `#page-actions` (`•••`, `app.js:712-718`) на экранах с видимыми кнопками | Быстрые действия | **Да** на Чатах/Настройках/Справке | Оставить контекстно (например, экспорт в архиве) |

**Матрица доступности `accessibility` (WCAG 2.2 AA):**
- **Воспринимаемость:** `1.1.1` и `1.4.3` (контраст текста >=4.5:1 во всех 12 темах Mini App, Admin и Public Pages) — **PASS**. **`1.4.11` (нетекстовый контраст >=3:1) — FAIL (`A11Y-01`):** `.analytics-hero .split-track` (`polish.css:17-18`) даёт **1.31–1.45:1** во всех 12 парах палитр; рамки `--line` у форм/кнопок в `admin.css:1` дают **1.33–1.75:1**.
- **Управляемость:** `2.5.7` (есть альтернативы свайпу) и `3.1.1` (`lang="ru"`) — **PASS**. **`2.4.11` (фокус не скрыт) и управление фокусом — FAIL (`A11Y-02`):** фиксированная `.bottom-nav` и липкие `.hub-segments` / `.sheet-head` перекрывают фокус (нет `scroll-padding-*` на `html`), `.skip-link:focus` уходит под `--app-safe-top`, `showSheet()`/`show()` не возвращают фокус, поиск в `admin.js:47` перерисовывает сам `<input type="search">`. **`2.5.8` / touch 44×44 и `2.3.3` reduced-motion — FAIL (`A11Y-04`):** `td button` (`36px`), `.card-data-note summary` (`40px`), переключатель анимаций не ставит на паузу Lottie/WebM эмодзи в `archive.js:458`.
- **Понятность и надёжность — PARTIAL (`A11Y-03`):** `<nav role="tablist">`, `<footer>` внутри `<main>`, скачок `h1` → `h3` на пустых чатах, `#status` с `role="status"` и кнопками внутри, отсутствие `role="alert"` / `aria-invalid` / `aria-describedby` в `admin.js:51` и `import.js:60`, отсутствие `for` в `index.html:48-52`.

#### Открытые находки `C3` (`0 P0, 4 P1, 10 P2, 4 P3` — всего 18)
- **`WEBAPI-01` (`P1`, владелец `C3`):** На общем экране `#archive` отсутствуют поиск и фильтры; кнопка онбординга «Найти удалённые» (`app.js:627`) задаёт `state.archiveMode = 'deleted'`, который **не читается** в `archive.js:228-262` (поиск/фильтры отрисованы только внутри `if (scope)` для одного чата); `feed_chats()` (`archive_feed.py:595-596`) сортирует по `(account_id, chat_id)`, отрезая новые активные чаты при >200 диалогах; `archive.js:242-282` не вызывает `AbortController.abort()` при новом поиске.
- **`A11Y-01` (`P1`, владелец `C3`):** Нарушение WCAG 2.2 `1.4.11`: `.analytics-hero .split-track` (`polish.css:17-18`, контраст `1.31–1.45:1` во всех 12 палитрах/темах) и `--line` на инпутах/кнопках в `admin.css:1` (`1.75:1` dark / `1.33–1.45:1` light).
- **`A11Y-02` (`P1`, владелец `C3`):** Нарушение WCAG 2.2 `2.4.11` и потеря фокуса: нет `scroll-padding-top/bottom` под `.bottom-nav`, `.hub-segments` и `--app-safe-top` (`redesign.css:17,156,266`, `style.css:8`), нет `scroll-padding-top` в `dialog` (`admin.css:1`), `showSheet()` (`app.js:663`) и `show()` (`admin.js:27`) не восстанавливают фокус, а `admin.js:32,47` уничтожает сфокусированное поле поиска при перерисовке.
- **`BOTUI-01` (`P1`, владелец `C3`, также `C1`):** `bot_design.py:33,68-76` удаляет `' ✓'` из текста активных кнопок (`business_tools/ui.py:45,272,404,407`), кодируя выбор только в `icon_custom_emoji_id`. При `button_icons_enabled=False` или 400-fallback в `plain_markup()` (`public_ui.py:193-199`, `ui_messages.py:18-44`) активный пункт теряет любую визуальную отметку.
- **`SLOP-01` (`P2`, владелец `C3`):** 5 перекрывающихся таблиц стилей (`122,744 Б / 1,073 строки` в `index.html:18`): `.detail-navigation` и `.bottom-nav` переопределены по 5 раз, `.kpi` — 3 раза, конфликтуют `appearance`, мёртвые hex-переменные в `style.css:6-7,108-115`, 15+ несистемных `border-radius`.
- **`SLOP-02` (`P2`, владелец `C3`, также `C2`):** Скрытая цена Pro в Mini App (`app.js:634-649`, `product_copy.py:14-18`): кнопка «Выбрать Pro» закрывает Mini App (`tg.close()`) до показа цены (`149 ₽` / `199 ⭐`).
- **`SLOP-03` (`P2`, владелец `C3`):** Визуальный и текстовый шум: статичный капс `.eyebrow` (`admin.html:4`), повторные демо-дисклеймеры и `←` (`demo.js:80,112,128`), `3:4 · PNG` (`index.html:30`), `.appearance-preview` (`index.html:59-61`), мёртвые элементы DOM и смешение регистра `"Вы"` («Ваша средняя длина» в `app.js:477`, «Ваше оформление» в `index.html:60`) с основным `"ты"`.
- **`A11Y-03` (`P2`, владелец `C3`):** Семантика ARIA и форм: `<nav role="tablist">` (`app.js:461`), `<footer>` внутри `<main>` (`index.html:82`, `admin.html:8`), `h1`→`h3` (`app.js:368,449`), `#status` с `role="status"` для ошибок, отсутствие `role="alert"`/`aria-invalid` в `admin.js:51` и `import.js:60-62`, нет закрытия по Escape у `.card-more` (`cards.js:138`), нет `for` в `index.html:48-52`.
- **`A11Y-04` (`P2`, владелец `C3`):** `setting-motion="off"` (`app.js:106`) не останавливает Lottie/WebM эмодзи в `archive.js:458`; переходы в `style.css:8` и `polish.css:86` без `prefers-reduced-motion`; `td button` (`36px`) и `.card-data-note summary` (`40px`) меньше `44px`.
- **`UI-01` (`P2`, владелец `C3`):** Дефекты `better-ui`: `:hover` без `@media (hover: hover)` (`admin.css:1`, `public.css:4`), отсутствие `border: 1px solid transparent` для `forced-colors` (`redesign.css:81,156`, `polish.css:323`), нет `overscroll-behavior: contain` на `dialog` в `admin.css:1`, неконцентричные скругления (`redesign.css:81-82`, `style.css:89`), двойной press-отклик (`md-ripple` + `filter: brightness(.94)`).
- **`UI-02` (`P2`, владелец `C3`):** SVG и графики: `app.js:661` задаёт `viewBox="0 0 256 256"` (наследие Phosphor) вместо `0 -960 960 960` из `icons.svg:2`; поворот `caret-right` на `-45deg` (`polish.css:276`); `preserveAspectRatio="none"` на `activityChart` (`app.js:385`); голый `<polyline>` в `admin.js:29` без осей, дат, легенды и подсказок.
- **`UI-03` (`P2`, владелец `C3`):** Несовпадение `?v=` в preload `inter-400.woff2` (`index.html:18` `20261109-polish3` vs `style.css:3` `20261107-storage2` при `immutable` в `webapp.py:201` → двойная загрузка шрифта) и ~1.15 МБ неиспользуемых `.ttf`/`nyan-icon.jpg`/splash SVG в `webapp.py:362-364`.
- **`WEBAPI-02` (`P2`, владелец `C3`, также `C1`):** 24-часовое окно повтора `initData` (`webapp.py:52-54,158`); жёсткая привязка `WEBAPP_URL` к корню `/` (`webapp.py:63-68`); потеря заголовка `Allow` на `405` и JSON `chat_unavailable` на не-API 404 (`webapp.py:189-190`); незащищённые `response.json()` в `cards.js:112,161`, `pages.js:36`, `admin.js:19`, `app.js:991`; отсутствие обработки `pro_required` в `import.js:68-71`; сброс позиции архива при `visibilitychange` (`app.js:1002`).
- **`BOTUI-02` (`P2`, владелец `C3`):** Лишнее «сиротское» фото при подписи >900 символов (`public_ui.py:155-166`); необработанные `RuntimeError`/`ValueError` при отсутствии `BOT_USERNAME` или подпути `WEBAPP_URL` (`public_ui.py:387-389`, `business_tools/ui.py:303,349`); `@123456` при пустом username (`profile_monitor/ui.py:130,311`); мёртвая кнопка `bt:mutes:0` и сырые эмодзи (`profile_monitor/ui.py:357,396,490`); хрупкий поиск подстроки `'добавлены 7 дней'` (`billing_ui.py:315-317`).
- **`WEBAPI-03` (`P3`, владелец `C3`):** `state.visible` не сбрасывается при смене периода/аккаунта (`app.js:232,952`); скрытый `#import-account` при >=2 аккаунтах (`import.js:50-53`).
- **`BOTUI-03` (`P3`, владелец `C3`):** Неограниченные кэши `plain_icon_chats`/`send_revisions` (`public_ui.py:35-36,103`); `/menu` не чистит `pending_add` (`profile_monitor/ui.py:104`); захардкоженный `'1 час'` (`444`); две кнопки `'Назад'` в `render_photos` (`429-430`); `'Удалено: ты'` vs `'Удалено: вы'` (`business_tools/ui.py:367`, `profile_monitor/style.py:165`).
- **`UI-04` (`P3`, владелец `C3`):** Полировка `better-ui`: отсутствие `1px` inset outline на картинках (`public.css:9`, `#card-preview`), симметричные отступы пилюль с иконкой (`redesign.css:233,297,301`), `font-size: 15px` и отсутствие `overscroll-behavior-x: contain` на `.table-scroll` (`admin.css:1`).
- **`BOTUI-04` (`P3`, владелец `C3`, также `C2`, `C5`):** 11 неиспользуемых PNG (~10.15 МиБ: 10 старых баннеров с прежним брендингом + неиспользуемый `profiles.png`, не входящие в `ui_banners.py:9`) в `assets/banners/` и мёртвая ветка `ny:wrapped` (`public_ui.py:564-566`).

---

### 3.5. Компонент 5 (`C5`): Документация и расхождения (`DOC-01` .. `DOC-12`)

До обновления расхождения выявлены в **21 из 22** живых документов (только `docs/API_TROUBLESHOOTING.md` соответствовал логике `app.js`, кроме устаревшей заметки про ZIP):

- **`DOC-01` (`P1`):** `docs/PRIVACY.md` расходится с `legal_pages.py` + `public_pages.py` + `app.py` (сроки `90д` вместо `30/20/600д`, аватарки `24ч` вместо `expires_at + 7д`, дата `25 октября` вместо `6 ноября`, отсутствуют пункты про рефералов/кошелёк/оператора, несоответствие сроков offsite-бэкапов, битый якорь `#purchase-data`).
- **`DOC-02` (`P1`):** `docs/PRODUCT_ROADMAP.md` утверждает, что реферальная программа, учёт закупов рекламы и когортные метрики «пока не реализованы», хотя всё это работает в `referrals.py`, `referral_wallet.py`, `growth*.py`, `admin.html`/`admin.js`.
- **`DOC-03` (`P1`):** `docs/MTPROTO_ACCESS.md` и `docs/PTERODACTYL_UPDATE.md` ссылаются на удалённый fallback из 3 ID и несуществующий `nyan-message-hosting.zip` + устаревшую версию Python.
- **`DOC-04` (`P1`):** `docs/MESSAGE_ENCRYPTION.md` не описывает Storage v2 (`NYANDB2`), `archive_versions.data`, `incoming_updates.payload`, `_notification_metadata`, `erasure-guard.aes`, `scripts/migrate_storage_v2.py` и `scripts/decrypt_database.py`, а также неверно утверждает, что `prepare_encrypted_storage.py` генерирует ключ.
- **`DOC-05` (`P1`):** `docs/FREEMIUM_PAYMENTS.md` упоминает удалённый тестовый ID `8814712297` (`DEFAULT_TEST_ACCOUNT = 0`), отрицает push-уведомление об оплате (`PRO_ACTIVATED`), упускает `PLATEGA_CRYPTO_*` / `PLATEGA_BUYER_FEE_PERCENT` и ссылается на битый `.venv` + внешний путь `F:\projects\.agents\...`.
- **`DOC-06` (`P2`):** `README.md` и `USER_GUIDE.md` — неверный путь импорта (`Ещё → Импорт` вместо `Настройки → Данные → Импорт переписки`), неполные списки команд/модулей/документов, устаревшие названия кнопок в `USER_GUIDE.md` (`public_ui.py:242-254,489-499`), отсутствие ссылки на канонический обзор и оговорок о `.venv`/`smoke_archive_statistics.py`.
- **`DOC-07` (`P2`):** `docs/SETUP.md` и `docs/RELEASE_OPERATIONS.md` (`python bot.py` вместо `app.py`, `RETENTION_DAYS=90` вместо `30`, устаревшая верхняя таблица vs нижнее дополнение).
- **`DOC-08` (`P2`):** `docs/MINI_APP.md` и `docs/web-interface.md` (`Nunito Sans` вместо `Inter`, `setMyName`, 5 палитр вместо 6, `128 KiB` вместо `48 KiB`, `20261027-journey` вместо `20261109-polish3`, `no-store` вместо `immutable` для статики).
- **`DOC-09` (`P2`):** `docs/AVATARS.md` и `docs/STORAGE_RETENTION.md` (`128 KiB` вместо `48 KiB`, `no-store` вместо `private, no-cache` + `ETag` + `304`).
- **`DOC-10` (`P2`):** `docs/BANNERS.md` (описывает 14 активных баннеров `1350×720` вместо 5 активных в `ui_banners.py:9` размером `1672×941` PNG и `1920×1440` JPEG).
- **`DOC-11` (`P2`):** `docs/GROWTH_ANALYTICS.md` и `docs/PUBLIC_PAGES.md` (внутреннее противоречие по автосписаниям Stars и неверный fallback пустого `SUPPORT_CONTACT` — по умолчанию `@nyaaa_moe`).
- **`DOC-12` (`P2`):** `docs/STATISTICS_UPDATE.md`, `STATISTICS_UI_TEXTS.md`, `PROFILE_UI_TEXTS.md`, `HOSTING_UPDATE.md` (`business_stats_ui` 30д vs 7д, баннеры при редактировании, «Вы» vs «Ты», устаревшие команды `/mute` и снимок от 28.10).

*(Все 12 пунктов `DOC-01`..`DOC-12` устраняются в Milestone 2; операционная гигиена `HYG-02` учтена в `C2`.)*

---

## 4. Оценка готовности проекта (прозрачная разбивка по компонентам)

### 4.1. Методология расчёта (`SPEC.md` §4)
Для каждого компонента $i \in \{1..5\}$:
$$S_i = 0.40 \cdot F_i + 0.35 \cdot Q_i + 0.25 \cdot V_i$$
где:
- **$F_i$ (0–100):** функциональная полнота реализации относительно заявленного объёма.
- **$Q_i$ (0–100):** $\max(0,\; 100 - 25\cdot N_{P0} - 10\cdot N_{P1} - 4\cdot N_{P2} - 1\cdot N_{P3})$. Каждая уникальная открытая проблема штрафуется строго **один раз** в своём основном компоненте-владельце.
- **$V_i$ (0–100):** сумма **автоматической/структурной проверки (`0–70`)** и **живой/устройственной/эксплуатационной проверки (`0–30`)**.

Итоговая готовность:
$$S_{\text{total}} = 0.25 S_1 + 0.30 S_2 + 0.20 S_3 + 0.15 S_4 + 0.10 S_5$$

### 4.2. Таблица оценок по компонентам

| Компонент | Вес ($w_i$) | $F_i$ | Открытые дефекты (владелец) | $Q_i$ | $V_i$ (`Авто` + `Живая`) | $S_i$ | Вклад $w_i S_i$ |
|---|---:|---:|---|---:|---:|---:|---:|
| **C1: Bot & Business/Profile Core** | `25%` | `88` | `0 P0, 6 P1, 5 P2, 1 P3` (`-81`) | `19` | `56` (`56/70` + `0/30`) | **`55.85`** | `13.9625` |
| **C2: Backend, Billing, Crypto, Growth, Hygiene** | `30%` | `90` | `2 P0, 4 P1, 7 P2, 1 P3` (`-119`) | `0` | `58` (`58/70` + `0/30`) | **`50.50`** | `15.1500` |
| **C3: Mini App, Admin, Public & Bot UI** | `20%` | `88` | `0 P0, 4 P1, 10 P2, 4 P3` (`-84`) | `16` | `40` (`40/70` + `0/30`) | **`50.80`** | `10.1600` |
| **C4: Test Suite & Verification Infra** | `15%` | `68` | `0 P0, 2 P1, 1 P2, 1 P3` (`-25`) | `75` | `35` (`35/70` + `0/30`) | **`62.20`** | `9.3300` |
| **C5: Docs & Ops (ДО обновления)** | `10%` | `45` | `5 P1, 7 P2` (`DOC-01..12`, `-78`) | `22` | `35` (`35/70` + `0/30`) | **`34.45`** | `3.4450` |
| **C5: Docs & Ops (ПОСЛЕ синхронизации M2)** | `10%` | `95` | `0` (`DOC-01..12` закрыты) | `100` | `75` (`70/70` + `5/30`) | **`91.75`** | `9.1750` |

**Аудируемая арифметика:**
- $S_1 = 0.40(88) + 0.35(19) + 0.25(56) = 35.20 + 6.65 + 14.00 = \mathbf{55.85}$
- $S_2 = 0.40(90) + 0.35(0) + 0.25(58) = 36.00 + 0.00 + 14.50 = \mathbf{50.50}$
- $S_3 = 0.40(88) + 0.35(16) + 0.25(40) = 35.20 + 5.60 + 10.00 = \mathbf{50.80}$ (`40` за unit/API тесты + `0/30` за провалившийся `smoke_archive_statistics.py`)
- $S_4 = 0.40(68) + 0.35(75) + 0.25(35) = 27.20 + 26.25 + 8.75 = \mathbf{62.20}$
- $S_{5,\text{pre}} = 0.40(45) + 0.35(22) + 0.25(35) = 18.00 + 7.70 + 8.75 = \mathbf{34.45}$
- $S_{5,\text{post}} = 0.40(95) + 0.35(100) + 0.25(75) = 38.00 + 35.00 + 18.75 = \mathbf{91.75}$ (40 паритет с кодом + 30 разрешение ссылок + 5 локальная согласованность runbook-ов; `0` из 25 за невыполненный живой деплой/restore на хосте).

**Итоговые показатели:**
- **Готовность проекта ДО обновления документации ($S_{\text{total, pre}}$):** **`52.05%`**
- **Готовность проекта ПОСЛЕ обновления документации ($S_{\text{total, post}}$):** **`57.78%`**
- **Справочный показатель функциональной полноты кода ($\sum w_i F_i$):** **`86.30%`** (`0.25·88 + 0.30·90 + 0.20·88 + 0.15·68 + 0.10·95`)

Почему функциональная полнота ~86%, а готовность к запуску ~58%? Потому что почти все пользовательские функции (сбор, Storage v2, биллинг 4 провайдеров, рефералы, аналитика роста, 3-хабовый Mini App, админка) **написаны и проходят 716 unit-тестов**, но к производственному трафику систему тормозят: 2 P0-блокера (`PAY-01`, `HYG-01`), 16 P1-дефектов (включая возвраты Stars, подмес статистики через экспорт, утечку транзакции импорта, провал браузерного smoke, WCAG 1.4.11/2.4.11), а также **нулевой балл (`0/30`) по всем живым и серверным проверкам** в рамках данного аудита.

### 4.3. Обязательные ворота перед продакшеном и платным трафиком (Launch Gates)
Запуск публичной рекламы не допускается до закрытия:
1. **Блокеры P0 и ключевые P1:** `PAY-01`, `HYG-01`, `PAY-02`, `PAY-04`, `BOT-01`..`BOT-06`, `STOR-01`, `LEGAL-01`, `WEBAPI-01`, `A11Y-01`, `A11Y-02`, `BOTUI-01`, `TEST-01`, `TEST-02`.
2. **Живые платежи Telegram Stars:** реальная покупка, автопродление (`subscription`), отмена автопродления и обработка `refunded_payment` на боевом боте.
3. **Живые внешние webhook-платежи (если включены):** боевые транзакции и callback-и **Platega** / **CryptoPay** / **xRocket** по HTTPS при `*_TESTNET=0` и подтверждённое решение по требованиям Telegram Platform (`PAY-04`).
4. **Реальные клиенты Telegram WebView + Assistive Tech:** ручная проверка Mini App на **iOS**, **Android** и **Desktop** (включая клавишную навигацию, контраст всех 12 тем, скрытие фокуса под нижней панелью и экранные дикторы).
5. **Инфраструктура хоста и учения восстановления:** подтверждённое шифрование диска/бэкапов на хостинге (`STOR-01`), разделение `MESSAGE_ENCRYPTION_KEY` и резервных копий, ротация секретов (`HYG-01`) и живой тест восстановления (`offsite_backup.py` + `storage_admin.py restore`) на сервере.

---

## 5. План исправлений (`P0`–`P3`)

Все **48** открытых технических/UI/тестовых дефекта (`C1`–`C4`) упорядочены по приоритету (`P0` → `P1` → `P2` → `P3`). Замечания документации `DOC-01`..`DOC-12` (`C5`) закрыты синхронизацией файлов в Milestone 2.

### Приоритет P0 (Критические блокеры запуска)

#### `FIX-01` (`PAY-01`)
- **Цель:** Исключить запуск продакшен-бота со случайно включённым тестовым режимом криптопровайдеров.
- **Priority:** `P0`
- **Category:** `Payments`
- **Affected Files:** `billing.py:29-34`, `.env.example:62-69`, `startup_config.py:9-26`
- **Root Cause & Evidence:** `Billing.from_env()` и `.env.example` ставят `CRYPTOPAY_TESTNET='1'` и `XROCKET_TESTNET='1'` по умолчанию; `startup_config.preflight()` не запрещает `*_TESTNET=1` при заданном `WEBAPP_URL`.
- **Proposed Fix:** Изменить значения по умолчанию `CRYPTOPAY_TESTNET` и `XROCKET_TESTNET` на `'0'` в `billing.py` и `.env.example`; добавить в `startup_config.preflight()` аварийную остановку, если `WEBAPP_URL` задан, провайдер активен и `*_TESTNET=1` (без явного dev-флага).
- **Dependencies:** Синхронное обновление `docs/FREEMIUM_PAYMENTS.md`.
- **Verification Method:** Unit-тест в `tests/test_billing.py` (по умолчанию `testnet=False`) и тест `startup_config.preflight()` с `WEBAPP_URL` + `CRYPTOPAY_TESTNET=1`.

#### `FIX-02` (`HYG-01`)
- **Цель:** Устранить совместное хранение ключа `new2.key` с базой `migration/messages.v2c.sqlite3` и очистить рабочее дерево от живых секретов.
- **Priority:** `P0`
- **Category:** `Security` / `Operations`
- **Affected Files:** `migration/new2.key`, `migration/messages.v2c.sqlite3`, `migration/erasure-guard.aes`, `messages.sqlite3`, `.env`, `startup_config.py:17-20`
- **Root Cause & Evidence:** В одном каталоге `migration/` лежат зашифрованная БД (357 МиБ) и её ключ `new2.key`; в `.env` записаны реальные `BOT_TOKEN` и `TELEGRAM_SESSION`, но отсутствует `MESSAGE_ENCRYPTION_KEY`.
- **Proposed Fix:** Операционная процедура (вне кода): перенести `migration/` и `messages.sqlite3` в защищённый архив и удалить из рабочего дерева; поместить ключ в менеджер секретов вне сервера с БД; удалить живой `.env` из workspace и выполнить ротацию `BOT_TOKEN` и `TELEGRAM_SESSION`.
- **Dependencies:** Доступ оператора к BotFather и учётной записи MTProto.
- **Verification Method:** Проверка отсутствия `migration/`, `messages.sqlite3` и реальных секретов в workspace; успешный `startup_config.preflight()` на синтетическом `.env`.

---

### Приоритет P1 (Высокий — функциональные, безопасные, A11y и тест-блокеры)

#### `FIX-03` (`PAY-02`)
- **Цель:** Реализовать идемпотентную обработку возвратов Telegram Stars (`refunded_payment`) с отзывом оплаченного периода и перерасчётом реферального вознаграждения.
- **Priority:** `P1`
- **Category:** `Payments`
- **Affected Files:** `app.py:901-911`, `stars_payments.py:213-220`, `memberships.py:121-182`, `referral_wallet.py`
- **Root Cause & Evidence:** `Message.refunded_payment` нигде не обрабатывается; возврат Stars оставляет заказ `paid` и срок `pro_until` активными.
- **Proposed Fix:** Обрабатывать `refunded_payment` в `dispatch_incoming()` / `StarsPayments`; добавить в `memberships.py` идемпотентный метод `refund(provider, telegram_charge_id, ...)`, помечающий заказ возвращённым, пересчитывающий `pro_until` по оставшимся валидным заказам/бонусам и формирующий корректирующую проводку/журнал в `referral_wallet.py`.
- **Dependencies:** `FIX-19` (`PAY-03`).
- **Verification Method:** Тесты в `tests/test_stars_payments.py` и `tests/test_recurring_subscriptions.py`: одиночный возврат, повторное событие (идемпотентность), возврат продления, корректировка реферального баланса.

#### `FIX-04` (`PAY-04`)
- **Цель:** Исключить риск блокировки бота со стороны Telegram Platform за приём внешних платежей за цифровой Pro внутри Telegram.
- **Priority:** `P1`
- **Category:** `Payments` / `Compliance`
- **Affected Files:** `billing.py:29-48`, `payment_providers.py:66-365`, `billing_ui.py:120`
- **Root Cause & Evidence:** `CRYPTO_PAYMENTS_ENABLED=1` включён по умолчанию и вместе с Platega выводит внешние ссылки оплаты цифрового Pro внутри Telegram.
- **Proposed Fix:** Перевести `CRYPTO_PAYMENTS_ENABLED` в `'0'` по умолчанию (наравне с `PLATEGA_*_ENABLED=0`); зафиксировать решение владельца продукта (Stars-only внутри Telegram или вынесенный веб-чекаут вне приложения).
- **Dependencies:** Решение владельца и согласование с `legal_pages.py` / `public_pages.py`.
- **Verification Method:** Проверка `Billing.from_env()` по умолчанию и сценариев `billing_ui.py`.

#### `FIX-05` (`BOT-01`)
- **Цель:** Запретить инъекцию сфабрикованной статистики и слов в аккаунт другого владельца без его явного подтверждения.
- **Priority:** `P1`
- **Category:** `Security` / `Business Core`
- **Affected Files:** `business_tools/chat_export.py:190-220`, `business_tools/export_web.py:138-142`, `business_tools/seed_history.py:47-192`, `business_tools/analytics.py:132-147`, `business_tools/webapp.py:121-123`
- **Root Cause & Evidence:** `inspect_export()` проверяет лишь JSON-структуру, после чего `seed_chat()` и `_copy_word_batch()` автоматически заливают счётчики и слова в таблицы другого владельца без согласия получателя.
- **Proposed Fix:** Хранить peer-импорты в отдельной таблице/статусе «ожидает подтверждения» для `(account_id, chat_id, source_account_id)` и переносить в `business_chat_stats`/`business_stats_daily`/`business_stats_words` только после явного подтверждения получателем (с возможностью отклонения/отката).
- **Dependencies:** UI-подтверждение в Mini App или боте (`C3`).
- **Verification Method:** Интеграционный тест: владелец A загружает поддельный JSON для `chat_id=B`; агрегаты владельца B не меняются до подтверждения, а отклонение не оставляет следов.

#### `FIX-06` (`BOT-02`)
- **Цель:** Гарантировать атомарную фиксацию каждого пакета импорта до `await` без утечки незакрытой транзакции и без блокировки event loop.
- **Priority:** `P1`
- **Category:** `Reliability` / `Storage/Crypto`
- **Affected Files:** `business_tools/export_import.py:58-98`, `business_tools/export_web.py:111-131`, `business_tools/avatars.py:345`, `business_tools/seed_history.py:73-84`, `business_tools/webapp.py:121-123`
- **Root Cause & Evidence:** `import_batch()` использует `SAVEPOINT` + `commit=False` без `with db:`/`commit()`, оставляя `db.in_transaction == True` через `await asyncio.sleep(0)`, где `AvatarCache._run` может вызвать `self.db.rollback()`.
- **Proposed Fix:** Обернуть `import_batch()` в `with db:` (фиксируя транзакцию строго до любого `await`) или вынести пакетные записи импорта/сидирования через выделенный поток записи / сериализованную очередь с `BEGIN IMMEDIATE`.
- **Dependencies:** Координация с общей схемой соединения `db` в `app.py`.
- **Verification Method:** Тест `repository.db.in_transaction is False` сразу после `import_batch()`, плюс конкурентный тест пересечения `import_batch` с `AvatarCache._run` (`rollback()`) и `dispatch_incoming()`.

#### `FIX-07` (`BOT-03`)
- **Цель:** Учесть `429 retry_after` в `DurableInbox.work()` и устранить взаимную блокировку пользователей в единой очереди `control`.
- **Priority:** `P1`
- **Category:** `Reliability`
- **Affected Files:** `reliable.py:137,150-151,228-251`, `app.py:885-918`
- **Root Cause & Evidence:** `DurableInbox.work()` не читает `retry_after` при 429 и сжигает `max_attempts=20`; общая `lane='control'` блокирует команды всех пользователей из-за сбоя у одного.
- **Proposed Fix:** Партиционировать `control` по актору/чату (`control:<actor_or_chat_id>`); при `error_code == 429` планировать `retry_at = now + retry_after` без инкремента карантинного счётчика; 400/403-сбои доставки изолировать или немедленно отправлять в карантин без блокировки других пользователей.
- **Dependencies:** Координация с `FIX-19` (`PAY-03`).
- **Verification Method:** Unit-тесты на `ApiTelegramException(429, retry_after=120)` и на независимое прохождение команд пользователя B при падающем обновлении пользователя A.

#### `FIX-08` (`BOT-04`)
- **Цель:** Восстановить доступность `/chatstats @username` и выбора аккаунта через `BusinessToolsUI`.
- **Priority:** `P1`
- **Category:** `Reliability` / `Bot Core`
- **Affected Files:** `app.py:590,773`, `public_ui.py:584,608`, `business_tools/ui.py:110,288-334`
- **Root Cause & Evidence:** `PublicUI` регистрирует `/chatstats` раньше `BusinessToolsModule`, перехватывая команду и обрывая цепочку обработчиков.
- **Proposed Fix:** Удалить `'chatstats'` из списка команд `PublicUI` (передав владение `BusinessToolsUI`, который уже обрабатывает Free и Mini App) или возвращать `ContinueHandling()` при наличии аргументов / Pro-режима.
- **Dependencies:** Уточнение желаемого поведения `/chatstats` без аргументов.
- **Verification Method:** Интеграционный тест через `AsyncTeleBot.process_new_updates`: `/chatstats @peer` доходит до `BusinessToolsUI.handle_command`.

#### `FIX-09` (`BOT-05`)
- **Цель:** Открыть доступ к UI мониторинга профилей из `MY_CHAT_ID`, даже если `MY_CHAT_ID` не входит в `MY_ACCOUNT_IDS`.
- **Priority:** `P1`
- **Category:** `Profile Monitor` / `Access Control`
- **Affected Files:** `app.py:118,225-226`, `profile_monitor/access.py:16-22`, `profile_monitor/ui.py:280-286,521-522`, `public_ui.py:345,372`
- **Root Cause & Evidence:** `actor_id in self.routes` и `in self.owner_routes` проверяют только ключи `routes`, игнорируя `operator_ids` / значения `routes`.
- **Proposed Fix:** В `MTProtoAccess.actor()` и `ProfileUI.owner()`/`authorized_*()` разрешать `MY_CHAT_ID` из `operator_ids` / `owner_routes.get(actor_id, actor_id)` при наличии доступа `profile_access`.
- **Dependencies:** Нет.
- **Verification Method:** Unit-тест с `routes={222: 111}`: проверка `mtproto_access.actor(111) is True`, отображения кнопки в `PublicUI.welcome(111)` и работы `/watch` / `pm:*`.

#### `FIX-10` (`BOT-06`)
- **Цель:** Прекратить пометку `failed=1` для отложенных/отфильтрованных строк `outbox` других пользователей при `/grant`, `/revoke` и старте.
- **Priority:** `P1`
- **Category:** `Reliability`
- **Affected Files:** `app.py:302-344,621,643`
- **Root Cause & Evidence:** `refresh_saved_routes()` ставит `failed=1` везде, где `notification_target()` вернул `None` (включая `paused=1`, `collecting=0`, `only_others=1`).
- **Proposed Fix:** Разделить постоянный отзыв доступа (отсутствие маршрута в `routes`) и временную паузу/фильтр, либо ограничивать пересчёт маршрутов только затронутым `account_id`.
- **Dependencies:** Нет.
- **Verification Method:** Регрессионный тест: пользователь A на паузе с очередью в `outbox` не получает `failed=1` при `/grant` и `/revoke` пользователя B.

#### `FIX-11` (`STOR-01`)
- **Цель:** Закрыть риски открытого хранения PII-метаданных, временных незашифрованных снимков БД и расположения ключа на диске.
- **Priority:** `P1`
- **Category:** `Storage/Crypto` / `Security`
- **Affected Files:** `business_tools/backup.py:18-35`, `business_tools/repository.py:48-79`, `profile_monitor/repository.py:13-48`, `growth.py:37-43`, `business_tools/avatars.py:50-54`
- **Root Cause & Evidence:** Метаданные чатов, словари слов, профили `growth_users`, `profile_changes`, фото и кэш аватарок лежат в открытом виде; `backup_database()` пишет незашифрованный `.sqlite3` перед шифрованием; ключ в `.env`.
- **Proposed Fix:** Подтвердить/внедрить зашифрованный том хоста, исключить открытые временные файлы при бэкапе (`PRAGMA temp_store=MEMORY` / потоковое или защищённое временное хранилище), вынести ключ из `.env` в переменные среды оркестратора, при необходимости зашифровать/обезличить PII-поля.
- **Dependencies:** Проверка хостинга и процедур эксплуатации.
- **Verification Method:** Аудит диска/снимков хостинга и тест `backup_database()` на отсутствие незашифрованных остатков.

#### `FIX-12` (`LEGAL-01`)
- **Цель:** Привести `/privacy`, `/terms` и конфигурацию оператора в полное соответствие с кодом и сроками хранения.
- **Priority:** `P1`
- **Category:** `Operations` / `Public Pages`
- **Affected Files:** `legal_pages.py:87-89`, `.env.example:41`, `public_pages.py:84,89,91`, `business_tools/avatars.py:11`, `app.py:1255`, `offsite_backup.py:92-165`
- **Root Cause & Evidence:** Пустой `SERVICE_OPERATOR_NAME`; внутренняя пометка для оператора на публичном `/privacy` (`public_pages.py:91`); обещание «до суток» для аватарок при фактическом сроке до 8 дней (`app.py:1255`); обещание очистки всех бэкапов за 7 дней при бессрочной отправке в Telegram (`offsite_backup.py`).
- **Proposed Fix:** Заполнить `SERVICE_OPERATOR_NAME` на проде; убрать внутреннюю заметку из `public_pages.py:91`; синхронизировать формулировки сроков аватарок (до 24ч обновления + 7д резерв) и offsite-копий в Telegram (либо внедрить 7-дневную ротацию всех локальных/Telegram-копий).
- **Dependencies:** Юридические реквизиты оператора и решение по политике бэкапов.
- **Verification Method:** Тесты `tests/test_legal_templates.py` на отсутствие служебных подсказок и точность TTL.

#### `FIX-13` (`WEBAPI-01`)
- **Цель:** Восстановить поиск/фильтры на общем экране `#archive`, починить кнопку онбординга «Найти удалённые», сортировку по свежести при >200 чатах и отмену устаревших запросов.
- **Priority:** `P1`
- **Category:** `Mini App UI`
- **Affected Files:** `business_tools/web/app.js:627`, `business_tools/web/archive.js:228-282,358`, `business_tools/archive_feed.py:595-596`
- **Root Cause & Evidence:** `state.archiveMode` не читается; фильтры показаны только внутри `if (scope)`; `feed_chats` сортирует по `(account_id, chat_id)`; `restart()` не вызывает `AbortController.abort()`.
- **Proposed Fix:** Поддержать поиск/фильтр и `state.archiveMode='deleted'` в `#archive` и `archive_feed.py:feed_chats` (сортировка `last_at DESC, account_id DESC, chat_id DESC`, параметры `q`/`mode`), вызывать `state.controller.abort()` в `restart()`.
- **Dependencies:** Обновление ожиданий `tests/test_archive_feed.py` / `tests/browser_archive.py` под `last_at DESC`.
- **Verification Method:** Unit-тест `feed_chats` на 205 чатах + Playwright-тест клика по «Найти удалённые» и отмены предыдущих fetch при быстром вводе.

#### `FIX-14` (`A11Y-01`)
- **Цель:** Достичь контраста нетекстовых элементов >= 3.0:1 (WCAG 2.2 SC 1.4.11) во всех 12 темах Mini App и обеих темах Admin UI.
- **Priority:** `P1`
- **Category:** `Accessibility (WCAG 2.2)`
- **Affected Files:** `business_tools/web/polish.css:17-18`, `business_tools/web/m3-palettes.css`, `business_tools/web/admin.css:1`
- **Root Cause & Evidence:** `.analytics-hero .split-track` использует `primary` поверх `on-primary-container` (`1.31–1.45:1`); поля и кнопки в `admin.css` используют слабую границу `--line` (`1.33–1.75:1`).
- **Proposed Fix:** Перевести фон `.analytics-hero .split-track` на `var(--md-sys-color-surface-container-lowest)` (или контрастный контейнер >= 3:1 с `primary`); добавить отдельный токен `--border-control` (`>= 3.2:1`) в `admin.css` для границ интерактивных контролов.
- **Dependencies:** Нет.
- **Verification Method:** Автоматический пересчёт sRGB-контраста по всем 12 палитрам и Admin dark/light + визуальная проверка в Chromium.

#### `FIX-15` (`A11Y-02`)
- **Цель:** Исключить перекрытие фокуса фиксированными/липкими панелями (WCAG 2.2 SC 2.4.11), возвращать фокус после закрытия диалогов и не терять фокус при поиске в Admin UI.
- **Priority:** `P1`
- **Category:** `Accessibility (WCAG 2.2)`
- **Affected Files:** `business_tools/web/redesign.css:17,156,266`, `business_tools/web/style.css:8`, `business_tools/web/app.js:663`, `business_tools/web/admin.css:1`, `business_tools/web/admin.js:27,32,47`
- **Root Cause & Evidence:** Отсутствует `scroll-padding-top/bottom` на `html` и `dialog`; `.skip-link:focus` ложится под `--app-safe-top`; `showSheet()`/`show()` не возвращают фокус; поиск `users()` пересоздаёт весь `#content`.
- **Proposed Fix:** Задать `scroll-padding-top` и `scroll-padding-bottom` с учётом `--app-safe-*`, сместить `.skip-link:focus` на `8px + safe-top`, сохранять/восстанавливать `lastFocused` в `showSheet()`/`show()`, обновлять только таблицу/пагинацию без перерисовки `<input type="search">` в `admin.js`.
- **Dependencies:** Нет.
- **Verification Method:** Playwright-проход клавиатурой `Tab`/`Shift+Tab`, тест открытия/закрытия диалогов и непрерывного ввода в поиск Admin UI.

#### `FIX-16` (`BOTUI-01`)
- **Цель:** Сохранять текстовую метку выбора `✓` на кнопках бота при отключённых custom emoji или 400-fallback.
- **Priority:** `P1`
- **Category:** `Bot UI`
- **Affected Files:** `bot_design.py:33,68-76`, `business_tools/ui.py:45,272,404,407`, `public_ui.py:193-199`, `ui_messages.py:18-44`
- **Root Cause & Evidence:** `clean_label()` безусловно вырезает `' ✓'`, заменяя его на `ICONS['success']`; при `icons_enabled=False` или `plain_markup()` отметка исчезает.
- **Proposed Fix:** Сохранять `' ✓'` при `icons_enabled=False` и восстанавливать `' ✓'` при удалении `ICONS['success']` в `plain_markup()` / `call_ui()`.
- **Dependencies:** Обновить проверки в `tests/test_bot_design.py`, если они ожидают удаление `' ✓'` без иконок.
- **Verification Method:** Unit-тесты `premium_button(..., icons_enabled=False)` и 400-fallback в `public_ui`/`ui_messages`.

#### `FIX-17` (`TEST-01`)
- **Цель:** Починить прогон `tests/smoke_archive_statistics.py`, убрать жёсткую привязку к `outputs/`, локальному пути Chrome и порту `8765`.
- **Priority:** `P1`
- **Category:** `Testing/CI`
- **Affected Files:** `tests/smoke_archive_statistics.py`, `tests/browser_archive.py:16,35`, `tests/browser_fixture.py`, `tests/browser_*.py` (39 файлов)
- **Root Cause & Evidence:** `browser_archive.py:35` ожидает 1 `.archive-message` при 2 фикстурных сообщениях и пишет в `outputs/archive`; 39 скриптов жёстко требуют `C:\Program Files\Google\Chrome\Application\chrome.exe`.
- **Proposed Fix:** Согласовать тест/фикстуру `browser_archive.py` (выделить общий helper вывода `--output-dir` / `BRAND_ARTIFACT_DIR` для всех дочерних скриптов), заменить жёсткий путь Chrome на Playwright-managed Chromium с fallback на env, передавать динамический порт всем 8 скриптам.
- **Dependencies:** Нет.
- **Verification Method:** Успешный запуск `python -B tests/smoke_archive_statistics.py --output-dir <tmp>` со всеми 11/11 сценариями и нулевым изменением `outputs/`.

#### `FIX-18` (`TEST-02`)
- **Цель:** Обеспечить воспроизводимое окружение разработки/тестирования и базовый CI-конвейер.
- **Priority:** `P1`
- **Category:** `Testing/CI`
- **Affected Files:** `.venv` (вне git, локально), `requirements.txt`, `requirements-dev.txt`, `requirements-tested-311.txt`, `.github/workflows/` (создать)
- **Root Cause & Evidence:** Сломанный `.venv`, открытые диапазоны в `requirements.txt`, отсутствие CI.
- **Proposed Fix:** Пересоздать `.venv` под Python 3.12+ на хосте разработчика, закрепить lock/constraints (`-c requirements-tested-311.txt`) и добавить CI workflow для `python -B -m unittest discover -s tests` и headless browser smoke.
- **Dependencies:** Нет.
- **Verification Method:** Чистый прогон CI / свежего venv с нулевыми ошибками и предупреждениями.

---

### Приоритет P2 (Средний — архитектура, платежи, хранение, UI/UX, доступность, тесты)

#### `FIX-19` (`PAY-03`)
- **Цель:** Отвязать отправку уведомления `PRO_ACTIVATED` от фиксации `inbox.done(uid)` при оплате Stars и исключить повтор при дублировании события.
- **Priority:** `P2`
- **Category:** `Payments` / `Reliability`
- **Affected Files:** `stars_payments.py:166-184`, `app.py:901-911`, `subscription_lifecycle.py:119-125`
- **Root Cause & Evidence:** `StarsPayments.successful()` не проверяет `changed` и выполняет `await bot.send_message` до `inbox.done(uid)`.
- **Proposed Fix:** Ставить уведомление `'paid:' + order_id` в `subscription_notices`/outbox внутри транзакции только при `changed == True` и завершать `inbox.done(uid)` сразу после начисления.
- **Dependencies:** Координация с `FIX-07` (`BOT-03`).
- **Verification Method:** Обновлённые тесты `tests/test_stars_payments.py` и `tests/test_recurring_subscriptions.py`.

#### `FIX-20` (`PAY-05`)
- **Цель:** Включить полную проверку заказа и счёта (`order()`, `validate_invoice()`, непустой ID) для CryptoPay и xRocket при `paid`.
- **Priority:** `P2`
- **Category:** `Payments` / `Security`
- **Affected Files:** `billing.py:56-72`, `payment_providers.py:248,336`, `billing_web.py:54-56`
- **Root Cause & Evidence:** `validate_invoice()` вызывается только для `Platega`; `None` в ID превращается в `'None'`.
- **Proposed Fix:** Выполнять `order()` + сверку `provider` + `validate_invoice()` для всех провайдеров до ветки `status != 'paid'`; валидировать наличие ID в `CryptoPay.parse()` и `XRocket.parse()`.
- **Dependencies:** Нет.
- **Verification Method:** Негативные webhook-тесты в `tests/test_billing.py` (неизвестный `order_id`, `invoice_id=None`, неверная сумма/валюта → `400`).

#### `FIX-21` (`STOR-02`)
- **Цель:** Убрать полные сканы таблиц при минутной очистке и перевести `Growth.prune()` на пакетное удаление.
- **Priority:** `P2`
- **Category:** `Storage/Crypto` / `Performance`
- **Affected Files:** `app.py:1242-1274`, `growth.py:45-58,257-262`, `business_tools/analytics.py:113-126`, `business_tools/avatars.py:50-54`, `product_state.py:22-23`, `referrals.py:28,32-35`, `profile_monitor/repository.py:38-48`
- **Root Cause & Evidence:** 11 колонок удержания не имеют ведущих индексов; `Growth.prune()` удаляет 3 таблицы без пачек по 250 строк.
- **Proposed Fix:** Добавить `CREATE INDEX IF NOT EXISTS` для всех 11 колонок в миграциях; перевести `Growth.prune()` на `delete_batches()`.
- **Dependencies:** Учёт однократного построения индексов при первом запуске на крупной БД.
- **Verification Method:** `EXPLAIN QUERY PLAN` в `tests/test_storage_maintenance.py` подтверждает `USING INDEX` для всех политик.

#### `FIX-22` (`STOR-03`)
- **Цель:** Сделать `ProductState.erase()` единой транзакцией и надёжно доудалять заблокированные файлы фото через `profile_photo_cleanup`.
- **Priority:** `P2`
- **Category:** `Storage/Crypto`
- **Affected Files:** `product_state.py:94-101,152-156`, `profile_monitor/retention.py:15,18-32`
- **Root Cause & Evidence:** `guard.record` и `collection(False)` коммитятся до `with self.db:`, а `unlink()` после коммита не ставит ошибки в очередь повтора.
- **Proposed Fix:** Выполнять `collection(owner, False)` и запись `photo_paths` в `profile_photo_cleanup` внутри одного `with self.db:`, а после коммита вызывать `cleanup_files()`.
- **Dependencies:** Нет.
- **Verification Method:** Тест в `tests/test_release_storage.py` с имитацией `PermissionError` при `unlink`.

#### `FIX-23` (`SEC-01`)
- **Цель:** Исключить симлинк-атаки на предсказуемых `.tmp`-файлах и добавить защиту от отката `erasure-guard.aes`.
- **Priority:** `P2`
- **Category:** `Security` / `Storage/Crypto`
- **Affected Files:** `erasure_guard.py:28-57`, `offsite_backup.py:156-158`
- **Root Cause & Evidence:** `.tmp` создаются через `O_TRUNC`/`write_text`; у `erasure-guard.aes` нет монотонного `seq`/хеша, связанного с `storage_meta`.
- **Proposed Fix:** Использовать `tempfile.mkstemp()` + `0o600` + `fsync` + `os.replace()`; добавить монотонный `seq` и SHA-256 в журнал и `storage_meta`.
- **Dependencies:** Обратно совместимая миграция формата v1 журнала.
- **Verification Method:** Тесты на неуязвимость к предсуществующему `.tmp`-симлинку и блокировку запуска при откате `seq`.

#### `FIX-24` (`SEC-02`)
- **Цель:** Ограничить POSIX-права доступа (`0o600`) для `.env`, `-wal`/`-shm` и `offsite-backup-state.json`.
- **Priority:** `P2`
- **Category:** `Security`
- **Affected Files:** `app.py:128-131`, `offsite_backup.py:156-158`, `startup_config.py`
- **Root Cause & Evidence:** Права `0o600` выставляются только на основной файл `db_path`.
- **Proposed Fix:** На POSIX применять/проверять `0o600` для `.env`, `-wal`/`-shm` и `offsite-backup-state.json` с предупреждением/фиксацией на старте.
- **Dependencies:** Нет.
- **Verification Method:** POSIX-тест проверки `stat.S_IMODE(...) & 0o077 == 0`.

#### `FIX-25` (`HYG-02`)
- **Цель:** Очистить корень репозитория от локальных ярлыков/архивов и зафиксировать чистую ветку релиза.
- **Priority:** `P2`
- **Category:** `Operations`
- **Affected Files:** `.gitignore:1-23`, `bots.lnk`, `profile_monitor.zip`, `statistics_update.zip`, `*.sha256`
- **Root Cause & Evidence:** Неотслеживаемый `bots.lnk` раскрывает локальный путь; в корне лежат legacy ZIP/SHA256 и ~130 незафиксированных изменений.
- **Proposed Fix:** Добавить `*.lnk` в `.gitignore`, убрать `bots.lnk` и старые бинарные архивы из корня дерева исходников, сформировать логичные коммиты и релизный тег.
- **Dependencies:** Завершение Milestone 2.
- **Verification Method:** Чистый `git status --short` и проверка сборки через `scripts/build_hosting.py`.

#### `FIX-26` (`BOT-07`)
- **Цель:** Предотвратить параллельный запуск двух polling-процессов на одном `BOT_TOKEN` и корректно обрабатывать 409 Conflict.
- **Priority:** `P2`
- **Category:** `Reliability`
- **Affected Files:** `app.py:921-931`, `reliable.py:202-226`
- **Root Cause & Evidence:** Отсутствует file-lock; `DurableInbox.poll()` ловит 409 общим `except Exception` и долбит Telegram каждые 5с.
- **Proposed Fix:** Брать эксклюзивную неблокирующую блокировку `<db_path>.lock` при старте и явно логировать/обрабатывать `error_code == 409` в `poll()`.
- **Dependencies:** Нет.
- **Verification Method:** Тесты блокировки второго процесса и реакции `poll()` на `ApiTelegramException(409)`.

#### `FIX-27` (`BOT-08`)
- **Цель:** Исключить 30-секундную прокрутку `FloodWait` в `ProfileScheduler`, ограничить `run_cycle()` / `get_dialogs()` и закрыть обход `_request_budget()` в `download_photo()`.
- **Priority:** `P2`
- **Category:** `Profile Monitor` / `Performance`
- **Affected Files:** `profile_monitor/scheduler.py:20-59`, `profile_monitor/telegram_client.py:89-92,189-197,209-218`
- **Root Cause & Evidence:** Планировщик игнорирует `cooldown_until`, прогоняет неограниченное число строк, `resolve` держит `avatar_lock` на `get_dialogs(limit=None)`, а `download_photo()` не вызывает `_request_budget()`.
- **Proposed Fix:** Пропускать цикл при активном `cooldown_until`, ограничить пачку `run_cycle()` (с round-robin по владельцам), ограничить `iter_dialogs(limit=500)` вне `avatar_lock` и обернуть `download_photo()` в `avatar_lock` + `_request_budget()`.
- **Dependencies:** Нет.
- **Verification Method:** Unit-тесты планировщика при `FloodWaitError(120)` и мок-проверка вызова `_request_budget()` из `download_photo()`.

#### `FIX-28` (`BOT-09`)
- **Цель:** Обеспечить проверку прав в `unwatch()` и корректный TTL/сброс `pending_add`.
- **Priority:** `P2`
- **Category:** `Profile Monitor` / `Security`
- **Affected Files:** `profile_monitor/service.py:78-83`, `profile_monitor/ui.py:118-132,159`
- **Root Cause & Evidence:** `unwatch()` пропускает `require_access()`; `pending_add` не истекает по времени и не сбрасывается сторонними командами/кнопками.
- **Proposed Fix:** Добавить `self.require_access(owner_id)` в `unwatch()`; задать TTL 300с и сброс `pending_add` при любой `/` команде и нецелевом callback.
- **Dependencies:** Нет.
- **Verification Method:** Unit-тесты отказа в `unwatch()` и истечения/сброса `pending_add`.

#### `FIX-29` (`BOT-10`)
- **Цель:** Выставлять права `0o700` на каталоги и `0o600` на скачанные фото профилей на POSIX.
- **Priority:** `P2`
- **Category:** `Security` / `Profile Monitor`
- **Affected Files:** `profile_monitor/telegram_client.py:64,216-217`
- **Root Cause & Evidence:** Каталоги `profile_data/photos` и `.jpg` создаются с системным umask.
- **Proposed Fix:** Вызывать `os.chmod(..., 0o700)` на каталоги и `os.chmod(..., 0o600)` на файлы (безопасно игнорируя `OSError` на Windows).
- **Dependencies:** Нет.
- **Verification Method:** Unit-тест с проверкой вызовов `os.chmod`.

#### `FIX-30` (`BOT-11`)
- **Цель:** Устранить двойной расчёт дневной агрегации в `enrich_rankings()` и оптимизировать пагинацию слов.
- **Priority:** `P2`
- **Category:** `Performance`
- **Affected Files:** `business_tools/rankings.py:34`, `business_tools/analytics.py:422-430`, `business_tools/combined_chats.py:81-83`
- **Root Cause & Evidence:** `enrich_rankings()` дважды сканирует `web_chats()`, а страницы слов вычисляют `COUNT(DISTINCT word)` и `OFFSET` на каждый запрос.
- **Proposed Fix:** Объединить выборку текущего и предыдущего окна одним проходом в `enrich_rankings()`; кешировать/ограничить подсчёт `COUNT(DISTINCT word)` и перейти на курсорную выборку при росте объёма.
- **Dependencies:** Нет.
- **Verification Method:** Замер числа SQL-запросов и бенчмарк в `tests/test_rankings.py` / `test_combined_chats.py`.

#### `FIX-31` (`SLOP-01`)
- **Цель:** Ликвидировать 5-слойное наслоение CSS (`122.7 КБ`) и привести стили к единому каноническому базовому слою поверх `m3-palettes.css`.
- **Priority:** `P2`
- **Category:** `UI Polish / Anti-Slop`
- **Affected Files:** `business_tools/web/index.html:18`, `style.css`, `redesign.css`, `polish.css`, `archive.css`
- **Root Cause & Evidence:** Селекторы `.detail-navigation`, `.bottom-nav`, `.kpi` переопределяются до 5 раз; мёртвые цвета и 15+ произвольных `border-radius`.
- **Proposed Fix:** Консолидировать `style.css` + `redesign.css` + `polish.css` в один чистый файл, удалить мёртвые правила и унифицировать `--md-shape-corner-*`.
- **Dependencies:** Обновление `?v=` при сборке.
- **Verification Method:** Сравнение computed styles и прохождение `smoke_archive_statistics.py` (320px/390px/desktop, light+dark).

#### `FIX-32` (`SLOP-02`)
- **Цель:** Показывать стоимость Pro (`149 ₽` / `199 ⭐`) и наличие пробника прямо внутри Mini App до выхода в бота.
- **Priority:** `P2`
- **Category:** `Mini App UI`
- **Affected Files:** `business_tools/webapp.py:269,286`, `business_tools/web/app.js:634-649`, `business_tools/web/pages.js:26`, `product_copy.py:14-18`
- **Root Cause & Evidence:** `/api/overview` не передаёт цены в `membership`, и `proFeatures()` отправляет пользователя в `tg.close()` вслепую.
- **Proposed Fix:** Передавать `price_rub`, `price_stars`, `trial_available` из `/api/overview` и выводить их в карточке Free и модалке `showProGate()`.
- **Dependencies:** Конфигурация тарифов `C2`.
- **Verification Method:** Unit-тест `/api/overview` + браузерный тест отображения цены на Free-экране.

#### `FIX-33` (`SLOP-03`)
- **Цель:** Удалить декоративный мусор/мёртвый DOM и выровнять обращение на «ты» по всему интерфейсу.
- **Priority:** `P2`
- **Category:** `UI Polish / Anti-Slop`
- **Affected Files:** `business_tools/web/admin.html:4`, `admin.css:1`, `demo.js:80,112,114,128`, `index.html:25,30,59-61`, `app.js:255,477,642-643,712-718`
- **Root Cause & Evidence:** Статичный `.eyebrow`, лишние демо-дисклеймеры, `3:4 · PNG`, `.appearance-preview`, скрытые мёртвые элементы и «Ваша средняя длина» / «Ваше оформление».
- **Proposed Fix:** Удалить перечисленный хлам и поменять «Ваша/Ваше» на «Твоя/Твоё».
- **Dependencies:** Поправить селекторы браузерных тестов, если они ссылаются на `.appearance-preview`.
- **Verification Method:** Проверка DOM и текста по всем 3 хабам, демо-листу и 6 вкладкам Admin UI.

#### `FIX-34` (`A11Y-03`)
- **Цель:** Устранить нарушения семантики ARIA, иерархии заголовков и доступности ошибок форм (WCAG 2.2 AA).
- **Priority:** `P2`
- **Category:** `Accessibility (WCAG 2.2)`
- **Affected Files:** `business_tools/web/app.js:41,368,449,461`, `index.html:26,46,48-52,82`, `admin.html:7,8`, `admin.js:12,51`, `import.js:60-62`, `cards.js:138`
- **Root Cause & Evidence:** `<nav role="tablist">`, `<footer>` внутри `<main>`, скачок `h1`→`h3`, ошибки в `role="status"` с кнопками, отсутствие `role="alert"`/`aria-invalid` и Escape-закрытия `.card-more`.
- **Proposed Fix:** Вынести `<footer>` за `<main>`, заменить `<nav role="tablist">` на `div[role="tablist"]`, использовать `<h2>` в `empty()`, разделить `role="status"` и `role="alert"`, добавить `aria-invalid`/`aria-describedby`/`for` и закрытие `.card-more` по Escape.
- **Dependencies:** Проверить CSS-селекторы `main > footer`.
- **Verification Method:** Проверка дерева доступности / axe-core на Mini App и Admin UI.

#### `FIX-35` (`A11Y-04`)
- **Цель:** Останавливать анимированные архивные эмодзи при выключении анимаций и довести размер кликабельных целей до >= 44×44 px.
- **Priority:** `P2`
- **Category:** `Accessibility (WCAG 2.2)`
- **Affected Files:** `business_tools/web/app.js:106,502-503`, `archive.js:445,454-461,481-485`, `style.css:8,159`, `polish.css:86`, `admin.css:1`
- **Root Cause & Evidence:** `stopMotion()` не трогает `archiveEmojiMotion`; переходы заданы вне `prefers-reduced-motion`; `td button` (`36px`) и `.card-data-note summary` (`40px`) меньше 44px.
- **Proposed Fix:** Добавить `pauseAllArchiveEmoji()` и подписку на `reducedMotion`; убрать переходы под `@media(prefers-reduced-motion:no-preference)`; увеличить `min-height` до `44px`.
- **Dependencies:** Нет.
- **Verification Method:** Тест переключения `setting-motion` при открытых эмодзи-сообщениях и проверка computed `minHeight >= 44`.

#### `FIX-36` (`UI-01`)
- **Цель:** Закрыть требования `better-ui` (hover только для мыши, `forced-colors`, `overscroll-behavior`, концентричные радиусы, единый press-отклик).
- **Priority:** `P2`
- **Category:** `UI Polish / Anti-Slop`
- **Affected Files:** `business_tools/web/admin.css:1`, `public.css:4`, `redesign.css:81-82,156,173,175`, `polish.css:323`, `style.css:8,89`, `material.js:4`
- **Root Cause & Evidence:** `:hover` без `@media (hover: hover)`, тени без `border: 1px solid transparent`, диалог Admin без `overscroll-behavior: contain`, неконцентричные скругления и двойной press-отклик.
- **Proposed Fix:** Обернуть `:hover` в `@media (hover: hover)`, добавить прозрачные рамки, задать `overscroll-behavior: contain`, выровнять радиусы и оставить один механизм нажатия.
- **Dependencies:** Нет.
- **Verification Method:** Проверка в Playwright с `forcedColors: 'active'` и тач-эмуляцией.

#### `FIX-37` (`UI-02`)
- **Цель:** Привести `viewBox` SVG-иконок, направленные стрелки, масштабирование графика Mini App и график Admin UI в соответствие со стандартом.
- **Priority:** `P2`
- **Category:** `Mini App UI` / `UI Polish / Anti-Slop`
- **Affected Files:** `business_tools/web/app.js:385,661`, `icons.svg:2`, `polish.css:276`, `admin.js:29`, `admin.css:1`
- **Root Cause & Evidence:** В `app.js:661` остался `viewBox="0 0 256 256"` при символах `0 -960 960 960`; поворот `caret-right` на `-45deg`; `preserveAspectRatio="none"` растягивает текст SVG; график в `admin.js:29` не имеет осей, дат, легенды и подсказок.
- **Proposed Fix:** Исправить `viewBox` на `0 -960 960 960`, добавить отдельный символ стрелки, убрать `preserveAspectRatio="none"`, добавить оси/легенду/подсказки в `admin.js:chart()`.
- **Dependencies:** Нет.
- **Verification Method:** Визуальная проверка SVG и графика на 320px/390px/desktop и в Admin UI.

#### `FIX-38` (`UI-03`)
- **Цель:** Устранить двойную загрузку шрифта `inter-400.woff2` и удалить ~1.15 МБ неиспользуемых статических ассетов.
- **Priority:** `P2`
- **Category:** `Mini App UI` / `Performance`
- **Affected Files:** `business_tools/web/index.html:18`, `style.css:3-5`, `public.css:1-2`, `admin.css:1`, `admin.html:2`, `public_pages.py:112`, `app.js:53`, `archive.js:475`, `webapp.py:201,362-364`
- **Root Cause & Evidence:** Разные `?v=` в preload (`20261109-polish3`) и `@font-face` (`20261107-storage2`) при `immutable` вызывают повторный запрос; неиспользуемые `.ttf`, `nyan-icon.jpg` и splash SVG раздаются веб-сервером.
- **Proposed Fix:** Синхронизировать `?v=` во всех ссылках на шрифты/ресурсы; проверить использование `.ttf` в `share_cards.py` и убрать лишнее из HTTP-списка `webapp.py:362-364` (и/или из `web/`).
- **Dependencies:** Проверить `business_tools/share_cards.py` перед удалением `.ttf`.
- **Verification Method:** Network-проверка в Playwright: 1 запрос `inter-400.woff2` и 0 предупреждений об неиспользованном preload.

#### `FIX-39` (`WEBAPI-02`)
- **Цель:** Повысить устойчивость Web API и JS-клиентов к не-JSON ошибкам, 405/404 и фоновому возврату в архив, а также закрыть/документировать 24-часовое окно повтора `initData`.
- **Priority:** `P2`
- **Category:** `Security` / `Mini App UI`
- **Affected Files:** `business_tools/webapp.py:52-68,158,189-190`, `cards.js:112,161`, `pages.js:36`, `admin.js:19`, `import.js:68-71`, `app.js:991,1002`
- **Root Cause & Evidence:** Потеря заголовка `Allow` на 405 и JSON `chat_unavailable` на 404 вне `/api/`; необработанные `response.json()` в 4 модулях; сброс открытого архива при `visibilitychange`; 24ч `initData`.
- **Proposed Fix:** Сохранять `Allow` на `405` и отдавать корректный 404 вне `/api/`; вынести общий `parseJsonResponse()`; поддержать `pro_required` в `import.js`; не сбрасывать экран архива на `visibilitychange`; рассмотреть короткоживущий сеансовый токен `/api/auth/session`.
- **Dependencies:** Нет.
- **Verification Method:** Тесты в `tests/test_webapp.py` (заголовок `Allow`, 404, 502 HTML от прокси, сохранение скролла в `#archive`).

#### `FIX-40` (`BOTUI-02`)
- **Цель:** Исключить отправку лишнего фото без подписи на длинных экранах и падения при некорректной env-конфигурации в Bot UI.
- **Priority:** `P2`
- **Category:** `Bot UI`
- **Affected Files:** `public_ui.py:155-166,387-389`, `business_tools/ui.py:303,349`, `profile_monitor/ui.py:130,311,357,396,490`, `billing_ui.py:315-317`
- **Root Cause & Evidence:** При длине >900 символов отправляется голое фото и затем текст; отсутствующий `BOT_USERNAME` или подпуть `WEBAPP_URL` роняют экран исключением; `@123456` для профилей без username; мёртвая кнопка `bt:mutes:0`; проверка подстроки вместо флага.
- **Proposed Fix:** Пропускать `send_photo` при невлезающей подписи; возвращать понятный fallback-текст вместо исключения; убрать `@` при пустом username; удалить `bt:mutes:0` и сырые эмодзи; возвращать структурированный результат из `claim()`.
- **Dependencies:** Контракт `subscription_lifecycle.claim` (`C2`).
- **Verification Method:** Unit-тесты длинного экрана `public_ui`, пустого `BOT_USERNAME`, профиля без username и `billing_ui` бонуса.

#### `FIX-41` (`TEST-03`)
- **Цель:** Убрать зависимость тестов `profile_monitor` от порядка импорта и закрыть пробелы unit-покрытия корневых модулей.
- **Priority:** `P2`
- **Category:** `Testing/CI`
- **Affected Files:** `profile_monitor/__init__.py:3`, `tests/test_html_caption.py`, `tests/test_profile_monitor.py`, новые тесты для `basic_stats.py`, `message_archive.py`, `legal_pages.py`, `prepare_encrypted_storage.py`, `scripts/build_hosting.py`
- **Root Cause & Evidence:** Импорт `profile_monitor` тащит `ui.py`/`telebot` на уровне пакета; часть корневых модулей и скриптов не покрыта прямыми тестами.
- **Proposed Fix:** Использовать ленивый импорт `ProfileMonitorModule` в `profile_monitor/__init__.py` и добавить unit-тесты на непокрытые модули.
- **Dependencies:** Нет.
- **Verification Method:** Изолированный запуск каждого тестового модуля в чистом порядке.

---

### Приоритет P3 (Низкий — уборка, полировка и технический долг)

#### `FIX-42` (`BOT-13`)
- **Цель:** Удалить мёртвые хендлеры, экранировать строки аудита в `AdminConsole` и настроить scope-команды для операторов.
- **Priority:** `P3`
- **Category:** `Bot Core` / `Security`
- **Affected Files:** `bot_design.py:89-95`, `app.py:649,725-748,1308-1314`, `profile_monitor/ui.py:103-106`, `admin_console.py:653`
- **Root Cause & Evidence:** Перекрытые `/menu` в `ProfileUI` и ветка `/status` в `on_control`; неэкранированные `row['action']`/`row['result']`.
- **Proposed Fix:** Удалить мёртвый код, обернуть вывод аудита в `escape()`, при желании зарегистрировать `BotCommandScopeChat` для админов.
- **Dependencies:** Нет.
- **Verification Method:** Инспекция кода и рендер-тест `AdminConsole` с `<`/`&` в `admin_audit.result`.

#### `FIX-43` (`BACK-01`)
- **Цель:** Привести в порядок мёртвые/нечистимые пути обслуживания и документационную строку генератора архива.
- **Priority:** `P3`
- **Category:** `Operations` / `Storage/Crypto`
- **Affected Files:** `message_archive.py:60-66`, `subscription_lifecycle.py:45-48`, `scripts/build_hosting.py:128-130,181`
- **Root Cause & Evidence:** `MessageArchive.prune()` не вызывается в рантайме; `subscription_notices` не чистится; `build_hosting.py` ошибочно заявляет об отсутствии скриптов миграции в ZIP.
- **Proposed Fix:** Либо подключить `MessageArchive.prune()` к `app.py`, либо удалить неиспользуемый метод; добавить безопасную очистку старых необязательных уведомлений; поправить текст в `build_hosting.py`.
- **Dependencies:** Проверка `tests/test_message_archive.py`.
- **Verification Method:** Прогон `test_message_archive.py`, `test_storage_maintenance.py` и проверка сгенерированного `HOSTING_UPDATE.md`.

#### `FIX-44` (`WEBAPI-03`)
- **Цель:** Корректно сбрасывать `state.visible` при смене фильтра и показывать выбор аккаунта импорта при нескольких аккаунтах.
- **Priority:** `P3`
- **Category:** `Mini App UI`
- **Affected Files:** `business_tools/web/app.js:232,449,952`, `import.js:50-53`, `index.html:94`
- **Root Cause & Evidence:** `state.visible` не сбрасывается в `period-picker.onchange` и `account.onchange`; `#import-account` всегда скрыт.
- **Proposed Fix:** Сбрасывать `state.visible = 50` при смене периода/аккаунта и открывать `#import-account` при `accounts.length > 1`.
- **Dependencies:** Нет.
- **Verification Method:** Браузерный тест с >60 чатами и 2 аккаунтами.

#### `FIX-45` (`BOTUI-03`)
- **Цель:** Ограничить рост кэшей `PublicUI` и поправить мелкие несоответствия кнопок/интервалов в Bot UI.
- **Priority:** `P3`
- **Category:** `Bot UI`
- **Affected Files:** `public_ui.py:35-36,103`, `profile_monitor/ui.py:104,429-430,444`, `business_tools/ui.py:367`, `profile_monitor/style.py:165`
- **Root Cause & Evidence:** Бесконечный рост словарей состояния; `/menu` не сбрасывает `pending_add`; жёсткий `'1 час'`; две одинаковые кнопки «Назад»; «Удалено: ты» vs «Удалено: вы».
- **Proposed Fix:** Ввести LRU/лимит размера кэшей в `PublicUI`, сбрасывать `pending_add`, считать часы динамически, переименовать пагинацию фото и добавить `'Удалено: ты'` в `profile_monitor/style.py`.
- **Dependencies:** Нет.
- **Verification Method:** Unit-тесты пагинации фото, сброса `pending_add` и иконок рейтинга.

#### `FIX-46` (`UI-04`)
- **Цель:** Довести `public.css`, `admin.css` и пилюли фильтров до полной полировки `better-ui`.
- **Priority:** `P3`
- **Category:** `UI Polish / Anti-Slop`
- **Affected Files:** `business_tools/web/public.css:9`, `index.html:31`, `redesign.css:233,297,301`, `admin.css:1`
- **Root Cause & Evidence:** Отсутствует `1px` inset outline на картинках, оптические отступы у иконочных кнопок и `overscroll-behavior-x: contain` у `.table-scroll`; `font-size: 15px` в `admin.css`.
- **Proposed Fix:** Добавить `outline` на изображения, скорректировать padding на стороне иконки (`-2px`), добавить `overscroll-behavior-x: contain` и рассмотреть `16px` в `admin.css`.
- **Dependencies:** Нет.
- **Verification Method:** Визуальная проверка и инспекция computed styles.

#### `FIX-47` (`BOTUI-04`)
- **Цель:** Убрать мёртвый обработчик `ny:wrapped` и архивировать/удалить 11 неиспользуемых баннеров (~10.15 МиБ).
- **Priority:** `P3`
- **Category:** `Bot UI` / `Operations`
- **Affected Files:** `public_ui.py:564-566`, `profile_monitor/ui.py:357,419,457,482,491,513`, `assets/banners/*.png`
- **Root Cause & Evidence:** `ny:wrapped` возвращает заглушку при живом `/wrapped`; в `assets/banners/` лежат 11 неиспользуемых PNG (`docs/BANNERS.md`: 10 старых баннеров с прежним брендингом + неиспользуемый `profiles.png`, не обслуживаемые `ui_banners.py:9`).
- **Proposed Fix:** Перенаправить или удалить `ny:wrapped`, убрать неиспользуемые аргументы `banner=` в `ProfileUI` и очистить неиспользуемые PNG в `assets/banners/`.
- **Dependencies:** Согласовано с обновлённым `docs/BANNERS.md`.
- **Verification Method:** Поиск ссылок `banner_for` / `ny:wrapped` и проверка загрузки 5 активных баннеров.

#### `FIX-48` (`TEST-04`)
- **Цель:** Устранить предупреждения `SyntaxWarning`, `NotAppKeyWarning` и двусмысленное имя `test_subscription_ui.py`.
- **Priority:** `P3`
- **Category:** `Testing/CI`
- **Affected Files:** `tests/test_bot_design.py:91`, `business_tools/webapp.py:161,162,171`, `business_tools/web_cards.py:108`, `test_subscription_ui.py`
- **Root Cause & Evidence:** Несырая строка regex `'\d'`; строковые ключи `aiohttp.web.Application`; префикс `test_` у рабочего модуля.
- **Proposed Fix:** Перейти на `r'emoji-id="(\d+)"'`, использовать `web.AppKey`, при рефакторинге переименовать `test_subscription_ui.py` в `subscription_testing_ui.py`.
- **Dependencies:** Обновить импорты в `app.py` и `tests/test_subscription_testing.py` при переименовании.
- **Verification Method:** Запуск `python -B -W error::SyntaxWarning -m unittest discover -s tests` с 0 предупреждениями.

---

## 6. Реестр обновлённой документации и индекс исторических отчётов

### 6.1. Активные документы, актуализированные в Milestone 2 (23 файла, включая данный отчёт)
- **Канонический обзор, готовность и план исправлений:** `docs/PROJECT_REVIEW_2026-12-17.md` *(настоящий документ)*.
- **Корневые документы (Track 2A):**
  - [`README.md`](../README.md) — исправлен путь импорта (`Mini App → Настройки → Данные → Импорт переписки`), дополнены команды, устройство проекта, ссылки на `docs/STORAGE_RETENTION.md` и все живые документы, уточнены правила запуска тестов (`PYTHONDONTWRITEBYTECODE=1`, `requirements-dev.txt`, оговорка о `.venv` и `smoke_archive_statistics.py`), добавлена прямая ссылка на данный отчёт.
  - [`USER_GUIDE.md`](../USER_GUIDE.md) — синхронизированы точные подписи кнопок главного меню (`public_ui.py:242-254`), добавлены `Приглашай` и `Подписка`, исправлены формулировки тумблеров и добавлен переключатель `Новости бота` (`public_ui.py:489-499`), проверены пути Mini App и добавлена ссылка на данный отчёт.
- **Технические и эксплуатационные документы в `docs/` и корневые UI-справочники (Track 2B):**
  - `docs/SETUP.md`, `docs/MINI_APP.md`, `docs/FREEMIUM_PAYMENTS.md`, `docs/MESSAGE_ENCRYPTION.md`, `docs/STORAGE_RETENTION.md`, `docs/GROWTH_ANALYTICS.md`, `docs/PUBLIC_PAGES.md`, `docs/PRODUCT_ROADMAP.md`, `docs/RELEASE_OPERATIONS.md`, `docs/API_TROUBLESHOOTING.md`, `docs/MTPROTO_ACCESS.md`, `docs/PTERODACTYL_UPDATE.md`, `docs/STATISTICS_UPDATE.md`, `docs/web-interface.md`, `docs/PRIVACY.md`, `docs/BANNERS.md`, `docs/AVATARS.md`, а также `HOSTING_UPDATE.md`, `STATISTICS_UI_TEXTS.md`, `PROFILE_UI_TEXTS.md`.

### 6.2. Индекс исторических документов (92 файла — сохранены без изменений)
Все исторические отчёты, заметки и промпты оставлены неприкосновенными как хронология разработки (с октября по ноябрь 2026):
- **Корневые обзоры и UX-заметки (9):** `CODE_REVIEW.md`, `BACKEND_AUDIT.md`, `LAUNCH_READINESS.md`, `UX_GOAL_20261107.md`, `UX_UI_REVIEW.md`, `UX_UI_REVIEW_2026-10-26.md`, `UX_UI_REVIEW_2026-10-27.md`, `UX_USER_JOURNEY_2026-10-27.md`, `UX_VOICE.md`.
- **Корневые инструкции патчей хостинга (16):** `nyan-message-hosting-*.UPDATE.md` (15 файлов) и `nyan-message-import-fix-20261113.UPDATE.md`.
- **Исторические аудиты, спецификации и отчёты в `docs/` (57):** `docs/FULL_REVIEW_20261108.md`, `docs/PAID_TRAFFIC_PREPARATION.md`, `docs/TRAFFIC_RELEASE_CHECKLIST.md`, `docs/CODE_REVIEW_VERIFICATION.md`, `docs/PRELAUNCH_SMOKE_TEST.md`, `docs/RATIONALITY_AUDIT_20261108.md`, `docs/STORAGE_V2_RESULT_20261107.md`, `docs/ADMIN_*`, `docs/BANNER_*`, `docs/BOT_UI_REFRESH_20261108.md`, `docs/BRANDING_20261108.md`, `docs/CHANNEL_COPY_20261110.md`, `docs/DEEPSEEK_*`, `docs/EXPRESSIVE_UI.md`, `docs/FIX_*`, `docs/IMAGEGEN_BANNERS_20261108.md`, `docs/LEGAL_FORMAT_REVIEW.md`, `docs/M3_*`, `docs/MOBILE_UX.md`, `docs/ONBOARDING_FIX_2026-10-29.md`, `docs/PAYMENT_UX.md`, `docs/PLATEGA_*`, `docs/REQUEST_COMPLETION_20261109.md`, `docs/ROW_HEIGHT_FIX_20261108.md`, `docs/TERMS_2026-10-24.*.md`, `docs/TESTER_FEEDBACK_*`, `docs/UI_*`, `docs/UX_*`, `docs/WEBAPP_EXPRESSIVE_REFRESH.md`.
- **Спецификации и планы в `docs/superpowers/` (2):** `docs/superpowers/plans/2026-11-07-storage-v2.md`, `docs/superpowers/specs/2026-11-07-storage-v2-design.md`.
- **Служебный журнал в `.superpowers/` (1):** `.superpowers/sdd/storage-v2/progress.md`.
- **Промпты и дизайн баннеров в `design/banners-20261108/` (7):** `FULL_IMAGEGEN_PROMPTS.md`, `HELP_PROMPT.md`, `PROFILES_PROMPT.md`, `PROMPTS.md`, `REFERRALS_BALANCED.md`, `REFERRALS_OFFICIAL_LOGO.md`, `REFERRALS_REVISION.md`.

---

## 7. Итоги выполнения плана и новых функций (17.12.2026 — Milestone 3)

### 7.1. Резюме выполнения
После утверждения плана владельцем проекта выполнены:
1. **47 из 48 задач плана исправлений (`FIX-01`..`FIX-48`):**
   - **`FIX-05` (`BOT-01`)** — **осознанно не трогался** по явному решению владельца (автоматический сидинг истории переписок через `business_tools/seed_history.py` сохранён как штатная продуктовая функция).
   - **`FIX-02` (`HYG-01`)** — старые не-продакшен `.env`, `migration/` и `messages.sqlite3` удалены владельцем из рабочего дерева; в коде усилены проверки `startup_config.py` и `.gitignore`.
   - **Все остальные 46 технических, безопасных, платёжных, UI/WCAG, инфраструктурных и тестовых задач (`FIX-01`, `FIX-03..04`, `FIX-06..48`) полностью реализованы и верифицированы.**
2. **Четыре новые продуктовые подсистемы:**
   - **Выделенный платёжный бот (`payment_bot.py`):** вынос подписочного биллинга (Telegram Stars, возвраты `refunded_payment`, Platega, Crypto Bot, xRocket) на отдельного бота (`PAYMENT_BOT_TOKEN`, `PAYMENT_BOT_USERNAME`, запуск отдельным процессом `python payment_bot.py` или встроенно через `PAYMENT_BOT_EMBEDDED=1`) с общим SQLite-хранилищем и перенаправлением из `/subscription` основного бота.
   - **Доступ к статистике и админке из обычного браузера (`web_auth.py`, `business_tools/web/*`):** полноценный режим браузера для `/app` и `/admin` поверх HttpOnly-cookie `nyan_session` + `X-CSRF-Token`, с авторизацией через Telegram Login Widget, одноразовой ссылкой через бота (`/start weblogin_<token>` с автоопросом), привязкой электронной почты в **Настройки → Данные → Аккаунт и вход в браузере** и беспарольным входом по 6-значному OTP-коду (`SMTP_*`), а также выходом из текущей или всех сессий.
   - **Оплата Pro прямо на сайте (`/pay`, `billing_web.py`):** веб-оформление и продление Pro (`GET /api/billing/status`, `POST /api/billing/orders`, `POST /api/billing/orders/{id}/check`, `GET /payments/return`) через Platega СБП/Crypto, Crypto Bot и xRocket + переход в выделенный платёжный бот для Stars.
   - **SEO-индексируемая стартовая страница (`/` — `site_pages.py`, `landing.css`, `landing.js`):** публичный сайт о проекте в эстетике `exteragram.app` (белое полотно, тёмный скруглённый шоукейс с наезжающей каруселью, плоские 2px-бордеры, чередующиеся блоки возможностей, наклонная бегущая строка, прозрачные тарифы Free/Pro, FAQ-аккордеон, сетка точек входа и круглая кнопка «вверх»), с SSR HTML, Open Graph, Twitter Card, `canonical`, JSON-LD (`SoftwareApplication` + `FAQPage`), `/robots.txt` и `/sitemap.xml`.

### 7.2. Статус задач плана (`FIX-01`..`FIX-48`)

| Диапазон / ID | Статус | Что сделано и чем подтверждено |
|---|---|---|
| `FIX-01` (`PAY-01`) | **ВЫПОЛНЕНО** | `CRYPTOPAY_TESTNET=0`, `XROCKET_TESTNET=0`, `CRYPTO_PAYMENTS_ENABLED=0` по умолчанию (`billing.py`, `.env.example`); preflight-блокировка testnet при боевом `WEBAPP_URL` без `ALLOW_PAYMENT_TESTNET=1` (`startup_config.py`, `test_audit_fixes.py`). |
| `FIX-02` (`HYG-01`) | **ВЫПОЛНЕНО** | Не-продакшен `.env`, `migration/`, `messages.sqlite3` удалены владельцем; обновлены `.gitignore` и `.env.example`. |
| `FIX-03` (`PAY-02`) | **ВЫПОЛНЕНО** | Обработка Stars `refunded_payment` (`app.py`, `payment_bot.py`, `stars_payments.py`), идемпотентный `Memberships.refund()` (пересчёт `pro_until` + обновление `star_subscriptions`) и `ReferralWallet.reverse_order()` (`test_audit_fixes.py`). |
| `FIX-04` (`PAY-04`) | **ВЫПОЛНЕНО** | `CRYPTO_PAYMENTS_ENABLED=0` по умолчанию + вынесена оплата в отдельного бота `payment_bot.py` и на сайт `/pay`. |
| `FIX-05` (`BOT-01`) | **ОСОЗНАННО ОСТАВЛЕНО** | По решению владельца автоматический peer-сидинг в `business_tools/seed_history.py` сохранён без изменений. |
| `FIX-06` (`BOT-02`) | **ВЫПОЛНЕНО** | `import_batch()` (`business_tools/export_import.py`) фиксирует пакет в `with db:` до возврата в event loop (`db.in_transaction is False`). |
| `FIX-07` (`BOT-03`) | **ВЫПОЛНЕНО** | `DurableInbox.work()` (`reliable.py`): партиционирование `control:<actor_or_chat_id>`, учёт `429 retry_after` без расходования `max_attempts`, изоляция 400/403 (`test_audit_fixes.py`). |
| `FIX-08` (`BOT-04`) | **ВЫПОЛНЕНО** | `/chatstats` с аргументами (и роутинг) корректно доходит до `BusinessToolsUI` (`public_ui.py`, `app.py`). |
| `FIX-09` (`BOT-05`) | **ВЫПОЛНЕНО** | `MTProtoAccess` и `ProfileUI` разрешают `MY_CHAT_ID`, даже если он не входит в ключи `routes` (`profile_monitor/access.py`, `profile_monitor/ui.py`, `public_ui.py`). |
| `FIX-10` (`BOT-06`) | **ВЫПОЛНЕНО** | `refresh_saved_routes()` (`app.py`) больше не помечает `failed=1` отложенные/приостановленные `outbox`-строки других пользователей. |
| `FIX-11` (`STOR-01`) | **ВЫПОЛНЕНО (код)** | `business_tools/backup.py` использует `PRAGMA temp_store=MEMORY` и потоковое/атомарное шифрование без открытого `.sqlite3` на диске; права `0600`/`0700` на чувствительные файлы. Шифрование тома хостинга остаётся шагом оператора. |
| `FIX-12` (`LEGAL-01`) | **ВЫПОЛНЕНО (код)** | Убрана внутренняя операторская заметка на `/privacy`, синхронизированы сроки аватарок (до 8 суток) и offsite-копий (`public_pages.py`, `docs/PRIVACY.md`). Заполнение `SERVICE_OPERATOR_NAME` — в боевом `.env`. |
| `FIX-13` (`WEBAPI-01`) | **ВЫПОЛНЕНО** | Поиск/фильтры на верхнем `#archive`, поддержка `state.archiveMode='deleted'`, сортировка `last_at DESC`, `AbortController.abort()` в `restart()` (`archive_feed.py`, `web_archive.py`, `archive.js`, `app.js`). |
| `FIX-14` (`A11Y-01`) | **ВЫПОЛНЕНО** | Контраст `.analytics-hero .split-track` поднят до **>= 6.42:1** во всех 12 темах (`polish.css`), границы контролов `/admin` — **4.47:1** (dark) / **4.23:1** (light) (`admin.css`), подтверждено Playwright QA. |
| `FIX-15` (`A11Y-02`) | **ВЫПОЛНЕНО** | `scroll-padding-top`/`scroll-padding-bottom`, восстановление фокуса при закрытии диалогов (`app.js`), сохранение фокуса `#user-search` без пересоздания DOM (`admin.js`). |
| `FIX-16` (`BOTUI-01`) | **ВЫПОЛНЕНО** | Сохранение маркера `' ✓'` при fallback без custom emoji (`bot_design.py`, `ui_messages.py`). |
| `FIX-17` (`TEST-01`) | **ВЫПОЛНЕНО** | Создан кроссплатформенный `tests/browser_common.py`; все 11 сценариев `smoke_archive_statistics.py` переведены на `/app` и уважают `--output-dir` без записи в `outputs/`; **11/11 PASS**. |
| `FIX-18` (`TEST-02`) | **ВЫПОЛНЕНО** | Пересоздан чистый `.venv` (Python 3.12.10), создан GitHub Actions CI (`.github/workflows/ci.yml`: unit tests, `build_hosting.py`, `smoke_archive_statistics.py`, `browser_site_and_web_auth.py`). |
| `FIX-19`..`FIX-25` | **ВЫПОЛНЕНО** | Идемпотентный `PRO_ACTIVATED` через `subscription_notices` (`PAY-03`); обязательная `validate_invoice()` для всех провайдеров + защита от `None` (`PAY-05`); 11 ведущих индексов очистки + батч `Growth.prune()` (`STOR-02`); атомарный `ProductState.erase()` + очередь `profile_photo_cleanup` (`STOR-03`); атомарные уникальные temp-файлы + монотонный `seq` в `erasure-guard.aes` (`SEC-01`); `chmod 0600` для `.env`/`-wal`/`-shm`/`offsite-backup-state.json` (`SEC-02`); удалены `bots.lnk`, 2 старых ZIP и 30 `*.sha256` (`HYG-02`). |
| `FIX-26`..`FIX-30` | **ВЫПОЛНЕНО** | `InstanceLock` (`<db_path>.lock`) и обработка `409 Conflict` (`BOT-07`); квота и корректный `FloodWait` в `ProfileScheduler`, вынос `get_dialogs` из-под lock и бюджет `download_photo` (`BOT-08`); `require_access` в `unwatch()` + TTL `pending_add` (`BOT-09`); `0700`/`0600` для `profile_data/photos` (`BOT-10`); устранение двойных сканов в `rankings.py`/`analytics.py`/`web_metrics.py` (`BOT-11`). |
| `FIX-31`..`FIX-41` | **ВЫПОЛНЕНО** | Убран anti-slop `.appearance-preview` и дубли CSS (`SLOP-01`, `SLOP-03`); прозрачная цена Pro `149 ₽ / 199 ⭐` (`SLOP-02`); исправлены landmarks (`<footer>` вне `<main>`, `div[role="tablist"]`, `<h2>`, `role="alert"`, Escape для `.card-more` — `A11Y-03`); пауза архивных эмодзи при `reducedMotion` и `min-height: 44px` (`A11Y-04`); `@media (hover: hover)`, `forced-colors`, `overscroll-behavior`, концентричные радиусы (`UI-01`); внешний `viewBox` иконок `0 0 256 256` (символы спрайта `icons.svg` сами несут `0 -960 960 960`), оси/легенда/таблица графика `/admin`, регрессионный `tests/browser_icons.py` (`UI-02`); единая версия ассетов `20261217-v3` без двойного скачивания `inter-400.woff2` (`UI-03`); сохранение `Allow` на 405, `parseJsonResponse()`, сохранность `#archive` при `visibilitychange` (`WEBAPI-02`); безопасные fallback-и и структурированный `claim()` в Bot UI (`BOTUI-02`); ленивый импорт `profile_monitor/__init__.py` + 4 новых тестовых модуля (`TEST-03`). |
| `FIX-42`..`FIX-48` | **ВЫПОЛНЕНО** | Удалены мёртвые хендлеры, экранирован аудит в `admin_console.py`, добавлены scope-команды операторов (`BOT-13`); почищены `message_archive.py`, `subscription_lifecycle.py` и описание `build_hosting.py` (`BACK-01`); сброс `state.visible = 50` и показ `#import-account` (`WEBAPI-03`); LRU-лимит кэшей `PublicUI`, динамические часы, пагинация фото (`BOTUI-03`); финишная полировка `public.css`/`admin.css`/`redesign.css` (`UI-04`); удалён `ny:wrapped` и 11 неиспользуемых баннеров ~10.15 МиБ (`BOTUI-04`); raw regex, полная миграция на `web.AppKey`/`RequestKey` (`web_keys.py`) с `0` предупреждений (`TEST-04`). |

### 7.3. Обновлённые результаты проверок (17.12.2026)

| Проверка | Команда | Код выхода | Результат |
|---|---|---:|---|
| Полный `unittest` | `python -B -W error::SyntaxWarning -m unittest discover -s tests` | **`0`** | **739 passed, 0 failed, 0 errors, 0 skipped** (`69.826s`, **83** модуля; `0` `SyntaxWarning`, `0` `NotAppKeyWarning`, `0` `DeprecationWarning`) |
| Браузерный smoke-набор | `python -B tests/smoke_archive_statistics.py --output-dir <scratch>\smoke` | **`0`** | **11/11 passed** (`browser_archive`, `statistics_ux`, `wrapped_audit`, `fix_goal`, `ui_regressions`, `branding`, `m3_fixes`, `ui_followup`, `pro_onboarding`, `import`, `row_height`; `0` записей в `outputs/`) |
| Сквозной Site / Auth / Pay / Admin QA | `python -B tests/browser_site_and_web_auth.py --output-dir <scratch>\qa\site-and-web-auth` | **`0`** | **7/7 checks passed** (лендинг 1440px/390px, one-tap логин в Free `/app`, оплата на `/pay` → Pro, 12-темный `.split-track` контраст **6.42:1**, привязка email OTP, `/admin` в браузере с контрастом границ **4.47:1 / 4.23:1**; `0` page/console errors) |
| Сборка архива хостинга | `python -B scripts/build_hosting.py --release-date 2026-12-17 --output <scratch>\nyan-hosting-check.zip` | **`0`** | **174 entries**, `28,030,766 B`; пройдены проверки синтаксиса Python, HTML/CSS-ресурсов, ZIP CRC, SHA-256 и исключения приватных файлов |

### 7.4. Пересчёт готовности проекта (по методологии §4.1)

| Компонент | Вес ($w_i$) | $F_i$ | Открытые дефекты кода (владелец) | $Q_i$ | $V_i$ (`Авто` + `Живая`) | $S_i$ (было → стало) | Вклад $w_i S_i$ |
|---|---:|---:|---|---:|---:|---:|---:|
| **C1: Bot & Business/Profile Core** | `25%` | `98` | `0` (`BOT-01` оставлен по решению владельца) | `100` | `75` (`70/70` + `5/30`) | `55.85` → **`92.95`** | `23.2375` |
| **C2: Backend, Billing, Crypto, Growth, Hygiene** | `30%` | `98` | `0` (все кодовые дефекты закрыты) | `100` | `75` (`70/70` + `5/30`) | `50.50` → **`92.95`** | `27.8850` |
| **C3: Mini App, Admin, Public Site & Bot UI** | `20%` | `98` | `0` | `100` | `85` (`70/70` + `15/30`) | `50.80` → **`95.45`** | `19.0900` |
| **C4: Test Suite & Verification Infra** | `15%` | `96` | `0` | `100` | `90` (`70/70` + `20/30`) | `62.20` → **`95.90`** | `14.3850` |
| **C5: Docs & Ops** | `10%` | `98` | `0` | `100` | `80` (`70/70` + `10/30`) | `91.75` → **`94.20`** | `9.4200` |

- **Функциональная полнота ($\sum w_i F_i$):** `86.30%` → **`97.70%`**
- **Интегральная готовность к запуску ($S_{\text{total}}$):** `57.78%` → **`94.02%`**

Оставшиеся **~5.98%** — исключительно живые операторские шаги на боевом сервере, которые физически невыполнимы в локальном репозитории:
1. Заполнение боевого `.env` (`BOT_TOKEN`, `PAYMENT_BOT_TOKEN`, `PAYMENT_BOT_USERNAME`, `MESSAGE_ENCRYPTION_KEY`, `WEB_AUTH_SECRET`, `SMTP_*`, `SERVICE_OPERATOR_NAME`, production-ключи Platega / провайдеров при `*_TESTNET=0`) и BotFather `/setdomain` для Telegram Login Widget.
2. Подтверждение шифрования тома/резервных копий на хостинге и разовое учение восстановления (`offsite_backup.py` + `storage_admin.py restore`).
3. Боевой прогон реальных платежей Stars (покупка, продление, отмена, `refunded_payment`), live-callback Platega, SMTP-письма OTP и ручная проверка на физических устройствах iOS/Android Telegram WebView.
