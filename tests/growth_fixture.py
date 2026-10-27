"""Synthetic owner analytics preview; no live secrets, accounts or payments."""
import time
from growth import Growth,day_of
from growth_admin import GrowthAdmin
from memberships import Memberships,PERIOD_SECONDS


def seed_growth(h):
    now=int(time.time());m=Memberships(h.db)
    g=Growth(h.db,h.routes,{100},bot_username='SyntheticNyanBot');h.product.growth=g
    h.db.execute("UPDATE growth_meta SET value=? WHERE name='tracking_since'",(now-45*86400,))
    campaigns=[g.save_campaign(100,dict(name=n,source='Telegram',budget_rub=b)) for n,b in [('Канал про Telegram',4100),('Подборка сервисов',2500),('Тестовое размещение',500)]]
    for i in range(55):
        uid=5000+i;h.routes[uid]=uid
        at=now-(i%35)*86400-3600
        g.start(uid,campaigns[i%3]['payload'],'s'+str(i),'synthetic'+str(i),'Тестовый пользователь '+str(i),at)
        if i%4!=0:
            g.connected(uid,True,'connection'+str(i),at+60)
            g.business(uid,i,'business_message',count=15+i,now=at+120)
        g.ui(uid,'ui'+str(i),now=now-(i%12)*86400)
        if i%3==0:
            g.ui(uid,'d7'+str(i),now=at+7*86400 if at+7*86400<now else now)
            key='synthetic-order-'+str(i)
            h.db.execute('INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,issued_at) VALUES(?,?,?,?,?,?,?,?,?)',
                (key,uid,'stars','149','XTR',PERIOD_SECONDS,at+300,'synthetic',at+301));h.db.commit()
            m.credit('stars',key,key,'149','XTR',at+310)
            if i%2==0:g.settlement(100,key,'120.50')
    for i,c in enumerate(campaigns):
        g.add_expense(100,c['id'],dict(amount_rub=c['budget_rub'],impressions=20000+i*7000,clicks=300+i*120,at=now-2*86400,note='Синтетический отчёт'))
    h.db.commit()
    return m,GrowthAdmin(g)
