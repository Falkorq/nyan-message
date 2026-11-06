"""Server-side Free/Pro entitlements and an idempotent purchase ledger."""
import time
from contextlib import nullcontext
from decimal import Decimal, InvalidOperation

PERIOD_SECONDS = 30 * 86400
TERMS_VERSION = '2026-11-06.2'


class Memberships:
    def __init__(self, db, complimentary_owners=()):
        self.db = db
        db.executescript('''
          CREATE TABLE IF NOT EXISTS memberships(
            owner_id INTEGER PRIMARY KEY, pro_until INTEGER NOT NULL DEFAULT 0,
            complimentary INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE IF NOT EXISTS purchase_orders(
            id TEXT PRIMARY KEY,owner_id INTEGER NOT NULL,provider TEXT NOT NULL,
            amount TEXT NOT NULL,currency TEXT NOT NULL,period_seconds INTEGER NOT NULL,
            created_at INTEGER NOT NULL,terms_version TEXT NOT NULL,
            invoice_id TEXT,pay_url TEXT,status TEXT NOT NULL DEFAULT 'creating',
            credited_at INTEGER,checked_at INTEGER NOT NULL DEFAULT 0,
            UNIQUE(provider,invoice_id));
          CREATE INDEX IF NOT EXISTS purchase_owner ON purchase_orders(owner_id,created_at);
          CREATE TABLE IF NOT EXISTS membership_test_overrides(
            owner_id INTEGER PRIMARY KEY,mode TEXT NOT NULL,pro_until INTEGER NOT NULL,
            updated_by INTEGER NOT NULL,updated_at INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS membership_test_events(
            id INTEGER PRIMARY KEY,actor_id INTEGER NOT NULL,owner_id INTEGER NOT NULL,
            mode TEXT NOT NULL,pro_until INTEGER NOT NULL,created_at INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS membership_bonuses(
            owner_id INTEGER PRIMARY KEY, channel TEXT NOT NULL,claimed_at INTEGER NOT NULL,
            starts_at INTEGER NOT NULL,pro_until INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS membership_referral_bonuses(
            owner_id INTEGER PRIMARY KEY,pro_until INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS star_subscriptions(
            invoice_payload TEXT PRIMARY KEY,owner_id INTEGER NOT NULL,payer_id INTEGER NOT NULL,
            charge_id TEXT,state TEXT NOT NULL DEFAULT 'pending',paid_until INTEGER NOT NULL DEFAULT 0,
            entitlement_offset INTEGER NOT NULL DEFAULT 0,last_update_id INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT 0);
        ''')
        columns = {r[1] for r in db.execute('PRAGMA table_info(purchase_orders)')}
        for column, definition in {'payer_id': 'INTEGER', 'checkout_id': 'TEXT', 'issued_at':'INTEGER', 'failure_code':'TEXT',
                                   'check_failures':'INTEGER NOT NULL DEFAULT 0',
                                   'next_check_at':'INTEGER NOT NULL DEFAULT 0', 'expires_at':'INTEGER',
                                   'platega_buyer_fee_percent':'TEXT', 'subscription_root':'TEXT',
                                   'telegram_charge_id':'TEXT'}.items():
            if column not in columns:
                db.execute(f'ALTER TABLE purchase_orders ADD COLUMN {column} {definition}')
        for owner in complimentary_owners:
            self.complimentary(owner, True, commit=False)
        db.commit()

    def complimentary(self, owner, enabled, commit=True):
        self.db.execute('INSERT INTO memberships(owner_id,complimentary) VALUES(?,?) '
                        'ON CONFLICT(owner_id) DO UPDATE SET complimentary=excluded.complimentary',
                        (owner, int(enabled)))
        if commit:
            self.db.commit()

    def status(self, owner, now=None):
        now = int(time.time()) if now is None else int(now)
        test = self.db.execute('SELECT mode,pro_until FROM membership_test_overrides WHERE owner_id=?', (owner,)).fetchone()
        if test:
            return dict(plan='pro' if test[0] == 'pro' and test[1] > now else 'free',
                        pro_until=test[1], complimentary=False, free_days=7, test_mode=True)
        row = self.db.execute('SELECT pro_until,complimentary FROM memberships WHERE owner_id=?', (owner,)).fetchone()
        until, gift = (row[0], bool(row[1])) if row else (0, False)
        bonus=self.db.execute('SELECT pro_until FROM membership_bonuses WHERE owner_id=?',(owner,)).fetchone()
        referral=self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?',(owner,)).fetchone()
        paid_until=until
        until=max(until,bonus[0] if bonus else 0,referral[0] if referral else 0)
        return dict(plan='pro' if gift or until > now else 'free', pro_until=until,
                    complimentary=gift, free_days=7,paid_until=paid_until,bonus_until=bonus[0] if bonus else 0,
                    referral_until=referral[0] if referral else 0)

    def grant_channel_bonus(self, owner, channel, now=None):
        """Call only after a successful server-side channel membership check."""
        now=int(time.time()) if now is None else now
        with self.db:
            paid=self.db.execute('SELECT pro_until FROM memberships WHERE owner_id=?',(owner,)).fetchone()
            referral=self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?',(owner,)).fetchone()
            start=max(now,paid[0] if paid else 0,referral[0] if referral else 0)
            changed=self.db.execute('INSERT OR IGNORE INTO membership_bonuses VALUES(?,?,?,?,?)',
                                   (owner,channel,now,start,start+7*86400)).rowcount
        return bool(changed)

    def pro(self, owner):
        return self.status(owner)['plan'] == 'pro'

    def credit(self, provider, invoice_id, payload, amount, currency, now=None, entitlement_until=None, commit=True):
        """Call only with an authenticated provider response. No network awaits here."""
        now = int(time.time()) if now is None else int(now)
        row = self.db.execute('SELECT * FROM purchase_orders WHERE id=? AND provider=?',
                              (payload, provider)).fetchone()
        if row is None:
            return False
        try:
            valid_amount = Decimal(str(amount)).is_finite() and Decimal(str(amount)) == Decimal(row['amount'])
        except (InvalidOperation, TypeError, ValueError):
            valid_amount = False
        if not valid_amount or currency != row['currency']:
            raise ValueError('payment_mismatch')
        if row['invoice_id'] is not None and str(invoice_id) != row['invoice_id']:
            raise ValueError('invoice_mismatch')
        # One transaction includes the receipt and the entitlement. A second webhook,
        # a status check or a restart cannot extend the same purchase twice.
        with self.db if commit else nullcontext():
            changed = self.db.execute(
                "UPDATE purchase_orders SET invoice_id=?,status='paid',credited_at=? "
                'WHERE id=? AND credited_at IS NULL', (str(invoice_id), now, payload)).rowcount
            if changed:
                if entitlement_until is None:
                    bonus=self.db.execute('SELECT pro_until FROM membership_bonuses WHERE owner_id=?',(row['owner_id'],)).fetchone()
                    referral=self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?',(row['owner_id'],)).fetchone()
                    start=max(now,bonus[0] if bonus else 0,referral[0] if referral else 0)
                    self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(?,?) '
                        'ON CONFLICT(owner_id) DO UPDATE SET pro_until=MAX(memberships.pro_until,?)+?',
                        (row['owner_id'], start + row['period_seconds'], start, row['period_seconds']))
                else:
                    self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(?,?) '
                        'ON CONFLICT(owner_id) DO UPDATE SET pro_until=MAX(memberships.pro_until,excluded.pro_until)',
                        (row['owner_id'], entitlement_until))
                # Keep conversion telemetry in the very same transaction as the credit.
                if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='growth_events'").fetchone():
                    self.db.execute("INSERT OR IGNORE INTO growth_events SELECT ?,?,'payment_success',? "
                        'WHERE EXISTS(SELECT 1 FROM growth_users WHERE user_id=? AND erased_at IS NULL)',
                        ('paid:'+row['id'], row['owner_id'], now, row['owner_id']))
                referrals = getattr(self, 'referrals', None)
                if referrals is not None:
                    referrals.purchase(row['id'], now=now)
        return bool(changed)
