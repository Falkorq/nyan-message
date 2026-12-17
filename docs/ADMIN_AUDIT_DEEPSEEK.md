# Аудит админского интерфейса Nyan message

**Статус:** исследование и предложение. Патч **не применён** к рабочему дереву.
**Дата:** 08.11.2026.
**Объект:** `F:\projects\bots\business-message-watcher`.
**Артефакты:** `outputs/deepseek-admin-proposal/` (новые модули, тесты, миграция,
`changes.patch`, UX-тексты, самопроверка).

> **Обновление 09.11.2026:** замечания ревью и исправления описаны в
> `docs/ADMIN_PROPOSAL_FIXES_20261109.md` и
> `docs/ADMIN_PROPOSAL_FIXES2_20261109.md`. Актуальный прогон — 46 тестов.
> Патч по-прежнему не применён к рабочему дереву.

В отчёте разделены **факты** (подтверждены файлом/функцией) и **предложения**
(что нужно сделать). Рабочее дерево содержит незакоммиченные изменения; аудит и
патч рассчитаны на текущее состояние файлов. `git apply --check` для
`changes.patch` проходит.

---

## 1. Метод и ограничения

Прочитаны исходники и тесты, связанные с доступами, подписками, платежами,
уведомлениями, ростом и публичным UI. Поиск по исходникам использовался для
проверки каждого вывода. Не читались `.env`, базы, сессии, пользовательские
данные и backup-файлы; не выполнялись запросы к Telegram, платёжным провайдерам и
хостингу; бот не запускался; зависимости не устанавливались.

Тесты предложения используют только `sqlite3(':memory:')` и `AsyncMock`
Telegram. Они не импортируют `app.py`, не читают реальную БД и не ходят в сеть.
Поскольку патч не применялся к рабочему дереву, проверка выполнялась с копиями
изменённых модулей через `ADMIN_PATCH_PATH`; после применения патча эта
переменная не нужна. Результат после исправлений 09.11: **46 тестов, OK**
(см. раздел 12 и `docs/ADMIN_PROPOSAL_FIXES_20261109.md`).

---

## 2. Карта архитектуры

### 2.1. Запуск и ключевые объекты

`app.py` — точка сборки. Он читает конфигурацию, открывает SQLite, создаёт
`AccessManager`, `DurableInbox`, `ProductState`, `Memberships`, `Billing`,
`StarsPayments`, `SubscriptionLifecycle`, `Growth`, `Referrals`, публичный UI,
биллинг-UI, тестовые подписки, `GrowthAdmin`, профильный и business-модули.

| Компонент | Файл | Ответственность |
|---|---|---|
| `AccessManager` | `access_control.py` | allowlist `invited_accounts`, `public_accounts`, `blocked_accounts`; маршруты `account_id -> owner_chat_id` |
| `ProductState` | `product_state.py` | сбор сообщений, пауза, удаление данных, состояния аккаунтов |
| `Memberships` | `memberships.py` | тариф, срок Pro, покупки, бонусы, реферальные дни, тестовые overrides |
| `Billing` | `billing.py` | заказы, счета, webhooks, reconciliation |
| `StarsPayments` | `stars_payments.py` | Telegram Stars, рекуррентные списания |
| `SubscriptionLifecycle` | `subscription_lifecycle.py` | пробник канала, уведомления об окончании, retry |
| `Growth` / `GrowthReport` | `growth.py`, `growth_reports.py` | телеметрия, пользователи, платежи, отчёты |
| `GrowthAdmin` | `growth_admin.py` | `/admin`, `/ads`, `/users`, Mini App-панель владельца |
| `PublicUI` | `public_ui.py` | публичные экраны, меню, баннеры, команды |
| `BillingUI` | `billing_ui.py` | экран подписки, способы оплаты, счёт, polling |
| `TestSubscriptionUI` | `test_subscription_ui.py` | `/testsub` только для фиксированного тестового аккаунта |
| `MTProtoAccess` | `profile_monitor/access.py` | отдельный доступ к профильному мониторингу |

### 2.2. Порядок регистрации обработчиков

Порядок важен: pyTelegramBotAPI выполняет **первый подходящий** handler и
останавливается, если тот не вернул `ContinueHandling`
(`.venv/Lib/site-packages/telebot/async_telebot.py:598-600`). Поэтому
`PublicUI`, зарегистрированный раньше `business_tools`, перехватывает
`/chatstats`.

Фактическая регистрация в `app.py`:

1. `ReferralUI.register()` — `ref:`, `refadmin:` (строки 579-581).
2. `PublicUI.register()` — команды `start/menu/id/connect/check/status/chatstats/help/privacy/data/notifications`;
   callbacks `ny:` и `pm:nav:*` (строки 584, 577-683).
3. `BillingUI.register()` — `/subscription`, `/paysupport`; callbacks `bill:`
   (строки 585, 277-379).
4. `StarsPayments.register()` — pre-checkout и successful payment (строки 586,
   207-214).
5. `TestSubscriptionUI.register()` — `/testsub`, `testsub:` (строки 587, 69-112).
6. `GrowthAdmin.register()` — `/admin`, `/ads`, `/users`, `ga:` (строки 590,
   88-103).
7. `app.py::on_access` — `/grant`, `/revoke`, `/access` (строки 593-639).
8. `app.py::on_control` — `/status`, `/retry_failed`, `/only_others`, `/style`,
   `/setemoji` (строки 642-741).
9. `business_tools` и `profile_monitor` регистрируются в конструкторах модулей
   (`business_tools/module.py:35`, `profile_monitor`).

Практическое следствие: `/status` и `/chatstats` обрабатывает `PublicUI`, а
одноимённые ветки `on_control`/`business_tools` могут быть недостижимы. Это не
ошибка само по себе, но объясняет, почему fallback текстовой статистики
`business_tools.ui.handle_command()` не спасает Pro-пользователя без
`WEBAPP_URL` (см. UX-аудит).

### 2.3. Авторизация и доступы

- `admin_ids = set(my_account_ids)` (`app.py:121`). Это ID бизнес-аккаунтов,
  которые считаются владельцами.
- `Growth.operators` — тот же набор; `Growth.authorized(actor)` проверяет
  членство (`growth.py:77-82`). `GrowthAdmin` использует именно его.
- `AccessManager`:
  - `join()` — публичная регистрация после `/start`, добавляет
    `public_accounts` и маршрут (`access_control.py:30-42`).
  - `grant()` — `invited_accounts`, снимает `blocked_accounts`, добавляет
    маршрут (`access_control.py:49-65`).
  - `revoke()` — удаляет `invited_accounts` и `public_accounts`, добавляет
    `blocked_accounts`, убирает маршрут (`access_control.py:67-79`).
- `MTProtoAccess` — **отдельный** allowlist для наблюдения за профилями
  (`profile_monitor/access.py:1-22`). `/grant` его не открывает; это прямо
  проверяется `tests/test_mtproto_access.py:35-44`.
- `blocked_accounts` не даёт повторно войти через `/start`; `/grant` снимает
  блокировку.

### 2.4. `/grant` и `/revoke`: что именно они делают

`app.py::on_access` (строки 593-639):

| Команда | Фактическое поведение |
|---|---|
| `/access` | Показывает только `invited_accounts` (не `public_accounts`) |
| `/grant ID [имя]` | `access.grant` + `memberships.complimentary(ID, True)` + `refresh_saved_routes` + `product.ensure` + приветствие |
| `/revoke ID` | `access.revoke` + `memberships.complimentary(ID, False)` + остановка сбора + `refresh_saved_routes` |

Ключевые факты:

1. `/grant` выдаёт **пожизненный** Pro через флаг `memberships.complimentary`
   (`app.py:613`, `memberships.py:54-59`). Это не оплаченный срок.
2. `/revoke` снимает **доступ** и флаг `complimentary`, но **не трогает**
   `memberships.pro_until`, `membership_bonuses`, `membership_referral_bonuses`
   и `star_subscriptions` (`app.py:629-637`).
3. Поэтому у отозванного пользователя с оплаченным сроком
   `Memberships.status()` всё ещё может вернуть `plan='pro'`, хотя маршрута и
   доступа к боту нет.
4. `/revoke` не отменяет автосписание Telegram Stars. Отмена автосписания —
   отдельное действие пользователя (`stars_payments.cancel`).
5. `/grant` не пишет аудит администратора. `membership_test_events` пишет только
   `TestSubscriptionUI` (`test_subscription_ui.py:42-43`).
6. `/grant` и `/revoke` не трогают `membership_manual_terms`. Если админ ранее
   поставил ручную дату/отзыв, повторный `/grant` вернёт доступ и пожизненный
   флаг, но ручная правка останется. Это осознанное разделение: снять её можно
   кнопкой «Вернуть расчётный срок» в карточке. Если бизнес хочет, чтобы
   `/grant` сбрасывал ручную правку, это нужно явно добавить в `on_access`.

**Вывод:** `/grant` и `/revoke` — это управление доступом к закрытым функциям
(и пожизненным приглашением), а не управление оплаченным Pro. Их нельзя
использовать как «выдать/отозвать Pro на срок».

### 2.5. Где хранится срок Pro

| Источник | Таблица/поле | Кто пишет | Как влияет |
|---|---|---|---|
| Оплаченный срок | `memberships.pro_until` | `Memberships.credit` | Основной оплаченный срок |
| Пожизненное приглашение | `memberships.complimentary` | `complimentary`, `/grant`, `/revoke` | `plan='pro'` без даты |
| Пробник канала 7 дней | `membership_bonuses.pro_until` | `grant_channel_bonus` | Добавляется после max(now, paid, referral, manual) |
| Реферальные дни | `membership_referral_bonuses.pro_until` | `Referrals._grant_days` | До 30 дней за 30-дневное окно |
| Тестовый override | `membership_test_overrides.mode/pro_until` | `TestSubscriptionUI.change` | Полностью подменяет обычный расчёт |
| Telegram Stars | `star_subscriptions.paid_until` + `entitlement_offset` | `StarsPayments.credit_recurring` | Формирует `entitlement_until` для `Memberships.credit` |
| Ручная правка (предложение) | `membership_manual_terms.mode/pro_until` | новый `AdminStore` | floor/exact поверх расчёта |

`Memberships.status()` (строки 61-75) сейчас:

```text
test override? -> plan по override, остальное скрыто
иначе:
  paid = memberships.pro_until
  bonus = membership_bonuses.pro_until
  referral = membership_referral_bonuses.pro_until
  until = max(paid, bonus, referral)
  plan = 'pro' if complimentary or until > now else 'free'
```

`Memberships.credit()` (строки 91-132):

```text
start = max(now, bonus, referral)
memberships.pro_until = max(existing paid, start) + period
```

То есть оплата добавляет период к более позднему из оплаченного/бонусного/
реферального срока, но **не** учитывает `complimentary` (он и так бессрочный).

### 2.6. Оплаты, автопродление и Stars

- `Billing.create` создаёт заказ, сериализует создание через `asyncio.Lock`,
  ограничивает 5 заказов в час и переиспользует активный счёт
  (`billing.py:121-188`).
- `Billing.accept`/`Memberships.credit` идемпотентны по `credited_at`
  (`billing.py:56-72`, `memberships.py:108-112`). Повторный webhook не продлевает
  срок второй раз.
- `StarsPayments.credit_recurring` (`stars_payments.py:120-158`) рассчитывает
  `remaining_until` из `memberships`/bonus/referral, затем:
  - `paid_until = max(expiry, star_subscriptions.paid_until)`;
  - `offset` растёт, если остаток больше baseline;
  - `entitlement_until = paid_until + offset`;
  - `Memberships.credit(... entitlement_until=...)` пишет срок.
- `StarsPayments.cancel` отменяет автосписание только для payer/actor
  (`stars_payments.py:192-205`). Админ не может отменить чужое автосписание
  существующим API.

**Важное различие:** ручной отзыв локального Pro — это не отмена
`star_subscriptions` и не возврат платежа. Если автосписание активно, следующее
списание снова выдаст Pro. Это должно быть явно написано администратору.

### 2.7. Уведомления и очереди

- `SubscriptionLifecycle` создаёт `subscription_notices` и
  `subscription_notice_meta` (`subscription_lifecycle.py:44-56`).
- `send_once` резервирует запись **до** сетевого вызова; при `TimeoutError`
  повтор не делается, при 429 сохраняется `retry_at`
  (`subscription_lifecycle.py:91-114`).
- `tick` ищет истекающие сроки в `memberships`, `membership_bonuses`,
  `membership_referral_bonuses` (`subscription_lifecycle.py:127-131`). Таблица
  ручных сроков в этот UNION не входила — это точка интеграции.
- `notification_target` (`app.py:302-320`) фильтрует события по правам,
  `product.allows`, `only_others`, профильному доступу. Outbox предназначен для
  событий переписки, а не для маркетинговых рассылок.
- `outbox_worker` (`app.py:1191-1215`) держит FIFO на получателя, 8 параллельных
  получателей, 20/с глобально через `DeliveryBudget` (`reliable.py:246-269`).
- `maintain_storage` (`app.py:1229-1271`) удаляет outbox старше 7 дней и другие
  данные; новые admin-таблицы нужно чистить отдельно.

### 2.8. Кеши

- Mini App: `business_tools/webapp.py:86-147`. Ключ кэша включает
  `memberships.status(owner)['plan']`, но **не** `pro_until`; TTL 20 секунд
  (`webapp.py:96`). Если админ меняет срок, не меняя план, Mini App может
  показывать старую карточку до 20 секунд.
- `cache_revision` инвалидирует статистику по триггерам на business-таблицах,
  но не на membership (`business_tools/cache_revision.py:4-20`).
- Баннеры кешируются по file_id в `BannerCache` (`ui_banners.py:16-59`), к
  подпискам отношения не имеют.

### 2.9. Уже существующие админские поверхности

| Поверхность | Файл/функция | Что умеет | Ограничение |
|---|---|---|---|
| `/admin`, `/ads`, `/users` | `GrowthAdmin.register` | панель владельца, 7/30 дней, заявки на вывод | нет управления Pro и рассылок |
| `/grant`, `/revoke`, `/access` | `app.py::on_access` | доступ и пожизненный Pro | не срок, не аудит, не отмена Stars |
| `/testsub` | `TestSubscriptionUI` | Pro/Free только фиксированному тестовому аккаунту | не произвольный пользователь |
| Web-панель | `/api/admin/*` | пользователи, платежи, кампании, экспорт | только чтение/финансы, не Telegram-сценарии |
| `/retry_failed` | `app.py::on_control` | повтор failed outbox **своему** получателю | не админский выбор пользователя |
| `/status` | `PublicUI.page` | состояние аккаунта и очереди | только свои данные |

---

## 3. Механика срока Pro и поведение ручных операций

### 3.1. Требуемое поведение (предложение)

Введена таблица `membership_manual_terms` с двумя режимами:

- `floor` — «не меньше указанной даты». Полезно для «выдать/добавить дни»:
  не скрывает оплаченный срок, а поднимает нижнюю границу.
- `exact` — «ровно эта дата». Полезно для «убавить/назначить точную дату/
  отозвать»: может временно скрыть оплаченные дни, бонусы и пожизненное
  приглашение, не удаляя их.

`Memberships.status()` в предложении:

```text
base = max(paid, bonus, referral)
manual = membership_manual_terms[owner]
if manual.mode == 'exact':
    effective = manual.pro_until
    plan = 'pro' if effective > now else 'free'
else:
    effective = max(base, manual.pro_until if manual else 0)
    plan = 'pro' if complimentary or effective > now else 'free'
```

Совместимость поля `complimentary`: в предложении оно означает **активное**
пожизненное приглашение, а новое `gift` — сохранённый флаг. При `exact`-правке
`complimentary=False` (публичный UI показывает Free), но `gift=True` (админка
видит, что приглашение не удалено, и может вернуть его через restore). Это
убирает рассинхрон `BillingUI`/`PublicUI`, которые проверяют `complimentary`
раньше `plan`.

`Memberships.credit()` в предложении:

- `floor`: `start = max(now, bonus, referral, manual.pro_until)`, затем обычное
  `MAX(memberships.pro_until, start) + period` — оплата сохраняет ручной запас.
- `exact`: оплата **снимает** exact-запись и начинает новый оплаченный срок от
  `max(now, exact.pro_until)`. Скрытые ранее оплаченные дни не воскресают.
- `entitlement_until` (Stars): exact снимается, пишется переданный
  `entitlement_until`; floor сохраняется через `MAX`.
- `grant_channel_bonus` начинает пробник после `manual.pro_until`, чтобы не
  потерять ручные дни.
- `StarsPayments.credit_recurring` учитывает `floor` в `remaining_until`, чтобы
  очередное списание Stars не «съело» ручной запас; `exact` заменяется оплатой.

### 3.2. Матрица операций

| Операция | Запись | Эффект | Оплата/автопродление | Уведомления |
|---|---|---|---|---|
| Выдать Pro +N | `floor = max(now, effective)+N` | Effective не меньше floor | Оплата позже добавляется поверх floor | Может изменить дату expiry |
| Прибавить N | то же | То же | То же | То же |
| Убавить N | `exact = max(0, effective−N)`; если ≤ now → 0 | Может скрыть оплаченные дни | Следующая оплата снимет exact и начнёт от даты | Expiry-уведомление по новой effective |
| Точная дата | `exact = target`; target ≤ now → 0 | Ровно target | Следующая оплата снимет exact | Цель в прошлом — без «Pro закончился» |
| Отозвать Pro | `exact = 0` | Plan Free, источники сохранены | **Не отменяет** Stars; следующее списание вернёт Pro | Нет expiry-уведомления для 0 |
| Вернуть расчётный срок | удалить manual | Возврат к base/gift | Без изменений | Дата снова расчётная |
| `/revoke` | `complimentary=0`, доступ удалён | Доступ и пожизненный Pro отозваны | Оплаченный срок/Stars не тронуты | — |

Уточнение после ревью 09.11: если уже стоит `exact`, добавление дней
**продолжает exact**, а не переключает на `floor`; после отзыва (`0`) добавление
начинает от текущего момента. Это защищает ручное сокращение от возврата
скрытого оплаченного срока. Подробности и тесты — в
`docs/ADMIN_PROPOSAL_FIXES_20261109.md`.

### 3.3. Границы и допущения

- Время — московское, фиксированный UTC+3 (в проекте уже так:
  `billing_ui.py:174`, `subscription_lifecycle.py:142`).
- Дата без времени — конец дня 23:59:59 МСК.
- Дата старше `now−1 день` отклоняется; дата в прошлом в пределах суток
  трактуется как отзыв (0).
- Верхняя граница — 10 лет.
- Exact-режим авторитетен локально, но **не** является отменой платежа,
  возврата или подписки Stars. Это главное различие, которое нельзя терять в
  UI.

---

## 4. Матрица требований: уже есть / нужно расширить / отсутствует

| № | Требование | Что уже есть | Вердикт | Точки интеграции | Риски |
|---|---|---|---|---|---|
| 1 | Показать текущее состояние Pro до изменения | `Memberships.status`, `GrowthReport.user`, `BillingUI.status_line` | **Есть чтение, нет админского экрана** | `AdminConsole.screen_user`, `source_lines` | Разные источники могут показывать разные даты, если не свести к `status()` |
| 2 | Выдать Pro в личном чате | `/testsub` только тестовому; `/grant` — пожизненный | **Нужно расширить** | `membership_manual_terms`, `AdminStore.set_manual_term` | Смешение с оплатой/бонусами/Stars |
| 3 | Отозвать Pro | `/revoke` отзывает доступ и gift, но не срок | **Нужно новое** | `manual exact=0`, confirmation | Не отменить автосписание; не удалить оплаченные данные |
| 4 | Прибавить/убавить срок | Нет | **Нужно новое** | `floor`/`exact`, date parser | Отрицательные дни, границы, exact cap |
| 5 | Точная дата окончания | Нет | **Нужно новое** | `exact`, `membership_manual_terms` | Часовой пояс, прошлое, DST (MSK — нет) |
| 6 | Аудит админских действий | Только `membership_test_events`, `growth_finance_audit`, `growth_expense_audit` | **Нужно новое** | `admin_audit` | PII/retention, старые backup |
| 7 | История действий в боте | Нет | **Нужно новое** | `admin_audit`, пагинация | Утечка ID/сумм |
| 8 | Поиск пользователя | Есть web `GrowthReport.users`, бот — только `/access` | **Нужно расширить** | `GrowthReport`/`growth_users`, `AdminConsole._search_owners` | Поиск по устаревшему username |
| 9 | Карточка пользователя | Web `/api/admin/users/{id}` | **Нужно расширить** | `Memberships.status`, `purchase_orders`, `outbox` | Дублирование логики отчётов |
| 10 | Просмотр платежа | Web `/api/admin/payments`, `GrowthReport.payments` | **Нужно расширить на бота** | `purchase_orders`, `GrowthReport.user` | Не показывать `pay_url`/секреты |
| 11 | Состояние очередей | `GrowthReport.operations`, `/status`, `/retry_failed` | **Нужно расширить** | `outbox`, `incoming_updates`, `DurableInbox.health` | Карантин/старые события |
| 12 | Повтор неудачных задач | `/retry_failed` только себе | **Нужно расширить** | `outbox` reset; `DurableInbox.retry` | Повтор может дублировать |
| 13 | Рассылка: черновик | Нет | **Отсутствует** | `broadcast_jobs` | Хранение текста, consent |
| 14 | Рассылка: предпросмотр/аудитория/счёт | Нет; `GrowthReport` даёт только агрегаты | **Отсутствует** | `BroadcastService.candidates` | Кто реально достижим |
| 15 | Рассылка: подтверждение/запуск | Нет | **Отсутствует** | nonce, snapshot recipients | Двойной клик |
| 16 | Рассылка: пауза/отмена/прогресс/итог | Нет | **Отсутствует** | `broadcast_jobs`/`broadcast_recipients` | Рестарт, in-flight |
| 17 | Профили не главный раздел, 4-й баннер помощи/подключению | `MTProtoAccess` отдельный; `profiles` ограничен; баннеры `menu/pro/referrals/profiles/connect` | **Есть ограничение, нужен UX-порядок** | `ui_banners.banner_for`, `PublicUI.keyboard` | Не рекламировать закрытый раздел |
| 18 | Жирные заголовки, только TgAndroidIcons через `bot_design` | `premium_button`, `ICONS`, `menu_keyboard` | **Есть инфраструктура** | `AdminConsole.button` | Не использовать raw emoji |
| 19 | Понятный возврат в меню | `menu_keyboard`, `ny:menu` | **Есть** | `AdminConsole.back_kb` | Не делать тупиков |
| 20 | Кеши и уведомления при ручной правке | Web cache 20с по plan; expiry UNION без manual | **Нужно расширить** | `webapp.py`, `subscription_lifecycle.py`, `growth_reports.py` | Старый срок в UI/уведомлениях |

---

## 5. Сценарии админки

### 5.1. Вход

Вход остаётся существующим: `/admin`, `/ads`, `/users` и кнопка «Панель
владельца» в публичном меню для оператора (`public_ui.py:343-344`). `GrowthAdmin`
показывает рост и добавляет блок:

- «Пользователи» → `adm:users`
- «Рассылка» → `adm:bcast`
- «Очереди» → `adm:ops`
- «Журнал» → `adm:hist:0:0`

Почему не новый `/admin2`: не плодим команды и не ломаем существующую панель.
Почему не отдельное сообщение на каждое действие: callback-экраны используют
`renderer.edit_current` (`public_ui.py:41-49`), поэтому карточка, подтверждение и
результат заменяют друг друга.

### 5.2. Поиск и карточка

Поиск принимает:

- числовой Telegram ID (аккаунт или владелец);
- `@username` (сначала точное совпадение, потом частичное);
- имя (частичное совпадение).

Пользователь должен иметь строку в `growth_users` (или маршрут), иначе
предлагается `/grant` для нового ID. Карточка показывает:

- доступ к боту (`owner in routes.values()`), приглашение, блокировку;
- `Memberships.status` и источники (`paid_until`, `bonus_until`,
  `referral_until`, `manual_mode/until`, `complimentary`, `test_mode`);
- подключённые аккаунты, очередь и failed;
- количество/последний платёж;
- последнюю активность.

Тексты и кнопки — в `outputs/deepseek-admin-proposal/ADMIN_UX_COPY.md`.

### 5.3. Выдача/отзыв/коррекция срока

Сценарий «выдать»:

1. Карточка → «Управлять Pro».
2. «+7/+30/+90» — сразу применяется, без лишнего подтверждения.
3. Карточка показывает «✅ +30 дн.» и новый срок.
4. Аудит пишется в той же транзакции.

Сценарий «убавить/точная дата»:

1. «−7/−30» или «Назначить точную дату».
2. Для даты — одно текстовое сообщение, парсер МСК.
3. `manual exact`; карточка показывает «ручная дата» и предупреждение, что
   оплаченные дни скрыты, но не удалены.

Сценарий «отозвать»:

1. «Отозвать Pro» → один экран подтверждения.
2. Если активен Stars — предупреждение: автосписание не отменяется.
3. «Отозвать Pro» → `manual exact=0`, карточка Free, аудит.
4. «Вернуть расчётный срок» доступен, пока стоит ручная правка.

Почему подтверждение только здесь и на запуске рассылки: это единственные
действия, которые меняют доступ/запускают необратимую отправку. Добавление
подтверждений на +7 дней было бы лишним.

### 5.4. История, очереди, платежи

- История — `admin_audit`: время МСК, actor, действие, target, результат,
  before/after в JSON (в тексте — только безопасные поля).
- Очереди — `outbox` (pending/failed), `incoming_updates` (pending/quarantine),
  `purchase_orders` в работе, `subscription_notices` retry, активные рассылки.
- Повтор failed outbox — из карточки пользователя, не глобально: меньше риск
  разослать чужие события.
- Повтор карантина — `DurableInbox.retry(update_id)` после аутентификации
  payload; это существующий безопасный путь.
- Платежи — `purchase_orders` + `growth_settlements`; карточка только чтение,
  без `pay_url` и без вызова провайдера. Сверку продолжает `Billing.reconcile`.

### 5.5. Мастер рассылки

Состояния: `draft → running → paused → running → done/cancelled`.

1. «Новая рассылка» создаёт `broadcast_jobs` со статусом `draft`.
2. «Изменить текст» — одно текстовое сообщение, до 3500 символов, без разметки.
3. «Аудитория» — экран с 6 сегментами и счетчиками.
4. «Предпросмотр» — точный текст, аудитория, число получателей, тест себе.
5. «Запустить» — один экран подтверждения с числом и предупреждением.
6. «Отправить N» — снимок получателей в `broadcast_recipients`, статус
   `running`, worker отправляет.
7. «Пауза»/«Продолжить»/«Отменить» — меняют статус job; pending/retry при
   отмене становятся `skipped`; уже отправленное не отзывается.
8. «Итог» — counts; «Повторить неизвестные/ошибки» — только явно, с
   предупреждением о возможном дубле.

Аудитория — **владельцы**, один раз на человека, не аккаунты. Это важно:
`routes` может содержать несколько аккаунтов с одним `owner_id` (например,
`10 -> 1`, `11 -> 1`), и рассылка не должна отправлять два сообщения.

### 5.6. Возвраты

- «В админку» → `adm:home`.
- «В меню» → `ny:menu` добавляется `menu_keyboard` автоматически.
- После ошибки — тот же экран с кнопкой возврата, без тупика.
- В черновике — «К рассылкам»; в карточке — «Назад» к пользователям.

---

## 6. Модель хранения и миграции

### 6.1. Новые таблицы

```sql
membership_manual_terms(owner_id, mode, pro_until, updated_by, updated_at, reason)
admin_audit(id, request_id UNIQUE, actor_id, action, target_owner, target_actor,
            before_json, after_json, result, created_at)
admin_sessions(actor_id PK, kind, target_owner, payload, nonce, expires_at)
admin_nonces(nonce PK, actor_id, action, target_owner, payload, expires_at, used_at)
broadcast_jobs(id PK, created_by, created_at, updated_at, text, audience,
               status, total, sent, failed, unknown, started_at, finished_at, last_error)
broadcast_recipients(job_id, owner_id, state, attempts, retry_at, message_id,
                     error_code, updated_at, PK(job_id,owner_id))
broadcast_optouts(owner_id PK, reason, created_at)
```

`membership_manual_terms` создаётся и в `Memberships.__init__`, и в
`AdminStore`; это additive, без ALTER существующих таблиц. `changes.patch`
добавляет её в `Memberships.__init__`; `AdminStore` создаёт остальные таблицы.
`migrations/001_admin_console.sql` — тот же DDL для ревью/ручного применения.

### 6.2. Инварианты и транзакции

- Один `owner_id` — одна ручная запись. `mode` только `floor/exact`.
- `admin_audit.request_id` уникален; nonce потребляется один раз.
- `broadcast_recipients` уникален по `(job_id, owner_id)`; повторный снимок
  использует `INSERT OR IGNORE`.
- Снимок получателей и запуск job — одна транзакция.
- Состояние получателя и счётчики job — одна транзакция.
- `sending` после рестарта — `unknown`, не `pending`.
- `admin_sessions`/`admin_nonces` истекают; `AdminStore.cleanup()` чистит
  expired, аудит старше 365 дней, завершённые рассылки старше 180 дней.

### 6.3. Почему не переиспользовать outbox для рассылки

Outbox — очередь **событий переписки**. `notification_target` (`app.py:302-320`)
проверяет `event`/`source` и права; маркетинговый payload туда не пройдёт без
расширения допустимых событий, а это смешает пользовательские уведомления и
рассылку, усложнит retry и позволит рассылке конкурировать за FIFO с правками и
удалениями. Поэтому — отдельные `broadcast_jobs/recipients`, но с тем же
`bot.send_message` и `DeliveryBudget`.

### 6.4. Почему не писать сразу в `memberships.pro_until`

Прямая запись смешала бы оплаченный срок, ручную правку и подарок. Тогда
«убавить» уничтожало бы оплаченные дни, а «отозвать» нельзя было бы отличить от
возврата. Отдельный `manual` слой сохраняет историю покупок и позволяет
`restore`. Это также даёт явную точку для `GrowthReport` и уведомлений.

### 6.5. Совместимость со старой БД

- Все новые таблицы — `IF NOT EXISTS`.
- `GrowthReport` и `SubscriptionLifecycle` проверяют наличие
  `membership_manual_terms` перед запросом.
- `Memberships.status` добавляет поля, не удаляя существующие.
- `GrowthAdmin.admin` опционален; старые тесты/инстансы без него работают.
- Патч проверен `git apply --check` на текущем рабочем дереве.

### 6.6. Минимальный план реализации

Порядок выбран так, чтобы каждый шаг был независимо проверяем и не требовал
одновременного изменения всех слоёв.

| Шаг | Файлы | Что сделать | Проверка |
|---|---|---|---|
| 1 | `memberships.py`, `admin_store.py` | Таблица `membership_manual_terms`, `manual()`, `status()`, `credit()`, `grant_channel_bonus()` | `test_membership_manual_terms::ManualTermTests` |
| 2 | `stars_payments.py` | Учесть `floor` в `credit_recurring`; exact заменяется оплатой | `StarsManualFloorTests` + существующие recurring-тесты |
| 3 | `growth_reports.py`, `subscription_lifecycle.py`, `business_tools/webapp.py` | Единый effective-срок в отчётах, expiry-уведомлениях и кеше | `test_growth`, `test_subscription_lifecycle`, `test_webapp` |
| 4 | `admin_store.py` | Аудит, nonce, сессии, cleanup | `test_admin_console::test_repeated...`, `test_exact_date...` |
| 5 | `admin_console.py` | Главный экран, поиск, карточка, Pro, история, очереди, платежи, retry | `test_admin_console` |
| 6 | `admin_broadcast.py` | Черновик, аудитория, снимок, worker, pause/cancel/retry/recover | `test_admin_broadcast`, `test_broadcast_wizard...` |
| 7 | `growth_admin.py`, `app.py` | Кнопки в существующей панели, регистрация, worker в `main` | `git apply --check`, smoke `/admin` |
| 8 | `docs/ADMIN_AUDIT...`, UX-копия | Тексты, ограничения, порядок применения | ревью |

Точки интеграции без дублирования:

- чтение пользователя/платежей — `Memberships.status` и `GrowthReport`, а не
  новые копии SQL;
- запись срока — только `Memberships.credit` (оплата) и
  `AdminStore.set_manual_term` (ручная правка);
- уведомления — `SubscriptionLifecycle.tick`, без второго планировщика;
- кеш — `business_tools/webapp.calculate`, без ручного сброса HTML;
- доставка — `bot.send_message` и `DeliveryBudget`, без отдельного HTTP-цикла.

---

## 7. Рассылка: кто реально доступен и что нельзя обещать

### 7.1. Аудитория

База — `growth_users` с `erased_at IS NULL` и хотя бы одним признаком
взаимодействия: `registered_at`, `last_ui` или `last_business`. Это лучше, чем
`routes.values()`: в `routes` есть приглашённые, которые ещё не отправили
`/start`; им бот не может написать первым. Это также лучше, чем только
`registered_at`: legacy-пользователи могли писать боту до появления поля.

Дополнительно исключаются:

- `growth.internal_ids` (операторы, тестовые, служебные);
- `blocked_accounts`;
- `broadcast_optouts`;
- владельцы, которых нет в `routes.values()` (доступ отозван).

Сегменты: `all`, `pro`, `free`, `active7`, `inactive30`, `buyers`. Дедупликация
по `owner_id`.

### 7.2. Отказавшиеся/заблокировавшие

`blocked_accounts` — это отозванный доступ (`AccessManager.revoke`), а не
маркетинговый отказ. Отдельная таблица `broadcast_optouts` предусмотрена, но
публичного механизма отказа в этом патче нет. Это сознательное ограничение:
нельзя обещать «мы никогда не напишем» без пользовательского opt-out. 403 от
Telegram фиксируется как `failed` в конкретной рассылке; автоматически
пополнять `broadcast_optouts` по 403 — спорно (пользователь мог разблокировать),
поэтому это оставлено на решение оператора/будущий публичный экран.

### 7.3. 429 и retry

- 429: `retry_at = now + retry_after`, `state='retry'`, глобальная пауза
  worker до `retry_after`. Глобальный deadline хранится отдельно в
  `broadcast_runtime`; после рестарта он не смешивается с индивидуальными
  `retry_at`.
- 400/401/403/404: `failed`, без автоматического повтора.
- 5xx/неизвестный Telegram-код: до 5 попыток с backoff.
- `TimeoutError`/обрыв: `unknown`, без автоматического повтора.

### 7.4. Рестарт и неопределённый результат

`BroadcastService.recover()` при старте:

- все `sending` → `unknown` с `restart_during_send`;
- job без `pending/retry/sending` → `done`.

Это не exactly-once. Если Telegram принял сообщение, а бот не получил
`message_id`, повтор может дать дубль. Поэтому:

- автоматического повтора `unknown` нет;
- оператор видит «неизвестно: N»;
- кнопка «Повторить неизвестные» предупреждает о дубле.

### 7.5. Скорость

Worker использует `bot.send_message`. В `app.py:269-299` этот метод обёрнут
`paced_send` → `limited_send` → `DeliveryBudget` (20/с глобально, 1.1 с на
получателя). Отдельный быстрый цикл не добавлен. Для 10 000 получателей это
порядка 8–10 минут; прогресс виден в админке.

### 7.6. Пауза/отмена

- Пауза: `running → paused`; worker перестаёт claim-ить.
- Продолжить: `paused → running`.
- Отмена: `running/paused → cancelled`; `pending/retry → skipped`; уже
  отправленные не отзываются; `sending` в полёте может завершиться.
- Повтор: переводит `unknown/failed/retry` в `pending`, job снова `running`.

---

## 8. Матрица проверок

| Проверка | Где закрыта | Статус |
|---|---|---|
| Чужой пользователь не меняет Pro | `test_non_admin_and_foreign_chat_cannot_change_pro` | ✅ |
| Чужой чат/не private | тот же тест | ✅ |
| Подделанный callback с чужим nonce | `consume_nonce` + тест повторного callback | ✅ |
| Повторное подтверждение | `test_repeated_callback_is_idempotent_and_audited_once` | ✅ |
| Рестарт: `sending → unknown` | `test_recover_marks_sending_unknown_and_finishes_job` | ✅ |
| Истёкший срок | `test_floor_does_not_hide_paid_and_exact_can_cap_or_revoke`; lifecycle tests | ✅ |
| Отрицательные/нулевые дни | `AdminConsole._apply_days` (1..3650), `TestSubscriptionUI` не тронут | ✅ |
| Границы даты | `_parse_date`: прошлое/10 лет/форматы; тест exact date | ✅ |
| Параллельная оплата и ручная правка | `Memberships.credit` транзакция + `test_payment_supersedes_exact...`; last-writer описан | ✅ (по коду) |
| Сокращение → добавление дней | `test_shorten_then_add_keeps_exact_authority` | ✅ |
| Отзыв → выдача | `test_revoke_then_grant_starts_from_now_not_hidden_term` | ✅ |
| Optout после запуска/паузы/retry | четыре broadcast-теста eligibility | ✅ |
| Глобальный 429 cooldown после рестарта | `test_recover_uses_only_global_429_cooldown` | ✅ |
| Комбинации exact + gift/bonus/Stars | три теста в `test_membership_manual_terms` | ✅ |
| Stars recurring + manual floor | `test_recurring_charge_preserves_manual_floor` | ✅ |
| 429 retry_after | `test_successful_delivery_and_429_retry` | ✅ |
| Неопределённая отправка | `test_ambiguous_send_is_not_retried...` | ✅ |
| Аудитория: дедуп/blocked/optout | `test_audience_deduplicates...` | ✅ |
| Пауза/отмена/снимок | `test_start_snapshot_and_pause_resume_cancel` | ✅ |
| Пустой текст/длинный текст/неизвестная аудитория | `test_text_and_audience_validation` | ✅ |
| Чтение платежа без изменений | `test_purchase_order_view_is_read_only` | ✅ |
| Повтор failed outbox | `test_search_card_and_outbox_retry` | ✅ |
| Мастер рассылки в UI | `test_broadcast_wizard_start_progress_and_view` | ✅ |
| Старая БД | `IF NOT EXISTS`, guards, `test_growth`/`test_billing` | ✅ (существующие тесты) |
| Утечка `.env`/БД/сессий | не читались; админка не показывает тексты/секреты | ✅ (по коду) |

Отдельно: **не запускались** реальный бот, webhook-провайдеры, Telegram API,
хостинг. Это соответствует ограничениям задания.

---

## 9. Дополнительные админские функции по приоритету

| # | Функция | Польза | В предложении |
|---|---|---|---|
| 1 | Поиск пользователя и карточка | быстрый ответ «кто это, что с доступом и Pro» | `adm:users`, `adm:u` |
| 2 | История админских действий | разбор спорных отзывов/выдач, accountability | `admin_audit`, `adm:hist` |
| 3 | Состояние очередей и доставок | видно, где застряли уведомления/входящие | `adm:ops` |
| 4 | Просмотр платежа | поддержка по заказу без выгрузки БД | `adm:pay:o` |
| 5 | Повтор неудачных задач | вернуть failed outbox/карантин без CLI | `adm:ops:retry`, `adm:ops:iq` |
| 6 | Обзор доступов | отделить `/grant`/`/revoke` от Pro | `adm:access` |
| 7 | Тестовая отправка рассылки себе | проверить текст/верстку до запуска | `adm:bcast:test` |
| 8 | Список и прогресс рассылок | не терять запуски после рестарта | `adm:bcast`, `adm:bcast:view` |

Не предлагаются в этом патче: экспорт CSV из бота (уже есть web-экспорт),
платёжные возвраты, изменение сумм/провайдеров, отмена чужого Stars, удаление
данных пользователя, массовая выдача Pro, scheduled-рассылки.

---

## 10. Самопроверка патча

Подробно — в `outputs/deepseek-admin-proposal/SELF_REVIEW.md`. Кратко:

- права проверяются на каждом callback; nonce — на каждой мутации;
- manual-срок + аудит + cache bump — одна транзакция;
- оплата и Stars сохраняют/снимают manual в одной транзакции;
- exact/floor semantics описаны и покрыты тестами;
- 429/5xx/timeout/restart разведены;
- админка не показывает тексты переписки, `pay_url`, токены, `.env`, БД;
- старые таблицы не переписываются.

Найдено и исправлено в процессе:

1. owner для `g/s/x/r` читался не из той части callback — исправлено;
2. кнопки `adm:bcast:v` не совпадали с `view` — исправлено;
3. кнопка «Аудитория» не открывала выбор — добавлен `audmenu`;
4. при нуле получателей показывалась кнопка запуска — скрыта;
5. Stars recurring не учитывал manual floor — добавлен;
6. тестовая аудитория не учитывала legacy-активность — теперь
   `registered_at/last_ui/last_business`.

---

## 11. UX-аудит существующих публичных разделов

Только доказуемые замечания; публичный UI **не входит** в `changes.patch`.

### 11.1. Pro без `WEBAPP_URL` получает меньше, чем Free

**Факт.** Для Free `PublicUI.page('stats')` отдаёт `basic_statistics`
(`public_ui.py:358-362`). Для Pro без `WEBAPP_URL` тот же экран говорит
«Статистика пока недоступна» (`public_ui.py:561-568`). При этом в
`business_tools/ui.py:288-294` есть текстовый fallback, но `/chatstats`
перехватывает `PublicUI` (он зарегистрирован раньше; TeleBot останавливается на
первом handler — `.venv/.../async_telebot.py:598-600`).

**Почему плохо.** Платящий пользователь в конфигурации без Mini App видит
тупик, а бесплатный — данные.

**Исправление.** В ветке Pro без `WEBAPP_URL` вызывать
`business_tools.ui.handle_command()` или показывать `basic_statistics` с
пояснением «Подробная статистика появится после настройки Приложения».
Добавить регрессионный тест на Pro + пустой `WEBAPP_URL`.

### 11.2. «Проверить на своём сообщении» меняет настройку навсегда

**Факт.** Кнопка `ny:test:own` пишет `only_others=0` в `settings`
(`public_ui.py:619-624`). Текст на экране говорит «После теста можно выключить
свои сообщения» (`public_ui.py:428-431`), то есть подразумевает временный тест,
но настройка сохраняется постоянно.

**Почему плохо.** Пользователь включает уведомления о своих сообщениях, не
понимая, что это изменило его профиль.

**Исправление.** Либо не менять `settings` в тесте (показывать пример без
подписки), либо переименовать кнопку в «Включить уведомления о своих
сообщениях» и добавить явный возврат. Тест: после `ny:test:own` настройка
восстанавливается/не меняется.

### 11.3. Дублирующиеся кнопки на истёкшем счёте

**Факт.** `BillingUI.invoice_screen` для истёкшего счёта добавляет
«Создать новый счёт» и «К способам оплаты», оба с callback `bill:pay`
(`billing_ui.py:186-188`).

**Почему плохо.** Две кнопки ведут в одно место, создают ощущение выбора.

**Исправление.** Оставить «Создать новый счёт»; «К подписке» — отдельно, если
нужен выход. Тест на набор кнопок в expired-состоянии.

### 11.4. Поддержка по оплате показывает сырые ID заказов

**Факт.** `BillingUI.payment_support` выбирает `id,status`, но выводит только
`Заказ: <id>` (`billing_ui.py:42-45`). Статус и дата не показываются.

**Почему плохо.** Пользователь не понимает, какой заказ ждёт оплаты, а полный
32-символьный ID трудно продиктовать.

**Исправление.** Показывать `короткий ID · статус · дата` и количество
заказов; полный ID — только в детали. Тест на текст.

### 11.5. Вход в рефералы скрыт до первого уведомления

**Факт.** В главном меню «Приглашай» показывается только при наличии строки
`notification_ui_state` (`public_ui.py:247`). В экране подписки кнопка
показывается по `referrals.available` без этого условия (`billing_ui.py:107`).

**Почему плохо.** Новый пользователь без доставленных уведомлений не видит
реферальную программу в главном меню, хотя может приглашать.

**Исправление.** Показывать «Приглашай» при `referrals.available(actor)` (как в
`BillingUI`), либо явно объяснить условие. Тест на меню нового пользователя.

### 11.6. Повторяющийся футер навигации

**Факт.** `PublicUI.welcome` каждый раз добавляет «Навигация /menu /help»
(`public_ui.py:347`), хотя команды уже опубликованы через `set_my_commands`
(`app.py:1299-1305`).

**Почему плохо.** Главный экран длиннее, текст повторяется при каждом входе.

**Исправление.** Показывать футер только на первом `/start` или убрать; тест
на длину/повтор.

### 11.7. Отказ в профилях — тупик

**Факт.** Если доступ к профилям пропал, `PublicUI.page('profiles')` отдаёт
«доступно по отдельному приглашению» с единственной кнопкой «В меню»
(`public_ui.py:371-373`). Кнопки поддержки нет.

**Почему плохо.** Пользователь со старой кнопкой не понимает, как вернуть
доступ.

**Исправление.** Добавить `support_button` и кнопку «Подключение». Тест на
страницу отказа.

### 11.8. Баннеры

**Факт.** `banner_for` знает `menu/pro/referrals/profiles/connect`
(`ui_banners.py:8-13`). `profiles` — закрытый раздел, который не должен быть
главным публичным. `connect` уже используется для подключения
(`public_ui.py:386-397`).

**Рекомендация.** Не выводить `profiles` как четвёртый публичный баннер; для
четвёртого слота использовать `connect`/помощь. Новые изображения не
генерировать (в патче их нет). Это UX-решение, а не изменение кода в
админском патче.

---

## 12. Тесты и результаты

### 12.1. Предложение

```powershell
$env:ADMIN_PATCH_PATH='C:\Users\falkor\AppData\Local\Temp\opencode\admin_proposal_mods\mod'
python -m unittest discover -s outputs/deepseek-admin-proposal/tests -t outputs/deepseek-admin-proposal -v
```

Результат после исправлений 09.11: **46 tests, OK**. Те же 46 тестов прогнаны в
отдельной копии исходников после `git apply changes.patch` (без
`ADMIN_PATCH_PATH`) — тоже **OK**. Это проверяет сценарий ревьюера, но не
заменяет запуск в реальном окружении.

Файлы:

- `tests/test_membership_manual_terms.py` — floor/exact, оплата, Stars recurring,
  bonus, GrowthReport, lifecycle, web cache;
- `tests/test_admin_console.py` — права, nonce, дата, отзыв, поиск, outbox retry,
  платежи, мастер рассылки;
- `tests/test_admin_broadcast.py` — аудитория, дедуп, 429, ambiguous, restart,
  pause/cancel, валидация.

### 12.2. Существующие тесты

С копиями изменённых модулей прогнаны и прошли:

`tests/test_billing.py` (13), `tests/test_subscription_lifecycle.py` (9),
`tests/test_growth.py` (14), `tests/test_subscription_testing.py` (7),
`tests/test_recurring_subscriptions.py` (14), `tests/test_stars_payments.py` (11),
`tests/test_referrals.py` (8), `tests/test_freemium.py` (4),
`tests/test_pro_onboarding.py` (5), `tests/test_webapp.py` (14),
`tests/test_mini_app_cache.py` (4), `tests/test_activation_ui.py` (10),
`tests/test_public_experience.py` (10), `tests/test_journey.py` (17).

### 12.3. Что не запускалось

- Реальный бот, polling, Telegram API, webhooks, платёжные провайдеры.
- Хостинг, backup/restore, миграция реальной БД.
- Браузерные тесты (нет изменений публичного UI в патче).
- Полный `unittest discover` по всем тестам проекта: часть тестов требует
  локальных артефактов/окружения, не относящихся к предложению.

---

## 13. Ограничения и открытые вопросы

1. **Маркетинговое согласие.** В проекте нет публичного opt-out для рассылок.
   `broadcast_optouts` — только хранилище; нужен публичный экран/команда и
   обновление privacy policy. До этого рассылать только сервисные сообщения?
2. **Отмена чужого Stars.** Админ не может отменить автосписание пользователя
   существующим API. Нужна ли отдельная операция и юридически допустима ли она?
3. **Точная семантика «отозвать Pro».** В предложении это локальное скрытие
   всех источников (exact=0), а не возврат и не отмена Stars. Если бизнес хочет
   «аннулировать оплаченный срок с возвратом» — это другой процесс, финансовые
   правила не менялись.
4. **Аудит и удаление данных.** `ProductState.erase` не удаляет `admin_audit`.
   Нужно юридическое решение: хранить 365 дней для accountability или
   обезличивать при удалении.
5. **Мультиинстанс.** Один SQLite-файл и один polling-процесс. Для нескольких
   экземпляров нужен lease/лидер, иначе broadcast worker может работать в двух
   процессах (уникальность строк защищает, но глобальной координации нет).
6. **Legacy-аудитория.** Признак reachability — `registered_at/last_ui/
   last_business`; пользователь, который писал давно и чьи `growth_*` записи
   чистились, может не попасть. Нужен ли отдельный «включая legacy» режим?
7. **Формат рассылки.** В предложении только plain text до 3500 символов.
   Нужны ли HTML, медиа, кнопки-ссылки, отложенный старт?
8. **Контент рассылки.** Текст хранится в БД в открытом виде (в отличие от
   сообщений переписки). Нужно ли шифрование/срок хранения короче 180 дней?
9. **Админы.** `admin_ids` — это бизнес-аккаунты. Если админов несколько,
   нужен ли отдельный список ролей и запрет одному админу менять другого?
10. **Платёжная сверка из админки.** В предложении только просмотр; вызов
    `Billing.check(force=True)` не добавлен, чтобы не делать сетевой запрос из
    UI. Нужна ли кнопка «Проверить платёж» с audit/лимитом?
11. **Тестовый режим.** Ручные действия Pro запрещены при `test_mode`; нужно ли
    разрешить их с явным предупреждением?
12. **Даты.** MSK фиксирован +3; если продукт выйдет за пределы РФ, нужен
    `zoneinfo`/настройка.

---

## 14. Порядок безопасного применения

1. Прочитать отчёт и `SELF_REVIEW.md`; согласовать семантику «отозвать Pro» и
   политику хранения аудита.
2. Сделать backup БД и рабочего дерева; остановить бота.
3. `git apply --check` → `git apply` для `changes.patch`.
4. Скопировать новые модули из `outputs/deepseek-admin-proposal/` в корень.
5. Запустить `python -m unittest discover -s outputs/deepseek-admin-proposal/tests ...`
   и существующие тесты подписки/платежей.
6. Запустить бота в тестовом окружении; проверить:
   - `/admin` → новый блок;
   - карточку тестового пользователя;
   - `+7 дней`, `−7 дней`, точную дату, отзыв, restore;
   - `/testsub` не сломан;
   - создание черновика, предпросмотр, тест себе;
   - запуск на 1–2 тестовых получателях, пауза/продолжить/отмена;
   - рестарт во время `running` (ожидаем `unknown`, не дубль).
7. Только после этого включать рассылку на реальную аудиторию; начинать с
   сегмента `active7`/`pro`.
8. Обновить privacy policy/retention и support-инструкцию.

---

## 15. Артефакты

| Путь | Что внутри |
|---|---|
| `docs/ADMIN_AUDIT_DEEPSEEK.md` | этот отчёт |
| `docs/ADMIN_PROPOSAL_FIXES_20261109.md` | ответ на первое ревью 09.11 |
| `docs/ADMIN_PROPOSAL_FIXES2_20261109.md` | ответ на второе ревью 09.11 (актуальный) |
| `outputs/deepseek-admin-proposal/admin_store.py` | таблицы, аудит, nonce, сессии, cleanup |
| `outputs/deepseek-admin-proposal/admin_console.py` | Telegram-админка |
| `outputs/deepseek-admin-proposal/admin_broadcast.py` | рассылка и worker |
| `outputs/deepseek-admin-proposal/admin_texts.py` | тексты/форматирование |
| `outputs/deepseek-admin-proposal/changes.patch` | изменения 7 существующих файлов |
| `outputs/deepseek-admin-proposal/migrations/001_admin_console.sql` | DDL |
| `outputs/deepseek-admin-proposal/ADMIN_UX_COPY.md` | точные тексты, кнопки, callbacks |
| `outputs/deepseek-admin-proposal/PUBLIC_UX_AUDIT.md` | отдельный UX-аудит публичных разделов |
| `outputs/deepseek-admin-proposal/SELF_REVIEW.md` | самопроверка и остаточные риски |
| `outputs/deepseek-admin-proposal/tests/` | 46 изолированных тестов |
| `outputs/deepseek-admin-proposal/logs/` | фактические журналы тестов и patch-check |
| `outputs/deepseek-admin-proposal/review_local_after_fix.py` | повтор двух сценариев ревью |
| `outputs/deepseek-admin-proposal/README.md` | порядок применения и команды |

**Итог:** существующая админка умеет доступы и пожизненный Pro, но не умеет
управлять сроком, не имеет аудита и рассылок. Предложенный патч добавляет
минимальный, транзакционный слой ручного срока, карточку/поиск/историю/очереди/
платежи и отдельную restart-aware рассылку, не меняя финансовые правила,
провайдеров и публичный UI.
