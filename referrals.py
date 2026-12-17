"""First-start referral attribution, bounded gifts and owner-confirmed net revenue."""
from decimal import Decimal, InvalidOperation
import os
import re
import time

from referral_wallet import ReferralWallet, WalletError

DAY = 86400
BONUS_DAYS = 3
WINDOW_DAYS = 30
WINDOW_LIMIT_DAYS = 30


class Referrals:
    def __init__(self, memberships, growth, routes, operators, price_rub, excluded_ids=()):
        self.memberships, self.growth, self.routes = memberships, growth, routes
        self.db = memberships.db
        self.wallet = ReferralWallet(memberships,routes,operators,price_rub,excluded_ids)
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS referral_start_intents(
            actor_id INTEGER PRIMARY KEY,event_key TEXT NOT NULL UNIQUE,
            inviter_owner INTEGER NOT NULL,captured_at INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS referral_day_grants(
            owner_id INTEGER NOT NULL,invitee_owner INTEGER NOT NULL,days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 3),
            granted_at INTEGER NOT NULL,starts_at INTEGER NOT NULL,pro_until INTEGER NOT NULL,
            PRIMARY KEY(owner_id,invitee_owner));
          CREATE INDEX IF NOT EXISTS referral_days_window ON referral_day_grants(owner_id,granted_at);
          CREATE INDEX IF NOT EXISTS referral_days_granted_at ON referral_day_grants(granted_at);
          CREATE TABLE IF NOT EXISTS referral_reward_state(
            order_id TEXT PRIMARY KEY,inviter_owner INTEGER NOT NULL,net_kopecks INTEGER NOT NULL CHECK(net_kopecks>=0),
            reward_kopecks INTEGER NOT NULL CHECK(reward_kopecks>=0),audit_id INTEGER NOT NULL,updated_at INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS referral_ui_requests(
            owner_id INTEGER NOT NULL,nonce TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('pro','withdraw')),
            amount_kopecks INTEGER NOT NULL,terms_version TEXT NOT NULL,expires_at INTEGER NOT NULL,result_id TEXT,
            PRIMARY KEY(owner_id,nonce));
          CREATE INDEX IF NOT EXISTS referral_ui_expires ON referral_ui_requests(expires_at);
        ''')
        memberships.referrals = self
        growth.referrals = self

    def available(self, actor):
        owner = self.routes.get(actor)
        return owner is not None and owner not in self.wallet.excluded and not self.memberships.status(owner).get('test_mode')

    def link(self, actor):
        if not self.available(actor):
            raise WalletError('referral_unavailable')
        username = os.getenv('BOT_USERNAME','').strip().lstrip('@')
        if not re.fullmatch(r'[A-Za-z0-9_]{5,32}',username):
            raise WalletError('bot_username_required')
        return 'https://t.me/'+username+'?start=ref_'+str(actor)

    def prepare_start(self, actor, payload, event_key):
        """Persist proof of newness before public registration commits its route."""
        existing = self.db.execute('SELECT event_key FROM referral_start_intents WHERE actor_id=?',(actor,)).fetchone()
        if existing:
            return existing[0]==event_key
        match = re.fullmatch(r'ref_([1-9][0-9]{0,18})',payload or '')
        if not match or actor in self.routes or actor in self.wallet.excluded or os.getenv('PUBLIC_REGISTRATION','1')!='1':
            return False
        if self.db.execute('SELECT 1 FROM growth_users WHERE user_id=?',(actor,)).fetchone():
            return False
        for table in ('public_accounts','invited_accounts','blocked_accounts'):
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name=?",(table,)).fetchone() and self.db.execute(f'SELECT 1 FROM {table} WHERE user_id=?',(actor,)).fetchone():
                return False
        inviter_actor = int(match[1])
        if inviter_actor==actor or not self.available(inviter_actor):
            return False
        inviter = self.routes[inviter_actor]
        known = self.db.execute('SELECT erased_at FROM growth_users WHERE user_id=?',(inviter,)).fetchone()
        if known is None:
            return False
        with self.wallet.atomic():
            self.db.execute('INSERT OR IGNORE INTO referral_start_intents VALUES(?,?,?,?)',(actor,event_key,inviter,int(time.time())))
        return True

    def used_days(self, owner, now=None):
        now = int(time.time()) if now is None else int(now)
        return self.db.execute('SELECT COALESCE(SUM(days),0) FROM referral_day_grants WHERE owner_id=? AND granted_at>?',
                               (owner,now-WINDOW_DAYS*DAY)).fetchone()[0]

    def _grant_days(self, owner, invitee, now):
        if self.used_days(owner,now)+BONUS_DAYS>WINDOW_LIMIT_DAYS:
            return 0
        start = max(now,self.memberships.status(owner,now=now)['pro_until'])
        until = start+BONUS_DAYS*DAY
        changed = self.db.execute('INSERT OR IGNORE INTO referral_day_grants VALUES(?,?,?,?,?,?)',
                                  (owner,invitee,BONUS_DAYS,now,start,until)).rowcount
        if not changed:
            return 0
        self.db.execute('INSERT INTO membership_referral_bonuses VALUES(?,?) ON CONFLICT(owner_id) DO UPDATE SET pro_until=MAX(pro_until,excluded.pro_until)',(owner,until))
        return BONUS_DAYS

    def activate_start(self, actor, event_key):
        if not self.available(actor):
            return 0
        owner = self.routes[actor]
        intent = self.db.execute('SELECT * FROM referral_start_intents WHERE actor_id=? AND event_key=?',(actor,event_key)).fetchone()
        if intent is None or owner!=actor:
            return 0
        inviter = intent['inviter_owner']
        if inviter==owner or inviter in self.wallet.excluded or inviter not in self.routes.values() or self.memberships.status(inviter).get('test_mode'):
            return 0
        # A known owner route, including newly connected aliases, is never self-referral.
        if self.routes.get(inviter,inviter)==self.routes.get(owner,owner):
            return 0
        now = int(time.time())
        with self.wallet.atomic():
            changed = self.db.execute('INSERT OR IGNORE INTO referral_attributions VALUES(?,?,?,NULL)',(owner,inviter,now)).rowcount
            if not changed:
                return 0
            self._event(owner,'ref_start','ref:start:'+str(owner),now)
            self._grant_days(inviter,owner,now)
            granted = self._grant_days(owner,owner,now)
            self.db.execute('UPDATE referral_attributions SET activated_at=? WHERE invitee_owner=?',(now,owner))
            self._event(owner,'ref_activate','ref:activate:'+str(owner),now)
        return granted

    def _event(self, owner, kind, key, now):
        self.db.execute('INSERT OR IGNORE INTO growth_events SELECT ?,?,?,? '
            'WHERE EXISTS(SELECT 1 FROM growth_users WHERE user_id=? AND erased_at IS NULL)',(key,owner,kind,now,owner))

    def purchase(self, order_id, now=None):
        """Join Memberships.credit's transaction; automatic receipt repeats do not call this."""
        row = self.db.execute('SELECT p.owner_id FROM purchase_orders p JOIN referral_attributions r ON r.invitee_owner=p.owner_id '
                              'WHERE p.id=? AND p.credited_at IS NOT NULL',(order_id,)).fetchone()
        if row:
            self._event(row[0],'ref_purchase','ref:purchase:'+order_id,int(time.time()) if now is None else int(now))

    def refund(self, order_id, now=None):
        """Reverse referral reward (bounded by available balance) when a credited order is refunded."""
        now = int(time.time()) if now is None else int(now)
        with self.wallet.atomic():
            old = self.db.execute('SELECT * FROM referral_reward_state WHERE order_id=?', (order_id,)).fetchone()
            if old is None or old['reward_kopecks'] <= 0:
                return False
            inviter = old['inviter_owner']
            recoverable = min(int(old['reward_kopecks']), max(0, self.wallet.balance(inviter)))
            if recoverable > 0:
                self.wallet.record_reward(
                    order_id, inviter, recoverable, revision='refund',
                    direction='debit', allow_refunded=True)
            self.db.execute(
                'UPDATE referral_reward_state SET net_kopecks=0, reward_kopecks=0, updated_at=? WHERE order_id=?',
                (now, order_id))
            return True

    def confirm_revenue(self, order_id, net_rub, audit_id):
        """Called only within an owner-authenticated financial settlement transaction."""
        proof = self.db.execute('SELECT a.new_value,a.actor,s.net_rub,p.owner_id,p.provider,p.credited_at,r.inviter_owner '
            'FROM growth_finance_audit a JOIN growth_settlements s ON s.order_id=a.order_id '
            'JOIN purchase_orders p ON p.id=a.order_id JOIN referral_attributions r ON r.invitee_owner=p.owner_id '
            'WHERE a.id=? AND a.order_id=?',(audit_id,order_id)).fetchone()
        if proof is None:
            return False
        if proof['credited_at'] is None or proof['actor'] not in self.wallet.operators or str(net_rub)!=proof['new_value'] or str(net_rub)!=proof['net_rub']:
            raise WalletError('unconfirmed_revenue')
        inviter = proof['inviter_owner']
        if inviter in self.wallet.excluded or proof['owner_id'] in self.wallet.excluded or self.routes.get(inviter,inviter)==self.routes.get(proof['owner_id'],proof['owner_id']):
            return False
        try:
            value = Decimal(str(net_rub))
            if not value.is_finite() or value<0 or value!=value.quantize(Decimal('.01')):
                raise ValueError()
            net = int(value*100)
        except (ValueError,InvalidOperation):
            raise WalletError('invalid_amount') from None
        if proof['provider']=='balance' and net:
            raise WalletError('balance_has_no_new_cash_revenue')
        target = net*40//100
        with self.wallet.atomic():
            old = self.db.execute('SELECT * FROM referral_reward_state WHERE order_id=?',(order_id,)).fetchone()
            delta = target-(old['reward_kopecks'] if old else 0)
            if delta:
                self.wallet.record_reward(order_id,inviter,abs(delta),revision=audit_id,direction='credit' if delta>0 else 'debit')
            self.db.execute('INSERT INTO referral_reward_state VALUES(?,?,?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET '
                'net_kopecks=excluded.net_kopecks,reward_kopecks=excluded.reward_kopecks,audit_id=excluded.audit_id,updated_at=excluded.updated_at',
                (order_id,inviter,net,target,audit_id,int(time.time())))
        return bool(delta)

    def summary(self, actor):
        owner = self.wallet.owner(actor)
        links = self.db.execute('SELECT COUNT(*) FROM referral_attributions WHERE inviter_owner=?',(owner,)).fetchone()[0]
        pending = self.db.execute("SELECT COUNT(*) FROM purchase_orders p JOIN referral_attributions r ON r.invitee_owner=p.owner_id "
            "WHERE r.inviter_owner=? AND p.credited_at IS NOT NULL AND p.provider<>'balance' AND NOT EXISTS(SELECT 1 FROM referral_reward_state s WHERE s.order_id=p.id)",(owner,)).fetchone()[0]
        return dict(balance_kopecks=self.wallet.balance(owner),invited=links,pending_purchases=pending,
                    available_days=max(0,WINDOW_LIMIT_DAYS-self.used_days(owner)))
