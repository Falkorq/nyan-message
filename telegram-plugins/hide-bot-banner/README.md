# Hide Bot Banner

Плагин для Telegram-клиентов на Android (exteraGram, AyuGram Full, exteraless, NimarkoGram) и на ПК (exDesktop), который скрывает панель **Chat Automation** — полосу управления бизнес-ботом в чате.

## Что именно скрывается

В чате, которым управляет подключённый бизнес-бот (Chat Automation), Telegram показывает сверху панель быстрых действий «бот управляет этим чатом».

- **Android** (`org.telegram.ui.ChatActivity`): `createBizBotButton()` (private void, без аргументов) создаёт `BusinessBotButton` (`bizBotButton`). Плагин подменяет этот метод на no-op, возвращающий `None`:
  - `ChatActivity` корректно обрабатывает `bizBotButton == null`;
  - `AnimatedLinearLayout.setViewVisible(null, ...)` сразу делает `return`;
  - панель не создаётся и не занимает место в чате.
- **exDesktop**: `HistoryView::BusinessBotStatus::show` показывает панель `BusinessBotStatus`. В exDesktop есть Xposed-алиас `AnimatedLinearLayout.setViewVisible` → `HistoryView::BusinessBotStatus::show` (`Telegram/SourceFiles/exd/python/exd_alias.py`). Плагин вешает хук на этот алиас и в `before_hooked_method` вызывает `param.setResult(None)` — показ панели отменяется.

Переписка, уведомления, сам бизнес-бот и остальные элементы интерфейса не затрагиваются — скрывается только панель управления в клиенте.

## Установка

Файл для установки — `hide_bot_banner.plugin` (байт-в-байт копия `hide_bot_banner.py`). Для exteraGram можно использовать и `hide_bot_banner.py`.

### exteraGram

1. Настройки → exteraGram Preferences → Плагины → включить движок плагинов (в некоторых сборках также включить режим разработчика на экране информации о плагинах).
2. Скачать `hide_bot_banner.plugin` и открыть его через exteraGram (либо положить `hide_bot_banner.py` в каталог плагинов приложения `files/plugins/hide_bot_banner.py`).
3. Включить плагин **Hide Bot Banner** в списке плагинов.
4. Открыть чат с подключённым бизнес-ботом — панель не появится.

### AyuGram

- Только **AyuGram Full APK**: в полной сборке есть встроенный движок плагинов.
- **AyuGram Lite плагины не поддерживает** — установить плагин в Lite невозможно.
- В Full: включить плагины в настройках AyuGram, открыть `hide_bot_banner.plugin` через AyuGram / импортировать и включить плагин.
- В части сборок AyuGram сообщают об отсутствии `hook_utils.get_method`. На этот случай плагин сначала пробует `get_method`, а затем Java-рефлексию `Class.forName("org.telegram.ui.ChatActivity").getDeclaredMethod("createBizBotButton")`; если и это недоступно — пишет предупреждение в лог и не падает. На живой сборке AyuGram не проверялось.

### exteraless

- При установке клиент запросит разрешение `hooks` (доступ к хукам) — его нужно подтвердить, иначе плагин не сможет подменить метод.
- После установки включить плагин и открыть чат с бизнес-ботом.

### NimarkoGram

- Установить `hide_bot_banner.plugin` как обычный плагин NimarkoGram (через менеджер плагинов или открыв файл клиентом) и включить его.

### exDesktop (ПК: Windows / Linux / macOS)

- Включить движок плагинов в настройках exDesktop и установить `hide_bot_banner.plugin`. exDesktop по умолчанию блокирует плагины из неизвестных источников — включите «Неизвестные источники» в настройках движка плагинов (или установите файл как доверенный).
- Плагин объявляет `__permissions__ = ["hooks"]`; подтвердить `hooks` при установке, если exDesktop запросит.
- Работает через Xposed-алиас `AnimatedLinearLayout.setViewVisible` → `HistoryView::BusinessBotStatus::show`, без неподдерживаемых Android-хуков.
- Статический анализатор совместимости exDesktop (`compat_scan.py`) не учитывает таблицу алиасов `exd_alias.TABLE`, поэтому может занизить оценку совместимости/показать предупреждение. На установку и работу хука это не влияет.
- Ограничение проверки: алиас подтверждён по исходникам exDesktop (`exd_alias.py`, `base_plugin.py`), но на живом exDesktop плагин не запускался. В сборках без алиаса движок вернёт `exd_unsupported` — плагин распознает это, очистит хук, напишет предупреждение в лог и не будет утверждать, что панель скрыта.

## Поведение

- **Определение платформы**: `client_utils.IS_DESKTOP` (в exDesktop равно `True`, в Android-клиентах атрибута нет). Внутренний модуль `exd_runtime` не импортируется.
- **Загрузка (`on_plugin_load`)**:
  - сначала снимается предыдущий хук, если он был (`_release_unhook`), затем `self._unhook = None`;
  - **Android**: метод `org.telegram.ui.ChatActivity.createBizBotButton` ищется через `hook_utils.get_method`; если его нет/вызов не удался — через Java-рефлексию `Class.forName` + `getDeclaredMethod` + `setAccessible(True)`; затем `self.hook_method(method, _CreateBizBotButtonReplacement())`; при неудаче — предупреждение в лог, плагин не падает, панель остаётся;
  - **exDesktop**: `self.hook_all_methods("org.telegram.ui.Components.AnimatedLinearLayout", "setViewVisible", _SuppressBizBotBarShow())`; пустой результат, исключение или handle с `exd_unsupported` считаются неудачей (с очисткой, если что-то установилось) и логируются предупреждением;
  - полученный handle сохраняется в `self._unhook`.
- **Замена**:
  - Android: `_CreateBizBotButtonReplacement(MethodReplacement).replace_hooked_method(param)` возвращает `None`;
  - exDesktop: `_SuppressBizBotBarShow(MethodHook).before_hooked_method(param)` вызывает `param.setResult(None)`.
- **Выгрузка (`on_plugin_unload`)**: если `self._unhook` установлен, вызывается `self.unhook_method(unhook)` ровно один раз, затем `_unhook` сбрасывается в `None`; повторная выгрузка безопасна.
- **Побочные эффекты**: нет сетевых запросов, файловых операций, `exec`/`eval`; заявлено только разрешение `hooks`. Метаданные без ограничений версии (`__app_version__`/`__sdk_version__`/`__desktop__` не заданы), чтобы файл ставился на Android 12.x–13.x и exDesktop 7.x.

## Проверка (чек-лист)

- [ ] В списке плагинов отображаются: **Hide Bot Banner**, версия `1.0.0`, автор `@Falkorq`, разрешение `hooks`.
- [ ] На Android при загрузке в логе есть сообщение об успешном хуке `ChatActivity.createBizBotButton()`.
- [ ] В чате с подключённым бизнес-ботом (Chat Automation) панель управления не отображается и не занимает место.
- [ ] В обычном чате без бизнес-бота интерфейс не изменился.
- [ ] После выгрузки плагина панель возвращается (сразу или после повторного открытия чата).
- [ ] На exDesktop в логе есть сообщение об успешном хуке алиаса `BusinessBotStatus::show`, панель не появляется; если в сборке нет алиаса — в логе предупреждение (`exd_unsupported`), плагин не падает и не пишет ложный успех.
- [ ] На exDesktop принят запрос про неизвестный источник (или включены «Неизвестные источники»); заниженный статический индикатор совместимости не мешает установке.
- [ ] На клиенте без метода/алиаса плагин не падает и пишет предупреждение в лог.
- [ ] В AyuGram Full (если `hook_utils.get_method` отсутствует) в логе успешный хук через рефлексию либо понятное предупреждение.
- [ ] Локально: `py_compile` для `.py`, `.plugin` и тестов, `python test_hide_bot_banner.py`, SHA-256 у `.py` и `.plugin` совпадают.

Статус проверки: пройдены только локальные автотесты на заглушках (`test_hide_bot_banner.py`, 22 теста); на реальных Android-клиентах и exDesktop плагин не запускался.

## Файлы

- `hide_bot_banner.py` — исходный код плагина (метаданные, ветки Android/exDesktop, хуки).
- `hide_bot_banner.plugin` — байт-в-байт копия `hide_bot_banner.py` для установки.
- `test_hide_bot_banner.py` — автотесты на стандартном `unittest` с заглушками `base_plugin`, `hook_utils`, `client_utils` (без реальной Java).
- `README.md` — этот файл.
