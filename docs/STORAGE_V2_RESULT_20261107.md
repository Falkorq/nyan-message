# Storage v2 · результат миграции · 7 ноября 2026

Исходные данные (локальная копия с сервера):

- `messages.sqlite3` — 823,7 МБ, ключ старого формата;
- `messages.decrypted.sqlite3` — 550 МБ;
- 166 745 сообщений;
- 168 870 версий архива (`message` 167 064, `edit` 1 482, `delete` 324);
- 490 085 строк detailed-статистики;
- 799 662 строк частых слов;
- 294 068 импортированных строк;
- 19 пользователей.

## Результат

- Новый файл: `migration/messages.v2c.sqlite3` — **374,6 МБ** (357,2 МиБ по `db_size_report`);
- сообщений после retention 30 дней: **138 805**;
- архивных версий после 20 дней: **1 806** (только `edit`/`delete`);
- detailed-статистика сохранена: **490 085** строк;
- `quick_check`: ok;
- новый ключ: `migration/new2.key` (содержимое не печатать);
- новый `erasure-guard.aes`: `migration/erasure-guard.aes`;
- старый ключ отклоняется новым файлом, новый открывает.

Сжатие `messages`: 96,9 МБ payload → 45,5 МБ BLOB; архив с 96,4 МБ → 0,7 МБ
за счёт удаления начальных копий. Файл уменьшился с 823,7 МБ до 374,6 МБ
(**−54,5%**) при сохранении всей detailed-статистики на 600 дней.

Проверки: `574` unittest OK (`outputs/ux-v23-final-tests.log`); браузерные
проверки на 320/360/390/480/1100 px — `tests/browser_m3_fixes.py`,
`tests/browser_m3_tabs.py`, `tests/browser_m3_pro_sheet.py`,
`tests/browser_m3_wide.py`, `tests/browser_archive.py` и
`tests/browser_pro_onboarding.py` пройдены; `quick_check` ok; 50/50
выборочных сообщений совпали с исходной расшифрованной копией.

Пакет кода: `nyan-message-hosting-storage-v2-m3-final-20261108.zip`
(30 431 436 байт, SHA-256
`147983f13e089cae9960d22e65a5aad0d6745295c8ed146ac2aff7ad47d6979f`).

## Деплой

1. Остановить сервер в Pterodactyl.
2. Сохранить старые `messages.sqlite3`, `messages.sqlite3-wal/-shm`,
   `erasure-guard.aes`, `.env`.
3. Загрузить код из `nyan-message-hosting-storage-v2-m3-final-20261108.zip`.
4. Заменить базу на `migration/messages.v2c.sqlite3` → `messages.sqlite3`.
5. Заменить `erasure-guard.aes` на новый.
6. В `.env` заменить `MESSAGE_ENCRYPTION_KEY` на содержимое
   `migration/new2.key` (одна строка, без кавычек).
7. Запустить, проверить `/status`, статистику, архив, уведомление о правке
   и удалении.
8. После проверки удалить с сервера `messages.search.sqlite3` и любые
   расшифрованные копии. Старую базу не оставлять на сервере: старый ключ
   засветился в переписке.

## Важно

- Новая база уже ужата по 30/20 дням; maintenance не должен удалить
  detailed-статистику раньше 600 дней.
- `messages.decrypted.sqlite3` и `messages.search.sqlite3` содержат тексты
  в открытом виде. После успешной проверки их нужно удалить.
- При повторной миграции сначала остановить бота и снять свежий снимок:
  данные, пришедшие после этой копии, иначе потеряются.
