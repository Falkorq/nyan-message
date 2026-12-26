"""Telegram statistics Mini App with explicit, authenticated history imports."""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict, deque, OrderedDict
import sqlite3
import hashlib
import hmac
import json
import logging
import os
import re
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from aiohttp import web
from .analytics import PERIODS
from .service import STAT_VIEWS
from .web_metrics import enrich_overview, enrich_detail, web_chats, period_totals
from .avatars import AvatarCache
from public_pages import render_public_page
from site_pages import render_landing_page, render_login_page, render_pay_page, render_robots, render_sitemap
from site_urls import normalize_host, web_link, is_web_host, is_landing_host, is_www_host
from ui_banners import banner_for
from web_auth import WebAuth, SESSION_COOKIE, register_web_auth
from .web_keys import ACTOR_KEY, OWNER_KEY, REQUIRED_PRO_KEY, CACHE_VARIANT_KEY, AUTH_METHOD_KEY
from .export_web import register_import
from .chat_export import MAX_BYTES
from .combined_chats import combine_chat_rows, combined_detail, chat_pin_keys
from .rankings import enrich_rankings
from .web_cards import register_cards
from .web_preferences import register_preferences
from .web_engagement import register_engagement
from .web_archive import register_archive
from . import cache_revision
from sqlite_pragmas import configure_sqlite

log = logging.getLogger(__name__)

SECTIONS = {'overview': 'Обзор', 'replies': 'Ответы', 'activity': 'Активность',
            'events': 'Удаления и правки', 'media': 'Медиа', 'words': 'Слова',
            'records': 'Рекорды', 'info': 'Об учёте'}


def validate_init_data(raw, token, now=None):
    """Check Telegram's signature and a bounded authentication lifetime."""
    try:
        pairs = parse_qsl(raw, strict_parsing=True)
        fields = dict(pairs)
        if len(pairs) != len(fields):
            raise ValueError('duplicate fields')
        signature = fields.pop('hash')
        secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
        check = '\n'.join(f'{k}={v}' for k, v in sorted(fields.items()))
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ValueError('signature')
        age = (time.time() if now is None else now) - int(fields['auth_date'])
        if not -30 <= age <= 86400:
            raise ValueError('expired')
        actor = json.loads(fields['user'])['id']
        if type(actor) is not int or actor <= 0:
            raise ValueError('user')
        return actor
    except (ValueError, KeyError, TypeError):
        raise web.HTTPUnauthorized(text='Открой приложение заново из бота.') from None


def validate_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.fragment
            or parsed.query or parsed.path not in ('', '/')):
        raise ValueError('WEBAPP_URL должен быть публичным HTTPS-адресом в корне домена')
    return url


def create_app(token, repository, service, routes, avatars=None, product=None, inbox=None, profile_module=None, memberships=None, billing=None, growth_admin=None, web_auth=None):
    assets = Path(__file__).with_name('web')
    assets_next = Path(__file__).with_name('web_next')
    bootstrap = re.search(r'<script id="appearance-bootstrap">(.*?)</script>',
                          (assets / 'index.html').read_text(encoding='utf-8'), re.S)
    bootstrap_hash = ('sha256-' + base64.b64encode(hashlib.sha256(
        bootstrap.group(1).encode('utf-8')).digest()).decode('ascii')) if bootstrap else ''
    avatars = avatars or AvatarCache(service.bot, repository.db)
    cache_revision.install(repository.db)
    if web_auth is None:
        web_auth = WebAuth(repository.db, routes, token)

    pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='statistics')
    # Peer-history seeding can legitimately process a large imported archive.
    # It must never occupy the request workers or block the aiohttp loop.
    seed_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='history-seed')
    seed_jobs = {}
    stop_seeds = threading.Event()
    slots = asyncio.Semaphore(4)
    limits = defaultdict(deque)
    cache = OrderedDict()
    database = next((r[2] for r in repository.db.execute('PRAGMA database_list') if r[1]=='main'), '')

    def seed_peer_history(owner):
        from .repository import BusinessToolsRepository
        from .seed_history import prepare_peer_seeds

        # A separate connection must observe pauses, erasures and revocations
        # between batches. Never initialize or migrate the production DB here.
        db = sqlite3.connect(Path(database).as_uri()+'?mode=rw', uri=True, timeout=15.0)
        try:
            db.row_factory = sqlite3.Row
            configure_sqlite(db, wal=True, busy_timeout_ms=15000)
            worker = BusinessToolsRepository(db, dict(routes), repository.message_cipher, seed_history=False)
            asyncio.run(prepare_peer_seeds(worker, owner, stop=stop_seeds, live_routes=routes))
        finally:
            db.close()

    def schedule_peer_seed(owner):
        # Only the aiohttp loop touches this mapping. A disconnected request
        # must neither cancel shared work nor start another copy of it.
        if stop_seeds.is_set():
            return None
        job = seed_jobs.get(owner)
        if job is not None and not job.done():
            return job
        job = asyncio.get_running_loop().run_in_executor(seed_pool, seed_peer_history, owner)
        seed_jobs[owner] = job

        def finished(done):
            if seed_jobs.get(owner) is done:
                seed_jobs.pop(owner)
            if not done.cancelled() and (error := done.exception()):
                log.warning('Peer history deferred (%s)', type(error).__name__)

        job.add_done_callback(finished)
        return job

    async def calculate(request, function, *args):
        owner = request[OWNER_KEY]
        permitted = tuple(sorted(repository.check_account(owner)))
        repository.check_account(owner, args[1] if len(args)>1 else None)
        membership = memberships.status(owner) if memberships else None
        key = (owner, function.__name__, request.path_qs, request.get(CACHE_VARIANT_KEY),
               membership['plan'] if membership else 'pro',
               membership['pro_until'] if membership else 0,
               cache_revision.current(repository.db, owner), tuple(routes.items()))
        erase_row=repository.db.execute("SELECT 1 FROM sqlite_master WHERE name='account_state'").fetchone()
        erase_before=repository.db.execute('SELECT MAX(erased_through) FROM account_state WHERE owner_id=?',(owner,)).fetchone()[0] if erase_row else None
        cached = cache.get(key)
        if cached and time.monotonic()-cached[0] < 20:
            return cached[1]
        if request.path in ('/api/overview','/api/cards/preview') or request.path.startswith('/api/chats/'):
            if database:
                # Give small imports a chance to appear immediately. A long or
                # queued job cannot hold a read slot, even for the first batch.
                job = schedule_peer_seed(owner)
                if job is not None:
                    await asyncio.wait((job,), timeout=.15)
            else:
                from .seed_history import prepare_peer_seeds
                await prepare_peer_seeds(repository, owner)
        try:
            await asyncio.wait_for(slots.acquire(), 2.0)
        except TimeoutError:
            raise web.HTTPTooManyRequests(text='Статистика занята. Повтори через несколько секунд.', headers={'Retry-After':'3'})
        def run():
            if not database:  # Only tiny isolated in-memory fixtures; production always uses a file.
                return function(repository, *args)
            from .repository import BusinessToolsRepository
            scope_routes=dict(routes)
            deadline=time.monotonic()+8
            db = sqlite3.connect(Path(database).as_uri()+'?mode=ro', uri=True, timeout=15.0)
            db.row_factory = sqlite3.Row
            db.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
            try:
                configure_sqlite(db, read_only=True, busy_timeout_ms=15000)
                db.execute('BEGIN')
                return function(BusinessToolsRepository(db, scope_routes, seed_history=False), *args)
            finally:
                db.close()
        deferred=False
        try:
            if database:
                future=asyncio.get_running_loop().run_in_executor(pool,run)
                try:data=await asyncio.shield(future)
                except asyncio.CancelledError:
                    deferred=True
                    future.add_done_callback(lambda done: (slots.release(),done.exception() if not done.cancelled() else None))
                    raise
            else:data=run()
        finally:
            if not deferred:slots.release()
        if routes.get(request[ACTOR_KEY])!=owner:
            raise web.HTTPForbidden(text='Приглашение больше не действует.')
        if request.get(REQUIRED_PRO_KEY) and memberships is not None and not memberships.pro(owner):
            raise web.HTTPForbidden(text='Для этой функции нужен Pro.')
        if tuple(sorted(repository.check_account(owner))) != permitted:
            raise web.HTTPConflict(text='Список доступных аккаунтов изменился. Обновите экран.')
        repository.check_account(owner, args[1] if len(args)>1 else None)
        erase_after=repository.db.execute('SELECT MAX(erased_through) FROM account_state WHERE owner_id=?',(owner,)).fetchone()[0] if erase_row else None
        if erase_after!=erase_before:raise web.HTTPConflict(text='Данные удалены. Обновите экран.')
        if isinstance(data,dict):
            data=dict(data,history_seed=[dict(r) for r in repository.db.execute(
                'SELECT account_id,chat_id,state,reason,words_state FROM business_history_seeds WHERE account_id IN ('+
                ','.join('?' for _ in permitted)+')',permitted)]) if permitted else dict(data,history_seed=[])
        cache[key] = (time.monotonic(), data)
        while len(cache)>64: cache.popitem(last=False)
        return data

    PUBLIC_API_PATHS = frozenset({
        '/api/auth/me', '/api/auth/telegram/widget', '/api/auth/telegram/widget/callback', '/api/auth/telegram/start',
        '/api/auth/telegram/poll', '/api/auth/email/login/start',
        '/api/auth/email/login/verify', '/api/auth/logout',
    })

    def _authenticate_request(request, optional=False):
        raw = request.headers.get('Authorization', '')
        if raw.startswith('tma '):
            actor = validate_init_data(raw[4:], token)
            if actor not in routes:
                if optional:
                    return None
                raise web.HTTPForbidden(text='Нет доступа к статистике.')
            return actor, routes[actor], 'miniapp', None
        cookie_token = request.cookies.get(SESSION_COOKIE)
        if cookie_token:
            session = web_auth.resolve_session(cookie_token)
            if session is not None and routes.get(session['actor_id']) == session['owner_id']:
                if not optional and request.method not in ('GET', 'HEAD', 'OPTIONS'):
                    csrf = request.headers.get('X-CSRF-Token', '')
                    if not csrf or not hmac.compare_digest(csrf, session['csrf_token']):
                        raise web.HTTPForbidden(reason='csrf_required', text='Обнови страницу и повтори действие.')
                return session['actor_id'], session['owner_id'], session['auth_method'], session
        if optional:
            return None
        raise web.HTTPUnauthorized(text='Войди через Telegram или открой приложение из бота.')

    @web.middleware
    async def protect(request, handler):
        if is_www_host(request.host):
            return web.Response(status=301, headers={'Location': 'https://nyaaa.moe' + request.rel_url.raw_path_qs})
        is_api = request.path.startswith('/api/')
        try:
            if is_api:
                if request.path in PUBLIC_API_PATHS:
                    if request.path == '/api/auth/me':
                        resolved = _authenticate_request(request, optional=True)
                        if resolved is not None:
                            request[ACTOR_KEY], request[OWNER_KEY], request[AUTH_METHOD_KEY] = resolved[0], resolved[1], resolved[2]
                else:
                    actor, owner, auth_method, _ = _authenticate_request(request, optional=False)
                    request[ACTOR_KEY] = actor
                    request[OWNER_KEY] = owner
                    request[AUTH_METHOD_KEY] = auth_method
                    admin_path = request.path.startswith('/api/admin/')
                    if admin_path and (growth_admin is None or not growth_admin.growth.authorized(actor)):
                        raise web.HTTPForbidden(text='Панель доступна только владельцу.')
                    if memberships is not None:
                        is_pro = memberships.pro(owner)
                        basic_paths = (
                            '/api/overview', '/api/preferences', '/api/health', '/api/engagement',
                            '/api/billing/status', '/api/billing/orders',
                            '/api/auth/email/bind/start', '/api/auth/email/bind/verify',
                            '/api/auth/email', '/api/auth/logout_all',
                        )
                        is_basic = request.path in basic_paths or request.path.startswith('/api/billing/orders/')
                        if not is_basic and not admin_path and not is_pro:
                            raise web.HTTPForbidden(reason='pro_required', text='Эта функция доступна в Pro.')
                        request[REQUIRED_PRO_KEY] = not is_basic
                    group = (
                        'admin' if admin_path else
                        'billing' if request.path.startswith('/api/billing/') else
                        'auth' if request.path.startswith('/api/auth/') else
                        'archive' if request.path.startswith('/api/archive') else
                        'import' if (request.path == '/api/import' or request.path.startswith('/api/import/')) else
                        'avatar_status' if request.path == '/api/avatars/status' else
                        'avatars' if request.path.startswith('/api/avatars/') else
                        'cards' if request.path.startswith('/api/cards/') else
                        'preferences' if request.path in ('/api/preferences','/api/engagement') else 'stats'
                    )
                    bucket = (owner, group)
                    recent = limits[bucket]
                    now = time.monotonic()
                    while recent and recent[0] < now-60: recent.popleft()
                    if len(recent) >= {'archive':240,'import':240,'admin':120,'avatars':120,'avatar_status':120,'cards':60,'preferences':60,'auth':60,'billing':30,'stats':40}[group]:
                        raise web.HTTPTooManyRequests(text='Слишком много запросов. Подожди минуту.', headers={'Retry-After':'60'})
                    recent.append(now)
                    if len(limits)>2048:
                        for old in list(limits):
                            if not limits[old] or limits[old][-1]<now-60: del limits[old]
            response = await handler(request)
            tracker=getattr(product,'growth',None)
            if tracker is not None and is_api and OWNER_KEY in request and not request.path.startswith(('/api/admin/','/api/auth/','/api/billing/')) and request.path!='/api/health' and request.method=='GET' and response.status==200:
                tracker.api(request[OWNER_KEY])
        except web.HTTPException as exc:
            headers = {}
            if 'Retry-After' in exc.headers:
                headers['Retry-After'] = exc.headers['Retry-After']
            if 'Allow' in exc.headers:
                headers['Allow'] = exc.headers['Allow']
            if 'Location' in exc.headers:
                headers['Location'] = exc.headers['Location']
            if is_api:
                code = {
                    401: 'auth_expired',
                    403: 'pro_required' if exc.reason=='pro_required' else 'csrf_required' if exc.reason=='csrf_required' else 'invitation_required',
                    404: 'chat_unavailable',
                    405: 'method_not_allowed',
                    429: 'rate_limit',
                }.get(exc.status, 'request_error')
                response = web.json_response({'error': exc.text, 'code': code}, status=exc.status, headers=headers or None)
            else:
                response = web.Response(text=exc.text or exc.reason, status=exc.status, headers=headers or None)
        except (ValueError, LookupError, OverflowError):
            if is_api:
                response = web.json_response({'error': 'Недоступный чат или неверные параметры.','code':'chat_unavailable'}, status=400)
            else:
                response = web.Response(text='Bad Request', status=400)
        except Exception:
            if is_api:
                response = web.json_response({'error':'Сервис временно недоступен. Попробуй позже или напиши в поддержку.', 'code':'server_error'}, status=500)
            else:
                response = web.Response(text='Internal Server Error', status=500)
        # Only authorized avatar responses may be kept privately by the browser.
        # Every reuse revalidates through the ownership checks above.
        web_next = bool(request.get('web_next_html'))
        if is_api:
            if not (request.path.startswith('/api/avatars/') and response.status in (200, 304)):
                response.headers['Cache-Control'] = 'no-store'
        elif request.path.startswith('/assets/') and isinstance(response, web.FileResponse) and response.status in (200, 304):
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        elif isinstance(response, web.FileResponse) and response.status in (200, 304) and Path(request.path).suffix in ('.js', '.css', '.woff2', '.jpg', '.webp', '.svg'):
            response.headers['Cache-Control'] = ('public, max-age=31536000, immutable'
                if request.query.get('v') else 'public, max-age=0, must-revalidate')
        elif request.path.startswith('/payments/') or request.path in ('/login', '/pay') or response.status >= 400:
            response.headers['Cache-Control'] = 'no-store'
        elif web_next or request.path in ('/','/app','/index.html','/admin','/admin.html'):
            response.headers['Cache-Control'] = 'no-store, max-age=0, must-revalidate'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        else:
            response.headers['Cache-Control'] = 'no-cache'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        if web_next:
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; script-src 'self' https://telegram.org; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
                "img-src 'self' data: blob:; media-src 'self' blob:; "
                "frame-src https://oauth.telegram.org https://telegram.org; frame-ancestors 'self'"
            )
        elif request.path in ('/login', '/pay'):
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; script-src 'self' https://telegram.org; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
                "img-src 'self' data: blob: https://t.me https://*.telegram.org; "
                "frame-src 'self' https://oauth.telegram.org https://telegram.org; "
                "media-src 'self' blob:; frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"
            )
        else:
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; script-src 'self' https://telegram.org '" + bootstrap_hash + "'; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
                "img-src 'self' data: blob:; media-src 'self' blob:; "
                "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"
            )
        return response

    def filters(request):
        period = request.query.get('period', '30')
        if period not in PERIODS:
            raise ValueError('period')
        account = request.query.get('account')
        return period, int(account) if account and account!='all' else None

    def overview_data(repository, owner, account, period, offset, search, sort, pins, favorites, ranking=False, chat_filter=None):
        now = int(time.time())
        base_rows = repository.filtered_chats(owner, account, 'all', now) if ranking else None
        rows = web_chats(repository, owner, account, period, now, include_empty=account is None, base_rows=base_rows)
        contacts = combine_chat_rows(rows) if account is None else rows
        contacts = [row for row in contacts if period=='all' or row['total_messages']]
        if chat_filter is not None:
            contacts = [row for row in contacts if row['chat_id']==chat_filter]
        visible_ids = {row['chat_id'] for row in contacts}
        rows = [row for row in rows if row['chat_id'] in visible_ids]
        contacts.sort(key=lambda r: r['last_at'] or 0, reverse=True)
        chats = [{k: r[k] for k in ('account_id', 'chat_id', 'display_name', 'username',
                  'total_messages', 'owner_messages', 'peer_messages', 'last_at')} for r in contacts]
        for chat, row in zip(chats, contacts):
            m = row['metrics']
            account_ids=row.get('account_ids',[row['account_id']])
            chat.update(account_ids=account_ids,avatar_account_id=row.get('avatar_account_id',row['account_id']),
                        account_name=f'Все твои аккаунты · {len(account_ids)}' if len(account_ids)>1 else service.account_labels.get(row['account_id'], str(row['account_id'])),
                        totals_basis=row['totals_basis'], undetailed=row['undetailed'],
                        voice=m['p_media_voice'], voice_seconds=m['p_voice_seconds'],
                        voice_missing=m['p_voice_missing'], deleted=m['p_deleted'], own_deleted=m['o_deleted'])
        result = {'accounts': [{'id': a, 'name': service.account_labels.get(a, str(a))}
                                  for a in repository.check_account(owner)], 'chats': chats,
                                  **enrich_overview(repository, owner, account, period, rows, now),
                                  'summary': {'messages': sum(r['total_messages'] for r in rows),
                                  'own': sum(r['owner_messages'] for r in rows),
                                  'peer': sum(r['peer_messages'] for r in rows), 'chats': len(chats)}}

        if ranking:
            result['rank_comparison'] = enrich_rankings(repository, owner, account, period, now, chats, base_rows=base_rows)
        matches = [c for c in chats if search in (str(c['display_name'] or '')+' '+str(c['username'] or '')+' '+str(c['chat_id'])).casefold()]
        if favorites: matches=[c for c in matches if chat_pin_keys(c).intersection(pins)]
        metric={'messages':'total_messages','peer_messages':'peer_messages','voice':'voice','voice_seconds':'voice_seconds','deleted':'deleted','own_deleted':'own_deleted'}.get(sort,'last_at')
        matches.sort(key=lambda c: c.get(metric) or 0,reverse=True)
        matches.sort(key=lambda c:bool(chat_pin_keys(c).intersection(pins)),reverse=True)
        result['top_chats']=sorted(chats,key=lambda c:c['total_messages'],reverse=True)[:5]
        result['chats'] = matches[offset:offset+50]
        result['pagination'] = dict(offset=offset,limit=50,total=len(matches),has_more=len(matches)>offset+50)
        result['generated_at'] = now
        return result

    def _pricing_meta(owner):
        trial_available = False
        if memberships is not None:
            st = memberships.status(owner)
            channel = os.getenv('PRO_BONUS_CHANNEL', '@nyanPJ').strip()
            if channel and not st.get('complimentary'):
                row = repository.db.execute('SELECT 1 FROM membership_bonuses WHERE owner_id=?', (owner,)).fetchone()
                trial_available = row is None
        return {
            'price_rub': billing.amount if billing is not None else os.getenv('PRO_PRICE_RUB', '149'),
            'price_stars': int(os.getenv('PRO_PRICE_STARS', '199') or '199'),
            'trial_available': trial_available,
            'payment_bot_username': os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@'),
            'web_checkout_enabled': bool(billing is not None and billing.providers),
        }

    async def overview(request):
        owner = request[OWNER_KEY]
        if memberships is not None and not memberships.pro(owner):
            from basic_stats import basic_statistics
            account_value = request.query.get('account')
            account = int(account_value) if account_value and account_value != 'all' else None
            data = dict(await calculate(request, basic_statistics, owner, account))
            data.update(membership=memberships.status(owner),
                pricing=_pricing_meta(owner),
                bot_username=os.getenv('BOT_USERNAME', '').lstrip('@'),
                accounts=[{'id': a, 'name': service.account_labels.get(a, str(a))}
                          for a in repository.check_account(owner)],
                connection_states=product.states(owner) if product else [])
            return web.json_response(data)
        request[REQUIRED_PRO_KEY] = memberships is not None
        period, account = filters(request)
        offset = int(request.query.get('offset','0'))
        if not 0<=offset<=100000: raise ValueError('offset')
        search = request.query.get('q','').strip().casefold()
        if len(search)>100: raise ValueError('search')
        pins=request.query.get('pins','').split(',') if request.query.get('pins') else []
        if len(pins)>200 or any(not __import__('re').fullmatch(r'\d+:-?\d+',value) for value in pins):raise ValueError('pins')
        data = dict(await calculate(request, overview_data, owner, account, period, offset, search, request.query.get('sort','recent'),pins,request.query.get('favorites')=='1',request.query.get('ranking')=='1'))
        data['bot_username'] = os.getenv('BOT_USERNAME','').lstrip('@')
        data['pricing'] = _pricing_meta(owner)
        if memberships is not None:
            data['membership'] = memberships.status(owner)
            from .web_onboarding import needed
            data['pro_onboarding_needed'] = needed(repository.db,owner)
        data['connection_states'] = product.states(owner) if product else []
        starts=[row['since'] for row in data['connection_states'] if account is None or row['account_id']==account]
        if starts:data['coverage']=dict(data['coverage'],since=min(starts))
        return web.json_response(data)

    async def detail(request):
        period, account = filters(request)
        now = int(time.time())
        if account is None and request.query.get('account')!='all':
            raise ValueError('account')
        chat = int(request.match_info['chat'])
        section = request.query.get('section', 'overview')
        side = request.query.get('side', 'both')
        page = int(request.query.get('page', '0'))
        if section not in SECTIONS or side not in ('both', 'o', 'p') or not 0 <= page <= 10000:
            raise ValueError('filter')
        view = request.query.get('view') or None
        choices = STAT_VIEWS.get(section, {})
        if view and view not in choices:
            raise ValueError('view')
        data = await calculate(request, detail_data, request[OWNER_KEY], account, chat, period, now, side, page, section)
        return web.json_response(data)

    def detail_data(repository, owner, account, chat, period, now, side, page, section, analytics_data=None):
        if account is None:
            result=combined_detail(repository,owner,chat,period,now,side,page,section,detail_data)
            if result is None:
                raise web.HTTPNotFound(text='Чат не найден.')
            return result
        choices = STAT_VIEWS.get(section, {})
        data = analytics_data if analytics_data is not None else repository.analytics(owner, account, chat, period, now=now, side=side, page=page, word_limit=50)
        if data is None:
            raise web.HTTPNotFound(text='Чат не найден.')
        metrics = data['metrics']
        row = data['legacy'][0]
        totals = period_totals(row, metrics, period, now)
        if side == 'both' and totals['complete_scope']:
            media_count = sum(bool(n) for n in json.loads(row['media_json']).values())
        else:
            sides = ('o', 'p') if side == 'both' else (side,)
            media_count = len({k[len(f'{s}_media_'):] for s in sides
                               for k, n in metrics.items() if n and k.startswith(f'{s}_media_')})
        own, peer = totals['own'], totals['peer']
        imported = repository.db.execute('SELECT COUNT(*) FROM business_stats_imported WHERE account_id=? AND chat_id=?',
                                         (account,chat)).fetchone()[0]
        return {'name': service.chat_name(row), 'own': own, 'peer': peer,
                                  'account_ids':[account], 'avatar_account_id':account,
                                  'imported_messages': imported,
                                  'account_name': service.account_labels.get(account, str(account)),
                                  **enrich_detail(repository, owner, account, chat, period, data, now=now, side=side, page=page),
                                  'days': data['activity_days'],
                                  'views': choices, 'word_count': data['word_count'], 'media_count': media_count,
                                  'sections': SECTIONS, 'page': page, 'generated_at':now}

    def html_document(request,filename):
        html=(assets/filename).read_text(encoding='utf-8')
        fresh=request.query.get('_reload','')
        if re.fullmatch(r'[A-Za-z0-9_-]{1,32}',fresh):
            # Fresh primary resources, with the CSP bootstrap unchanged.
            html=re.sub(r'((?:src|href)="/[^"\s]+\?v=[A-Za-z0-9_.-]+)',
                        lambda match:match[1]+'&reload='+fresh,html)
        return web.Response(text=html,content_type='text/html')

    def web_next_document(request):
        html=(assets_next/'index.html').read_text(encoding='utf-8')
        request['web_next_html']=True
        return web.Response(text=html,content_type='text/html')

    def _request_origin(request):
        proto = request.headers.get('X-Forwarded-Proto') or request.scheme or 'https'
        host = request.headers.get('Host') or request.host or ''
        return f'{proto}://{host}' if host else ''

    async def landing_or_app(request):
        host = request.host
        if is_landing_host(host):
            return web.Response(text=render_landing_page(_request_origin(request)), content_type='text/html')
        if is_web_host(host):
            return web_next_document(request)
        if any(k in request.query for k in ('app_version', '_reload', 'tgWebAppPlatform', 'tgWebAppStartParam')):
            return html_document(request, 'index.html')
        return web.Response(text=render_landing_page(_request_origin(request)), content_type='text/html')

    async def app_page(request):
        host = request.host
        if is_landing_host(host):
            raise web.HTTPFound(web_link('/chats'))
        if is_web_host(host):
            raise web.HTTPFound('/chats')
        return html_document(request, 'index.html')

    async def login_page(request):
        host = request.host
        query = ('?' + request.query_string) if request.query_string else ''
        if is_landing_host(host):
            raise web.HTTPFound(web_link('/login' + query))
        if is_web_host(host):
            return web_next_document(request)
        return web.Response(text=render_login_page(_request_origin(request)), content_type='text/html')

    async def pay_page(request):
        host = request.host
        query = ('?' + request.query_string) if request.query_string else ''
        if is_landing_host(host):
            raise web.HTTPFound(web_link('/pay' + query))
        return web.Response(text=render_pay_page(_request_origin(request)), content_type='text/html')

    async def robots_txt(request):
        return web.Response(text=render_robots(_request_origin(request)), content_type='text/plain')

    async def sitemap_xml(request):
        return web.Response(text=render_sitemap(_request_origin(request)), content_type='application/xml')

    async def next_asset(request):
        filename = request.match_info.get('file', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9]+', filename):
            raise web.HTTPNotFound()
        path = assets_next / 'assets' / filename
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={'Cache-Control': 'public, max-age=31536000, immutable'})

    async def spa_fallback(request):
        if request.path.startswith(('/api/', '/payments/')) or request.path in ('/robots.txt', '/sitemap.xml', '/admin', '/admin.html'):
            raise web.HTTPNotFound()
        if is_web_host(request.host):
            return web_next_document(request)
        raise web.HTTPNotFound()

    LEGACY_ASSETS = ('lottie_light.min.js','lottie-LICENSE.txt','archive.js','archive.css','admin.html','admin.js','admin.css','index.html', 'app.js', 'import.js', 'cards.js', 'choices.js', 'pages.js', 'material.js', 'hubs.js', 'demo.js', 'm3-palettes.css', 'redesign.css', 'polish.css', 'style.css', 'public.css', 'landing.css', 'landing.js', 'site_app.js', 'icons.svg',
                     'inter-400.woff2', 'inter-600.woff2', 'inter-700.woff2', 'nyan-icon.webp',
                     'nyan-menu.jpg', 'nyan-pro.jpg', 'nyan-menu-mask.webp', 'nyan-pro-mask.webp',
                     'nunito-cyrillic.woff2', 'nunito-latin.woff2',
                     'nyan-message-logo.svg','nyan-message-logo-light.svg')

    async def asset(request):
        page = {'/privacy':'privacy', '/privacy.html':'privacy', '/help':'help', '/terms':'terms'}.get(request.path)
        if page:
            return web.Response(text=render_public_page(page), content_type='text/html')
        filename = request.match_info.get('file', 'index.html')
        if filename in ('connect.jpg','connect-ios.jpg'):
            image = banner_for('connect')
            if image is None:
                raise web.HTTPNotFound()
            return web.FileResponse(image)
        if filename not in LEGACY_ASSETS:
            if is_web_host(request.host) and not re.search(r'\.[A-Za-z0-9]+$', filename):
                return web_next_document(request)
            raise web.HTTPNotFound()
        if filename in ('index.html','admin.html'):
            # Always send the document, including requests carrying stale
            # If-None-Match/If-Modified-Since from an embedded WebView.
            return html_document(request,filename)
        # Some Windows MIME registries do not include WebP.
        headers = {'Content-Type': 'image/webp'} if filename.endswith('.webp') else None
        return web.FileResponse(assets / filename, headers=headers)

    async def avatar_status(request):
        owner = request[OWNER_KEY]
        try:
            account = int(request.query.get('account', ''))
            chat_ids = []
            for value in request.query.get('chats', '').split(','):
                value = value.strip()
                if not value:
                    continue
                chat = int(value)
                if chat not in chat_ids:
                    chat_ids.append(chat)
        except ValueError:
            raise ValueError('avatars') from None
        if not chat_ids or len(chat_ids) > 100:
            raise ValueError('avatars')
        repository.check_account(owner, account)
        alternates = []
        try:
            for value in request.query.get('accounts', '').split(','):
                value = value.strip()
                if not value:
                    continue
                alternate = int(value)
                repository.check_account(owner, alternate)
                if alternate != account and alternate not in alternates:
                    alternates.append(alternate)
        except ValueError:
            raise ValueError('avatars') from None
        items = {}
        for chat in chat_ids:
            known = repository.db.execute(
                'SELECT username FROM business_chat_stats WHERE owner_id=? AND account_id=? AND chat_id=?',
                (owner, account, chat)).fetchone()
            if known is None:
                continue
            result, image, mime, _ = avatars.request_any(owner, account, chat, known['username'], alternates)
            if result == 'ready':
                etag = '"' + hashlib.sha256(image).hexdigest() + '"'
                items[str(chat)] = {'state': 'ready', 'etag': etag}
            else:
                state = result if result in ('pending', 'none', 'forbidden', 'retry') else 'retry'
                items[str(chat)] = {'state': state, 'etag': None}
        return web.json_response({'items': items},
                                 headers={'Cache-Control': 'no-store', 'Vary': 'Authorization, Cookie'})

    async def avatar(request):
        owner = request[OWNER_KEY]
        account = int(request.query.get('account', '0'))
        chat = int(request.match_info['chat'])
        repository.check_account(owner, account)
        known = repository.db.execute('SELECT username FROM business_chat_stats WHERE owner_id=? AND account_id=? AND chat_id=?',(owner,account,chat)).fetchone()
        if known is None:
            raise web.HTTPNotFound(text='Чат не найден.')
        alternates = []
        raw_accounts = request.query.get('accounts', '')
        for value in raw_accounts.split(','):
            value = value.strip()
            if not value:
                continue
            alternate = int(value)
            repository.check_account(owner, alternate)
            if alternate != account and alternate not in alternates:
                alternates.append(alternate)
        result, image, mime, header_state = avatars.request_any(
            owner, account, chat, known['username'], alternates)
        if result == 'ready':
            etag = '"' + hashlib.sha256(image).hexdigest() + '"'
            cache = ('private, max-age=86400, immutable' if request.query.get('v') == etag
                     else 'private, no-cache')
            headers = {'ETag': etag, 'Cache-Control': cache, 'Vary': 'Authorization, Cookie',
                       'X-Avatar-State': header_state}
            tags = request.headers.get('If-None-Match', '').split(',')
            if any(tag.strip().removeprefix('W/') in (etag, '*') for tag in tags):
                return web.Response(status=304, headers=headers)
            return web.Response(body=image, content_type=mime, headers=headers)
        if result in ('none','forbidden'):
            return web.Response(status=204, headers={'Cache-Control':'no-store','Vary':'Authorization, Cookie','X-Avatar-State':result})
        return web.Response(status=202 if result == 'pending' else 429,
                            headers={'Cache-Control':'no-store','Vary':'Authorization, Cookie','Retry-After': '3' if result == 'pending' else '10','X-Avatar-State':result})

    async def refresh_avatars(request):
        owner = request[OWNER_KEY]
        raw=request.query.get('account','')
        account=int(raw) if raw else None
        repository.check_account(owner,account)
        retry=avatars.refresh(owner,account)
        if retry:
            raise web.HTTPTooManyRequests(text='Фото уже обновляются. Повтори через минуту.', headers={'Retry-After':str(retry)})
        return web.json_response({'status':'refreshing','retry_after':60,
            'message':'Серверный кеш обновлён. Видимые фото проверяются заново; остальные — при открытии. Ограничения Telegram сохраняются.'})

    async def start_avatars(app):
        await avatars.start()

    async def close_avatars(app):
        await avatars.close()
        pool.shutdown(wait=False, cancel_futures=True)
        stop_seeds.set()
        await asyncio.to_thread(seed_pool.shutdown, wait=True, cancel_futures=True)
        tracker = getattr(product, 'growth', None)
        if tracker is not None and callable(getattr(tracker, 'flush_api', None)):
            try:
                tracker.flush_api()
            except sqlite3.ProgrammingError:
                pass
            except Exception:
                log.warning('Growth API flush failed during web cleanup')

    app = web.Application(middlewares=[protect], client_max_size=MAX_BYTES)
    register_cards(app, repository, service, avatars, calculate, overview_data, filters)
    register_preferences(app, repository, product)
    register_engagement(app, product)
    from .web_onboarding import register_onboarding
    register_onboarding(app, repository, memberships)
    register_archive(app, repository, calculate, service.bot)
    register_import(app, repository, routes, product, cache.clear, schedule_peer_seed if database else None)
    register_web_auth(app, web_auth, memberships=memberships)
    if billing is not None:
        from billing_web import register_billing
        register_billing(app, billing)
    if growth_admin is not None:
        from growth_admin import register_growth
        register_growth(app,growth_admin)
        async def admin_page(request):
            return html_document(request,'admin.html')
        async def close_admin(app):
            growth_admin.close()
        app.router.add_get('/admin',admin_page)
        app.on_cleanup.append(close_admin)
    app.on_startup.append(start_avatars)
    app.on_cleanup.append(close_avatars)
    async def health(request):
        # Detailed operational data is available only through authenticated /api/health.
        incoming = inbox.health() if inbox else {}
        out = repository.db.execute('SELECT COUNT(*),MIN(created_at),SUM(failed) FROM outbox').fetchone() if inbox else (0,None,0)
        progress = repository.db.execute("SELECT value FROM business_stats_progress WHERE name='backfill_complete'").fetchone()
        state = dict(incoming=incoming, outbox=dict(pending=out[0],failed=out[2] or 0,
                     oldest_seconds=int(time.time())-out[1] if out[1] else 0),
                     statistics_recovering=not bool(progress and progress[0]),
                     mtproto=getattr(profile_module,'state','disabled'))
        maintenance=repository.db.execute("SELECT value FROM business_stats_progress WHERE name='maintenance_at'").fetchone()
        state['maintenance_age']=int(time.time())-maintenance[0] if maintenance else None
        ready = not incoming.get('quarantined',0) and out[0]<20000 and (not out[1] or time.time()-out[1]<300) and (maintenance is not None and time.time()-maintenance[0]<180) and incoming.get('poll_age') is not None and incoming['poll_age']<90 and incoming.get('attempts',0)<5 and incoming.get('oldest_seconds',0)<300
        if request.path == '/healthz':
            return web.json_response({'ready':ready},status=200 if ready else 503)
        if not profile_module or request[OWNER_KEY] not in getattr(profile_module.access_policy,'operator_ids',set()):
            raise web.HTTPForbidden(text='Диагностика доступна владельцу.')
        return web.json_response(state)
    app.router.add_get('/healthz', health)
    app.router.add_get('/api/health', health)
    app.router.add_get('/api/overview', overview)
    app.router.add_get('/api/chats/{chat}', detail)
    app.router.add_get('/api/avatars/status', avatar_status)
    app.router.add_get('/api/avatars/{chat}', avatar)
    app.router.add_post('/api/avatars/refresh', refresh_avatars)
    app.router.add_get('/', landing_or_app)
    app.router.add_get('/app', app_page)
    app.router.add_get('/login', login_page)
    app.router.add_get('/pay', pay_page)
    app.router.add_get('/robots.txt', robots_txt)
    app.router.add_get('/sitemap.xml', sitemap_xml)
    app.router.add_get('/assets/{file}', next_asset)
    app.router.add_get('/{file}', asset)
    app.router.add_get('/{tail:.*}', spa_fallback)
    return app


def server_ssl_context(cert=None, key=None):
    if bool(cert) != bool(key):
        raise ValueError('Укажите оба пути: WEBAPP_SSL_CERT и WEBAPP_SSL_KEY')
    if not cert:
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


async def start_server(token, repository, service, routes, host, port, cert=None, key=None, profile_module=None, product=None, inbox=None, memberships=None, billing=None, growth_admin=None, web_auth=None):
    context = server_ssl_context(cert, key)
    avatars = AvatarCache(service.bot, repository.db, profile_module)
    runner = web.AppRunner(create_app(token, repository, service, routes, avatars, product, inbox, profile_module, memberships, billing, growth_admin, web_auth=web_auth))
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port, ssl_context=context).start()
    except Exception:
        await runner.cleanup()
        raise
    return runner
