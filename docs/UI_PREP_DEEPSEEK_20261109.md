# Подготовка UI-предложения DeepSeek, 9 ноября 2026

Рабочий код не изменялся. Патчи в рабочее дерево не применялись. Настоящий
бот, Telegram API, платежи, хостинг, `.env`, рабочая база, сессии и backups не
запускались и не читались.

## Результат

Предложение лежит в `outputs/deepseek-ui-proposal/`.

- `archive.patch`: backend-патч объединённой ленты архива.
- `avatars.patch`: отдельный патч холодной загрузки фото.
- `changes.patch`: оба патча подряд.
- `files/business_tools/archive_feed.py`: новый модуль ленты.
- `files/tests/test_archive_feed.py` и
  `files/tests/test_avatar_cold_start.py`: новые регрессии.
- `UI_AUDIT.md`, `COLOR_A11Y.md`, `COPY.md`, `MOTION_STATES.md`,
  `TEST_MATRIX.md`, `ARCHIVE_DATA_MAP.md`, `REPORT.md`.
- `logs/`: команды, версии, exit codes и фактические журналы.

## Причины

Архив показывает журнал правок и удалений, потому что
`MessageArchive.record` пропускает `kind='message'`, а `query` и `chats`
читают только `archive_messages` и `archive_versions`. Новая лента читает
`messages` как текущие тела и архивные версии как историю. Одно сообщение
показывается один раз, текущий текст и старые версии различимы, поиск,
фильтры, пагинация и owner/account/chat сохранены.

Фото на экране проверяло только `avatar_account_id` одного аккаунта. Если у
объединённого контакта фото было в кеше другого своего аккаунта, экран его не
запрашивал. В карточке `missing += failed` смешивало временную ошибку с
отсутствием фото. Патч добавляет поиск по своим аккаунтам, разделяет
`none`, `forbidden`, `retry`, `busy` и `pending`, а также не публикует
устаревший ответ после смены экрана, периода или аккаунта.

## Проверки

В отдельной копии исходников, после применения патчей:

```text
python -m pytest tests -q --ignore=tests/browser_ui_completion.py --ignore=tests/browser_fixture.py
703 passed, 38 subtests passed, 5 warnings in 79.50s
exit 0
```

Новые точечные тесты: `23 passed`, exit 0. Синтетический браузерный фикстур:
`first-open-202-then-200`, `final-absence-distinct`,
`stale-response-not-published`, без page errors. Доступность: цели 44 px,
фокус 2 px с offset 3 px, у группы фильтров архива нет `role` и `aria-label`.
Контраст: текст проходит, границы и выбранные состояния дают 1.04-2.00:1 при
пороге 3:1.

Полные команды и журналы: `outputs/deepseek-ui-proposal/logs/commands.txt`,
`pytest-full.log`, `browser-avatar.json`, `browser-a11y.json`,
`contrast-declared.txt`, `contrast-rendered-light.json`,
`contrast-rendered-dark.json`, `environment.txt`.

## Скиллы

| Скилл | Конкретный результат |
|---|---|
| accessibility | Найдена группа фильтров без доступного имени; проверены цели 44 px, фокус и reduced motion |
| better-ui | Найдено противоречие правил кнопки возврата; предложен один контрол для сегментов; press-scale на строках не возвращался |
| audit-ai-design-slop | 8 корневых находок по 15 скриншотам, с классами quality defect и slop pattern, без процента ИИ |
| better-colors | 150 декларированных пар и rendered-измерения в двух темах; текст проходит, границы нет |
| better-writing | Строки «до → после» для архива, фильтров, ошибок и фото; исправлены ложное «нет фото» и смешанное «вы/ты» |
| humanize | Финальная редактура отчётов, без выдуманных фактов и рекламных оценок |
| ui-ux-pro-max | Подтверждены требования к фокусу, состояниям и стабильной загрузке |
| frontend-design | Новый лендинг и редизайн не делались; использованы только иерархия и restraint |
| webapp-testing | Playwright на синтетическом фикстуре: 202→200, отсутствие, устаревший ответ, фокус и контраст |

## Ограничения

- Настоящий Telegram WebView, реальные фото и нативные safe areas не
  проверялись.
- Визуальная лента, сетка, контраст и motion остаются планом. В рабочем коде
  они не применялись.
- Поиск по истории ограничен 100 версиями на сообщение и сообщает
  `search_truncated`.
- Полный набор запускался на Python 3.14.4, а проект имеет
  `requirements-tested-311.txt`. Это ограничение среды.
- По unit-тестам нельзя объявлять решение готовым к продакшену. Нужна
  независимая проверка патчей и реального браузера.
