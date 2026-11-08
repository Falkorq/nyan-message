"""Owner-scoped, one-time Pro activation guidance."""
from aiohttp import web
import time


def needed(db, owner):
    return not db.execute('SELECT 1 FROM pro_onboarding_state WHERE owner_id=?',(owner,)).fetchone()


def register_onboarding(app, repository, memberships):
    repository.db.execute('CREATE TABLE IF NOT EXISTS pro_onboarding_state(owner_id INTEGER PRIMARY KEY,seen_at INTEGER NOT NULL)')
    repository.db.commit()
    async def seen(request):
        if memberships is not None and not memberships.pro(request['owner']):
            raise web.HTTPForbidden()
        claimed=repository.db.execute('INSERT OR IGNORE INTO pro_onboarding_state VALUES(?,?)',(request['owner'],int(time.time()))).rowcount==1
        repository.db.commit()
        return web.json_response({'show':claimed})
    app.router.add_post('/api/pro-onboarding',seen)
