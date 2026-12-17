"""Bounded, authenticated intent events for the existing owner analytics."""
import json
import asyncio
import time
from aiohttp import web
from .web_keys import OWNER_KEY

EVENTS=frozenset(('pro_example_view','pro_subscription_click'))


def register_engagement(app, product):
    async def engagement(request):
        try:raw=await request.content.readexactly(129)
        except asyncio.IncompleteReadError as error:raw=error.partial
        if len(raw)>128:raise ValueError('event size')
        data=json.loads(raw)
        if not isinstance(data,dict) or set(data)!={'event'} or not isinstance(data['event'],str) or data['event'] not in EVENTS:
            raise ValueError('event')
        tracker=getattr(product,'growth',None)
        if tracker is not None:
            owner=request[OWNER_KEY];now=int(time.time())
            tracker.ui(owner,f'web:{owner}:{data["event"]}:{now//60}',data['event'],now)
        return web.Response(status=204)
    app.router.add_post('/api/engagement',engagement)
