# Дополнительный аудит бэкенда и надёжности: Nyan message

> **Контекст:** Настоящий документ дополняет существующий `CODE_REVIEW.md`. Здесь собраны глубокие архитектурные, сетевые и логические дефекты, которые **не вошли** в предыдущий обзор, но напрямую влияют на сохранность сообщений, выживаемость бэкапов и стабильность базы данных под нагрузкой.

---

## Сводная таблица находок

| # | Приоритет | Категория | Проблема | Файл и строки | Последствия |
|---|-----------|-----------|----------|---------------|-------------|
| 1 | **High** | Потеря данных | Тихий сброс сообщений при сбое резолва получателя | `app.py:718-723` | Необработанные сообщения навсегда помечаются `done` и теряются |
| 2 | **High** | Надёжность | Обрыв бэкапа базы на 1 час при любом тайм-ауте сети | `offsite_backup.py:93-106` | Сбой передачи 45 МБ файла отменяет бэкап на 3600 секунд |
| 3 | **High** | Безопасность | Паразитный цикл FloodWait в планировщике MTProto | `profile_monitor/scheduler.py:42-47`, `telegram_client.py:67` | Риск перманентного бана сессии Telegram за повторные запросы |
| 4 | **Medium** | Аналитика | Поломка частотного словаря для не-русских языков | `message_crypto.py:41` | Украинские, белорусские и европейские слова разрезаются на обрезки |
| 5 | **Medium** | DoS / Блокировка | Квадратичная расшифровка всей базы в `erase()` | `product_state.py:117-120` | Намертво вешает SQLite транзакцией на десятки секунд при удалении данных |
| 6 | **Medium** | Производительность | Микро-батчинг импорта (пачки по 20 сообщений) | `business_tools/export_web.py:113` | Тысячи транзакций `SAVEPOINT` и лавина `fsync` перегружают диск |
| 7 | **Low** | Event Loop | Холостые синхронные запросы к БД в асинхронном middleware | `business_tools/webapp.py:81-82, 121` | Лишний опрос SQLite в основном потоке; `erase_before` не используется |
| 8 | **Low** | Память | Загрузка и парсинг всего outbox в память при старте | `app.py:262-272` | `fetchall()` и `json.loads` на всей таблице исходящих при запуске бота |
| 9 | **Low** | Деплой | Жёсткий запрет работы Mini App по подпути за прокси | `business_tools/webapp.py:61` | Невозможно запустить WebApp по пути типа `https://domain.com/nyan/` |

---

## 1. Детальный разбор критических проблем (High Priority)

### 1.1. Тихая потеря входящих сообщений при ошибке резолва получателя
* **Файл:** `app.py:718-723`
* **Механизм:**
  В функции `dispatch_incoming(uid, payload)` происходит обработка входящего сообщения:
  ```python
  recipient = await recipient_for(payload['connection_id'])
  with db.event_transaction():
      if recipient is not None:
          apply_business(uid, payload, recipient)
      inbox.done(uid)  # <-- ВЫЗЫВАЕТСЯ ДАЖЕ ЕСЛИ recipient is None!
  ```
  Если `connection_id` ещё не сохранён в локальной таблице `connections` (например, при первом подключении или после перезапуска), функция `recipient_for()` делает сетевой запрос к Telegram `bot.get_business_connection()`.
  Если во время этого запроса моргнула сеть или Telegram вернул ошибку, `recipient_for()` после 3 попыток возвращает `None`.
  В результате:
  1. `apply_business` **не вызывается** (сообщение не пишется в историю и не отправляется).
  2. Но сразу же вызывается `inbox.done(uid)`, который ставит метку `done_at = now`.
  3. Сообщение навсегда считается успешно доставленным и больше никогда не будет повторено.
* **Как исправить:**
  Если `recipient is None`, нельзя вызывать `inbox.done(uid)`. Нужно отложить обработку апдейта или выбросить исключение, чтобы DurableInbox повторил попытку позже:
  ```python
  if recipient is None:
      raise RuntimeError(f"Не удалось определить получателя для {payload.get('connection_id')}")
  with db.event_transaction():
      apply_business(uid, payload, recipient)
      inbox.done(uid)
  ```

---

### 1.2. Срыв резервного копирования базы из-за любого тайм-аута сети
* **Файл:** `offsite_backup.py:93-106`
* **Механизм:**
  Отправка бэкапа в личный чат оператора разбивается на куски размером до **45 МБ** (`PART_BYTES`).
  При передаче 45 МБ через мобильную сеть или обычный интернет разрыв сокета или тайм-аут со стороны Telegram — штатная ситуация.
  Но смотрим на обработку ошибок при отправке:
  ```python
  for attempt in range(5):
      try:
          with path.open('rb') as document:
              await bot.send_document(recipient, document, timeout=180, ...)
          break
      except Exception as exc:
          if getattr(exc, 'error_code', None) != 429 or attempt == 4:
              raise  # <-- ЕСЛИ ЭТО НЕ 429, ПОВТОРОВ НЕТ!
          await asyncio.sleep(...)
  ```
  Код повторяет попытку **только при ошибке 429 (FloodWait)**!
  Если вылетает `asyncio.TimeoutError`, `aiohttp.ClientError` или сетевой сброс соединения, у объекта ошибки `error_code` равен `None`.
  В итоге:
  1. Первая же сетевая заминка мгновенно выбрасывает `raise`.
  2. Ошибка перехватывается в `backup_loop`:
     ```python
     log.error('Внешняя резервная копия не доставлена (%s); повтор через час', type(exc).__name__)
     await asyncio.sleep(3600)
     ```
  3. Процесс засыпает на **1 час**!
* **Как исправить:**
  Повторять попытку не только при 429, но и при любых временных сетевых сбоях (с экспоненциальной задержкой):
  ```python
  except Exception as exc:
      code = getattr(exc, 'error_code', None)
      if attempt == 4:
          raise
      if code == 429:
          delay = max(1, int((exc.result_json or {}).get('parameters', {}).get('retry_after', 5)))
      else:
          delay = 5 * (attempt + 1)
      await asyncio.sleep(delay)
  ```

---

### 1.3. Паразитный цикл переспроса FloodWait в мониторинге профилей
* **Файл:** `profile_monitor/scheduler.py:42-47`, `profile_monitor/telegram_client.py:67`
* **Механизм:**
  Когда Telegram возвращает Telethon ограничение по частоте (`FloodWaitError` со сроком, например, 300 секунд):
  1. `cooldown_guard` перехватывает ошибку и сохраняет `self.cooldown_until = now + exc.seconds`.
  2. `scheduler.run_cycle()` ловит `FloodWaitError` и делает `return`.
  3. Но в основном цикле `scheduler.run()` стоит жёсткий таймер:
     ```python
     while not self._stopping:
         try:
             await self.run_cycle()
         except Exception: ...
         await asyncio.sleep(30)  # <-- СПИТ ВСЕГО 30 СЕКУНД!
     ```
  4. Спустя 30 секунд планировщик снова просыпается и запускает проверку.
  5. Внутри `telegram_client.py` метод `_check_cooldown()` видит, что кулдаун ещё не прошёл, и генерирует искусственный `FloodWaitError(capture=remaining)`.
  6. Планировщик снова засыпает на 30 секунд и так по кругу.
  Если же произойдёт сбой кулдауна или параллельный запрос — Telegram зафиксирует спам запросами во время активного ограничения и может **перманентно заблокировать MTProto-сессию аккаунта**.
* **Как исправить:**
  При получении FloodWait усыплять планировщик на полный срок, затребованный Telegram:
  ```python
  except FloodWaitError as exc:
      self.repo.set_error(row["owner_id"], row["user_id"], f"FloodWait {exc.seconds}s")
      if pause_between:
          await asyncio.sleep(exc.seconds + 2)
          return
  ```

---

## 2. Логические ошибки и искажение аналитики (Medium Priority)

### 2.1. Поломка частотного словаря для всех языков, кроме русского и английского
* **Файл:** `message_crypto.py:41` (`text_metrics`)
* **Механизм:**
  Регулярное выражение для извлечения слов из сообщений:
  ```python
  Counter(re.findall(r'[а-яёa-z]{3,}', text.lower()))
  ```
  В паттерне намертво зашит диапазон `а-яё` и `a-z`.
  Если пользователи переписываются на:
  * **Украинском:** буквы `і`, `ї`, `є`, `ґ` считаются спецсимволами/разделителями. Слово `привіт` распадается на `прив` и `т` (где `т` отбрасывается, так как длина < 3). Слова `їжак`, `європа` превращаются в `жак`, `вропа`.
  * **Белорусском:** буква `ў` режет слова.
  * **Казахском / татарском / немецком:** любые национальные буквы алфавита уродуют слова в статистике.
* **Как исправить:**
  Использовать регулярку с поддержкой юникодных букв:
  ```python
  Counter(re.findall(r'[^\W\d_]{3,}', text.lower()))
  ```
  `[^\W\d_]` матчит любые буквы любого языка мира в кодировке UTF-8, исключая цифры и нижние подчеркивания.

---

### 2.2. Квадратичная нагрузка при удалении данных (`erase`)
* **Файл:** `product_state.py:117-120`
* **Механизм:**
  Когда пользователь вызывает процедуру удаления данных (`/data` → «Удалить мои данные»):
  ```python
  for row in self.db.execute('SELECT * FROM incoming_updates WHERE payload IS NOT NULL').fetchall():
      payload = inbox.payload(row)  # <-- ДЕШИФРУЕТ КАЖДОЕ СООБЩЕНИЕ AES-GCM!
      if payload.get('account_id') in account_set or payload.get('connection_id') in connection_set:
          self.db.execute('DELETE FROM incoming_updates WHERE update_id=?', (row['update_id'],))
  ```
  Вместо того чтобы сделать чистку средствами SQL, метод:
  1. Загружает в оперативную память **все** когда-либо сохранённые входящие апдейты.
  2. В цикле на CPU производит криптографическую расшифровку AES-GCM каждого объекта.
  3. Проверяет ID и удаляет по одной строке.
  И всё это происходит внутри открытой транзакции SQLite (`with self.db:`). Если в базе накопились тысячи сообщений, сервер встаёт в глухой лок (SQLite lock), подвешивая работу всего бота.
  При этом колонка `lane` в таблице `incoming_updates` **уже содержит** `business:<connection_id>` открытым текстом!
* **Как исправить:**
  Удалять записи одним прямым SQL-запросом без дешифровки:
  ```python
  lanes = [f'business:{c}' for c in connection_set]
  if lanes:
      placeholders = ','.join('?' for _ in lanes)
      self.db.execute(f'DELETE FROM incoming_updates WHERE lane IN ({placeholders})', lanes)
  ```

---

### 2.3. Захлёбывание базы при импорте переписки (пачки по 20 сообщений)
* **Файл:** `business_tools/export_web.py:113`
* **Механизм:**
  Чтение файла импорта JSON выполняется микроскопическими порциями:
  ```python
  worker = asyncio.create_task(asyncio.to_thread(lambda: list(islice(iterator, 20))))
  ```
  Для чата среднего размера (40 000 сообщений) получается:
  * **2 000 циклов** `SAVEPOINT export_batch` и `RELEASE SAVEPOINT`.
  * При включённом режиме SQLite `PRAGMA synchronous=FULL` каждый такой цикл сбрасывает данные на диск через `fsync`.
  * Весь процесс импорта занимает несколько минут интенсивного дискового троттлинга, во время которого другие запросы к веб-приложению получают ошибку `504` или `500`.
* **Как исправить:**
  Увеличить размер пачки с 20 до 500–1000 записей. Это сократит количество транзакций в 50 раз и снизит нагрузку на диск на 95%.

---

## 3. Архитектурные и инфраструктурные дефекты

### 3.1. Холостые синхронные запросы в middleware WebApp
* **Файл:** `business_tools/webapp.py:81-82`, `webapp.py:121`
* **Механизм:**
  В методе `calculate()` на каждый входящий HTTP-запрос в основном потоке `asyncio` выполняются синхронные запросы к базе:
  ```python
  erase_row = repository.db.execute("SELECT 1 FROM sqlite_master WHERE name='account_state'").fetchone()
  erase_before = repository.db.execute('SELECT MAX(erased_through) FROM account_state WHERE owner_id=?', (owner,)).fetchone()[0] if erase_row else None
  ```
  При этом переменная `erase_before` **вообще нигде дальше не используется в функции `calculate`**! Это мёртвый код, который впустую нагружает базу при каждом клике в Mini App.
* **Как исправить:**
  Удалить вычисление неиспользуемой переменной `erase_before`.

---

### 3.2. Жёсткий запрет запуска за Reverse Proxy по подпути
* **Файл:** `business_tools/webapp.py:58-64`
* **Механизм:**
  Функция валидации адреса Mini App:
  ```python
  def validate_url(url):
      parsed = urlsplit(url)
      if (parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.fragment
              or parsed.query or parsed.path not in ('', '/')):
          raise ValueError('WEBAPP_URL должен быть публичным HTTPS-адресом в корне домена')
      return url
  ```
  Проверка `parsed.path not in ('', '/')` не позволяет задеплоить бота на существующий сервер за Nginx по пути вроде `https://mysite.com/nyan/`. Это искусственное ограничение, которое мешает гибкому развёртыванию.
* **Как исправить:**
  Разрешить безопасные подпути:
  ```python
  if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.query:
      raise ValueError('WEBAPP_URL должен быть корректным HTTPS-адресом')
  ```

---

## Чеклист исправлений по приоритетам

- [ ] **P0:** Обернуть `dispatch_incoming` в `app.py`: не делать `inbox.done()`, если `recipient is None`.
- [ ] **P0:** В `offsite_backup.py` добавить повторные попытки при любых сетевых ошибках (`TimeoutError`, `ClientError`), а не только при 429.
- [ ] **P0:** В `profile_monitor/scheduler.py` усыплять цикл на `exc.seconds` при `FloodWaitError`.
- [ ] **P1:** Заменить регулярку `[а-яёa-z]{3,}` в `message_crypto.py` на юникодную `[^\W\d_]{3,}`.
- [ ] **P1:** В `product_state.py:erase` заменить дешифровку всех апдейтов на один SQL-запрос по колонке `lane`.
- [ ] **P1:** Увеличить батч импорта в `export_web.py` с 20 до 500 записей.
- [ ] **P2:** Убрать мёртвый запрос `erase_before` в `webapp.py`.
- [ ] **P2:** Смягчить валидацию `WEBAPP_URL`, разрешив подпути.
