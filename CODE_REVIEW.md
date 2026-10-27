# Code review: `business-message-watcher` (Nyan message)

**Дата:** 2026-10-22
**Состояние кода:** рабочий каталог целиком, включая незакоммиченные изменения (16 изменённых файлов + 25 новых: `business_tools/rankings.py`, `share_cards.py`, `card_text.py`, `web_cards.py`, `web_preferences.py`, `web/*.js`, `assets/fonts`, новые тесты).
**Тип ревью:** read-only, файлы проекта не изменялись.

## Как проверялось

- Прочитан код по модулям: `app.py`, `reliable.py`, `public_ui.py`, `public_pages.py`, `message_crypto.py`, `encrypted_backup.py`, `offsite_backup.py`, `storage_admin.py`, `erasure_guard.py`, `product_state.py`, `access_control.py`, `business_tools/*`, `profile_monitor/*`.
- Просмотрены HTTP-роуты, middleware, авторизация Mini App, схема SQLite, индексы, retention.
- Сверено с `README.md`, `docs/SETUP.md`, `docs/RELEASE_OPERATIONS.md`, `docs/MTPROTO_ACCESS.md`, `docs/PRIVACY.md`.
- Прогнаны тесты.
- Ключевые находки перепроверены вручную по исходникам (не только по отчётам вспомогательных ревью).

### Результат тестов

```powershell
cd F:\projects\bots\business-message-watcher
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

```text
Ran 242 tests in 26.626s

OK
```

- 242 теста, 0 failures, 0 errors, 0 skip.
- Python 3.14.4.
- PowerShell может показать код возврата 1 из-за предупреждений в stderr (`NotAppKeyWarning` в `business_tools/webapp.py:137-138`), сам unittest завершается успешно.
- Браузерные скрипты `tests/browser_*.py` в этот прогон **не входят** (см. находку 24).
- Линтера, типизации, CI и замера покрытия в проекте нет.

## Общий вывод

Проект заметно выше среднего для бота такого класса. Криптография, изоляция владельцев, durable-очередь входящих и приватность карточек сделаны осознанно.

Но есть **6 проблем высокого уровня**:

- две ведут к тихой потере архива;
- одна открывает доступ посторонним Telegram ID на свежей установке;
- одна обесценивает кэш статистики и провоцирует 500;
- одна ломает сбор при смене маршрута аккаунта;
- одна утекает токен бота в логи.

Их нужно закрыть до релиза. Ниже находки сгруппированы по приоритету, у каждой указаны файл:строка, механизм, последствия и конкретное исправление. Все находки, кроме явно помеченных как «риск», подтверждены чтением кода.

---

## Сводная таблица

| # | Приоритет | Проблема | Основные файлы |
|---|-----------|----------|----------------|
| 1 | High | Захардкоженный allowlist из трёх Telegram ID | `app.py:184`, `storage_admin.py:83`, `.env.example:20` |
| 2 | High | Переполнение outbox останавливает архивацию | `app.py:397-402`, `app.py:686`, `app.py:705`, `app.py:720` |
| 3 | High | Нет dead-letter, одно событие блокирует lane навсегда | `reliable.py:88-180`, `app.py:709-723` |
| 4 | High | Токен бота в логах через `str(exc)` | `business_tools/service.py:192`, `module.py:56-61`, `profile_monitor/ui.py:59` |
| 5 | High | Аватарки сбрасывают кэш статистики всем | `business_tools/webapp.py:68,80`, `avatars.py:90-92` |
| 6 | High | Смена владельца аккаунта ломает сбор | `product_state.py:39-50`, `analytics.py:134-138` |
| 7 | Medium | initData переиспользуема 24 часа | `webapp.py:47-48` |
| 8 | Medium | Журнал удалений fail-open, без версии | `app.py:641-642`, `erasure_guard.py:11-14`, `storage_admin.py:37-38` |
| 9 | Medium | Удаление данных не атомарно и молча падает | `product_state.py:83-120`, `public_ui.py:489` |
| 10 | Medium | `.env` и фото профилей с правами 0644/0755 | `app.py:113-116`, `telegram_client.py:64` |
| 11 | Medium | Retention: неиндексированные сканы, unlink до коммита | `app.py:1011-1043`, `reliable.py:65,107` |
| 12 | Medium | Барьер паузы по времени записи, а не сообщения | `app.py:661,674`, `product_state.py:61-64` |
| 13 | Medium | `refresh_saved_routes()` убивает чужие уведомления | `app.py:254-272` |
| 14 | Medium | FloodWait: в БД пишется `"str"`, ложные «проверено» | `scheduler.py:42-47`, `repository.py:162-166` |
| 15 | Medium | UI профилей недоступен из `MY_CHAT_ID` | `access.py:16-22`, `profile_monitor/ui.py` |
| 16 | Low | Мёртвый `/menu` в ProfileUI, порядок регистрации неявный | `profile_monitor/ui.py:100`, `public_ui.py:410` |
| 17 | Medium | `get_dialogs(limit=None)` под глобальным локом | `telegram_client.py:175-202` |
| 18 | Medium | OverflowError → 500 на больших числах в API | `webapp.py:155,173,233,293-294` |
| 19 | Medium | Топ ограничен 50 чатами без пагинации | `webapp.py:208`, `web/app.js:179` |
| 20 | Medium | Рейтинг и слова считаются повторно и дорого | `rankings.py:34`, `analytics.py:362-370` |
| 21 | Medium | Импорт блокирует event loop | `export_web.py:113-129`, `export_import.py:58-95` |
| 22 | Medium | Планировщик без бюджета, дубли проверок | `scheduler.py:31-57`, `service.py:82-105` |
| 23 | Medium | Текущее фото профиля удаляется через 90 дней | `app.py:1024-1030`, `public_pages.py:60` |
| 24 | Medium | Браузерные проверки не входят в suite, но заявлены | `tests/browser_*.py`, `README.md:148` |
| 25 | Low | Предсказуемые временные файлы (симлинки) | `erasure_guard.py:20-25`, `offsite_backup.py:147-149` |
| 26 | Low | Нет обработки SIGTERM | `app.py:1093` |
| 27 | Low | 404/405 вне middleware | `webapp.py:127-166` |
| 28 | Low | Статика с `no-store` | `webapp.py:161-162` |
| 29 | Low | Старый период под новым заголовком, AbortError в статусе | `web/app.js:106-131,177` |
| 30 | Low | `unwatch()` без `require_access()` | `service.py:75-80` |
| 31 | Low | `pending_add` без TTL и отмены | `ui.py:115-129` |
| 32 | Low | Связанность и хрупкость части тестов | `test_rankings.py:7`, `test_share_cards.py:93`, `test_menu_delivery.py:207` |
| 33 | Low | Гигиена репозитория: `outputs/`, 22,5 МБ шрифтов, нет CI | `.gitignore`, `assets/fonts`, `.github` |

---

## High priority

### 1. Захардкоженный allowlist выдаёт доступ трём чужим Telegram ID

**Где:** `app.py:184`, `app.py:191-195`, `storage_admin.py:83`, `.env.example:20`

```python
(os.getenv("MTPROTO_ALLOWED_USER_IDS") or "6640457762,6851862358,803489862")
```

Если переменная не задана **или пуста**, используются три реальных ID. Далее `app.py:191-195` выдаёт им обычный доступ к боту через `access.grant()`, а `MTProtoAccess` — доступ к общей MTProto-сессии. В `.env.example:20` эти же ID стоят активной строкой, а `docs/SETUP.md` предлагает копировать пример в `.env`.

**Последствие:** новая установка молча открывает трём аккаунтам возможность:

- подключать свои Business-аккаунты;
- складывать переписку на сервер оператора;
- мониторить профили через его Telethon-сессию;
- получать уведомления.

`storage_admin.py:83` заносит те же ID при восстановлении базы.

**Исправление:**

- убрать fallback: пустое/отсутствующее значение = «никого»;
- в `.env.example` заменить ID на плейсхолдеры и закомментировать;
- при старте логировать итоговый allowlist;
- в `storage_admin.py` не подставлять значения по умолчанию, требовать явную конфигурацию;
- существующим установкам нужно проверить `initial_access_seeds` и сделать `/revoke` этим ID.

**Критерий готовности:** на чистой установке без `MTPROTO_ALLOWED_USER_IDS` в `routes` нет никого, кроме владельца и его аккаунтов; в `.env.example` нет реальных ID.

---

### 2. Переполнение outbox останавливает архивацию, а не доставку

**Где:** `app.py:397-402`, `app.py:686`, `app.py:705`, `app.py:720`, `reliable.py:164-179`

```python
def enqueue(recipient_id, payload):
    ...
    if (db.execute("SELECT COUNT(*) FROM outbox WHERE recipient_id=?", ...) >= 2000
            or db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] >= 20000):
        raise RuntimeError("outbox_capacity")
```

Считаются **все** строки, включая `failed=1`. Вызов происходит внутри `db.event_transaction()` в `dispatch_incoming()`, поэтому откатываются:

- само сообщение;
- статистика;
- `message_versions`;
- `inbox.done()`.

`reliable.work()` (`reliable.py:164-179`) повторяет событие бесконечно, backoff ограничен 60 секундами. Пока событие в голове FIFO своей lane, все последующие события этой lane тоже стоят.

**Сценарий:** получатель заблокировал бота → за ≤7 дней накопилось 2000 `failed=1` → любое новое редактирование/удаление (и всё, что за ним) больше не сохраняется. Тело сообщения теряется без уведомления, `/status` показывает аккаунт подключённым.

**Исправление:**

- не бросать исключение из `enqueue()` в транзакцию архивации;
- исключить `failed=1` из подсчёта ёмкости;
- ограничить срок жизни failed-строк и/или заменять их;
- при переполнении дропать именно уведомление со счётчиком, а не событие;
- архивацию полностью развязать с ёмкостью outbox.

**Критерий готовности:** тест, где outbox заполнен failed-строками, а `record_message` продолжает сохранять сообщения и помечать inbox done.

---

### 3. Нет dead-letter: одно «ядовитое» событие блокирует lane навсегда

**Где:** `reliable.py:88-104`, `reliable.py:106-107`, `reliable.py:148-180`, `app.py:709-723`

Проблемы:

1. `attempts` не ограничен, терминального статуса нет. Сбойное событие ретраится вечно и всегда первое в FIFO своей lane.
2. `normalize_update()` выполняется внутри общей транзакции батча (`reliable.py:88-104`). Одно исключение откатывает весь батч, offset не двигается, те же 100 апдейтов приходят снова.
3. При 10 000 pending `persist()` бросает `InboxFull`, `poll()` логирует и повторяет **тот же** батч — сбор останавливается для всех аккаунтов.
4. `validate_database_key()` проверяет только `messages` и `outbox` (`app.py:117-121`, `message_crypto.py:195-199`), но не `incoming_updates`. Строка, зашифрованная старым ключом, падает на каждом `payload()`.
5. `next()` (`reliable.py:106-107`) использует `NOT EXISTS ... p.lane = i.lane AND p.update_id < i.update_id`, но индекса по `lane` нет: подзапрос сканирует все pending-строки ниже кандидата. При 10k pending и вызове каждые 100 мс это O(n²) на event loop.

**Последствие:** один неожиданный shape апдейта или одна строка со старым ключом → lane не дренится → через 10k pending сбор встаёт целиком, в логах только `log.error`.

**Исправление:**

- терминальный статус + `last_error` + лимит попыток;
- dead-letter таблица и операторская команда просмотра/сброса;
- изолировать нормализацию каждого апдейта: сбойный — в карантин, остальные — в checkpoint;
- валидировать `incoming_updates` при старте;
- добавить индекс `(lane, done_at, update_id)` и `(done_at, retry_at)`;
- алерт по `health().oldest_seconds`.

---

### 4. Токен бота может попасть в логи через текст исключения

**Где:** `business_tools/service.py:192`, `business_tools/module.py:56,58,61`, `profile_monitor/ui.py:59,67,289`

```python
log.warning("... %s", command, msg.message_id, exc)   # service.py:192
log.exception("Ошибка business tools ...")            # module.py:58,61
```

`requests` включает в текст сетевых ошибок полный URL вида `https://api.telegram.org/bot<TOKEN>/...`. Любой таймаут, DNS- или TLS-сбой при вызове Telegram выводит живой токен в консоль хостинга, support-бандл, лог-агрегатор или CI-артефакт.

Показательно, что `offsite_backup.py:151-153` уже делает правильно — пишет только `type(exc).__name__`.

**Исправление:**

- не логировать `str(exc)` и traceback от HTTP-вызовов;
- логировать `type(exc).__name__` + correlation id;
- добавить logging-фильтр, вырезающий `bot\d+:[A-Za-z0-9_-]+` и `api.telegram.org/bot...`;
- если логи уже выгружались наружу — ротировать токен.

---

### 5. Каждый показ аватарки сбрасывает кэш статистики всем пользователям

**Где:** `business_tools/webapp.py:68`, `webapp.py:80`, `webapp.py:298-305`, `business_tools/avatars.py:90-92`

`AvatarCache` создаётся с тем же соединением `repository.db` (`webapp.py:68`), а ключ кэша статистики включает `repository.db.total_changes`:

```python
key = (owner, request.path_qs, request.get('cache_variant'),
       repository.db.total_changes, tuple(routes.items()))
```

На каждом попадании в кэш аватарок выполняется:

```python
self.db.execute('UPDATE business_avatar_cache SET last_used=? ...')
self.db.commit()
```

то есть `total_changes` растёт. Список из ~50 чатов = ~50 изменений ключа. 20-секундный кэш статистики не прогревается **ни у кого**. `avatars.request()` вызывается до проверки `If-None-Match`, поэтому UPDATE выполняется и при 304.

Дополнительно `repository.stat()` (`repository.py:316-319`) делает лишний `ORDER BY ... LIMIT 10` по словам на каждый запрос аватарки.

**Последствие:** на больших аккаунтах каждый переход заново запускает полную агрегацию; она может не уложиться в 8-секундный `progress_handler` (`webapp.py:95-96`) → `OperationalError: interrupted` → 500. Плюс WAL-коммит на каждый запрос аватарки.

**Исправление:**

- ввести отдельный `stats_version`, который инкрементируют только запись сообщений, импорт и удаление;
- `last_used` держать в памяти и сбрасывать пачкой при вытеснении;
- не обновлять `last_used` при 304;
- убрать запрос слов из `stat()` — обработчику нужен только `username`.

**Критерий готовности:** серия запросов `/api/avatars/*` не меняет ключ кэша `/api/overview`.

---

### 6. Смена получателя для аккаунта ломает сбор без предупреждения

**Где:** `product_state.py:39-50`, `business_tools/analytics.py:134-138`, `app.py:442`

```python
self.db.execute('INSERT OR IGNORE INTO account_state(account_id,owner_id,since) VALUES(?,?,?)',
                (account, owner, since))
```

Если строка уже есть, `owner_id` не обновляется. При переносе аккаунта между `SECOND_ACCOUNT_IDS` и `MY_ACCOUNT_IDS` (или исправлении `MY_CHAT_ID`) все известные чаты начинают падать в `check_chat_owner()`:

```python
if row and row[0]!=owner_id:
    raise LookupError('Это чужой личный чат')
```

Обработчик не классифицирует это как постоянную ошибку → событие уходит в вечный ретрай из п. 3, а сбор по аккаунту фактически останавливается. `product.states()` при этом продолжает считать аккаунт подключённым, потому что итерирует `routes` и не сверяет `account_state.owner_id`.

**Исправление:**

- при изменении маршрута обновлять `account_state.owner_id` и owner-поля в `business_chat_stats` и зависимых таблицах;
- при старте сверять `routes` с `account_state` и либо чинить, либо падать с внятной ошибкой;
- `states()` фильтровать по владельцу;
- добавить миграционную проверку и тест на перенос аккаунта.

---

## Medium priority

### 7. initData переиспользуема 24 часа

**Где:** `business_tools/webapp.py:47-48`

```python
age = now - int(fields['auth_date'])
if not -30 <= age <= 86400:
    raise ValueError('expired')
```

HMAC проверяется корректно, но `initData` — bearer-креденшл на сутки. Нет nonce, серверной сессии, привязки к устройству/IP/origin.

**Исправление:** окно 5–15 минут с допуском 30–60 с; обменивать проверенную `initData` на короткоживущую серверную сессию (случайный 128-битный ID, HttpOnly/Secure/SameSite cookie или bearer). Проверку `routes` оставить на каждый запрос, чтобы отзыв доступа работал.

---

### 8. Журнал удалений fail-open и без защиты от отката

**Где:** `app.py:641-642`, `storage_admin.py:37-38`, `erasure_guard.py:11-14,31-35`

```python
if not product.erasure_guard.path.exists():
    product.erasure_guard.record(0, 0)
```

Пропавший журнал молча создаётся пустым. У журнала нет версии/sequence/хеш-цепочки, поэтому старую аутентичную копию можно подставить без обнаружения.

**Последствие:** восстановление старой БД после удаления журнала возвращает удалённые сообщения и профильные данные; сбор возобновляется.

**Исправление:** fail-closed при наличии данных; явный флаг восстановления; монотонный sequence + хеш-цепочка; версия и digest журнала в манифесте бэкапа.

---

### 9. Удаление данных не атомарно и молча падает

**Где:** `product_state.py:83-120`, `public_ui.py:485-492`, `erasure_guard.py:31-35`

`guard.record()` и `collection(owner, False)` коммитятся **до** удаления. Само удаление идёт в `with self.db:`, но при расшифровке pending-строк (`inbox.payload(row)`, строки 117–120) одно исключение откатывает транзакцию. Колбэк `product.erase(owner, self.inbox)` в `public_ui.py:489` не обёрнут в `try/except`; telebot проглатывает исключение, пользователь не получает ответа.

На следующем старте `ErasureGuard.apply()` повторяет `erase()` при импорте модуля; если строка снова падает, процесс завершается — цикл перезапусков без доступа к данным.

Дополнительно `unlink` файлов (`product_state.py:124-127`) идёт после коммита: на Windows ошибка удаления (файл открыт в `FileResponse`) снова оставляет пользователя без ответа, хотя данные уже удалены.

**Исправление:**

- сделать erase одной транзакцией или писать журнал только после успеха (с идемпотентным timestamp);
- обернуть колбэк в `try/except` и сообщать результат;
- в `apply()` карантинить нечитаемые строки, а не падать при импорте;
- возвращать результат в `PublicUI`, не полагаясь на «тихий» путь.

---

### 10. Секреты и фото профилей с правами по умолчанию

**Где:** `app.py:113-116`, `profile_monitor/telegram_client.py:64,204-217`, `docs/SETUP.md:25`

`chmod 0600` есть только у SQLite. `.env` (BOT_TOKEN, TELEGRAM_API_HASH, Telethon-сессия = полный контроль аккаунта) и скачанные фото третьих лиц создаются с 0644/0755.

**Исправление:** `chmod 0600` на `.env`, ledger, файлы сессии; `0700` на `profile_data` и подкаталоги; `0600` на скачанные фото; проверка прав при старте на POSIX.

---

### 11. Retention: неиндексированные сканы и unlink до коммита

**Где:** `app.py:1011-1043`, `reliable.py:65,107`

- Удаление идёт по `business_stats_events.detected_at`, `business_stats_seen.observed_at`, `profile_changes.created_at`, `profile_photos.created_at`, `business_stats_ui.updated_at`, `business_self_deletions.created_at`, `data_confirmations.expires_at` — индексов по этим колонкам нет.
- Всё выполняется синхронно на event loop каждые 60 секунд.
- Файлы фото удаляются **внутри** транзакции (строки 1024–1030), до коммита; при ошибке позже `db.rollback()` вернёт строки, а файлы уже удалены.
- `next()` в inbox без индекса по lane (см. п. 3).

**Исправление:** добавить индексы; удалять файлы после успешного коммита; обрабатывать retention батчами с `await asyncio.sleep(0)` или в отдельном потоке с собственным соединением.

---

### 12. Барьер паузы/удаления сравнивает время записи, а не сообщения

**Где:** `app.py:661,674`, `product_state.py:61-64`, `public_ui.py:361`, `public_pages.py:50,63`, `README.md:115`

`normalize_update()` ставит `received_at = int(time.time()*1000)` в момент persist, а `allows()` сравнивает его с `cutoff`. Время самого сообщения (`msg.date`) не используется.

**Последствие:** если polling застрял (п. 2 или 3), Telegram ещё держит апдейты до паузы/удаления. Пользователь возобновляет сбор, cutoff = «сейчас», застрявший батч записывается со свежим `received_at` и проходит барьер. Обещания «сообщения за время паузы не загрузятся» и «удалённая история не вернётся» нарушаются.

**Исправление:** прокидывать `sent_at`/`edit_date` в payload и сравнивать их с cutoff; для удалений — время события; добавить тест «persist после resume → событие отброшено».

---

### 13. `refresh_saved_routes()` убивает чужие уведомления

**Где:** `app.py:254-272`

Скан всего outbox, для каждой строки `notification_target()` (до 3–4 SELECT), и при `None` — `UPDATE outbox SET failed=1`. `notification_target()` возвращает `None` и когда у пользователя временно выключен тип уведомлений или остановлен сбор. Такие строки навсегда исключаются воркером (`failed=0`), и `/retry_failed` их не вернёт, пока состояние не изменится.

Любой `/grant` или `/revoke` может молча убить очередь уведомлений другого пользователя.

**Исправление:** не помечать transient-состояния как failed; перетаргетить только затронутые account/recipient; батчить lookup одним JOIN; вынести в явную maintenance-задачу.

---

### 14. FloodWait в планировщике учитывается неверно

**Где:** `profile_monitor/scheduler.py:42-47`, `profile_monitor/repository.py:162-166`

```python
self.repo.set_error(row["owner_id"], row["user_id"], f"FloodWait {exc.seconds}s")
```

`set_error` сохраняет `type(error).__name__`, то есть в БД попадает строка `"str"`, а секунды теряются. Там же обновляется `last_checked_at=now`.

**Последствие:** во время длинного flood каждая итерация берёт следующую due-строку, сразу получает FloodWait, помечает её «проверенной» без проверки и откладывает на полный интервал. За 20 минут десятки профилей получают ложный статус.

**Исправление:** передавать тип/отдельное поле `retry_after`; не обновлять `last_checked_at` при rate-limit; спать `min(exc.seconds, cap)` или не потреблять строки; тест на FloodWait.

---

### 15. UI профилей недоступен из `MY_CHAT_ID`

**Где:** `profile_monitor/access.py:16-22`, `profile_monitor/ui.py:authorized_message`

```python
def actor(self, actor_id):
    return (actor_id in self.allowed_ids and actor_id in self.routes
            and self.owner(self.routes[actor_id]))
```

`routes = {account_id: recipient_id}` (`app.py:103-104`). Если `MY_CHAT_ID` не входит в `MY_ACCOUNT_IDS`, `actor(MY_CHAT_ID)` = False, хотя `owner(MY_CHAT_ID)` = True. `authorized_message()` дополнительно требует, чтобы `from_user.id` был ключом `owner_routes`.

**Последствие:** оператор не может открыть раздел профилей из чата, куда приходят уведомления, хотя `docs/MTPROTO_ACCESS.md:4` обещает доступ для `MY_ACCOUNT_IDS / MY_CHAT_ID`.

**Исправление:** резолвить владельца как `self.routes.get(actor_id, actor_id)`; явно self-map'ить `MY_CHAT_ID`; тест на реальной форме `{222: 111}`.

---

### 16. `/menu` в ProfileUI — мёртвый обработчик, порядок регистрации неявный

**Где:** `profile_monitor/ui.py:100`, `public_ui.py:410-413`, `public_ui.py:427-434`

**Проверено по установленному telebot:** `async_telebot.py:599-600` после первого совпавшего хендлера делает `break`, если тот не вернул `ContinueHandling`. Поэтому двойных ответов нет: `PublicUI` зарегистрирован первым (`app.py:461` против `:630`) и выигрывает `/menu`, а его же обработчик `pm:nav:main` (`public_ui.py:427-434`) переводит кнопку «В меню бота» в публичное меню. Пользователь видит один ответ, dead-end'а нет.

Остаётся реальный, но низкий риск: `/menu` в `ProfileUI` — мёртвый код, а поведение держится только на порядке регистрации. Если модули переставят, /menu и `pm:nav:main` молча начнут открывать профильный экран.

**Исправление:** удалить `/menu` из `ProfileUI` (или дать ему отдельную команду), оставить комментарий у регистрации о том, почему `PublicUI` должен идти первым, и добавить тест на порядок.

---

### 17. `get_dialogs(limit=None)` под глобальным локом

**Где:** `profile_monitor/telegram_client.py:175-202`

При неудачном `get_entity`:

```python
dialogs = await self.client.get_dialogs(limit=None)
...
contacts = await self.client(GetContactsRequest(hash=0))
```

Выполняется внутри `fetch()` под `avatar_lock`. Любой unknown numeric ID от authorized-пользователя выгружает весь граф диалогов и контактов в память, блокирует плановые проверки и может привести к FloodWait/бану аккаунта.

**Исправление:** ограниченный `iter_dialogs`, кэш `access_hash`, негативный кэш, rate limit на добавление по ID, вынести скан из-под лока.

---

### 18. OverflowError → 500 на больших числах в API

**Где:** `business_tools/webapp.py:155,173,233,293-294`

`int('9'*30)` валиден в Python, но SQLite бросает `OverflowError: Python int too large to convert to SQLite INTEGER`. Middleware ловит только `(ValueError, LookupError)`, поэтому ответ — 500 `server_error`.

Доступно из `/api/overview?account=…`, `/api/chats/{chat}`, `/api/avatars/{chat}?account=…`.

**Исправление:** проверять signed 64-bit диапазон и бросать `ValueError`, либо добавить `OverflowError` в типизированный `except`.

---

### 19. Топ ограничен 50 чатами без пагинации

**Где:** `business_tools/webapp.py:208-209`, `business_tools/web/app.js:179`

`rank_comparison` и позиции считаются по всем чатам, но отдаётся `matches[offset:offset+50]`. Экран рейтинга рендерит `state.overview.chats`; кнопка «Показать все» расширяет `state.visible` только до уже загруженного массива (то есть до 50). Пагинации у рейтинга нет.

**Последствие:** позиции ниже 50-й недостижимы, список молча неполный.

**Исправление:** для `ranking=1` отдавать полный набор либо добавить offset/limit и кнопку «Ещё»; `pagination.total/has_more` держать согласованными с рендером.

---

### 20. Рейтинг и слова считаются повторно и дорого

**Где:** `business_tools/rankings.py:34`, `web_metrics.py:27-43`, `analytics.py:318-331,362-370`, `combined_chats.py:80-83`

- `enrich_rankings` вызывает `web_chats()` для прошлого окна: полный скан чатов и дневных строк выполняется дважды на каждый cache miss.
- Страница слов: `page` до 10 000 (`webapp.py:237`), `OFFSET` до 500k, при каждом клике заново выполняется группировка и отдельный `COUNT(DISTINCT word)`.
- `enrich_detail` делает ещё один запрос слов даже при уже посчитанном detailed basis.

**Исправление:** агрегировать объединённое окно `[previous_start, end)` один раз и разделять счётчики в Python; считать `word_total` раз на окно кэша; перейти на keyset-пагинацию `(count DESC, word)`.

---

### 21. Импорт блокирует event loop

**Где:** `business_tools/export_web.py:113-129`, `business_tools/export_import.py:58-95`

`asyncio.to_thread` применяется только к декодированию. Сами `import_batch` по 20 сообщений идут в корутине: на каждое сообщение — lookup `imported`, lookup `business_stats_seen`, `check_chat_owner`, INSERT, `record_message`, merge дневных метрик, `SAVEPOINT/RELEASE`. Для 100k сообщений это ~5000 блокирующих батчей.

**Последствие:** во время импорта aiohttp и обработка апдейтов стоят в очередях; `poll_age` растёт к порогу `/healthz`.

**Исправление:** выполнять батч в отдельном writer-потоке (`BEGIN IMMEDIATE`), адаптивный размер батча, чаще уступать loop.

---

### 22. Планировщик без бюджета и дубли проверок

**Где:** `profile_monitor/scheduler.py:31-57`, `service.py:82-105`

- `run_cycle()` берёт все due-строки и проверяет последовательно со sleep 0.4–1.2 с; нет лимита строк/времени и round-robin по владельцам. При 100 профилях цикл идёт минутами, FloodWait обрывает остаток.
- Нет лока на `(owner_id, user_id)`: ручная проверка и планировщик читают одинаковый `old` snapshot, оба сохраняют diff под разными `batch_id` и оба уведомляют.
- `download_photo()` обходит `_request_budget()`.

**Исправление:** бюджет на цикл, чередование владельцев, per-row lock или CAS по `last_checked_at`, бюджет на скачивание фото.

---

### 23. Текущее фото профиля удаляется через 90 дней

**Где:** `app.py:1024-1030` vs `public_pages.py:60`

Retention удаляет все `profile_photos` с `created_at < now-90d`, включая актуальный снимок (`profile_watchers.photo_id`). Страница приватности обещает: «Текущие снимки профилей хранятся до удаления данных».

**Исправление:** исключать фото, на которое ссылается `profile_watchers`, или удалять только замещённые снимки.

---

### 24. Браузерные проверки не входят в suite, но заявлены как проверка

**Где:** `tests/browser_*.py`, `README.md:148`, `docs/RELEASE_OPERATIONS.md:81`

- `unittest discover` видит только `test*.py`, поэтому `browser_checks.py`, `browser_fullscreen_checks.py` и остальные не запускаются.
- Chrome-путь захардкожен: `C:\Program Files\Google\Chrome\Application\chrome.exe` (`browser_checks.py:15`, `browser_fullscreen_checks.py:13`).
- `playwright` отсутствует в `requirements.txt`.
- Нужен вручную поднятый сервер на 8765/8768 и `PYTHONPATH` (иначе `ModuleNotFoundError: No module named 'reliable'`).
- `browser_fullscreen_checks.py:47` использует `#more-tab`, которого нет в текущих ассетах.

**Исправление:** вынести в `e2e/` с отдельной документированной командой и CI-джобой; параметризовать браузер; починить или удалить устаревшие селекторы; не описывать их как пройденные тесты.

---

## Low priority и гигиена

### 25. Предсказуемые временные файлы (симлинки)

**Где:** `erasure_guard.py:20-25`, `offsite_backup.py:147-149`

`O_TRUNC` следует по симлинку, нет `O_EXCL`/`O_NOFOLLOW`. Локальный сосед по хосту может подготовить `erasure-guard.tmp` как ссылку на чужой файл.

**Исправление:** `tempfile.mkstemp(dir=...)` + запись через fd + `fsync` + `os.replace`.

### 26. Нет обработки SIGTERM

**Где:** `app.py:1093`

`asyncio.run(main())` ловит только `KeyboardInterrupt`. Под systemd/Pterodactyl SIGTERM убивает процесс, `finally` не выполняется: незаписанные отправки теряются, отправленные дублируются после рестарта, WAL/сессия не закрываются.

**Исправление:** `loop.add_signal_handler(SIGTERM, ...)` с отменой main task.

### 27. 404/405 вне middleware

**Где:** `business_tools/webapp.py:127-166`

aiohttp не оборачивает `SystemRoute`, поэтому `GET /api/unknown` и `POST /api/overview` возвращают plain-text без `{error, code}`, CSP, `nosniff` и `no-store`. SPA показывает «Получен некорректный ответ статистики».

**Исправление:** catch-all `/api/{tail:.*}`, бросающий обычный `HTTPNotFound`, либо отдельный error-middleware.

### 28. Статика с `no-store`

**Где:** `business_tools/webapp.py:161-162`, `web/index.html`

Всё, кроме аватарок, получает `no-store`, включая CSS, шрифты, `icons.svg` и версионированные скрипты. `style.css` без `?v=`, поэтому версионирование JS ничего не даёт.

**Исправление:** `max-age=31536000, immutable` на версионированные файлы или `no-cache` + ETag; `no-store` только для `/api/*`.

### 29. Старый период под новым заголовком

**Где:** `web/app.js:106-131,177`

`updateChrome()` выполняется в начале `load()`, но `state.detail` не очищается. Если overview обновился, а `/api/chats/...` упал, рендер не вызывается и на экране остаются цифры прошлого периода под новой подписью.

В обработчике «Ещё чаты» (`app.js:177`) показывается `e.message` для `AbortError` («signal is aborted without reason»), нет `seq`-guard.

**Исправление:** хранить период последнего успешного рендера и либо показывать баннер «данные за прошлый период», либо очищать контент; игнорировать `AbortError` и проверять sequence.

### 30. `unwatch()` без `require_access()`

**Где:** `profile_monitor/service.py:75-80`

`watch()`, `check()`, `check_row()` проверяют доступ, `unwatch()` — нет. Сейчас закрыто UI, но противоречит `docs/MTPROTO_ACCESS.md:18` и опасно для будущих вызовов.

### 31. `pending_add` без TTL и отмены

**Где:** `profile_monitor/ui.py:115-129`

После «Добавить профиль» любое следующее текстовое сообщение съедается как цель. Нет TTL, отмены и валидации формата.

### 32. Связанность и хрупкость тестов

- `tests/test_rankings.py:7` (`import test_webapp`) и `tests/test_avatars.py:14` не запускаются по отдельности; suite работает только через `discover -s tests`.
- `RankingTests` наследует `ApiTests` и его `asyncSetUp/asyncTearDown/get`.
- `tests/test_share_cards.py:93` спит 1.01 с из-за rate limiter.
- `tests/test_release_api.py:60-63` полагается на 41 одновременный запрос.
- `tests/test_menu_delivery.py:207-208` проверяет текст `EXPLAIN QUERY PLAN` с именем индекса.
- `test_release_product.py:29-38` называется «recovers», но проверяет только состояние ошибки.
- Нет тестов на erasure профилей (файлы + строки), FloodWait в `run_cycle()`, `unwatch()` без доступа.

**Исправление:** общий `tests/support.py`, запуск каждого модуля отдельно в CI, fake clock для rate limiter, проверка `PRAGMA index_list` вместо плана, добавить перечисленные негативные тесты.

### 33. Гигиена репозитория

- `outputs/` (5,2 МБ скриншотов и `browser-results.json`) не в `.gitignore` и лежит untracked.
- `assets/fonts` — 22,5 МБ; лицензии OFL приложены (хорошо), но стоит проверить, что все файлы реально нужны в репозитории.
- Нет `.github/workflows`, нет ruff/mypy/pytest-cov.
- В рабочем дереве 16 изменённых и 25 новых файлов одним куском — крупный неразделённый diff.
- `.env`, `*.aes`, `*.session`, `*.sqlite3`, `profile_data/`, `*.zip` корректно игнорируются; в истории git этих файлов нет (проверено `git log --all`). Это сильная сторона.

---

## Что сделано сильно (не переделывать)

- **Криптография (`message_crypto.py`):** AES-256-GCM, случайные 12-байтные nonce, раздельные ключи по назначению (`compare_key`, `backup_key`), AAD с именем поля, key id и тегом, `hmac.compare_digest`, отсутствие секретов в текстах ошибок.
- **Бэкапы (`encrypted_backup.py`, `offsite_backup.py`):** чанкованный GCM с AAD по заголовку, SHA-256 после шифрования, `O_EXCL` + `0600`, удаление частичных файлов, проверка имён частей на traversal, `xb` при сборке, логирование только классов исключений.
- **Durable ingest (`reliable.py`):** событие коммитится до сдвига offset, payload только шифротекстом, `done()` сразу стирает тело, версии сообщений делают повторы идемпотентными, delete-then-late-metadata обрабатывается корректно.
- **Атомарность записи события:** `AtomicConnection.event_transaction()` + `app.py:719-723`; комментарий «no await inside this transaction» соответствует коду.
- **Изоляция владельцев:** `actor → owner → account` на каждом API-запросе; повторная проверка после запроса в треде (`webapp.py:116-122`); owner-фильтры во всех запросах репозитория; SQL параметризован, включая динамические `IN (...)` и `UNION ALL`.
- **Чтение статистики:** отдельное `mode=ro` соединение на запрос, `PRAGMA query_only`, `BEGIN`, дедлайн 8 с через progress handler, пул из 2 воркеров и семафор, корректное освобождение слота при отмене.
- **Карточки (`web_cards.py`, `share_cards.py`):** непредсказуемые одноразовые токены, привязка к actor/owner, TTL, лимит 16, получатель всегда сам автор, скрытие имён/аватарок, лимиты на размер и `DecompressionBomb` при декодировании.
- **Профили:** owner-scoped репозиторий, тройная проверка доступа вокруг сетевого вызова, сохранение `access_hash`, защита от recycling username, персистентный FloodWait между рестартами, `flood_sleep_threshold=0`.
- **Доставка:** строгий FIFO на получателя, учёт 429 `retry_after`, персистентный cooldown, честный отказ от гарантий exactly-once в README и на странице приватности.
- **Frontend:** нет `innerHTML`/`eval`, CSP, `textContent`/`setAttribute`, abort/deadline-дисциплина, sequence-guard, debounce в карточках, безопасные состояния 320px.
- **Документация:** README, USER_GUIDE, PRIVACY, SETUP, RELEASE_OPERATIONS, MTPROTO_ACCESS согласованы между собой (кроме перечисленных расхождений).
- **Тесты:** 242 быстрых детерминированных теста без сети, реальных секретов и «тихих» skip.

---

## План действий

### P0 — до любого релиза

1. Убрать захардкоженный allowlist (п. 1).
2. Не бросать `outbox_capacity` в транзакцию архивации (п. 2).
3. Dead-letter и лимит попыток в inbox, изоляция нормализации (п. 3).
4. Убрать токен из логов (п. 4).
5. Починить ключ кэша статистики / `last_used` (п. 5).
6. Исправить `ensure()` при смене владельца (п. 6).

### P1 — ближайший спринт

7. Сократить окно initData, ввести серверную сессию (п. 7).
8. Сделать erasure атомарным, журнал fail-closed (п. 8–9).
9. Права 0600/0700 на `.env`, сессию, фото (п. 10).
10. Индексы + вынести retention с event loop, удалять файлы после коммита (п. 11).
11. Барьер по времени сообщения (п. 12), `refresh_saved_routes` (п. 13), FloodWait (п. 14).

### P2 — техдолг

12. `actor()`/`MY_CHAT_ID`, мёртвый `/menu` и явный порядок регистрации (п. 15–16).
13. Ограничить `get_dialogs`, валидация int, пагинация топа, дешёвые запросы (п. 17–20).
14. Импорт в отдельный writer-поток, бюджет цикла планировщика (п. 21–22).
15. Вынести браузерные проверки в `e2e/` с Playwright и отдельной командой; добавить `outputs/` в `.gitignore`; закоммитить фичу частями; включить CI (ruff + unittest + coverage) (п. 24, 32–33).

---

## Приложение: команды для проверки

```powershell
cd F:\projects\bots\business-message-watcher

# тесты
.\.venv\Scripts\python.exe -m unittest discover -s tests

# отдельные модули (после исправления импортов должны работать)
.\.venv\Scripts\python.exe -m unittest tests.test_rankings
.\.venv\Scripts\python.exe -m unittest tests.test_avatars

# поиск проблемных мест
Select-String -Path app.py -Pattern 'MTPROTO_ALLOWED_USER_IDS|outbox_capacity|INSERT OR IGNORE INTO account_state'
Select-String -Path reliable.py -Pattern 'def next|attempts|InboxFull|CREATE INDEX'
Select-String -Path business_tools\webapp.py -Pattern 'auth_date|total_changes|except \(ValueError'

# состояние git
git status --porcelain
git diff --stat
```

**Ожидаемые результаты после исправлений:**

- тесты остаются зелёными (242+);
- новые тесты: смена владельца аккаунта, переполнение outbox, poison event, erasure профилей с файлами, FloodWait в `run_cycle()`, `unwatch()` без доступа;
- на чистой установке без `MTPROTO_ALLOWED_USER_IDS` никто не получает доступ автоматически;
- запросы аватарок не инвалидируют кэш `/api/overview`;
- в логах при сетевой ошибке Telegram нет строки с токеном.
