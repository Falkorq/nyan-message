# Исправление предложения по повторному ревью · 9 ноября 2026

**Статус:** промежуточное предложение для третьего ревью. В рабочий код ничего
не применено. Рабочая БД, `.env`, Telegram, платежи и хостинг не использовались.

Вход: `docs/ADMIN_PROPOSAL_REVIEW2_20261109.md`.
Предыдущие исправления сохранены: `docs/ADMIN_PROPOSAL_FIXES_20261109.md`.
Актуальные артефакты: `outputs/deepseek-admin-proposal/`.

---

## 1. Подтверждение привязано к рассылке, операции и версии черновика

### Что было подтверждено ревью

`outputs/admin-review2-20261109/confirmation-findings.json`:

```json
{"confirmed_job_status":"draft","different_job_status":"running","input_session_survives_home":true}
```

То есть nonce, выданный для подтверждения A, позволял запустить B; кроме того,
изменение текста/аудитории после предпросмотра не инвалидировало подтверждение.

### Исправление

`AdminBroadcast` теперь умеет считать версию содержимого:

```text
sha256(text + "\0" + audience)
```

Nonce для рассылки хранит:

- `job` — ID рассылки, для которой показан экран;
- `kind` — тип повтора (`unknown`/`failed`) там, где он есть;
- `version` — хеш текста и аудитории для start/test/delete.

`AdminConsole._consume_broadcast()` сначала **читает** nonce (`peek_nonce`) и
проверяет job/kind/version, и только потом потребляет его. Поэтому подделанный
callback с чужим job не «сжигает» легитимное подтверждение.

Проверки перед мутацией:

| Операция | Связка |
|---|---|
| start | job + version; `BroadcastService.start` повторно проверяет версию внутри транзакции и обновляет job только `WHERE status='draft'` |
| pause/resume/cancel | job; операция всё равно проверяет допустимый статус |
| retry | job + kind (`unknown`/`failed`); нельзя подменить вид повтора |
| delete | job + version; удаление только `status='draft'` |
| test | job + version; тест не отправит текст другой рассылки |
| preview/start screen | version фиксируется на момент показа |

Если текст или аудитория изменились после показа подтверждения, старое
подтверждение становится недействительным и требует нового экрана.

Регрессионные тесты:

- `test_start_nonce_is_bound_to_job`;
- `test_start_nonce_is_invalidated_by_draft_edit`;
- `test_start_nonce_is_invalidated_by_audience_edit`;
- `test_all_broadcast_action_nonces_bind_job_and_kind` (pause/resume/cancel/
  retry/delete);
- `test_test_send_nonce_binds_job_and_version`.

Фактический результат после исправления
(`logs/review2-after-fix-20261109.json`):

```json
{"forged_confirmation":{"confirmed":"draft","different":"draft"},
 "stale_confirmation_status":"draft",
 "input_session_survives_home":false}
```

---

## 2. Выход из ввода отменяет сессию

### Что было подтверждено ревью

Сессия `bcast_text`/`pro_date` оставалась после `adm:home`; следующее обычное
сообщение администратора могло попасть в старый сценарий.

### Исправление

`AdminConsole` регистрирует **до всех остальных** message/callback-модулей:

1. `cancel_on_command` — для любой команды (`/menu`, `/admin`, `/start`,
   `/subscription`, `/grant` и т.д.) очищает сессию и возвращает
   `ContinueHandling`, чтобы команда продолжила обычную обработку;
2. `cancel_on_callback` — для любого callback в личном чате администратора
   очищает сессию и возвращает `ContinueHandling`;
3. `cancel_command` — `/cancel` очищает сессию и отвечает «Ввод отменён».

`app.py` теперь регистрирует `AdminConsole` **раньше** `ReferralUI`, `PublicUI`,
`BillingUI`, `GrowthAdmin` и остальных обработчиков; это важно, потому что
TeleBot останавливается на первом handler, если тот не вернул
`ContinueHandling`.

Также:

- любой `adm:` callback очищает сессию перед обработкой;
- неверный ввод (`ValueError`) сохраняет сессию только пока пользователь
  остаётся в этом сценарии; после `/menu`, `/admin`, `/cancel` или любого
  callback она удаляется;
- чужие пользователи/чаты не могут очистить сессию администратора.

Тесты:

- `test_cancel_clears_every_input_session_kind` (search/pro_date/bcast_text/
  pay_search);
- `test_menu_and_cancel_commands_clear_session` (`/menu`, `/admin`, `/cancel`);
- `test_invalid_input_keeps_session_only_while_in_scenario`;
- `test_non_admin_callback_does_not_clear_admin_session`;
- `test_admin_cancel_handlers_are_registered_before_public_ui` (проверяет
  порядок в `app.py`).

---

## 3. Проверки

| Проверка | Результат | Журнал |
|---|---|---|
| Тесты предложения после исправлений | **46 tests, OK** | `logs/proposal-tests-20261109.log` |
| Независимое воспроизведение **до** исправлений | forged → draft/running; session → true | `logs/review2-before-fix-20261109.json` |
| Независимое воспроизведение **после** исправлений | forged → draft/draft; session → false | `logs/review2-after-fix-20261109.json` |
| `git apply --check changes.patch` | **OK** | `logs/patch-check-20261109.log` |
| Тесты в отдельной копии после `git apply` | **46 tests, OK** | `logs/clean-patched-copy-20261109.log` |
| Релевантные существующие тесты | **OK** | `logs/existing-tests-20261109.log` |
| Предыдущие регрессии (exact/add, optout, 429) | сохранены, тесты входят в 46 | `logs/proposal-tests-20261109.log` |

Тесты запускались только на SQLite `:memory:` и AsyncMock; `app.py` не
импортировался. Реальный бот, сеть, платежи и хостинг не использовались.

---

## 4. Изменённые файлы предложения

- `admin_console.py` — `peek_nonce`, `_consume_broadcast`, привязка job/kind/
  version, отмена всех видов ввода, `/cancel`, generic cancel handlers;
- `admin_broadcast.py` — `version_of`/`draft_version`, атомарный start с
  expected_version, удаление с версией;
- `admin_store.py` — `peek_nonce`, `clear_session`;
- `app.py` (в `changes.patch`) — регистрация `AdminConsole` до ReferralUI/
  PublicUI;
- тесты — новые регрессии на подделку подтверждений и выход из ввода;
- `README.md`, `SELF_REVIEW.md`, `ADMIN_UX_COPY.md`;
- `review2_local_after_fix.py` — локальное воспроизведение после исправления;
- `logs/review2-after-fix-20261109.json` — фактические значения;
- `changes.patch` — перегенерирован и проверен.

---

## 5. Остаточные риски

1. Публичный opt-out рассылок по-прежнему отсутствует.
2. Ручной отзыв Pro не отменяет Stars auto-renew.
3. После реальной оплаты `exact` снимается, и снова видны бонус/реферал/gift;
   это выбранная семантика.
4. `broadcast_runtime` хранит глобальный 429 cooldown; для нескольких
   экземпляров нужен общий lease/лидер.
5. `admin_audit`/`broadcast_jobs` требуют решения по retention/privacy.
6. Рассылка — plain text до 3500 UTF-16 units; медиа/HTML/кнопки не входят.
7. `delete`/`test`/`start` используют хеш текста и аудитории; при изменении
   **только статуса** (например, параллельный запуск) операция всё равно
   проверяет статус в сервисе.

**Вывод:** оба дефекта review2 исправлены; подтверждения связаны с job/kind/
version, выходы из ввода очищают все виды сессий. Предложение остаётся
промежуточным и требует независимого ревью перед применением.
