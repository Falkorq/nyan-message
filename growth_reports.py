"""Read-only operator reports with explicit cohorts, units and missing values."""
import statistics
import math
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from growth import MOSCOW, day_of
from storage_metrics import database_storage


def ratio(a,b,percent=True):
    return round(float(a)/float(b)*(100 if percent else 1),2) if b else None


def totals(rows, field='amount'):
    result = defaultdict(Decimal)
    for row in rows:
        result[row['currency']] += Decimal(row[field])
    return {k:str(v) for k,v in result.items()}


class GrowthReport:
    def __init__(self, db, internal_ids=(), routes=None, now=None):
        self.db, self.internal_ids, self.routes = db,set(internal_ids),routes or {}
        self.now = int(time.time()) if now is None else int(now)

    def dataset(self, include_internal=False):
        users = {r['user_id']:dict(r) for r in self.db.execute('SELECT * FROM growth_users WHERE erased_at IS NULL')
                 if include_internal or r['user_id'] not in self.internal_ids}
        paid = [dict(r) for r in self.db.execute('SELECT p.*,s.net_rub,s.at settled_at FROM purchase_orders p '
            "LEFT JOIN growth_settlements s ON s.order_id=p.id WHERE p.provider<>'balance' AND p.credited_at IS NOT NULL AND p.credited_at<=? "
            'ORDER BY p.credited_at,p.id',(self.now,)) if include_internal or r['owner_id'] not in self.internal_ids]
        memberships = {r['owner_id']:dict(r) for r in self.db.execute('SELECT * FROM memberships')}
        bonuses = {r['owner_id']:r['pro_until'] for r in self.db.execute('SELECT owner_id,pro_until FROM membership_bonuses')}
        referrals = {r['owner_id']:r['pro_until'] for r in self.db.execute('SELECT owner_id,pro_until FROM membership_referral_bonuses')}
        overrides = {r['owner_id']:dict(r) for r in self.db.execute('SELECT * FROM membership_test_overrides')}
        manual = ({r['owner_id']:dict(r) for r in self.db.execute('SELECT * FROM membership_manual_terms')}
                  if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='membership_manual_terms'").fetchone()
                  else {})
        for u in users.values():
            m = memberships.get(u['user_id'],{})
            test = overrides.get(u['user_id'])
            term = manual.get(u['user_id'])
            u['internal'] = u['user_id'] in self.internal_ids
            base = max(m.get('pro_until',0),bonuses.get(u['user_id'],0),referrals.get(u['user_id'],0))
            if test:
                u['pro_until'] = test['pro_until']
            elif term and term['mode']=='exact':
                u['pro_until'] = term['pro_until']
            else:
                u['pro_until'] = max(base, term['pro_until'] if term else 0)
            u['gift'] = bool(m.get('complimentary')) and not test
            u['complimentary'] = u['gift'] and not (term and term['mode'] == 'exact')
            u['test_mode'] = test is not None
            u['manual_until'] = term['pro_until'] if term else 0
            u['manual_mode'] = term['mode'] if term else None
            u['plan'] = ('pro' if test['mode']=='pro' and test['pro_until']>self.now else 'free') if test else (
                'pro' if (m.get('complimentary') and not (term and term['mode']=='exact')) or u['pro_until']>self.now else 'free')
        by_user = defaultdict(list)
        for order in paid:
            by_user[order['owner_id']].append(order)
        return users,paid,by_user

    def bounds(self, days):
        if days not in (1,7,30,90,180):
            raise ValueError('Период: 1, 7, 30, 90 или 180 дней.')
        today = datetime.fromtimestamp(self.now,MOSCOW).replace(hour=0,minute=0,second=0,microsecond=0)
        return int((today-timedelta(days=days-1)).timestamp()), self.now

    def overview(self, days=30, include_internal=False):
        start,end = self.bounds(days)
        users,paid,by_user = self.dataset(include_internal)
        selected = [p for p in paid if start<=p['credited_at']<=end]
        daily = [dict(r) for r in self.db.execute('SELECT * FROM growth_daily WHERE day>=? AND day<=?',
                   (day_of(self.now-180*86400),day_of(end))) if r['user_id'] in users]
        def active(n,ui=True):
            bound = day_of(self.bounds(n)[0])
            return {r['user_id'] for r in daily if r['day']>=bound and (r['ui_actions']>0 if ui else r['business_messages']+r['edits']+r['deletions']>0)}
        dau,wau,mau = (len(active(n)) for n in (1,7,30))
        cohort = [u for u in users.values() if u['registered_at'] is not None and start<=u['registered_at']<=end]
        activated = [u for u in cohort if u['activated_at'] is not None]
        delays = sorted(u['activated_at']-u['registered_at'] for u in activated if u['activated_at']>=u['registered_at'])
        period_daily = [r for r in daily if r['day']>=day_of(start)]
        period_ui = {r['user_id'] for r in period_daily if r['ui_actions']>0}
        service_users = period_ui | {r['user_id'] for r in period_daily if r['business_messages']+r['edits']+r['deletions']>0} | {p['owner_id'] for p in selected}
        period_orders = [dict(r) for r in self.db.execute("SELECT * FROM purchase_orders WHERE provider<>'balance' AND created_at BETWEEN ? AND ? "
                         'AND (subscription_root IS NULL OR subscription_root=id)', (start,end))
                         if include_internal or r['owner_id'] not in self.internal_ids]
        expenses = [dict(r) for r in self.db.execute('SELECT * FROM growth_expenses WHERE at BETWEEN ? AND ?', (start,end))]
        expense = sum((Decimal(r['amount_rub']) for r in expenses),Decimal(0))
        net = sum((Decimal(p['net_rub']) for p in selected if p['net_rub'] is not None),Decimal(0))
        gross = totals(selected)
        payers = {p['owner_id'] for p in selected}
        first_payers = {owner for owner,orders in by_user.items() if start<=orders[0]['credited_at']<=end}
        renewal_orders = [p for p in selected if by_user[p['owner_id']][0]['id']!=p['id']]
        ends = {}
        active_at_start = set()
        for p in paid:
            owner = p['owner_id']
            finish = max(ends.get(owner,0),p['credited_at'])+p['period_seconds']
            ends[owner] = finish
            if p['credited_at']<=start<finish:
                active_at_start.add(owner)
        churned = {u for u in active_at_start if ends[u]<=end}
        upcoming = sum(1 for u in users.values() if not u['complimentary'] and not u['test_mode'] and self.now<u['pro_until']<=self.now+7*86400)
        connections = [dict(r) for r in self.db.execute('SELECT account_id,MAX(enabled) enabled FROM connections GROUP BY account_id')]
        connected_owners = {self.routes.get(r['account_id']) for r in connections if r['enabled']}
        series = defaultdict(lambda:Counter(ui_users=0,service_users=0,new_users=0,messages=0))
        service_days=defaultdict(set)
        for r in period_daily:
            series[r['day']]['ui_users'] += int(r['ui_actions']>0)
            if r['ui_actions']+r['business_messages']+r['edits']+r['deletions']>0:
                service_days[r['day']].add(r['user_id'])
            series[r['day']]['messages'] += r['business_messages']
        for p in selected:
            service_days[day_of(p['credited_at'])].add(p['owner_id'])
        for day,owners in service_days.items():
            series[day]['service_users']=len(owners)
        for u in cohort:
            series[day_of(u['registered_at'])]['new_users']+=1
        for offset in range(days):
            series.setdefault(day_of(start+offset*86400),Counter())
        tracking = self.db.execute("SELECT value FROM growth_meta WHERE name='tracking_since'").fetchone()[0]
        events=[dict(r) for r in self.db.execute('SELECT user_id,kind FROM growth_events WHERE at BETWEEN ? AND ?',(start,end)) if r['user_id'] in users]
        interest={kind:len({r['user_id'] for r in events if r['kind']==kind}) for kind in ('subscription_view','checkout_open','payment_attempt','pro_example_view','pro_subscription_click','payment_success')}
        providers=[]
        for provider in sorted({p['provider'] for p in period_orders+selected}):
            attempts=[p for p in period_orders if p['provider']==provider]
            receipts=[p for p in selected if p['provider']==provider]
            providers.append(dict(provider=provider,attempts=len(attempts),issued=sum(p['issued_at'] is not None for p in attempts),
                failed=sum(p['status']=='failed' for p in attempts),paid=len(receipts),gross=totals(receipts),
                conversion_pct=ratio(sum(p['credited_at'] is not None for p in attempts),len(attempts))))
        pay_delays=[by_user[u['user_id']][0]['credited_at']-u['registered_at'] for u in cohort
                    if u['user_id'] in by_user and by_user[u['user_id']][0]['credited_at']>=u['registered_at']]
        return dict(period_days=days,tracking_since=tracking,partial_period=start<tracking,
            payment_interest=interest,providers=providers,
            audience=dict(total=len(users),legacy=sum(u['legacy'] for u in users.values()),new=len(cohort),
                dau=dau,wau=wau,mau=mau,active_period=len(period_ui),service_active=len(service_users),
                stickiness_pct=ratio(dau,mau),connected=sum(u in connected_owners for u in users),
                free=sum(u['plan']=='free' for u in users.values()),pro=sum(u['plan']=='pro' for u in users.values()),
                complimentary=sum(u['complimentary'] for u in users.values()),test=sum(u['test_mode'] for u in users.values()),
                inactive_7d=sum(u['last_ui'] is not None and u['last_ui']<self.now-7*86400 for u in users.values()),
                inactive_30d=sum(u['last_ui'] is not None and u['last_ui']<self.now-30*86400 for u in users.values())),
            funnel=dict(registrations=len(cohort),connected=sum(u['connected_at'] is not None for u in cohort),
                activated=len(activated),activation_pct=ratio(len(activated),len(cohort)),
                buyers=sum(u['user_id'] in by_user for u in cohort),
                paid_pct=ratio(sum(u['user_id'] in by_user for u in cohort),len(cohort)),
                renewed=sum(len(by_user.get(u['user_id'],[]))>1 for u in cohort),
                first_purchase_median_seconds=statistics.median(pay_delays) if pay_delays else None,
                activation_median_seconds=statistics.median(delays) if delays else None,
                activation_p90_seconds=delays[math.ceil(len(delays)*.9)-1] if delays else None),
            payments=dict(count=len(selected),payers=len(payers),first_payers=len(first_payers),renewals=len(renewal_orders),
                gross=gross,net_rub=str(net),net_recorded=sum(p['net_rub'] is not None for p in selected),
                arppu={k:str(Decimal(v)/len(payers)) for k,v in gross.items()} if payers else {},
                arpu={k:str(Decimal(v)/len(service_users)) for k,v in gross.items()} if service_users else {},
                attempts=len(period_orders),pending=sum(p['credited_at'] is None and p['status'] in ('active','creating') and p['created_at']>self.now-3600 for p in period_orders),
                failed=sum(p['status']=='failed' for p in period_orders),
                abandoned=sum(p['credited_at'] is None and p['status']!='failed' and p['created_at']<=self.now-3600 for p in period_orders),
                order_conversion_pct=ratio(sum(p['credited_at'] is not None for p in period_orders),len(period_orders)),
                expiring_7d=upcoming,lapsed_period=sum(start<=e<=end for e in ends.values()),
                churn_base=len(active_at_start),churned=len(churned),churn_pct=ratio(len(churned),len(active_at_start))),
            acquisition=dict(spend_rub=str(expense),net_profit_recorded_rub=str(net-expense),
                roas_recorded=ratio(net,expense,False),romi_recorded_pct=ratio(net-expense,expense)),
            usage=dict(messages=sum(r['business_messages'] for r in period_daily),edits=sum(r['edits'] for r in period_daily),
                deletions=sum(r['deletions'] for r in period_daily),miniapp_users=len({r['user_id'] for r in period_daily if r['api_reads']>0}),
                api_reads=sum(r['api_reads'] for r in period_daily)),
            series=[dict(day=day,**counts) for day,counts in sorted(series.items())])

    def operations(self):
        tables={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        def scalar(table,sql,default=0):
            if table not in tables:
                return default
            row=self.db.execute(sql).fetchone()
            return row[0] if row and row[0] is not None else default
        return dict(incoming=dict(
            pending=scalar('incoming_updates','SELECT COUNT(*) FROM incoming_updates WHERE done_at IS NULL AND quarantined_at IS NULL'),
            quarantined=scalar('incoming_updates','SELECT COUNT(*) FROM incoming_updates WHERE quarantined_at IS NOT NULL')),
            emoji_state=scalar('notification_capabilities','SELECT emoji_state FROM notification_capabilities WHERE id=1','unknown'),
            outbox=dict(pending=scalar('outbox','SELECT COUNT(*) FROM outbox WHERE failed=0'),
                        failed=scalar('outbox','SELECT COUNT(*) FROM outbox WHERE failed<>0')),
            last_poll=scalar('receiver_runtime','SELECT last_poll FROM receiver_runtime WHERE id=1',None),
            maintenance_at=scalar('business_stats_progress',"SELECT value FROM business_stats_progress WHERE name='maintenance_at'",None),
            **database_storage(self.db),
            paused_collection=scalar('account_state','SELECT COUNT(DISTINCT owner_id) FROM account_state WHERE collecting=0'),
            paused_notifications=scalar('notification_preferences','SELECT COUNT(*) FROM notification_preferences WHERE paused=1'),
            erased_profiles=scalar('growth_users','SELECT COUNT(*) FROM growth_users WHERE erased_at IS NOT NULL'))

    def campaigns(self, days=30, include_internal=False, attribution='first'):
        if attribution not in ('first','last30'):
            raise ValueError('attribution')
        start,end = self.bounds(days)
        users,paid,by_user = self.dataset(include_internal)
        visits = [dict(r) for r in self.db.execute('SELECT * FROM growth_visits ORDER BY at,rowid') if r['user_id'] in users]
        by_owner = defaultdict(list)
        for v in visits:
            by_owner[v['user_id']].append(v)
        def source(payment):
            if attribution=='first':
                return users.get(payment['owner_id'],{}).get('first_campaign')
            matches = [v for v in by_owner[payment['owner_id']] if v['campaign_id'] and payment['credited_at']-30*86400<=v['at']<=payment['credited_at']]
            return matches[-1]['campaign_id'] if matches else None
        assigned = [(p,source(p)) for p in paid if start<=p['credited_at']<=end]
        expenses = [dict(r) for r in self.db.execute('SELECT * FROM growth_expenses WHERE at BETWEEN ? AND ?', (start,end))]
        lifetime_expenses=[dict(r) for r in self.db.execute('SELECT * FROM growth_expenses WHERE at<=?',(end,))]
        activity={(r['user_id'],r['day']) for r in self.db.execute('SELECT user_id,day FROM growth_daily WHERE ui_actions>0')}
        result = []
        for c in self.db.execute('SELECT * FROM growth_campaigns ORDER BY created_at DESC'):
            row = dict(c)
            relevant = [v for v in visits if v['campaign_id']==c['id'] and start<=v['at']<=end]
            cohort = [u for u in users.values() if u['first_campaign']==c['id'] and u['registered_at'] is not None and start<=u['registered_at']<=end]
            costs = [e for e in expenses if e['campaign_id']==c['id']]
            spent = sum((Decimal(e['amount_rub']) for e in costs),Decimal(0))
            orders = [p for p,s in assigned if s==c['id']]
            net = sum((Decimal(p['net_rub']) for p in orders if p['net_rub'] is not None),Decimal(0))
            activated = sum(u['activated_at'] is not None for u in cohort)
            buyers = sum(u['user_id'] in by_user for u in cohort)
            clicks = sum(e['clicks'] or 0 for e in costs) if costs and all(e['clicks'] is not None for e in costs) else None
            views = sum(e['impressions'] or 0 for e in costs) if costs and all(e['impressions'] is not None for e in costs) else None
            row.update(starts=len(relevant),unique_starts=len({v['user_id'] for v in relevant}),new_users=len(cohort),
                returning_starts=sum(not v['is_new'] for v in relevant),connected=sum(u['connected_at'] is not None for u in cohort),
                activated=activated,buyers=buyers,renewed=sum(len(by_user.get(u['user_id'],[]))>1 for u in cohort),
                activation_pct=ratio(activated,len(cohort)),paid_pct=ratio(buyers,len(cohort)),
                spend_rub=str(spent),clicks=clicks,impressions=views,ctr_pct=ratio(clicks,views) if clicks is not None else None,
                cpc_rub=ratio(spent,clicks,False),cpm_rub=round(float(spent)/views*1000,2) if views else None,
                cpa_start_rub=ratio(spent,len({v['user_id'] for v in relevant}),False),
                cpa_registered_rub=ratio(spent,len(cohort),False),cpa_activated_rub=ratio(spent,activated,False),
                cac_rub=ratio(spent,buyers,False),paid_orders=len(orders),gross=totals(orders),net_rub=str(net),
                net_recorded=sum(p['net_rub'] is not None for p in orders),
                romi_recorded_pct=ratio(net-spent,spent),roas_recorded=ratio(net,spent,False),
                payload='ad_'+c['id'])
            lifetime=[u for u in users.values() if u['first_campaign']==c['id'] and u['registered_at'] is not None]
            ids={u['user_id'] for u in lifetime}
            receipts=[p for p in paid if p['owner_id'] in ids]
            lifetime_cost=sum((Decimal(e['amount_rub']) for e in lifetime_expenses if e['campaign_id']==c['id']),Decimal(0))
            tracking_day=day_of(self.db.execute("SELECT value FROM growth_meta WHERE name='tracking_since'").fetchone()[0])
            mature=[u for u in lifetime if max(tracking_day,day_of(end-180*86400))<=day_of(u['registered_at']+7*86400)<day_of(end)]
            earned=sum((Decimal(p['net_rub']) for p in receipts if p['net_rub'] is not None),Decimal(0))
            row['lifetime']=dict(users=len(lifetime),buyers=sum(u in by_user for u in ids),
                spend_rub=str(lifetime_cost),gross=totals(receipts),paid_orders=len(receipts),net_rub=str(earned),
                net_recorded=sum(p['net_rub'] is not None for p in receipts),
                observed_ltv={k:str(Decimal(v)/len(lifetime)) for k,v in totals(receipts).items()} if lifetime else {},
                net_ltv_rub=str(earned/len(lifetime)) if lifetime else None,
                cac_rub=ratio(lifetime_cost,sum(u in by_user for u in ids),False),
                romi_recorded_pct=ratio(earned-lifetime_cost,lifetime_cost),
                retention_d7_pct=ratio(sum((u['user_id'],day_of(u['registered_at']+7*86400)) in activity for u in mature),len(mature)),
                retention_d7_mature=len(mature))
            result.append(row)
        return result

    def retention(self, include_internal=False):
        users,paid,by_user = self.dataset(include_internal)
        today = date.fromisoformat(day_of(self.now))
        retained_since=day_of(self.now-180*86400)
        tracking_day=day_of(self.db.execute("SELECT value FROM growth_meta WHERE name='tracking_since'").fetchone()[0])
        activity = {(r['user_id'],r['day']) for r in self.db.execute('SELECT user_id,day FROM growth_daily WHERE ui_actions>0')}
        groups = defaultdict(list)
        for u in users.values():
            if u['registered_at'] is not None:
                groups[day_of(u['registered_at'])].append(u)
        result = []
        for cohort_day,cohort in sorted(groups.items(),reverse=True):
            row = dict(day=cohort_day,users=len(cohort),buyers=sum(u['user_id'] in by_user for u in cohort))
            for n in (1,7,30):
                target = date.fromisoformat(cohort_day)+timedelta(days=n)
                mature = target<today
                observed=target.isoformat()>=max(retained_since,tracking_day)
                row['d'+str(n)] = ratio(sum((u['user_id'],target.isoformat()) in activity for u in cohort),len(cohort)) if mature and observed else None
                row['d'+str(n)+'_mature'] = mature
            result.append(row)
        return result[:180]

    def users(self, include_internal=False, search='', offset=0, limit=50, plan='all'):
        if not 0<=offset<=1000000 or not 1<=limit<=10000 or plan not in ('all','free','pro','paid','unactivated','inactive'):
            raise ValueError('filters')
        users,paid,by_user = self.dataset(include_internal)
        query = search.strip().casefold()
        result = []
        for u in users.values():
            if query and query not in (str(u['user_id'])+' '+u['username']+' '+u['display_name']).casefold():
                continue
            if plan in ('free','pro') and u['plan']!=plan:
                continue
            if plan=='paid' and u['user_id'] not in by_user:
                continue
            if plan=='unactivated' and u['activated_at'] is not None:
                continue
            if plan=='inactive' and (u['last_ui'] is None or u['last_ui']>self.now-7*86400):
                continue
            u.update(purchases=len(by_user[u['user_id']]),gross=totals(by_user[u['user_id']]))
            result.append(u)
        result.sort(key=lambda u:u['last_ui'] or u['registered_at'] or u['known_since'],reverse=True)
        return dict(total=len(result),offset=offset,limit=limit,users=result[offset:offset+limit])

    def user(self, user_id, include_internal=False):
        users,paid,by_user = self.dataset(include_internal)
        if user_id not in users:
            raise ValueError('Пользователь недоступен или удалил профиль.')
        u = users[user_id]
        u['payments'] = by_user[user_id]
        u['visits'] = [dict(r) for r in self.db.execute('SELECT campaign_id,at,is_new FROM growth_visits WHERE user_id=? ORDER BY at DESC LIMIT 50',(user_id,))]
        u['daily'] = [dict(r) for r in self.db.execute('SELECT * FROM growth_daily WHERE user_id=? ORDER BY day DESC LIMIT 90',(user_id,))]
        u['events'] = [dict(r) for r in self.db.execute('SELECT kind,at FROM growth_events WHERE user_id=? ORDER BY at DESC LIMIT 50',(user_id,))]
        u['gross'] = totals(by_user[user_id])
        return u

    def payments(self, days=30, include_internal=False, offset=0, limit=50):
        start,end = self.bounds(days)
        if not 0<=offset<=1000000 or not 1<=limit<=10000:
            raise ValueError('pagination')
        rows = [dict(r) for r in self.db.execute('SELECT p.*,s.net_rub FROM purchase_orders p LEFT JOIN growth_settlements s '
            'ON s.order_id=p.id WHERE p.created_at BETWEEN ? AND ? ORDER BY p.created_at DESC',(start,end))
            if include_internal or r['owner_id'] not in self.internal_ids]
        return dict(total=len(rows),offset=offset,orders=rows[offset:offset+limit])
