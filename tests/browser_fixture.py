"""Local synthetic-only browser fixture. Never reads .env or opens the working DB."""
import argparse
import asyncio
import tempfile
from pathlib import Path
from aiohttp import web
from release_support import Harness
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--combined',action='store_true')
    parser.add_argument('--rankings',action='store_true')
    parser.add_argument('--deep-data',action='store_true')
    parser.add_argument('--cards',action='store_true')
    parser.add_argument('--admin',action='store_true')
    parser.add_argument('--archive-pages',action='store_true')
    parser.add_argument('--free',action='store_true');parser.add_argument('--archive',action='store_true');args=parser.parse_args()
    temporary=tempfile.TemporaryDirectory();h=Harness(str(Path(temporary.name)/'synthetic.sqlite3'))
    h.db.execute('PRAGMA journal_mode=WAL')
    async def seed():
        for i in range(65):
            raw=h.message(i+1,text='Синтетический пример '+str(i),mid=i+1)
            raw['business_message']['chat']['id']=1000+i
            raw['business_message']['chat']['first_name']='Синтетический чат '+str(i)
            await h.feed(raw)
        if args.archive:
            import time
            edited=h.message(1001,'Исправленный текст сообщения',int(time.time()))
            edited['edited_business_message']['chat']['id']=1000
            await h.feed(edited)
            deleted=h.delete(1002);deleted['deleted_business_messages']['chat']['id']=1000
            await h.feed(deleted)
            own=h.message(1003,'Своя переписка: <script>window.archiveXss=true</script>\nВторая строка',mid=100)
            own['business_message']['chat']['id']=1000;own['business_message']['from']['id']=100
            await h.feed(own)
    asyncio.run(seed())
    if args.deep_data:
        import time
        words=' '.join('слово'+chr(0x430+i//32)+chr(0x430+i%32) for i in range(80))
        h.repo.record_message('synthetic-words',100,1,99000,dict(chat_id=1000,chat_name='Синтетический чат 0',
            sender_id=1000,type='text',text=words,sent_at=int(time.time()),metadata={}))
    if args.rankings:
        import time
        from business_tools.analytics import period_bounds
        now=int(time.time());start,_=period_bounds('7',now)
        for chat,old,current in [(1000,10,0),(1001,2,8)]:
            for i in range(old+current):
                h.repo.record_message('synthetic-ranks',100,1,10000+i,
                    dict(chat_id=chat,chat_name='Синтетический чат '+str(chat-1000),sender_id=chat,
                         type='text',text='пример',sent_at=start-86400 if i<old else now-1,metadata={}))
        for i,kind in enumerate(['gift','pinned_message','rich_message']):
            h.repo.record_message('synthetic-ranks',100,1,20000+i,
                dict(chat_id=1000,chat_name='Синтетический чат 0',sender_id=1000,
                     type=kind,text='',sent_at=now-1,metadata={}))
        h.db.execute('DELETE FROM observation_intervals WHERE account_id=100')
        # Simulate a recent restart with dated statistics from the past week.
        h.db.execute('INSERT INTO observation_intervals VALUES(100,?,NULL)',(now-3600,))
        h.db.execute("INSERT OR REPLACE INTO business_stats_progress VALUES('backfill_complete',1)")
    if args.combined:
        import time
        h.routes[101]=1;h.product.ensure(101,1)
        h.repo.record_message('second-account',101,1,1,dict(chat_id=1000,
            chat_name='Синтетический чат 0',sender_id=101,sent_at=int(time.time()),
            text='Второй аккаунт',type='text'))
    if args.archive_pages:
        import time
        now=int(time.time())
        for i in range(201):
            h.repo.archive.record(1,100,('c',2000+i,1),f'page-chat:{i}','delete',
                                 dict(type='text',text='Synthetic extra chat '+str(i),sent_at=now))
        for i in range(90):
            h.repo.archive.record(1,100,('c',1000,10000+i),f'page-message:{i}',
                                 'delete' if i%2 else 'edit',dict(type='text',text='Page marker '+str(i),sent_at=now))
        h.repo.archive.record(1,101,('second-account',1000,1),'other-account-archive','delete',
                             dict(type='text',text='Account 101 exclusive',sent_at=now))
    h.db.execute("UPDATE business_stats_progress SET value=1 WHERE name='backfill_complete'")
    for account in (500,600,700):
        h.routes[account]=account;h.product.ensure(account,account);h.repo.reset_continuity(account)
    h.db.execute("INSERT INTO connections VALUES('empty',600,600,1)")
    h.db.execute("INSERT INTO connections VALUES('off',700,700,0)");h.db.commit()
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    h.bot.get_me=AsyncMock(return_value=SimpleNamespace(username='SyntheticNyanBot'))
    service=BusinessToolsService(h.bot if args.cards else None,h.repo,None,{100:'Личный',101:'Второй',300:'Другой',500:'Новый',600:'Пустой',700:'Отключённый'})
    memberships = None
    if args.free:
        from memberships import Memberships
        memberships = Memberships(h.db)
        h.product.memberships = memberships
    admin=None
    if args.admin:
        from growth_fixture import seed_growth
        memberships,admin=seed_growth(h)
    app=create_app('test-token',h.repo,service,h.routes,product=h.product,memberships=memberships,growth_admin=admin)
    try:web.run_app(app,host='127.0.0.1',port=args.port,print=None)
    finally:h.close();temporary.cleanup()


if __name__=='__main__':main()
