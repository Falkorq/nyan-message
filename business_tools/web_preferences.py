"""Authenticated notification preferences shared with the bot's settings."""
import json
import asyncio
from aiohttp import web
from .web_keys import OWNER_KEY


def register_preferences(app, repository, product):
    async def preferences(request):
        if product is None:
            raise web.HTTPServiceUnavailable(text='Настройки уведомлений сейчас недоступны.')
        owner=request[OWNER_KEY]
        data=None
        if request.method=='PATCH':
            try:raw=await request.content.readexactly(1025)
            except asyncio.IncompleteReadError as error:raw=error.partial
            if len(raw)>1024:raise ValueError('preferences size')
            data=json.loads(raw)
            if not isinstance(data,dict) or not data or set(data)-{'paused','edits','deletions','peers','own'} or any(type(v) is not bool for v in data.values()):
                raise ValueError('preferences')
        # Read the current settings after the request body: another client or
        # bot action may have changed them while a slow upload was arriving.
        row=repository.db.execute('SELECT * FROM notification_preferences WHERE owner_id=?',(owner,)).fetchone()
        values={key:bool(row[key]) if row else key!='paused' for key in ('paused','edits','deletions','peers')}
        own=repository.db.execute('SELECT only_others FROM settings WHERE recipient_id=?',(owner,)).fetchone()
        values['own']=not bool(own[0]) if own else False
        if data is not None:
            values.update(data)
            repository.db.execute('''INSERT INTO notification_preferences(owner_id,paused,edits,deletions,peers) VALUES(?,?,?,?,?)
                ON CONFLICT(owner_id) DO UPDATE SET paused=excluded.paused,edits=excluded.edits,deletions=excluded.deletions,peers=excluded.peers''',
                (owner,*(int(values[key]) for key in ('paused','edits','deletions','peers'))))
            if 'own' in data:
                repository.db.execute('INSERT INTO settings(recipient_id,only_others) VALUES(?,?) ON CONFLICT(recipient_id) DO UPDATE SET only_others=excluded.only_others',(owner,int(not values['own'])))
            if values['paused']:
                repository.db.execute('DELETE FROM outbox WHERE recipient_id=?',(owner,))
            repository.db.commit()
        return web.json_response(values)
    app.router.add_get('/api/preferences',preferences)
    app.router.add_patch('/api/preferences',preferences)
