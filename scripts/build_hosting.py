"""Package the current runtime tree without importing the bot or reading .env."""
import argparse
import ast
from datetime import date
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import re
import stat
from urllib.parse import urlsplit, unquote, parse_qs
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
ASSET_EXTENSIONS={'.py','.js','.css','.html','.svg','.ttf','.otf','.woff','.woff2','.png','.jpg','.jpeg','.webp','.txt','.json'}


class References(HTMLParser):
    def __init__(self):
        super().__init__();self.urls=[]

    def handle_starttag(self,tag,attrs):
        if tag in ('script','link','img'):
            self.urls.extend(value for key,value in attrs if key in ('src','href') and value)


def digest(data):return hashlib.sha256(data).hexdigest()


def instruction(archive,release_date,static_version):
    return f'''# Обновление Nyan message · {release_date}

Архив: `{archive}`. Полный текущий код для обновления существующего
приложения: `app.py` лежит в корне, папки модулей и ресурсов сохранены.
Версия статических CSS/JS: `{static_version}`.

Включено исправление импорта истории от 13 ноября 2026: записи
`unsupported`, для которых Telegram не сохранил автора, время и содержимое,
пропускаются при проверке и импорте. Остальные сообщения добавляются,
а число пропущенных записей видно до подтверждения и после завершения.
После обновления нажми «Настройки → Оформление → Перезагрузить приложение»,
чтобы обновить кеш import.js. Повторная загрузка не считает сообщения дважды.

Минимум: Python 3.11. Проверены Python 3.11.16 и 3.14.4.
Полировка Mini App: архив читает все доступные сохранённые сообщения,
включая обычные, и показывает их лентой с правками/удалениями и историей.
Это чтение существующих зашифрованных данных, не восстановление уже удалённых
retention записей и не импорт текстов из статистики. Старый JSONL экспорт
остаётся журналом событий. Для поиска используются продолжаемые страницы
с общим бюджетом расшифровок. Исправлена первая загрузка доступных аватарок.
В статистике сохранены переключатели и кеш соответствующего чата/периода/
автора, чтобы повторное открытие не очищало весь экран. Сетка метрик,
главное число и контраст упорядочены; обычная строка счётчика под «Чаты»
удалена. Период экспорта выбирается списком, PNG содержит фирменный логотип.
Для этой версии обязательны polish.css, archive_feed.py и оба PNG логотипа.
В /admin добавлены пользователи, ручное управление сроком Pro и рассылки.
Доступ — только настроенным администраторам в личном чате. Ручной отзыв
Pro не отменяет автосписание Stars. Новая оплата снимает exact-ограничение,
после чего учитываются сохранённые бонусы и пожизненный доступ.
Рассылка: обычный текст, предпросмотр, подтверждение версии, аудитория,
пауза/отмена и прогресс. Неопределённый результат не повторяется автоматически.
Отказ от новостей доступен пользователю в /notifications и не влияет на
уведомления о переписке. Запускай один экземпляр приложения с этой БД.
Служебные таблицы создаются автоматически; SQL вручную применять не нужно.
Исправлены область аккаунта, поиск, фильтры, страницы и экспорт архива,
гонки профилей, копирование частичных дней, восстановление worker оплаты,
порционная очистка/backfill и адресное удаление входящей очереди.
D5 Wrapped сохраняет все аккаунты и всю известную историю, включая импорт.
Отложенные пользователем F1 (поддельный импорт), F2/F4 (Stars) не исправлены.
В сборке с брендингом добавлены фирменный логотип, прозрачный логотип
первой загрузки и новая аватарка в иконках и шапках. Первая загрузка без
искусственной задержки; при ошибке остаются доступными повтор и помощь.
У логотипа и загрузки нет отдельных цветных подложек; вариант начертания
выбирается по светлой/тёмной теме, чтобы логотип оставался читаемым.
Ссылки новых кнопок бота содержат app_version. В «Настройки → Оформление»
добавлена «Перезагрузить приложение»: документ и основные JS/CSS получают
новый ключ кеша, оформление и sessionStorage сохраняются. HTML отдаётся
с no-store и без условного 304. Старые сообщения и URL, заданный вручную
в BotFather, сами не меняются — при необходимости укажи адрес
`https://ТВОЙ-ДОМЕН/?app_version={static_version}` в настройках кнопки Mini App.
WEBAPP_URL в .env оставь корневым адресом без query-параметров.
Период аналитики теперь сгруппирован с действиями заголовка, сортировка и
период списка чатов занимают равные колонки. У сегментированных переключателей
остаётся один движущийся индикатор без второго ripple при удержании.
Геометрия строк проверена длительным нажатием мышью и касанием, включая
отмену движения пальцем, обычную/сокращённую/выключенную анимацию.
Отдельно исправлен конфликт min-height: средние строки раньше имели 88 px,
а :active переключал их на 76 px. Устаревшие размеры удалены; первая,
средняя, последняя и единственная строки используют общий размер без
изменения при нажатии. Компактная плотность сохраняется.
Оригинал фирменной аватарки: `assets/branding/nyan-message-avatar.png`.
Это не меняет фото самого Telegram-бота: его при необходимости установи
отдельно через BotFather. Сборка не обращается к Telegram.

Баннеры меню, возможностей Pro, приглашений и помощи целиком созданы imagegen
по образцу пользователя, включая шрифты и композицию. Арты Ваниллы
использованы как входные изображения. Готовые PNG установлены без SVG-сборки
и без наложения текста после генерации. Статусы, настройки, оплата, данные, списки профилей и
служебные экраны работают текстом. Старая декоративная картинка удаляется
при переходе к текстовому экрану после успешной отправки нового сообщения.
Реальные версии фото профилей и вложения уведомлений сохранены.
connect.jpg остаётся отдельной инструкцией со скриншотами Telegram.
Оформление бота использует только TgAndroidIcons: общий конструктор
кнопок и публичный каталог ID включены в релиз. При отказе Telegram
иконки убираются целиком, обычные декоративные эмодзи не подставляются.
Команда /menu — первая в новом меню; /help открывает помощь. Внутренние
разделы имеют возврат в меню, заголовки и важные статусы выделены жирным.
Список команд обновится при обычном запуске после установки этого архива:
общий список, список личных чатов и его русская локализация. Ограничения
setMyCommands не останавливают бот. /status открывает пользовательский экран.

В архиве нет `.env`, баз SQLite, WAL/SHM, ключей, Telegram-сессий,
пользовательских фото, резервных копий и локальных тестов/отчётов.
`test_subscription_ui.py` включён намеренно: приложение импортирует эту
панель управления тестовым тарифом; доступ ограничен сервером.

1. Останови бот и сохрани резервную копию прежнего кода, существующей базы,
   `.env`, актуального `erasure-guard.aes` и Telegram-сессии, если она есть.
2. Распакуй содержимое ZIP в каталог текущего `app.py` с заменой файлов кода.
   Сохрани рабочие `.env`, базу, журнал удалений, сессию и `profile_data`.
   Ключ шифрования не меняется. При первом запуске автоматически добавятся
   индексы времени, generation профилей, область inbox и происхождение seed.
   Создание индексов блокирует запись; на большой базе первый запуск может
   занять заметное время. Старый inbox аутентифицируется порциями по 50:
   это однократная синхронная миграция ДО включения приёма. При повреждённом
   payload запуск остановится; нужно сохранить базу и устранить ошибку,
   не очищать очередь и не помечать миграцию успешно завершённой вручную.
   Если хостинг ещё не перешёл на storage v2, выполни миграцию отдельно по
   инструкции; сам процесс запуска `app.py` не запускает офлайн-миграцию
   автоматически (корневые утилиты входят в пакет, но вызываются вручную).
3. Обнови зависимости штатным способом панели или командой
   `python -m pip install -r requirements.txt -c requirements-tested-311.txt`.
   В constraints записаны версии полного прогона на Python 3.11.16.
   Не запускай этот релиз на Python 3.10: ранняя проверка его отклонит.
4. Сохрани текущие порты, сертификаты, платёжные настройки, `DB_PATH`,
   `MESSAGE_ENCRYPTION_KEY`, `BOT_USERNAME` и `WEBAPP_URL`.
5. Запусти прежней командой `python app.py` (`PY_FILE=app.py` в панели).
   Второй экземпляр с тем же токеном одновременно не запускай.
6. Полностью закрой и заново открой Mini App, чтобы получить новые CSS/JS.
7. На тестовом аккаунте проверь `/status`, правку/удаление сообщения,
   настройки уведомлений, вкладки аналитики, архив и `/#cards/all`.
   Wrapped открывает все аккаунты за всё время; для Free показываются
   условия Pro. Старые D1 и quiet7 больше не отправляются.

Настройки тарифов, стоимости и платёжных провайдеров этим релизом не меняются.
Копирование истории остаётся автоматическим. Старые непересекающиеся
подробные строки переносятся; агрегаты без точных исходных строк не
складываются, состояние partial видно в API и пояснении учёта. Частоты слов
при пересечении истории могут быть неполными. Полный первоначальный перенос
в пустой чат сохраняет доступный снимок слов; позднее дополнение истории
не выдаёт этот снимок за обновлённый полный словарь.

Откат после запуска: остановить приложение, восстановить согласованный
снимок кода И базы до миграций, рабочий ключ и самый свежий erasure-guard.aes.
Не откатывать схему одной заменой Python-файлов. События после резервной
копии могут потребовать отдельного восстановления; offset и очереди
должны соответствовать возвращаемому снимку. Сначала проверить копию
изолированно. Свежий журнал стираний обязателен, чтобы не вернуть удалённое.
Настоящие Telegram WebView и платежи нужно проверить после обновления:
локальные изолированные проверки не подтверждают их работу на хостинге.

`RELEASE_MANIFEST.json` содержит размеры и SHA-256 включённых файлов.
Рядом с ZIP находится `.sha256` с контрольной суммой всего архива.
Упаковщик проверяет синтаксис Python, ресурсы HTML/CSS, целостность ZIP,
контрольные суммы и неизменность исходников во время сборки.
Сборка не запускает бот, миграции и деплой.
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-date',required=True,type=date.fromisoformat)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--runtime-only',action='store_true',help='Omit generated documentation and release manifest')
    args=parser.parse_args()
    output=args.output or ROOT/f'nyan-message-hosting-ux-retention-{args.release_date:%Y%m%d}.zip'
    if not output.is_absolute():output=ROOT/output
    if output.exists() or output.with_suffix(output.suffix+'.sha256').exists():
        raise FileExistsError('Release output already exists; choose a new name.')

    selected=list(ROOT.glob('*.py'))+[ROOT/'requirements.txt',ROOT/'requirements-tested-311.txt',ROOT/'banner.jpg']
    for directory in ('business_tools','profile_monitor','assets'):
        selected.extend(p for p in (ROOT/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix.lower() in ASSET_EXTENSIONS)
    content={};source_hashes={}
    for path in sorted(selected):
        if not path.resolve().is_relative_to(ROOT):raise ValueError('Source is outside the project')
        name=path.relative_to(ROOT).as_posix();data=path.read_bytes()
        if path.suffix.lower() in {'.py','.js','.css','.html','.svg','.txt'}:
            text=data.decode('utf-8-sig')
            if re.search(r'\b\d{6,12}:[A-Za-z0-9_-]{30,}\b|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',text):
                raise ValueError('Credential pattern in '+name)
        if path.suffix=='.py':ast.parse(data.decode('utf-8-sig'),filename=name,feature_version=(3,11))
        content[name]=data;source_hashes[name]=digest(data)
    for name in ('business_tools/chat_export.py','business_tools/export_import.py','business_tools/export_web.py','business_tools/web/import.js','business_tools/archive_feed.py','business_tools/web/polish.css','assets/branding/nyan-message-logo-dark.png','assets/branding/nyan-message-logo-light.png','admin_console.py','admin_store.py','admin_broadcast.py','admin_texts.py','app.py','runtime_version.py','storage_maintenance.py','mini_app_links.py','ui_messages.py','bot_design.py','requirements.txt','requirements-tested-311.txt','test_subscription_ui.py','business_tools/web_engagement.py','business_tools/web_preferences.py','business_tools/web/material.js',
                 'assets/banners/menu.png','assets/banners/pro.png','assets/banners/referrals.png','assets/banners/help.png','assets/banners/connect.jpg','assets/emoji/TgAndroidIcons.json',
                 'assets/branding/nyan-message-avatar.png','business_tools/web/nyan-message-logo.svg',
                 'business_tools/web/nyan-message-logo-light.svg',
                 'assets/branding/nyan-message-wordmark-card-dark.png',
                 'assets/branding/nyan-message-wordmark-card-light.png',
                 'business_tools/web/nyan-message-splash-mobile.svg','business_tools/web/nyan-message-splash-desktop.svg',
                 'notification_digest.py','notification_unseen.py','notification_content.py','notification_health.py','notification_capabilities.py',
                 'notification_storm.py','notification_actions.py','lifecycle_engagement.py','lifecycle_metrics.py','product_copy.py','product_status.py',
                 'business_tools/emoji_media.py','business_tools/web_onboarding.py','business_tools/seed_history.py',
                 'business_tools/web_keys.py','payment_bot.py','web_auth.py','site_pages.py',
                 'business_tools/web/landing.css','business_tools/web/landing.js','business_tools/web/site_app.js',
                 'business_tools/web/lottie_light.min.js','business_tools/web/lottie-LICENSE.txt'):
        if name not in content:raise ValueError('Required runtime file missing: '+name)

    # Validate the actual HTML references and CSS fonts shipped in this snapshot.
    for name,data in content.items():
        if name.startswith('business_tools/web/') and name.endswith('.html'):
            parsed=References();parsed.feed(data.decode('utf-8'))
            for url in parsed.urls:
                target=urlsplit(url)
                if target.scheme or not target.path:continue
                file='business_tools/web/'+unquote(target.path.lstrip('/'))
                if file not in content:raise ValueError('Missing web resource: '+file)
        if name.startswith('business_tools/web/') and name.endswith('.css'):
            for url in re.findall(r'url\([\'"]?([^\)\'\"]+)',data.decode('utf-8')):
                if url.startswith(('data:','http:','https:','#')):continue
                file='business_tools/web/'+urlsplit(url).path.lstrip('/')
                if file not in content:raise ValueError('Missing CSS asset: '+file)

    if not args.runtime_only:
        index=References();index.feed(content['business_tools/web/index.html'].decode('utf-8'))
        versions={parse_qs(urlsplit(url).query)['v'][0] for url in index.urls
                  if not urlsplit(url).scheme and 'v' in parse_qs(urlsplit(url).query)}
        if len(versions)!=1:raise ValueError('Web resources must share one version')
        static_version=versions.pop()
        content['HOSTING_UPDATE.md']=instruction(output.name,args.release_date.isoformat(),static_version).encode('utf-8')
        manifest={'release_date':args.release_date.isoformat(),'entrypoint':'app.py','python_requires':'>=3.11','static_version':static_version,
            'files':{name:{'bytes':len(data),'sha256':digest(data)} for name,data in sorted(content.items())}}
        content['RELEASE_MANIFEST.json']=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    if len({name.casefold() for name in content})!=len(content):raise ValueError('Duplicate archive names')
    for name in content:
        path=PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or ':' in name or '\\' in name:raise ValueError('Unsafe archive path')
        if any(part.startswith('.') or part in ('tests','outputs','profile_data','__pycache__','backups','ssl') for part in path.parts):
            raise ValueError('Private or development file selected')
    with ZipFile(output,'x',compression=ZIP_DEFLATED,compresslevel=9) as archive:
        for name,data in sorted(content.items()):
            info=ZipInfo(name,date_time=(args.release_date.year,args.release_date.month,args.release_date.day,0,0,0))
            info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16
            archive.writestr(info,data,compress_type=ZIP_DEFLATED,compresslevel=9)
    with ZipFile(output) as archive:
        if archive.testzip() is not None:raise ValueError('ZIP integrity check failed')
        if set(archive.namelist())!=set(content):raise ValueError('ZIP contents do not match the snapshot')
        for name,data in content.items():
            if digest(archive.read(name))!=digest(data):raise ValueError('ZIP member checksum mismatch')
    for name,expected in source_hashes.items():
        if digest((ROOT/name).read_bytes())!=expected:raise ValueError('Source changed during packaging: '+name)
    checksum=digest(output.read_bytes())
    output.with_suffix(output.suffix+'.sha256').write_text(checksum+'  '+output.name+'\n',encoding='ascii')
    print(json.dumps({'archive':str(output),'bytes':output.stat().st_size,'entries':len(content),
        'sha256':checksum,'checks':['Python syntax','HTML and CSS resources','ZIP CRC','all member SHA-256','unchanged source snapshot','private file exclusion']},ensure_ascii=False))


if __name__=='__main__':main()
