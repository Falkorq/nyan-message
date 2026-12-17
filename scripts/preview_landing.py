"""Local preview server for the public landing / login / pay pages.

Usage:
    .venv\\Scripts\\python.exe scripts/preview_landing.py [port]

Serves /, /login, /pay, /robots.txt, /sitemap.xml and static files from
business_tools/web with Cache-Control: no-store, so edits to site_pages.py,
landing.css or landing.js show up on refresh. Never touches the bot, database
or Telegram API. Not part of the hosting archive.
"""
import sys
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import site_pages  # noqa: E402

WEB = (ROOT / 'business_tools' / 'web').resolve()


def make_app(origin):
    app = web.Application()

    async def index(request):
        return web.Response(text=site_pages.render_landing_page(origin), content_type='text/html')

    async def login(request):
        return web.Response(text=site_pages.render_login_page(origin), content_type='text/html')

    async def pay(request):
        return web.Response(text=site_pages.render_pay_page(origin), content_type='text/html')

    async def robots(request):
        return web.Response(text=site_pages.render_robots(origin), content_type='text/plain')

    async def sitemap(request):
        return web.Response(text=site_pages.render_sitemap(origin), content_type='application/xml')

    async def static(request):
        target = (WEB / request.match_info['file']).resolve()
        if not target.is_file() or not target.is_relative_to(WEB):
            raise web.HTTPNotFound()
        response = web.FileResponse(target)
        response.headers['Cache-Control'] = 'no-store'
        return response

    app.router.add_get('/', index)
    app.router.add_get('/login', login)
    app.router.add_get('/pay', pay)
    app.router.add_get('/robots.txt', robots)
    app.router.add_get('/sitemap.xml', sitemap)
    app.router.add_get('/{file:.+}', static)
    return app


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    print(f'Landing preview: http://127.0.0.1:{port}/  (Ctrl+C to stop)')
    web.run_app(make_app(f'http://127.0.0.1:{port}'), host='127.0.0.1', port=port, print=None)
