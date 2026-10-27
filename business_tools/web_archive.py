"""Archive endpoints share the Mini App's signed-user and Pro checks."""
from aiohttp import web
import os
from message_archive import MessageArchive


def register_archive(app, repository, calculate):
    cipher=repository.message_cipher

    def page_data(repo, owner, account, chat, cursor, query, mode, events):
        return MessageArchive(repo.db,repo.routes,cipher).query(owner,account,chat,cursor,query,mode,events,limit=100 if events else 40)

    def history_data(repo, owner, account, entry, cursor):
        return MessageArchive(repo.db,repo.routes,cipher).history(owner,entry,cursor)

    async def page(request):
        account=request.query.get('account')
        account=int(account) if account and account!='all' else None
        chat=request.query.get('chat')
        chat=int(chat) if chat else None
        data=await calculate(request,page_data,request['owner'],account,chat,
            int(request.query.get('cursor','0')),request.query.get('q','').strip(),
            request.query.get('mode','all'),request.query.get('events')=='1')
        data=dict(data,retention_days=int(os.getenv('RETENTION_DAYS','90')))
        return web.json_response(data)

    async def history(request):
        entry=int(request.match_info['entry'])
        cursor=int(request.query.get('cursor','0'))
        if cursor<0:raise ValueError('Invalid cursor')
        row=repository.db.execute('SELECT account_id FROM archive_messages WHERE id=? AND owner_id=?',(entry,request['owner'])).fetchone()
        if not row:raise web.HTTPNotFound(text='Сообщение недоступно.')
        data=await calculate(request,history_data,request['owner'],row['account_id'],entry,cursor)
        return web.json_response(data)

    app.router.add_get('/api/archive',page)
    app.router.add_get('/api/archive/{entry}/history',history)
