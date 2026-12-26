"""Owner-only acquisition and customer reporting, inside the existing Mini App."""
from bot_design import premium_button
import asyncio
import csv
import io
import json
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from aiohttp import web
from telebot import types
from growth_reports import GrowthReport
from billing_icons import payment_button
from referral_wallet import WalletError
from mini_app_links import mini_app_url
from business_tools.web_keys import ACTOR_KEY
from sqlite_pragmas import configure_sqlite


class GrowthAdmin:
    def __init__(self, growth, bot=None, renderer=None):
        self.growth,self.bot,self.renderer = growth,bot,renderer
        self.admin = None
        self.pool = ThreadPoolExecutor(max_workers=2,thread_name_prefix='growth-report')
        self.slots = asyncio.Semaphore(2)
        self.database = next((r[2] for r in growth.db.execute('PRAGMA database_list') if r[1]=='main'),'')

    async def read(self, method, *args, **kwargs):
        try:
            await asyncio.wait_for(self.slots.acquire(), .2)
        except TimeoutError:
            raise web.HTTPTooManyRequests(text='Отчёт занят. Повторите через несколько секунд.') from None
        internal,routes = set(self.growth.internal_ids),dict(self.growth.routes)
        def run():
            if not self.database:
                return getattr(GrowthReport(self.growth.db,internal,routes),method)(*args,**kwargs)
            db = sqlite3.connect(Path(self.database).as_uri()+'?mode=ro',uri=True,timeout=15)
            db.row_factory=sqlite3.Row
            deadline=time.monotonic()+10
            db.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
            try:
                configure_sqlite(db, read_only=True)
                db.execute('BEGIN')
                return getattr(GrowthReport(db,internal,routes),method)(*args,**kwargs)
            finally:
                db.close()
        deferred=False
        try:
            if not self.database:
                return run()
            future=asyncio.get_running_loop().run_in_executor(self.pool,run)
            try:
                return await asyncio.shield(future)
            except asyncio.CancelledError:
                deferred=True
                future.add_done_callback(lambda done:(self.slots.release(),done.exception() if not done.cancelled() else None))
                raise
        finally:
            if not deferred:
                self.slots.release()

    def close(self):
        self.pool.shutdown(wait=False,cancel_futures=True)

    async def screen(self, actor, days=7):
        self.growth.require_operator(actor)
        report=await self.read('overview',days)
        a,p,f=report['audience'],report['payments'],report['funnel']
        text=(f'<b>Панель владельца · {days} дней</b>\n\n'
              f"Пользователей: <b>{a['total']}</b> · новых: <b>{a['new']}</b>\n"
              f"DAU / WAU / MAU: <b>{a['dau']} / {a['wau']} / {a['mau']}</b>\n"
              f"Активировали из новых: <b>{f['activated']}</b>\n"
              f"Плательщиков: <b>{p['payers']}</b> · продлений: <b>{p['renewals']}</b>\n\n"
              'Пользователи, закупы, платежи и удержание — в панели. Тестовые и операторские аккаунты исключены.')
        kb=types.InlineKeyboardMarkup()
        base=os.getenv('WEBAPP_URL','').rstrip('/')
        if base:
            kb.row(premium_button('Открыть панель',web_app=types.WebAppInfo(mini_app_url(base+'/admin'))))
        else:
            text+='\n\nДля веб-панели настройте WEBAPP_URL.'
        kb.row(payment_button('7 дней','ga:7'),payment_button('30 дней','ga:30'))
        if getattr(self.growth,'referrals',None) is not None:
            kb.row(premium_button('Заявки на вывод',callback_data='refadmin:menu'))
        if self.admin is not None:
            self.admin.add_home_buttons(kb)
        kb.row(payment_button('В меню','ny:menu'))
        if self.renderer:
            return await self.renderer.send(actor,text,parse_mode='HTML',reply_markup=kb)
        return await self.bot.send_message(actor,text,parse_mode='HTML',reply_markup=kb)

    def register(self):
        @self.bot.message_handler(commands=['admin','ads','users'])
        async def command(msg):
            if msg.chat.type=='private' and msg.chat.id==msg.from_user.id and self.growth.authorized(msg.from_user.id):
                await self.screen(msg.from_user.id)
        decorate=self.renderer.edit_current if self.renderer else lambda f:f
        @self.bot.callback_query_handler(func=lambda c:bool(c.data and c.data.startswith('ga:')))
        @decorate
        async def callback(call):
            if not call.message or call.message.chat.type!='private' or call.message.chat.id!=call.from_user.id:
                return
            if not self.growth.authorized(call.from_user.id):
                return await self.bot.answer_callback_query(call.id,'Нет доступа.',show_alert=True)
            await self.bot.answer_callback_query(call.id)
            days=30 if call.data=='ga:30' else 7
            await self.screen(call.from_user.id,days)


def register_growth(app, admin):
    growth=admin.growth
    def params(request):
        if not growth.authorized(request[ACTOR_KEY]):
            raise web.HTTPForbidden(text='Панель доступна только владельцу.')
        return int(request.query.get('days','30')),request.query.get('internal')=='1'
    async def body(request):
        raw=bytearray()
        async for chunk in request.content.iter_chunked(4096):
            raw.extend(chunk)
            if len(raw)>8192:
                raise ValueError('Запрос слишком большой.')
        data=json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError('Нужен объект JSON.')
        return data
    async def overview(request):
        days,internal=params(request)
        return web.json_response(await admin.read('overview',days,internal))
    async def operations(request):
        params(request)
        return web.json_response(await admin.read('operations'))
    async def campaigns(request):
        days,internal=params(request)
        if request.method=='POST':
            return web.json_response(growth.save_campaign(request[ACTOR_KEY],await body(request)))
        rows=await admin.read('campaigns',days,internal,request.query.get('attribution','first'))
        for row in rows:
            row['link']=growth.campaign(row['id'])['link']
        return web.json_response({'campaigns':rows})
    async def campaign(request):
        params(request)
        key=request.match_info['campaign']
        if request.method=='PATCH':
            return web.json_response(growth.save_campaign(request[ACTOR_KEY],await body(request),key))
        value=growth.campaign(key)
        value['expenses']=[dict(r) for r in growth.db.execute('SELECT * FROM growth_expenses WHERE campaign_id=? ORDER BY at DESC',(key,))]
        return web.json_response(value)
    async def expense(request):
        params(request)
        key=growth.add_expense(request[ACTOR_KEY],request.match_info['campaign'],await body(request),request.match_info.get('expense'))
        return web.json_response({'id':key})
    async def retention(request):
        _,internal=params(request)
        return web.json_response({'cohorts':await admin.read('retention',internal)})
    async def users(request):
        _,internal=params(request)
        search=request.query.get('q','')
        if len(search)>100:
            raise ValueError('Поиск слишком длинный.')
        return web.json_response(await admin.read('users',internal,search,int(request.query.get('offset','0')),50,request.query.get('plan','all')))
    async def user(request):
        _,internal=params(request)
        return web.json_response(await admin.read('user',int(request.match_info['user']),internal))
    async def payments(request):
        days,internal=params(request)
        return web.json_response(await admin.read('payments',days,internal,int(request.query.get('offset','0'))))
    async def settlement(request):
        params(request)
        data=await body(request)
        try:
            growth.settlement(request[ACTOR_KEY],request.match_info['order'],data.get('net_rub'))
        except WalletError as error:
            if str(error)=='insufficient_balance':
                raise web.HTTPConflict(text='Нельзя уменьшить награду: средства уже потрачены или зарезервированы. Сначала разберите баланс и заявки на вывод.') from None
            raise web.HTTPBadRequest(text='Не удалось согласовать реферальное начисление с подтверждённой выручкой.') from None
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error)) from None
        return web.json_response({'ok':True})
    async def export(request):
        days,internal=params(request)
        kind=request.query.get('kind','users')
        if kind=='users':
            data=await admin.read('users',internal,request.query.get('q',''),0,10000,request.query.get('plan','all'))
            rows=data['users']
            columns=['user_id','username','display_name','registered_at','legacy','last_ui','last_business','plan','pro_until','first_campaign','purchases','gross']
        elif kind=='campaigns':
            rows=await admin.read('campaigns',days,internal,request.query.get('attribution','first'))
            columns=['id','name','source','status','spend_rub','starts','unique_starts','new_users','activated','buyers','renewed','cac_rub','gross','net_rub','romi_recorded_pct']
        elif kind=='payments':
            rows=(await admin.read('payments',days,internal,0,10000))['orders']
            columns=['id','owner_id','provider','amount','currency','status','created_at','credited_at','failure_code','net_rub']
        else:
            raise ValueError('Экспорт недоступен.')
        stream=io.StringIO()
        writer=csv.writer(stream)
        writer.writerow(columns)
        def safe(value):
            if isinstance(value,dict):
                value=json.dumps(value,ensure_ascii=False)
            if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r')):
                return "'"+value
            return value
        writer.writerows([[safe(row.get(c,'')) for c in columns] for row in rows[:10000]])
        return web.Response(body=('\ufeff'+stream.getvalue()).encode('utf-8'),content_type='text/csv',
            headers={'Content-Disposition':'attachment; filename="nyan-'+kind+'.csv"','X-Export-Limit':'10000'})
    app.router.add_get('/api/admin/overview',overview)
    app.router.add_get('/api/admin/operations',operations)
    app.router.add_get('/api/admin/campaigns',campaigns)
    app.router.add_post('/api/admin/campaigns',campaigns)
    app.router.add_get('/api/admin/campaigns/{campaign}',campaign)
    app.router.add_patch('/api/admin/campaigns/{campaign}',campaign)
    app.router.add_post('/api/admin/campaigns/{campaign}/expenses',expense)
    app.router.add_patch('/api/admin/campaigns/{campaign}/expenses/{expense}',expense)
    app.router.add_get('/api/admin/retention',retention)
    app.router.add_get('/api/admin/users',users)
    app.router.add_get('/api/admin/users/{user}',user)
    app.router.add_get('/api/admin/payments',payments)
    app.router.add_post('/api/admin/payments/{order}/settlement',settlement)
    app.router.add_get('/api/admin/export',export)
