# Исправление предложения по ревью 9 ноября 2026

> **Исторический отчёт по первому ревью.** Актуальный отчёт после второго
> ревью — `docs/ADMIN_PROPOSAL_FIXES2_20261109.md`; текущий прогон — 46 тестов.

**Статус:** промежуточное предложение для повторного ревью. В рабочий код
ничего не применено. `.env`, рабочая БД, Telegram, платежи и хостинг не
использовались.

Вход: `docs/ADMIN_PROPOSAL_REVIEW_20261109.md`.
Предложение: `outputs/deepseek-admin-proposal/`.
Проверки — только SQLite `:memory:` и AsyncMock; `app.py` не импортировался.

---

## 1. Блокирующий дефект: добавление дней отменяло ручное сокращение

### Воспроизведение до исправления

Сценарий из ревью: оплачено 100 дней, вручную оставлено 10, затем добавлено 7.
Старое поведение давало `100` дней вместо `17`, потому что
`AdminConsole._apply_days` всегда писал `mode=floor`; `Memberships.status`
снова учитывал скрытый оплаченный срок.

Фактический журнал: `outputs/deepseek-admin-proposal/logs/failing-before-fix-20261109.log`
(6 падений, включая `test_shorten_then_add_keeps_exact_authority`).

### Исправление

`AdminConsole._apply_days` теперь различает текущий ручной режим:

| Текущее состояние | Добавление дней | Результат |
|---|---|---|
| `exact` (сокращение/дата) | `mode='exact'`, `until = max(now, exact)+days` | Продолжает видимую ручную дату, не возвращает скрытый оплаченный срок |
| `exact 0` (отзыв) | `mode='exact'`, `until = now+days` | Начинает от текущего момента, а не от скрытых 100 дней |
| `floor` | `mode='floor'`, обычное добавление | Оплаченный срок и ручной запас складываются |
| нет ручной правки | `mode='floor'` | Обычное продление от текущего effective-срока |
| `gift` без `exact` | отклоняется | Пожизненный Pro не нуждается в сроке |
| `gift` + `exact` | `exact` продолжается | Позволяет выдать срок после ручного отзыва пожизненного Pro |

Тесты:

- `test_shorten_then_add_keeps_exact_authority` — 10 → +7 = 17;
- `test_revoke_then_grant_starts_from_now_not_hidden_term` — 0 → +7 = 7;
- существующий `test_exact_date_overrides_lifetime_invitation_but_keeps_it`
  по-прежнему проверяет `complimentary`/`gift`.

Машинный результат после исправления:
`logs/reproductions-after-fix-20261109.json`:

```json
{"shorten_to_10_then_add_7_days":17,"revoke_then_grant_7_days":7}
```

---

## 2. Блокирующий дефект: optout после запуска не останавливал отправку

### Воспроизведение до исправления

`BroadcastService.candidates` проверял optout только при снимке. Если добавить
optout всем получателям после `start`, `deliver_one` всё равно вызывал
`send_message` (в ревью — 1 отправка; в нашем прогоне — 4).

Фактический журнал: `logs/failing-before-fix-20261109.log`
(`test_optout_after_start_skips_every_recipient` и родственные).

### Исправление

Добавлен `BroadcastService.eligibility(owner)` и повторная проверка в
`deliver_one` непосредственно перед сетевым вызовом:

- владелец всё ещё есть в `routes.values()` (доступ не отозван);
- не входит в `growth.internal_ids`/`operators`;
- нет `blocked_accounts`;
- нет `broadcast_optouts`;
- `growth_users.erased_at IS NULL` (данные не удалены).

Дополнительно:

- если job успели поставить на паузу после `claim`, получатель возвращается в
  `pending` (при следующем resume), а не отправляется;
- если job отменили — получатель становится `skipped`;
- если optout/block/erasure появился до повторной доставки `retry`, отправка
  снова проверяется и не происходит;
- progress показывает `Пропущено`.

Тесты:

- `test_optout_after_start_skips_every_recipient` — 0 отправок, 4 skipped;
- `test_blocked_erased_revoked_and_optout_are_skipped_before_send`;
- `test_optout_while_paused_is_skipped_after_resume`;
- `test_optout_before_retry_never_reenables_send`.

Машинный результат:

```json
{"optout_after_start":{"sends":0,"sent":0,"skipped":4}}
```

---

## 3. Дополнительные замечания

### 3.1. Декоративные ✅/⚠️

Убраны из `admin_console.py`: вместо них текст `Готово:` и `Внимание:`.
Добавлен регрессионный тест `test_admin_copy_has_no_decorative_emoji`, который
проверяет отсутствие этих символов в исходнике. Пользовательские сообщения
остаются с HTML-заголовками и премиум-кнопками из `bot_design`.

### 3.2. Глобальный 429 cooldown отделён от индивидуальных retry

Добавлена таблица `broadcast_runtime(id=1, retry_after)` и методы
`_global_retry()`/`_save_global_retry()`. При 429 пишется только глобальный
deadline; `recover()` больше не берёт `MAX(retry_at)` всех индивидуальных
ошибок. Индивидуальные `retry_at` продолжают работать через `claim`.

Тест `test_recover_uses_only_global_429_cooldown`:

- индивидуальный retry на `NOW+10000`;
- глобальный 429 на `NOW+120`;
- после `recover` глобальная пауза — `NOW+120`, а не `NOW+10000`;
- 429 после рестарта сохраняется в `broadcast_runtime` и перечитывается новым
  экземпляром сервиса.

### 3.3. Комбинации оплаты и ручной правки

Добавлены тесты и зафиксирована семантика:

| Ситуация | Поведение |
|---|---|
| `exact` + реальная оплата | `exact` снимается; оплаченный срок начинается от exact-даты; скрытые ранее оплаченные дни не воскресают |
| `exact` + бонус длиннее exact | после оплаты `exact` снимается, снова виден бонус; если бонус длиннее нового оплаченного срока, effective = бонус |
| `exact` + `complimentary` + оплата | `exact` снимается, `gift`/`complimentary` снова активны; оплаченный срок сохраняется |
| `exact` + Stars renewal | `exact` снимается, `entitlement_until` пишется в `memberships`; `gift` сохраняется |
| `floor` + оплата | ручной запас сохраняется, оплата добавляется поверх |
| `exact` + добавление дней | продолжается `exact`, а не исходный оплаченный срок |

Тесты:

- `test_payment_after_exact_with_gift_clears_cap_and_keeps_gift`;
- `test_payment_after_exact_reveals_longer_bonus`;
- `test_stars_renewal_clears_exact_but_keeps_gift`;
- `test_stars_renewal_after_exact_with_long_bonus`;
- существующие `test_payment_supersedes_exact_but_keeps_floor`,
  `test_recurring_entitlement_replaces_exact_override`,
  `test_recurring_charge_preserves_manual_floor`.

---

## 4. Фактические проверки

| Проверка | Результат | Журнал |
|---|---|---|
| Тесты предложения после исправлений | **36 tests, OK** | `outputs/deepseek-admin-proposal/logs/proposal-tests-20261109.log` |
| Тесты до исправлений (2 блокирующих сценария) | **6 failures** | `outputs/deepseek-admin-proposal/logs/failing-before-fix-20261109.log` |
| Релевантные существующие тесты | **OK** | `outputs/deepseek-admin-proposal/logs/existing-tests-20261109.log` |
| `git apply --check changes.patch` | **OK** | `outputs/deepseek-admin-proposal/logs/patch-check-20261109.log` |
| Тесты в отдельной копии после `git apply` | **36 tests, OK** | `outputs/deepseek-admin-proposal/logs/clean-patched-copy-20261109.log` |
| Повтор двух сценариев ревью | 17 дней / 7 дней / 0 отправок | `logs/reproductions-after-fix-20261109.json` |

Существующие тесты, прогнанные дополнительно: `test_billing.py`,
`test_subscription_lifecycle.py`, `test_growth.py`, `test_subscription_testing.py`,
`test_recurring_subscriptions.py`, `test_stars_payments.py`, `test_referrals.py`,
`test_freemium.py`, `test_pro_onboarding.py`, `test_webapp.py`,
`test_mini_app_cache.py`, `test_activation_ui.py`, `test_public_experience.py`,
`test_journey.py`.

Не запускались: реальный бот, Telegram API, платёжные провайдеры, хостинг,
рабочая БД, браузерные тесты.

---

## 5. Обновлённые файлы предложения

- `admin_console.py` — exact-авторитетность при добавлении дней, eligibility
  перед отправкой, текст вместо декоративных emoji, `Пропущено` в прогрессе;
- `admin_broadcast.py` — `eligibility`, проверки после claim/паузы/retry,
  `broadcast_runtime` для глобального 429;
- `admin_store.py`, `migrations/001_admin_console.sql` — `broadcast_runtime`;
- `tests/test_admin_console.py`, `tests/test_admin_broadcast.py`,
  `tests/test_membership_manual_terms.py` — 12 регрессионных/комбинационных
  тестов;
- `README.md` — явный статус «не готово к запуску без ревью», 36 тестов;
- `ADMIN_UX_COPY.md` — убраны декоративные символы, описана семантика
  exact/revoke/добавления и `Пропущено`;
- `SELF_REVIEW.md` — новые исправления и остаточные риски;
- `changes.patch` — перегенерирован и проверен; изменения ядра не менялись по
  смыслу, патч снова проходит `git apply --check`.

---

## 6. Что осталось открытым

1. Публичный opt-out для рассылок по-прежнему отсутствует; `broadcast_optouts`
   заполняется вручную/будущим экраном. `blocked_accounts` — это отзыв доступа,
   а не маркетинговый отказ.
2. Ручной отзыв Pro не отменяет Stars auto-renew. Это остаётся отдельной
   операцией пользователя.
3. После оплаты `exact` снимается, и бонус/реферал/gift снова видны. Это
   выбранная семантика; если нужен «вечный cap», потребуется другая модель.
4. `broadcast_runtime` хранит глобальный cooldown; при нескольких экземплярах
   приложения всё ещё нужен общий lease/лидер.
5. `admin_audit`/`broadcast_jobs` требуют решения по retention и privacy policy.
6. Формат рассылки — plain text до 3500 UTF-16 units; медиа/HTML/кнопки не
   входят.

**Вывод:** оба блокирующих сценария исправлены и покрыты падающими до фикса
тестами. Предложение остаётся промежуточным и требует повторного независимого
ревью перед применением.
