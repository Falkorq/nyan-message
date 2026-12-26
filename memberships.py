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
          CREATE TABLE IF NOT EXISTS membership_manual_terms(
            owner_id INTEGER PRIMARY KEY,
            mode TEXT NOT NULL CHECK(mode IN ('floor','exact')),
            pro_until INTEGER NOT NULL,
            updated_by INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            reason TEXT NOT NULL DEFAULT '');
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
                                   'telegram_charge_id':'TEXT', 'refunded_at':'INTEGER'}.items():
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

    def manual(self, owner):
        row = self.db.execute(
            'SELECT mode,pro_until,updated_by,updated_at,reason '
            'FROM membership_manual_terms WHERE owner_id=?', (owner,)
        ).fetchone()
        return dict(row) if row else None

    def status(self, owner, now=None):
        now = int(time.time()) if now is None else int(now)
        test = self.db.execute('SELECT mode,pro_until FROM membership_test_overrides WHERE owner_id=?', (owner,)).fetchone()
        if test:
            return dict(plan='pro' if test[0] == 'pro' and test[1] > now else 'free',
                        pro_until=test[1], complimentary=False, gift=False, free_days=7, test_mode=True,
                        paid_until=0, bonus_until=0, referral_until=0, base_until=test[1],
                        manual_until=0, manual_mode=None)
        row = self.db.execute('SELECT pro_until,complimentary FROM memberships WHERE owner_id=?', (owner,)).fetchone()
        until, gift = (row[0], bool(row[1])) if row else (0, False)
        bonus=self.db.execute('SELECT pro_until FROM membership_bonuses WHERE owner_id=?',(owner,)).fetchone()
        referral=self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?',(owner,)).fetchone()
        paid_until=until
        base_until=max(until,bonus[0] if bonus else 0,referral[0] if referral else 0)
        manual=self.manual(owner)
        if manual and manual['mode'] == 'exact':
            # An exact manual date is authoritative locally. It can shorten a
            # paid term or hide a lifetime invitation without deleting either.
            effective=manual['pro_until']
            plan='pro' if effective > now else 'free'
        else:
            effective=max(base_until, manual['pro_until'] if manual else 0)
            plan='pro' if gift or effective > now else 'free'
        return dict(plan=plan, pro_until=effective,
                    complimentary=bool(gift and not (manual and manual['mode'] == 'exact')),
                    gift=gift, free_days=7,paid_until=paid_until,bonus_until=bonus[0] if bonus else 0,
                    referral_until=referral[0] if referral else 0, base_until=base_until,
                    manual_until=manual['pro_until'] if manual else 0,
                    manual_mode=manual['mode'] if manual else None)

    def grant_channel_bonus(self, owner, channel, now=None):
        """Call only after a successful server-side channel membership check."""
        now=int(time.time()) if now is None else now
        with self.db:
            paid=self.db.execute('SELECT pro_until FROM memberships WHERE owner_id=?',(owner,)).fetchone()
            referral=self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?',(owner,)).fetchone()
            manual=self.manual(owner)
            start=max(now,paid[0] if paid else 0,referral[0] if referral else 0,
                      manual['pro_until'] if manual else 0)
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
                manual=self.manual(row['owner_id'])
                if entitlement_until is None:
                    bonus=self.db.execute('SELECT pro_until FROM membership_bonuses WHERE owner_id=?',(row['owner_id'],)).fetchone()
                    referral=self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?',(row['owner_id'],)).fetchone()
                    if manual and manual['mode']=='exact':
                        # A real payment supersedes an exact manual date. The
                        # new paid term starts from the exact date, not from
                        # hidden paid days that the operator intentionally hid.
                        start=max(now, manual['pro_until'])
                        self.db.execute("DELETE FROM membership_manual_terms WHERE owner_id=? AND mode='exact'",
                                        (row['owner_id'],))
                        self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(?,?) '
                            'ON CONFLICT(owner_id) DO UPDATE SET pro_until=excluded.pro_until',
                            (row['owner_id'], start + row['period_seconds']))
                    else:
                        start=max(now,bonus[0] if bonus else 0,referral[0] if referral else 0,
                                  manual['pro_until'] if manual else 0)
                        self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(?,?) '
                            'ON CONFLICT(owner_id) DO UPDATE SET pro_until=MAX(memberships.pro_until,?)+?',
                            (row['owner_id'], start + row['period_seconds'], start, row['period_seconds']))
                else:
                    if manual and manual['mode']=='exact':
                        self.db.execute("DELETE FROM membership_manual_terms WHERE owner_id=? AND mode='exact'",
                                        (row['owner_id'],))
                        self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(?,?) '
                            'ON CONFLICT(owner_id) DO UPDATE SET pro_until=excluded.pro_until',
                            (row['owner_id'], entitlement_until))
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

    def refund(self, provider, telegram_charge_id=None, order_id=None, now=None, commit=True):
        """Idempotently mark a paid order as refunded and recompute paid entitlement."""
        now = int(time.time()) if now is None else int(now)
        row = None
        # A recurring Stars charge reuses the root invoice_payload, so the charge id
        # identifies the actual credited order; the payload is only a fallback.
        if telegram_charge_id:
            row = self.db.execute(
                'SELECT * FROM purchase_orders WHERE provider=? AND (telegram_charge_id=? OR invoice_id=?) '
                'ORDER BY credited_at DESC LIMIT 1',
                (provider, str(telegram_charge_id), str(telegram_charge_id))).fetchone()
        if row is None and order_id:
            row = self.db.execute(
                'SELECT * FROM purchase_orders WHERE id=? AND provider=?',
                (order_id, provider)).fetchone()
        if row is None or row['credited_at'] is None:
            return False
        if row['status'] == 'refunded' or row['refunded_at'] is not None:
            return False
        owner = row['owner_id']
        with self.db if commit else nullcontext():
            changed = self.db.execute(
                "UPDATE purchase_orders SET status='refunded', refunded_at=? "
                "WHERE id=? AND credited_at IS NOT NULL AND refunded_at IS NULL",
                (now, row['id'])).rowcount
            if not changed:
                return False
            # Recompute paid_until from all remaining non-refunded credited orders.
            remaining = self.db.execute(
                "SELECT credited_at, period_seconds FROM purchase_orders "
                "WHERE owner_id=? AND credited_at IS NOT NULL AND status='paid' AND refunded_at IS NULL "
                "ORDER BY credited_at ASC, id ASC",
                (owner,)).fetchall()
            recomputed = 0
            for item in remaining:
                start = max(int(item['credited_at']), recomputed)
                recomputed = start + int(item['period_seconds'])
            # Preserve at most existing paid_until minus the refunded period if smaller
            # (handles offset-extended recurring schedules without granting extra time).
            current_row = self.db.execute('SELECT pro_until FROM memberships WHERE owner_id=?', (owner,)).fetchone()
            current_until = int(current_row[0]) if current_row else 0
            shrunk = max(0, current_until - int(row['period_seconds']))
            new_until = min(recomputed, shrunk) if remaining else 0
            self.db.execute(
                'INSERT INTO memberships(owner_id,pro_until) VALUES(?,?) '
                'ON CONFLICT(owner_id) DO UPDATE SET pro_until=excluded.pro_until',
                (owner, new_until))
            if provider == 'stars':
                root = row['subscription_root'] or row['id']
                sub = self.db.execute('SELECT * FROM star_subscriptions WHERE invoice_payload=?', (root,)).fetchone()
                if sub is not None:
                    sub_until = max(0, int(sub['paid_until']) - int(row['period_seconds'])) if remaining else 0
                    self.db.execute(
                        "UPDATE star_subscriptions SET paid_until=?, state=CASE WHEN ?>? THEN state ELSE 'canceled' END, updated_at=? "
                        'WHERE invoice_payload=?',
                        (sub_until, sub_until, now, now, root))
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='growth_events'").fetchone():
                self.db.execute(
                    "INSERT OR IGNORE INTO growth_events SELECT ?,?,'payment_refund',? "
                    'WHERE EXISTS(SELECT 1 FROM growth_users WHERE user_id=? AND erased_at IS NULL)',
                    ('refund:' + row['id'], owner, now, owner))
            referrals = getattr(self, 'referrals', None)
            if referrals is not None and hasattr(referrals, 'refund'):
                referrals.refund(row['id'], now=now)
        return True
