"""Archive endpoints share the Mini App's signed-user and Pro checks."""
from aiohttp import web
import os
import asyncio
import time
from message_archive import MessageArchive
from .archive_feed import feed_chats as logical_feed_chats
from .archive_feed import feed_page as logical_feed_page
from .emoji_media import decode_emoji, MAX_EMOJI_BYTES
from .web_keys import OWNER_KEY


def register_archive(app, repository, calculate, bot=None):
    cipher=repository.message_cipher
    emoji_cache={}
    emoji_slots=asyncio.Semaphore(4)

    def remember(key,data=None,mime=None,repaint=False):
        while emoji_cache and (len(emoji_cache)>=256 or sum(len(v[1] or b'') for v in emoji_cache.values())+len(data or b'')>16*1024*1024):
            emoji_cache.pop(next(iter(emoji_cache)))
        emoji_cache[key]=(time.monotonic()+3600,data,mime,repaint)

    def media_response(cached):
        if cached[1] is None:raise web.HTTPNotFound()
        return web.Response(body=cached[1],content_type=cached[2],headers={
            'Cache-Control':'private, max-age=3600','X-Emoji-Repaint':'1' if cached[3] else '0'})

    async def emoji(request):
        identity=request.match_info['emoji']
        if not identity.isdigit() or len(identity)>24 or bot is None:
            raise web.HTTPNotFound()
        poster=request.query.get('poster')=='1'
        key=(identity,poster)
        cached=emoji_cache.get(key)
        if cached and cached[0]>time.monotonic():
            return media_response(cached)
        if emoji_slots.locked():raise web.HTTPTooManyRequests()
        async with emoji_slots:
            try:
                async with asyncio.timeout(8):
                    stickers=await bot.get_custom_emoji_stickers([identity])
                    sticker=stickers[0]
                    file_id=sticker.thumbnail.file_id if poster and (sticker.is_animated or sticker.is_video) else sticker.file_id
                    file=await bot.get_file(file_id)
                    if file.file_size and file.file_size>MAX_EMOJI_BYTES:raise ValueError('emoji size')
                    data=await bot.download_file(file.file_path)
                    data,mime=decode_emoji(data,animated=sticker.is_animated and not poster,video=sticker.is_video and not poster)
                    repaint=getattr(sticker,'needs_repainting',False) is True
            except Exception:
                remember(key)
                raise web.HTTPNotFound() from None
        remember(key,data,mime,repaint)
        return media_response(emoji_cache[key])

    def page_data(repo, owner, account, chat, cursor, query, mode, events):
        return MessageArchive(repo.db,repo.routes,cipher).query(owner,account,chat,cursor,query,mode,events,limit=100 if events else 40)

    def chat_list_data(repo, owner, account, cursor):
        return MessageArchive(repo.db,repo.routes,cipher).chat_page(owner,account,cursor)

    def history_data(repo, owner, account, entry, cursor):
        return MessageArchive(repo.db,repo.routes,cipher).history(owner,entry,cursor)

    def logical_chat_data(repo, owner, account, cursor, chat_query="", mode="all"):
        return logical_feed_chats(repo.db,repo.routes,owner,account,cursor,query=chat_query,mode=mode)

    def logical_page_data(repo, owner, account, chat, cursor, query, mode):
        return logical_feed_page(repo.db,repo.routes,cipher,owner,account,chat,cursor,query,mode,limit=40)

    async def page(request):
        account=request.query.get('account')
        account=int(account) if account and account!='all' else None
        chat=request.query.get('chat')
        chat=int(chat) if chat else None
        logical=(request.query.get('feed')=='logical' and
                 request.query.get('events')!='1')
        if logical and chat is None and request.query.get('q','').strip():
            raise ValueError('archive search requires chat')
        if logical and chat is None:
            data=await calculate(request,logical_chat_data,request[OWNER_KEY],account,
                request.query.get('cursor'),request.query.get('chat_q','').strip(),
                request.query.get('mode','all'))
        elif logical:
            data=await calculate(request,logical_page_data,request[OWNER_KEY],account,chat,
                request.query.get('cursor'),request.query.get('q','').strip(),
                request.query.get('mode','all'))
        elif chat is None and request.query.get('events')!='1':
            data=await calculate(request,chat_list_data,request[OWNER_KEY],account,request.query.get('cursor'))
        else:
            data=await calculate(request,page_data,request[OWNER_KEY],account,chat,
                int(request.query.get('cursor','0')),request.query.get('q','').strip(),
                request.query.get('mode','all'),request.query.get('events')=='1')
        data=dict(data,retention_days=int(os.getenv('ARCHIVE_RETENTION_DAYS','20')))
        if logical:
            data['feed']='logical'
        return web.json_response(data)

    async def history(request):
        entry=int(request.match_info['entry'])
        cursor=int(request.query.get('cursor','0'))
        if cursor<0:raise ValueError('Invalid cursor')
        row=repository.db.execute('SELECT account_id FROM archive_messages WHERE id=? AND owner_id=?',(entry,request[OWNER_KEY])).fetchone()
        if not row:raise web.HTTPNotFound(text='Сообщение недоступно.')
        data=await calculate(request,history_data,request[OWNER_KEY],row['account_id'],entry,cursor)
        return web.json_response(data)

    app.router.add_get('/api/archive',page)
    app.router.add_get('/api/archive/emoji/{emoji}',emoji)
    app.router.add_get('/api/archive/{entry}/history',history)
