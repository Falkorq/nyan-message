import time
import unittest
from datetime import datetime
from aiohttp.test_utils import TestClient,TestServer
from growth import Growth,MOSCOW,money,day_of
from growth_reports import GrowthReport
from growth_admin import GrowthAdmin
from memberships import Memberships,PERIOD_SECONDS
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from release_support import Harness
from test_webapp import signed,TOKEN


class GrowthTests(unittest.TestCase):
    def setUp(self):
        self.h=Harness();self.m=Memberships(self.h.db)
        self.g=Growth(self.h.db,self.h.routes,{100},{8814712297},'SyntheticBot')
        self.h.product.growth=self.g
        self.now=int(time.time())
        self.c=self.g.save_campaign(100,dict(name='Канал',source='Telegram',budget_rub=4100))

    def tearDown(self):self.h.close()

    def new(self,uid=500,at=None,campaign=None):
        self.h.routes[uid]=uid
        self.g.start(uid,(campaign or self.c)['payload'],'start:'+str(uid),'user'+str(uid),'User',now=at or self.now-60)

    def paid(self,uid=500,key='p1',at=None,currency='XTR',amount='149'):
        at=self.now-10 if at is None else at
        self.h.db.execute('INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,issued_at) VALUES(?,?,?,?,?,?,?,?,?)',
            (key,uid,'stars' if currency=='XTR' else 'xrocket',amount,currency,PERIOD_SECONDS,at-10,'test',at-9))
        self.h.db.commit();self.m.credit('stars' if currency=='XTR' else 'xrocket',key,key,amount,currency,at)

    def report(self,now=None):return GrowthReport(self.h.db,self.g.internal_ids,self.h.routes,now or self.now)

    def test_legacy_new_and_first_touch_idempotence(self):
        self.g.start(300,self.c['payload'],'legacy',now=self.now)
        self.new()
        second=self.g.save_campaign(100,dict(name='Другой'))
        self.g.start(500,second['payload'],'visit',now=self.now)
        self.g.start(500,second['payload'],'visit',now=self.now)
        r=self.report().overview(7)
        self.assertEqual(r['audience']['new'],1)
        self.assertEqual(r['audience']['legacy'],1)
        self.assertEqual(r['audience']['total'],2)
        self.assertEqual(self.report().user(500)['first_campaign'],self.c['id'])
        rows={c['id']:c for c in self.report().campaigns(7)}
        self.assertEqual(rows[second['id']]['starts'],1)
        self.assertEqual(rows[second['id']]['new_users'],0)

    def test_money_real_receipts_attribution_lifetime(self):
        self.new();self.paid();self.paid(key='p2',currency='USDT',amount='1.8625')
        second=self.g.save_campaign(100,dict(name='Ретаргетинг'))
        self.g.start(500,second['payload'],'return',now=self.now-15)
        self.g.add_expense(100,self.c['id'],dict(amount_rub='100',clicks=20,impressions=1000,at=self.now-50))
        self.g.settlement(100,'p1','120');self.g.settlement(100,'p2','140')
        r=self.report().overview(7)
        self.assertEqual(r['payments']['gross'],{'XTR':'149','USDT':'1.8625'})
        self.assertEqual(r['payments']['renewals'],1)
        self.assertEqual(r['payments']['net_rub'],'260.00')
        self.assertEqual(r['acquisition']['romi_recorded_pct'],160)
        c=next(c for c in self.report().campaigns(7) if c['id']==self.c['id'])
        self.assertEqual(c['buyers'],1);self.assertEqual(c['cac_rub'],100)
        self.assertEqual(c['ctr_pct'],2);self.assertEqual(c['lifetime']['paid_orders'],2)
        c=next(c for c in self.report().campaigns(7,attribution='last30') if c['id']==second['id'])
        self.assertEqual(c['paid_orders'],2);self.assertEqual(c['new_users'],0)
        self.assertEqual(self.m.status(500)['plan'],'pro')

    def test_internal_test_entitlement_not_revenue(self):
        self.new(8814712297)
        self.h.db.execute("INSERT INTO membership_test_overrides VALUES(8814712297,'pro',?,100,?)",(self.now+86400,self.now));self.h.db.commit()
        self.assertEqual(self.report().overview()['audience']['total'],1) # legacy owner 3
        included=self.report().overview(include_internal=True)
        self.assertEqual(included['audience']['test'],1)
        self.assertEqual(included['payments']['count'],0)

    def test_retention_exact_calendar_mature_not_passive(self):
        now=int(datetime(2026,10,24,12,tzinfo=MOSCOW).timestamp())
        at=int(datetime(2026,10,16,23,59,tzinfo=MOSCOW).timestamp())
        self.h.db.execute("UPDATE growth_meta SET value=? WHERE name='tracking_since'",(at-86400,))
        self.new(at=at)
        self.g.ui(500,'d1','callback',at+120)
        self.g.business(500,1,'business_message',now=at+7*86400)
        row=self.report(now).retention()[0]
        self.assertEqual(row['d1'],100)
        self.assertEqual(row['d7'],0)
        self.assertIsNone(row['d30'])
        self.assertEqual(day_of(at+120),'2026-10-17')

    def test_erasure_no_profile_resurrection_and_explicit_resume(self):
        self.new();self.paid();self.g.erase(500)
        self.g.start(500,self.c['payload'],'again','secret','Name')
        self.g.business(500,90,'delete',2)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_visits WHERE user_id=500').fetchone()[0],0)
        self.assertEqual(self.h.db.execute('SELECT username FROM growth_users WHERE user_id=500').fetchone()[0],'')
        self.assertEqual(self.report().overview()['payments']['count'],1)
        self.g.resume(500);self.g.ui(500,'resume')
        u=self.report().user(500)
        self.assertIsNone(u['registered_at']);self.assertIsNone(u['first_campaign'])

    def test_validation_roles_and_no_undefined_ratios(self):
        with self.assertRaises(PermissionError):self.g.save_campaign(300,dict(name='Denied'))
        for value in ('NaN','Infinity',-1,'1e1000'):
            with self.assertRaises(ValueError):money(value)
        with self.assertRaises(ValueError):self.g.settlement(100,'missing','149')
        with self.assertRaises(ValueError):self.g.add_expense(100,self.c['id'],dict(clicks=-1))
        row=self.report().campaigns()[0]
        self.assertIsNone(row['cac_rub']);self.assertIsNone(row['ctr_pct'])
        self.assertIsNone(self.report().overview()['funnel']['activation_pct'])

    def test_provider_failures_not_abandonment(self):
        self.new();self.paid()
        self.h.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,status,failure_code) VALUES('bad',500,'xrocket','2','USDT',1,?,'test','failed','bad_currency')",(self.now-7200,));self.h.db.commit()
        r=self.report().overview()
        self.assertEqual(r['payments']['failed'],1);self.assertEqual(r['payments']['abandoned'],0)
        self.assertEqual(next(p for p in r['providers'] if p['provider']=='xrocket')['paid'],0)

    def test_expense_correction_audit_and_partial_clicks(self):
        key=self.g.add_expense(100,self.c['id'],dict(amount_rub=100,clicks=10,impressions=100))
        self.g.add_expense(100,self.c['id'],dict(amount_rub=75,clicks=5,impressions=100),key)
        c=self.report().campaigns()[0]
        self.assertEqual(c['spend_rub'],'75.00');self.assertEqual(c['clicks'],5)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_expense_audit').fetchone()[0],2)
        self.g.add_expense(100,self.c['id'],dict(amount_rub=25))
        c=self.report().campaigns()[0]
        self.assertIsNone(c['clicks']);self.assertIsNone(c['ctr_pct'])

    def test_tied_start_times_last_touch_uses_arrival_order(self):
        self.new()
        second=self.g.save_campaign(100,dict(name='Второй'))
        self.g.start(500,self.c['payload'],'z9',now=self.now-20)
        self.g.start(500,second['payload'],'a10',now=self.now-20)
        self.paid()
        c=next(c for c in self.report().campaigns(attribution='last30') if c['id']==second['id'])
        self.assertEqual(c['paid_orders'],1)

    def test_pruning_and_missing_retention_not_reported_as_zero(self):
        self.new(at=self.now-200*86400)
        self.g.ui(500,'old','callback',self.now-199*86400)
        self.g.prune(self.now)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_events').fetchone()[0],0)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_visits').fetchone()[0],0)
        row=self.report().retention()[0]
        self.assertIsNone(row['d1']);self.assertIsNone(row['d7'])


class GrowthApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_settlement_cannot_hide_spent_referral_conflict(self):
        from unittest.mock import patch
        from referral_wallet import WalletError
        with patch.object(self.g,'settlement',side_effect=WalletError('insufficient_balance')):
            response=await self.req('payments/order/settlement','post',json={'net_rub':'0'})
        self.assertEqual(response.status,409)
        self.assertIn('зарезервированы',(await response.json())['error'])

    async def asyncSetUp(self):
        self.h=Harness();self.m=Memberships(self.h.db)
        self.g=Growth(self.h.db,self.h.routes,{100},bot_username='SyntheticBot')
        self.admin=GrowthAdmin(self.g)
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,BusinessToolsService(None,self.h.repo,None,{}),self.h.routes,product=self.h.product,memberships=self.m,growth_admin=self.admin)))
        await self.client.start_server()

    async def asyncTearDown(self):await self.client.close();self.h.close()

    async def req(self,path,method='get',actor=100,**kwargs):
        return await getattr(self.client,method)('/api/admin/'+path,headers={'Authorization':'tma '+signed(actor)},**kwargs)

    async def test_every_admin_route_owner_only_even_paid_customer(self):
        self.m.complimentary(3,True)
        for path,method in [('overview','get'),('operations','get'),('users','get'),('users/1','get'),('campaigns','get'),('campaigns','post'),('campaigns/x','patch'),('campaigns/x/expenses','post'),('payments','get'),('payments/x/settlement','post'),('retention','get'),('export','get')]:
            self.assertEqual((await self.req(path,method,300,json={} if method!='get' else None)).status,403,(path,method))
        self.assertEqual((await self.client.get('/api/admin/overview')).status,401)

    async def test_all_reports_empty_and_campaign_mutations_csv_safe(self):
        for path in ('overview','operations','users','campaigns','payments','retention'):
            res=await self.req(path);self.assertEqual(res.status,200,await res.text())
        res=await self.req('campaigns','post',json=dict(name='=HYPERLINK("bad")',source='Channel'))
        c=await res.json();self.assertEqual(res.status,200)
        self.assertTrue(c['link'].startswith('https://t.me/SyntheticBot?start=ad_'))
        self.assertEqual((await self.req('campaigns/'+c['id']+'/expenses','post',json=dict(amount_rub=100))).status,200)
        res=await self.req('export?kind=campaigns');text=await res.text()
        self.assertEqual(res.status,200);self.assertIn("'=HYPERLINK",text)
        self.assertEqual(res.headers['Cache-Control'],'no-store')
        res=await self.req('overview?days=999');self.assertEqual(res.status,400)


class GrowthPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_business_and_stale_edit_count_once(self):
        h=Harness();Memberships(h.db);g=Growth(h.db,h.routes,{300});h.product.growth=g
        try:
            await h.feed(h.message(1));await h.feed(h.message(1))
            await h.feed(h.message(2,edit=int(time.time())))
            await h.feed(h.message(3,edit=int(time.time())-10))
            await h.feed(h.delete(4))
            u=GrowthReport(h.db,g.internal_ids,h.routes).user(1)
            self.assertEqual((u['business_messages'],u['edits'],u['deletions']),(1,1,1))
        finally:h.close()
