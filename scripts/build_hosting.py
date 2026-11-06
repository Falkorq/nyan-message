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
from urllib.parse import urlsplit, unquote
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
ASSET_EXTENSIONS={'.py','.js','.css','.html','.svg','.ttf','.otf','.woff','.woff2','.png','.jpg','.jpeg','.webp','.txt'}


class References(HTMLParser):
    def __init__(self):
        super().__init__();self.urls=[]

    def handle_starttag(self,tag,attrs):
        if tag in ('script','link','img'):
            self.urls.extend(value for key,value in attrs if key in ('src','href') and value)


def digest(data):return hashlib.sha256(data).hexdigest()


def instruction(archive,release_date):
    return f'''# Обновление Nyan message · {release_date}

Архив: `{archive}`. Это полный текущий код для обновления существующего
хостинга: `app.py` находится в корне, папки модулей и ресурсов сохранены.
Включены изменения первого запуска, Free/Pro, подписки, уведомлений,
аватарок, архива, истории профилей и аналитики интереса к Pro.

В архиве нет `.env`, баз SQLite и WAL/SHM, ключей, Telegram-сессий,
пользовательских фото, резервных копий, тестов и локальных отчётов.
`test_subscription_ui.py` включён намеренно: это используемая приложением
панель тестового тарифа, доступ к которой проверяется сервером.

1. Остановите существующий бот. Сохраните резервную копию рабочего каталога,
   `.env`, базы с её WAL/SHM, текущего `erasure-guard.aes` и Telegram-сессии.
2. Распакуйте содержимое архива в каталог существующего `app.py` с заменой
   файлов кода и ресурсов. Рабочие `.env`, базу, профильные данные и журнал
   удалений оставьте на месте. Существующий ключ шифрования не меняйте и
   генератор ключей при обновлении не запускайте.
3. Обновите зависимости: `python -m pip install -r requirements.txt`.
4. Сохраните существующие адреса, порты, сертификаты, права и платёжные
   настройки. Проверьте корректный `BOT_USERNAME` и текущий `WEBAPP_URL`:
   они используются для переходов из Mini App в вашего бота.
5. Запустите прежней командой `python app.py` либо оставьте `PY_FILE=app.py`
   в панели хостинга. Изменения схемы выполняются приложением автоматически.
   Не запускайте второй экземпляр с тем же токеном.
6. Полностью закройте и заново откройте Mini App. Версия локальных CSS/JS —
   `20261027-journey`; загружать нужно всю папку `business_tools/web` и все
   Python-модули, включая новый `business_tools/web_engagement.py`.
7. На тестовом аккаунте проверьте `/start`, `/connect`, `/check`, `/status`,
   уведомления о правке и удалении, Free/Pro, архив, срок подписки и переход
   к боту с закрытием Mini App. У подключения сохранён диплинк
   `tg://settings/edit_profile` и подпись «Изменить профиль Telegram».

Для СБП через Platega задайте PLATEGA_PAYMENTS_ENABLED=1, PLATEGA_MERCHANT_ID
и PLATEGA_SECRET. В кабинете Platega укажите HTTPS callback:
WEBAPP_URL/payments/webhooks/platega. Покупка даёт 30 дней Pro, без автосписаний.
Без включения провайдера СБП отображается информационно. Цена и доступные
способы определяются конфигурацией сервера; настройка описана в документации проекта.
Нативные действия Telegram Android/iOS и реальные платежи требуют проверки
на хостинге; синтетические локальные проверки их не подтверждают.

`RELEASE_MANIFEST.json` содержит размер и SHA-256 каждого включённого файла.
Файл `.sha256` рядом с ZIP содержит контрольную сумму всего архива.
Сборка архива сама по себе не запускает бот, миграции или деплой.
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

    selected=list(ROOT.glob('*.py'))+[ROOT/'requirements.txt',ROOT/'banner.jpg']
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
        if path.suffix=='.py':ast.parse(data.decode('utf-8-sig'),filename=name)
        content[name]=data;source_hashes[name]=digest(data)
    for name in ('app.py','requirements.txt','test_subscription_ui.py','business_tools/web_engagement.py','business_tools/web_preferences.py','business_tools/web/material.js'):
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
        content['HOSTING_UPDATE.md']=instruction(output.name,args.release_date.isoformat()).encode('utf-8')
        manifest={'release_date':args.release_date.isoformat(),'entrypoint':'app.py','static_version':'20261027-journey',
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
