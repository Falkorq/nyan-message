"""Private, short-lived card previews and explicit delivery to the requesting user."""
import asyncio
import json
import os
import re
import secrets
import time
from collections import OrderedDict
from datetime import datetime
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor

from aiohttp import web
from .analytics import MOSCOW, PERIODS, period_bounds
from .share_cards import METRICS, options, render_card
from .web_keys import ACTOR_KEY, OWNER_KEY, CACHE_VARIANT_KEY


def register_cards(app, repository, service, avatars, calculate, overview_data, filters):
    previews = OrderedDict()
    recent = {}
    pending = set()
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='share-cards')
    rendering = asyncio.Semaphore(2)
    bot_username = ''

    async def card_caption():
        nonlocal bot_username
        if not bot_username:
            name=getattr(getattr(service.bot,'user',None),'username',None) or os.getenv('BOT_USERNAME','').lstrip('@')
            if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_]{5,32}',name):
                try:
                    identity=await asyncio.wait_for(service.bot.get_me(),timeout=5)
                    name=getattr(identity,'username','')
                except Exception:
                    name=''
            if isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9_]{5,32}',name):
                bot_username=name
        return f'Мои итоги · <a href="https://t.me/{bot_username}">Nyan message</a>' if bot_username else 'Мои итоги · Nyan message'

    async def close(app):
        previews.clear()
        pool.shutdown(wait=False, cancel_futures=True)
    app.on_cleanup.append(close)

    def prune():
        now = time.monotonic()
        for key, card in list(previews.items()):
            if now-card['created'] > 300:
                del previews[key]
        for actor, stamp in list(recent.items()):
            if now-stamp > 60:
                del recent[actor]

    async def expire(app):
        async def sweep():
            while True:
                await asyncio.sleep(30)
                prune()
        task = asyncio.create_task(sweep(), name='expire-share-cards')
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    app.cleanup_ctx.append(expire)

    def policy(owner):
        accounts = tuple(sorted(repository.check_account(owner)))
        states = ()
        if repository.db.execute("SELECT 1 FROM sqlite_master WHERE name='account_state'").fetchone():
            states = tuple(tuple(row) for row in repository.db.execute(
                'SELECT account_id,collecting,erased_through FROM account_state WHERE owner_id=? ORDER BY account_id', (owner,)))
        return accounts, states, avatars._mt_allowed(owner)

    async def body(request):
        raw = bytearray()
        async for chunk in request.content.iter_chunked(2049):
            raw.extend(chunk)
            if len(raw) > 2048:
                raise web.HTTPRequestEntityTooLarge(max_size=2048, actual_size=len(raw))
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ValueError('card body') from None
        if not isinstance(result, dict):
            raise ValueError('card body')
        return result

    async def preview(request):
        prune()
        actor, owner = request[ACTOR_KEY], request[OWNER_KEY]
        period, account = filters(request)
        metric = request.query.get('metric', 'messages')
        chat_filter = request.query.get('chat')
        chat_filter = int(chat_filter) if chat_filter else None
        if metric not in METRICS:
            raise ValueError('card metric')
        config = options(await body(request))
        if config['template'] == 'summary':
            metric = 'messages'
        if actor in pending or time.monotonic()-recent.get(actor, -100) < 1:
            raise web.HTTPTooManyRequests(text='Подожди несколько секунд перед созданием следующей карточки.', headers={'Retry-After':'1'})
        pending.add(actor)
        recent[actor] = time.monotonic()
        before = policy(owner)
        try:
            # calculate's cache also distinguishes body-dependent template choices.
            request[CACHE_VARIANT_KEY] = ('card', metric, chat_filter)
            data = dict(await calculate(request, overview_data, owner, account, period, 0, '', metric, [], False, True, chat_filter))
            key = METRICS[metric][0]
            contacts = [dict(row) for row in data['chats'] if row[key] > 0 and (chat_filter is None or row['chat_id']==chat_filter)][:3 if config['template']=='summary' else 10]
            if chat_filter is not None:
                if not contacts:
                    raise web.HTTPNotFound(text='Для этого чата нет данных выбранного периода.')
            photos = {}
            missing = failed = 0
            if not config['hide_names'] and not config['hide_avatars']:
                photos, waiting, missing, failed = await avatars.collect(owner, contacts)
                if policy(owner) != before or repository.routes.get(actor) != owner:
                    raise web.HTTPConflict(text='Доступ или данные изменились. Создайте карточку заново.')
                if failed and not photos:
                    raise web.HTTPServiceUnavailable(text='Не удалось загрузить все аватарки из Telegram. Карточка не создана. Повтори позже или выбери «Без фотографий».',
                                                     headers={'Retry-After':'30'})
                if waiting:
                    return web.json_response({'state':'loading_avatars', 'loaded':len(photos)+missing,
                                              'total':len(contacts)}, status=202, headers={'Retry-After':'2'})
                # A transient download failure is not the same as Telegram
                # withholding a photo.  Keep the counts separate so the client
                # never tells the user that a retryable failure is final.
            now = int(time.time())
            start, end = period_bounds(period, now)
            label = PERIODS[period]
            if start is not None:
                label += ' · '+datetime.fromtimestamp(start,MOSCOW).strftime('%d.%m.%Y')+' — '+datetime.fromtimestamp(min(now,end-1),MOSCOW).strftime('%d.%m.%Y')
            else:
                label += ' · сохранённая история'
            data.update(contacts=contacts, metric=metric, period_label=label,
                        metric_title={'messages':'По числу сообщений','peer_messages':'По сообщениям собеседника',
                                      'voice':'По числу голосовых','voice_seconds':'По длительности голосовых',
                                      'deleted':'По удалениям у собеседника','own_deleted':'По твоим удалениям'}[metric],
                        scope_label=next((a['name'] for a in data['accounts'] if a['id']==account),'Все аккаунты'))
            try:
                await asyncio.wait_for(rendering.acquire(), 2.0)
            except TimeoutError:
                raise web.HTTPTooManyRequests(
                    text='Карточки сейчас создаются. Повтори через несколько секунд.',
                    headers={'Retry-After': '2'},
                )
            released = False
            try:
                future = asyncio.get_running_loop().run_in_executor(pool, render_card, data, config, photos)
                future.add_done_callback(lambda done: (rendering.release(), done.exception() if not done.cancelled() else None))
                released = True
                image = await asyncio.shield(future)
            except BaseException:
                if not released:
                    rendering.release()
                raise
            if policy(owner) != before or repository.routes.get(actor) != owner:
                raise web.HTTPConflict(text='Доступ или данные изменились. Создайте карточку заново.')
            for key, old in list(previews.items()):
                if old['actor']==actor:
                    del previews[key]
            while len(previews)>=16:
                previews.popitem(last=False)
            token = secrets.token_urlsafe(24)
            previews[token] = dict(actor=actor,owner=owner,policy=before,image=image,
                                   created=time.monotonic(),state='ready')
            return web.Response(body=image, content_type='image/png',
                                headers={'X-Card-Token':token,
                                         'X-Card-Missing-Avatars':str(missing),
                                         'X-Card-Failed-Avatars':str(failed)})
        finally:
            pending.discard(actor)

    async def send(request):
        prune()
        token = (await body(request)).get('token')
        if not isinstance(token, str) or len(token)>100:
            raise ValueError('card token')
        card = previews.get(token)
        if not card or card['actor']!=request[ACTOR_KEY] or card['owner']!=request[OWNER_KEY]:
            raise web.HTTPNotFound(text='Предпросмотр устарел. Создайте карточку заново.')
        if policy(request[OWNER_KEY]) != card['policy']:
            del previews[token]
            raise web.HTTPConflict(text='Доступ или данные изменились. Создайте карточку заново.')
        if card['state']=='sent':
            return web.json_response({'sent':True})
        if card['state']!='ready':
            raise web.HTTPConflict(text='Отправка уже началась. Проверь чат с ботом; при необходимости создай карточку заново.')
        if not service.bot:
            raise web.HTTPServiceUnavailable(text='Отправка через бота временно недоступна. Сохраните PNG.')
        caption=await card_caption()
        # Identity lookup may yield: revalidate permissions and token state afterwards.
        if previews.get(token) is not card or policy(request[OWNER_KEY]) != card['policy'] or repository.routes.get(request[ACTOR_KEY]) != card['owner']:
            raise web.HTTPConflict(text='Доступ или данные изменились. Создайте карточку заново.')
        if card['state']=='sent':return web.json_response({'sent':True})
        if card['state']!='ready':raise web.HTTPConflict(text='Отправка уже началась. Проверь чат с ботом.')
        # The recipient is always the authenticated actor, never a supplied chat ID.
        card['state']='sending'
        file = BytesIO(card['image'])
        file.name='nyan-message.png'
        try:
            await asyncio.wait_for(service.bot.send_photo(request[ACTOR_KEY],file,
                caption=caption,parse_mode='HTML'), timeout=30)
        except Exception:
            card['state']='uncertain'
            raise web.HTTPBadGateway(text='Не удалось подтвердить отправку. Проверь чат с ботом. PNG можно сохранить из предпросмотра.') from None
        card['state']='sent'
        return web.json_response({'sent':True})

    app.router.add_post('/api/cards/preview', preview)
    app.router.add_post('/api/cards/send', send)
