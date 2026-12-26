"""Product telemetry: IDs, counters and attribution only; never message bodies."""
import asyncio
import json
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

MOSCOW = timezone(timedelta(hours=3))


def day_of(stamp):
    return datetime.fromtimestamp(stamp, MOSCOW).date().isoformat()


def money(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or not 0 <= result <= Decimal('1000000000'):
            raise ValueError('Сумма должна быть от 0 до 1 000 000 000.')
        return str(result.quantize(Decimal('.01')))
    except (InvalidOperation, TypeError):
        raise ValueError('Некорректная сумма.') from None


class Growth:
    def __init__(self, db, routes, operators, internal_ids=(), bot_username=''):
        self.db, self.routes = db, routes
        self.operators = set(operators)
        self.internal_ids = set(internal_ids) | {routes.get(a,a) for a in operators}
        self.bot_username = bot_username.strip().lstrip('@')
        self._api_lock = threading.Lock()
        self._api_buffer = {}
        db.executescript('''
          CREATE TABLE IF NOT EXISTS growth_meta(name TEXT PRIMARY KEY,value INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS growth_campaigns(
            id TEXT PRIMARY KEY,name TEXT NOT NULL,source TEXT NOT NULL,status TEXT NOT NULL,
            budget_rub TEXT NOT NULL,post_url TEXT NOT NULL,notes TEXT NOT NULL,
            created_at INTEGER NOT NULL,created_by INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS growth_users(
            user_id INTEGER PRIMARY KEY,registered_at INTEGER,known_since INTEGER NOT NULL,
            username TEXT NOT NULL DEFAULT '',display_name TEXT NOT NULL DEFAULT '',
            first_campaign TEXT,first_seen INTEGER,last_ui INTEGER,last_business INTEGER,
            connected_at INTEGER,activated_at INTEGER,legacy INTEGER NOT NULL DEFAULT 0,
            legacy_activated INTEGER NOT NULL DEFAULT 0,erased_at INTEGER,
            business_messages INTEGER NOT NULL DEFAULT 0,edits INTEGER NOT NULL DEFAULT 0,deletions INTEGER NOT NULL DEFAULT 0);
          CREATE INDEX IF NOT EXISTS growth_users_source ON growth_users(first_campaign,registered_at);
          CREATE TABLE IF NOT EXISTS growth_visits(
            event_key TEXT PRIMARY KEY,user_id INTEGER NOT NULL,campaign_id TEXT,at INTEGER NOT NULL,
            is_new INTEGER NOT NULL,registered INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS growth_visits_campaign ON growth_visits(campaign_id,at,user_id);
          CREATE INDEX IF NOT EXISTS growth_visits_at ON growth_visits(at);
          CREATE TABLE IF NOT EXISTS growth_events(
            event_key TEXT PRIMARY KEY,user_id INTEGER NOT NULL,kind TEXT NOT NULL,at INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS growth_events_owner ON growth_events(user_id,at,kind);
          CREATE INDEX IF NOT EXISTS growth_events_at ON growth_events(at);
          CREATE TABLE IF NOT EXISTS growth_daily(
            user_id INTEGER NOT NULL,day TEXT NOT NULL,ui_actions INTEGER NOT NULL DEFAULT 0,
            api_reads INTEGER NOT NULL DEFAULT 0,business_messages INTEGER NOT NULL DEFAULT 0,
            edits INTEGER NOT NULL DEFAULT 0,deletions INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id,day));
          CREATE INDEX IF NOT EXISTS growth_daily_day ON growth_daily(day,user_id);
          CREATE TABLE IF NOT EXISTS growth_expenses(
            id TEXT PRIMARY KEY,campaign_id TEXT NOT NULL,amount_rub TEXT NOT NULL,
            impressions INTEGER,clicks INTEGER,at INTEGER NOT NULL,note TEXT NOT NULL,created_by INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS growth_settlements(
            order_id TEXT PRIMARY KEY,net_rub TEXT NOT NULL,at INTEGER NOT NULL,updated_by INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS growth_finance_audit(
            id INTEGER PRIMARY KEY,order_id TEXT NOT NULL,old_value TEXT,new_value TEXT NOT NULL,
            at INTEGER NOT NULL,actor INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS growth_expense_audit(
            id INTEGER PRIMARY KEY,expense_id TEXT NOT NULL,old_value TEXT,new_value TEXT NOT NULL,
            at INTEGER NOT NULL,actor INTEGER NOT NULL);
        ''')
        now = int(time.time())
        db.execute("INSERT OR IGNORE INTO growth_meta VALUES('tracking_since',?)", (now,))
        # Existing routes are known legacy users, not new registrations today.
        for owner in set(routes.values()):
            db.execute('INSERT OR IGNORE INTO growth_users(user_id,known_since,legacy) VALUES(?,?,1)', (owner,now))
        db.commit()

    def authorized(self, actor):
        return actor in self.operators

    def require_operator(self, actor):
        if not self.authorized(actor):
            raise PermissionError('Панель доступна только владельцу.')

    def ensure(self, owner, now=None):
        now = int(time.time()) if now is None else int(now)
        self.db.execute('INSERT OR IGNORE INTO growth_users(user_id,known_since,first_seen) VALUES(?,?,?)', (owner,now,now))

    def campaign(self, campaign_id):
        row = self.db.execute('SELECT * FROM growth_campaigns WHERE id=?',(campaign_id,)).fetchone()
        if not row:
            raise ValueError('Кампания не найдена.')
        result = dict(row)
        result['payload'] = 'ad_'+result['id']
        result['link'] = ('https://t.me/'+self.bot_username+'?start='+result['payload']) if self.bot_username else None
        return result

    def save_campaign(self, actor, data, campaign_id=None):
        self.require_operator(actor)
        name, source = str(data.get('name','')).strip(), str(data.get('source','')).strip()
        status = data.get('status','active')
        post, notes = str(data.get('post_url','')).strip(), str(data.get('notes','')).strip()
        if not name or len(name)>100 or len(source)>100 or len(notes)>1000 or status not in ('active','paused','completed'):
            raise ValueError('Проверьте название, источник и статус кампании.')
        if post and (not post.startswith('https://') or len(post)>500):
            raise ValueError('Ссылка на пост должна начинаться с https://.')
        budget = money(data.get('budget_rub',0))
        if campaign_id:
            self.campaign(campaign_id)
            self.db.execute('UPDATE growth_campaigns SET name=?,source=?,status=?,budget_rub=?,post_url=?,notes=? WHERE id=?',
                            (name,source,status,budget,post,notes,campaign_id))
        else:
            campaign_id = secrets.token_urlsafe(9)
            self.db.execute('INSERT INTO growth_campaigns VALUES(?,?,?,?,?,?,?,?,?)',
                (campaign_id,name,source,status,budget,post,notes,int(time.time()),actor))
        self.db.commit()
        return self.campaign(campaign_id)

    def add_expense(self, actor, campaign_id, data, expense_id=None):
        self.require_operator(actor)
        self.campaign(campaign_id)
        values = []
        for key in ('impressions','clicks'):
            value = data.get(key)
            if value in ('',None):
                values.append(None)
            elif type(value) is int and 0 <= value <= 1000000000:
                values.append(value)
            else:
                raise ValueError('Показы и клики: целое неотрицательное число или пустое поле.')
        stamp = data.get('at',int(time.time()))
        if type(stamp) is not int or not 0 < stamp < 2**40:
            raise ValueError('Некорректная дата расхода.')
        note = str(data.get('note','')).strip()
        if len(note)>500:
            raise ValueError('Примечание слишком длинное.')
        old=None
        if expense_id:
            old=self.db.execute('SELECT * FROM growth_expenses WHERE id=? AND campaign_id=?',(expense_id,campaign_id)).fetchone()
            if not old:
                raise ValueError('Расход не найден.')
        expense_id=expense_id or secrets.token_hex(8)
        row=(expense_id,campaign_id,money(data.get('amount_rub',0)),*values,stamp,note,actor)
        with self.db:
            self.db.execute('INSERT INTO growth_expenses VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '
                'amount_rub=excluded.amount_rub,impressions=excluded.impressions,clicks=excluded.clicks,at=excluded.at,note=excluded.note',row)
            self.db.execute('INSERT INTO growth_expense_audit(expense_id,old_value,new_value,at,actor) VALUES(?,?,?,?,?)',
                (expense_id,json.dumps(dict(old),ensure_ascii=False) if old else None,json.dumps(row,ensure_ascii=False),int(time.time()),actor))
        return expense_id

    def settlement(self, actor, order_id, amount):
        self.require_operator(actor)
        order = self.db.execute('SELECT credited_at,provider FROM purchase_orders WHERE id=?',(order_id,)).fetchone()
        if not order or order[0] is None:
            raise ValueError('Чистое поступление можно указать только для подтверждённой оплаты.')
        value, now = money(amount), int(time.time())
        if order['provider']=='balance' and Decimal(value)!=0:
            raise ValueError('Оплата с баланса не создаёт нового денежного поступления. Чистая выручка этого заказа — 0 ₽.')
        old = self.db.execute('SELECT net_rub FROM growth_settlements WHERE order_id=?',(order_id,)).fetchone()
        with self.db:
            self.db.execute('INSERT INTO growth_settlements VALUES(?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET '
                            'net_rub=excluded.net_rub,at=excluded.at,updated_by=excluded.updated_by', (order_id,value,now,actor))
            audit = self.db.execute('INSERT INTO growth_finance_audit(order_id,old_value,new_value,at,actor) VALUES(?,?,?,?,?)',
                            (order_id,old[0] if old else None,value,now,actor))
            referrals = getattr(self,'referrals',None)
            if referrals is not None:
                referrals.confirm_revenue(order_id,value,audit.lastrowid)

    def start(self, actor, payload, key, username='', display_name='', now=None):
        now = int(time.time()) if now is None else int(now)
        owner = self.routes.get(actor,actor)
        if self.db.execute('SELECT 1 FROM growth_visits WHERE event_key=?',(key,)).fetchone():
            return
        existing = self.db.execute('SELECT * FROM growth_users WHERE user_id=?',(owner,)).fetchone()
        if existing and existing['erased_at'] is not None:
            return
        new = existing is None
        campaign = payload[3:] if payload.startswith('ad_') else None
        if campaign and not self.db.execute('SELECT 1 FROM growth_campaigns WHERE id=?',(campaign,)).fetchone():
            campaign = None
        self.ensure(owner,now)
        registered = actor in self.routes
        self.db.execute('INSERT INTO growth_visits VALUES(?,?,?,?,?,?)', (key,owner,campaign,now,int(new),int(registered)))
        self.db.execute('UPDATE growth_users SET username=?,display_name=?,first_campaign=CASE WHEN ? THEN ? ELSE first_campaign END,'
            'registered_at=CASE WHEN ? AND registered_at IS NULL AND legacy=0 AND erased_at IS NULL THEN ? ELSE registered_at END '
            'WHERE user_id=?', (username[:64],display_name[:100],int(new),campaign,int(registered),now,owner))
        self.ui(owner,key+':ui','start',now)
        self.db.commit()

    def ui(self, owner, key, kind='command', now=None):
        now = int(time.time()) if now is None else int(now)
        self.ensure(owner,now)
        if self.db.execute('SELECT erased_at FROM growth_users WHERE user_id=?',(owner,)).fetchone()[0]:
            return
        changed = self.db.execute('INSERT OR IGNORE INTO growth_events VALUES(?,?,?,?)',(key,owner,kind,now)).rowcount
        if changed:
            self.db.execute('INSERT INTO growth_daily(user_id,day,ui_actions) VALUES(?,?,1) '
                'ON CONFLICT(user_id,day) DO UPDATE SET ui_actions=ui_actions+1',(owner,day_of(now)))
            self.db.execute('UPDATE growth_users SET last_ui=MAX(COALESCE(last_ui,0),?) WHERE user_id=?',(now,owner))
        self.db.commit()

    def api(self, owner, now=None):
        now = int(time.time()) if now is None else int(now)
        key = (owner, day_of(now))
        with self._api_lock:
            entry = self._api_buffer.get(key)
            if entry is None:
                self._api_buffer[key] = [1, now]
            else:
                entry[0] += 1
                if now > entry[1]:
                    entry[1] = now

    def flush_api(self):
        with self._api_lock:
            if not self._api_buffer:
                return 0
            drained = self._api_buffer
            self._api_buffer = {}
        try:
            owners = {}
            for (owner, _day), (_count, max_ts) in drained.items():
                prev = owners.get(owner)
                if prev is None or max_ts > prev:
                    owners[owner] = max_ts
            with self.db:
                active_owners = set()
                for owner, max_ts in owners.items():
                    self.db.execute(
                        'INSERT OR IGNORE INTO growth_users(user_id,known_since,first_seen) VALUES(?,?,?)',
                        (owner, max_ts, max_ts),
                    )
                    row = self.db.execute(
                        'SELECT erased_at FROM growth_users WHERE user_id=?', (owner,)
                    ).fetchone()
                    if row and row[0] is None:
                        active_owners.add(owner)
                for (owner, day), (count, _max_ts) in drained.items():
                    if owner not in active_owners:
                        continue
                    self.db.execute(
                        'INSERT INTO growth_daily(user_id,day,ui_actions,api_reads) VALUES(?,?,?,?) '
                        'ON CONFLICT(user_id,day) DO UPDATE SET '
                        'ui_actions=ui_actions+excluded.ui_actions,api_reads=api_reads+excluded.api_reads',
                        (owner, day, count, count),
                    )
                for owner in active_owners:
                    self.db.execute(
                        'UPDATE growth_users SET last_ui=MAX(COALESCE(last_ui,0),?) WHERE user_id=?',
                        (owners[owner], owner),
                    )
            return sum(count for count, _ in drained.values())
        except Exception:
            with self._api_lock:
                for key, (count, max_ts) in drained.items():
                    entry = self._api_buffer.get(key)
                    if entry is None:
                        self._api_buffer[key] = [count, max_ts]
                    else:
                        entry[0] += count
                        if max_ts > entry[1]:
                            entry[1] = max_ts
            raise

    def delivered(self, owner, key, now=None):
        """Join the outbox completion transaction; this is not a user UI action."""
        now = int(time.time()) if now is None else int(now)
        self.db.execute("INSERT OR IGNORE INTO growth_events SELECT ?,?,'notification_delivered',? "
            'WHERE EXISTS(SELECT 1 FROM growth_users WHERE user_id=? AND erased_at IS NULL)',
            (key, owner, now, owner))

    def connected(self, owner, enabled, key, now=None):
        now = int(time.time()) if now is None else int(now)
        self.ensure(owner,now)
        if self.db.execute('SELECT erased_at FROM growth_users WHERE user_id=?',(owner,)).fetchone()[0] is not None:
            return
        if enabled:
            self.db.execute('UPDATE growth_users SET connected_at=COALESCE(connected_at,?) WHERE user_id=?',(now,owner))
        self.db.execute('INSERT OR IGNORE INTO growth_events VALUES(?,?,?,?)',
                        (key,owner,'business_connected' if enabled else 'business_disconnected',now))
        self.db.commit()

    def business(self, owner, uid, kind, count=1, now=None):
        now = int(time.time()) if now is None else int(now)
        self.ensure(owner,now)
        if self.db.execute('SELECT erased_at FROM growth_users WHERE user_id=?',(owner,)).fetchone()[0] is not None:
            return
        column = {'business_message':'business_messages','edited_business_message':'edits','delete':'deletions'}[kind]
        changed = self.db.execute('INSERT OR IGNORE INTO growth_events VALUES(?,?,?,?)',
            ('business:'+str(uid)+':'+kind,owner,kind,now)).rowcount
        if changed:
            self.db.execute(f'INSERT INTO growth_daily(user_id,day,{column}) VALUES(?,?,?) '
                f'ON CONFLICT(user_id,day) DO UPDATE SET {column}={column}+excluded.{column}',(owner,day_of(now),count))
            self.db.execute(f'UPDATE growth_users SET {column}={column}+?,last_business=MAX(COALESCE(last_business,0),?),'
                'activated_at=CASE WHEN ? THEN COALESCE(activated_at,?) ELSE activated_at END WHERE user_id=?',
                (count,now,int(kind=='business_message'),now,owner))
        self.db.commit()

    def resume(self, owner):
        self.db.execute('UPDATE growth_users SET erased_at=NULL,legacy=1 WHERE user_id=? AND erased_at IS NOT NULL',(owner,))
        self.db.commit()

    def erase(self, owner):
        with self._api_lock:
            for key in [k for k in self._api_buffer if k[0] == owner]:
                del self._api_buffer[key]
        with self.db:
            for table in ('growth_visits','growth_events','growth_daily'):
                self.db.execute(f'DELETE FROM {table} WHERE user_id=?',(owner,))
            self.db.execute("UPDATE growth_users SET username='',display_name='',first_campaign=NULL,registered_at=NULL,"
                'first_seen=NULL,last_ui=NULL,last_business=NULL,connected_at=NULL,activated_at=NULL,'
                'business_messages=0,edits=0,deletions=0,erased_at=? WHERE user_id=?',(int(time.time()),owner))
        with self._api_lock:
            for key in [k for k in self._api_buffer if k[0] == owner]:
                del self._api_buffer[key]

    def _prune_policies(self, now=None):
        now = int(time.time()) if now is None else int(now)
        return [
            ('growth_events', 'at<?', (now - 90 * 86400,)),
            ('growth_visits', 'at<?', (now - 180 * 86400,)),
            ('growth_daily', 'day<?', (day_of(now - 180 * 86400),)),
        ]

    def prune(self, now=None, batch=250):
        for table, where, args in self._prune_policies(now):
            while True:
                removed = self.db.execute(
                    f'DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE {where} LIMIT ?)',
                    (*args, batch)).rowcount
                self.db.commit()
                if removed < batch:
                    break

    async def prune_async(self, now=None, batch=250):
        for table, where, args in self._prune_policies(now):
            while True:
                removed = self.db.execute(
                    f'DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE {where} LIMIT ?)',
                    (*args, batch)).rowcount
                self.db.commit()
                if removed > 0:
                    await asyncio.sleep(0)
                if removed < batch:
                    break
