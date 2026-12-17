"""Append-only referral money and manually reviewed withdrawals; no bank API calls.

Reward valuation and free-day limits belong to the referral policy, not this ledger.
Amounts in this module are integer kopecks. Instantiate during startup, before work.
"""
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import hashlib
import re
import secrets
import sqlite3
import time

from memberships import PERIOD_SECONDS, TERMS_VERSION

MIN_WITHDRAWAL_KOPECKS = 90000


class WalletError(ValueError):
    pass


def kopecks(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal('.01')):
            raise ValueError()
        result = int(amount * 100)
        if result > 10**12:
            raise ValueError()
        return result
    except (ValueError, InvalidOperation):
        raise WalletError('invalid_amount') from None


class ReferralWallet:
    def __init__(self, memberships, routes, operators, price_rub, excluded_ids=()):
        self.memberships, self.db, self.routes = memberships, memberships.db, routes
        self.operators = set(operators)
        self.excluded = {routes.get(actor,actor) for actor in set(excluded_ids) | self.operators}
        self.price_kopecks = kopecks(price_rub)
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS referral_attributions(
            invitee_owner INTEGER PRIMARY KEY CHECK(invitee_owner>0),
            inviter_owner INTEGER NOT NULL CHECK(inviter_owner>0 AND inviter_owner<>invitee_owner),
            created_at INTEGER NOT NULL,activated_at INTEGER);
          CREATE INDEX IF NOT EXISTS referral_inviter ON referral_attributions(inviter_owner);
          CREATE TRIGGER IF NOT EXISTS referral_attribution_identity
            BEFORE UPDATE OF invitee_owner,inviter_owner ON referral_attributions
            BEGIN SELECT RAISE(ABORT,'immutable_referral_attribution'); END;
          CREATE TABLE IF NOT EXISTS referral_wallet_entries(
            id INTEGER PRIMARY KEY AUTOINCREMENT,owner_id INTEGER NOT NULL CHECK(owner_id>0),
            entry_key TEXT NOT NULL UNIQUE,direction TEXT NOT NULL CHECK(direction IN ('credit','debit')),
            amount_kopecks INTEGER NOT NULL CHECK(typeof(amount_kopecks)='integer' AND amount_kopecks>0),
            reason TEXT NOT NULL CHECK(reason IN ('purchase_reward','pro_purchase','withdrawal_hold','withdrawal_release')),
            reference TEXT NOT NULL,created_at INTEGER NOT NULL,actor_id INTEGER);
          CREATE INDEX IF NOT EXISTS referral_wallet_owner ON referral_wallet_entries(owner_id,id);
          CREATE TRIGGER IF NOT EXISTS referral_wallet_no_overdraft BEFORE INSERT ON referral_wallet_entries
            WHEN NEW.direction='debit' AND NEW.amount_kopecks>COALESCE((SELECT SUM(
              CASE direction WHEN 'credit' THEN amount_kopecks ELSE -amount_kopecks END)
              FROM referral_wallet_entries WHERE owner_id=NEW.owner_id),0)
            BEGIN SELECT RAISE(ABORT,'insufficient_balance'); END;
          CREATE TRIGGER IF NOT EXISTS referral_wallet_no_update BEFORE UPDATE ON referral_wallet_entries
            BEGIN SELECT RAISE(ABORT,'immutable_wallet_ledger'); END;
          CREATE TRIGGER IF NOT EXISTS referral_wallet_no_delete BEFORE DELETE ON referral_wallet_entries
            BEGIN SELECT RAISE(ABORT,'immutable_wallet_ledger'); END;
          CREATE TABLE IF NOT EXISTS referral_withdrawals(
            id TEXT PRIMARY KEY,owner_id INTEGER NOT NULL,
            amount_kopecks INTEGER NOT NULL CHECK(typeof(amount_kopecks)='integer' AND amount_kopecks>=90000),
            state TEXT NOT NULL CHECK(state IN ('requested','approved','paid','rejected')),
            created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS referral_withdrawal_owner ON referral_withdrawals(owner_id,created_at);
          CREATE TABLE IF NOT EXISTS referral_withdrawal_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,request_id TEXT NOT NULL,actor_id INTEGER NOT NULL,
            previous_state TEXT,new_state TEXT NOT NULL,at INTEGER NOT NULL,note TEXT NOT NULL);
          CREATE TRIGGER IF NOT EXISTS referral_withdrawal_audit_no_update BEFORE UPDATE ON referral_withdrawal_events
            BEGIN SELECT RAISE(ABORT,'immutable_withdrawal_audit'); END;
          CREATE TRIGGER IF NOT EXISTS referral_withdrawal_audit_no_delete BEFORE DELETE ON referral_withdrawal_events
            BEGIN SELECT RAISE(ABORT,'immutable_withdrawal_audit'); END;
        ''')

    @contextmanager
    def atomic(self):
        nested = self.db.in_transaction
        savepoint = 'wallet_' + secrets.token_hex(8)
        self.db.execute('SAVEPOINT ' + savepoint if nested else 'BEGIN IMMEDIATE')
        try:
            yield
        except BaseException:
            if nested:
                self.db.execute('ROLLBACK TO ' + savepoint)
                self.db.execute('RELEASE ' + savepoint)
            else:
                self.db.rollback()
            raise
        else:
            if nested:
                self.db.execute('RELEASE ' + savepoint)
            else:
                self.db.commit()

    def owner(self, actor):
        if actor not in self.routes:
            raise WalletError('access_unavailable')
        owner = self.routes[actor]
        if owner in self.excluded:
            raise WalletError('referral_unavailable')
        return owner

    def balance(self, owner):
        return self.db.execute("SELECT COALESCE(SUM(CASE direction WHEN 'credit' THEN amount_kopecks ELSE -amount_kopecks END),0) "
                               'FROM referral_wallet_entries WHERE owner_id=?',(owner,)).fetchone()[0]

    def balance_for(self, actor):
        return self.balance(self.owner(actor))

    @staticmethod
    def request_id(prefix, owner, key):
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}',key):
            raise WalletError('invalid_request_key')
        return hashlib.sha256((prefix+':'+str(owner)+':'+key).encode()).hexdigest()[:32]

    def _append(self, owner, key, direction, amount, reason, reference, actor=None):
        """Internal primitive. Caller holds atomic(); no UI may supply a reward amount."""
        if type(amount) is not int or not 0 < amount <= 10**12:
            raise WalletError('invalid_amount')
        previous = self.db.execute('SELECT * FROM referral_wallet_entries WHERE entry_key=?',(key,)).fetchone()
        if previous:
            if (previous['owner_id'],previous['direction'],previous['amount_kopecks'],previous['reason'],previous['reference']) != (owner,direction,amount,reason,reference):
                raise WalletError('idempotency_mismatch')
            return False
        try:
            self.db.execute('INSERT INTO referral_wallet_entries(owner_id,entry_key,direction,amount_kopecks,reason,reference,created_at,actor_id) VALUES(?,?,?,?,?,?,?,?)',
                            (owner,key,direction,amount,reason,reference,int(time.time()),actor))
        except sqlite3.IntegrityError as exc:
            if str(exc)=='insufficient_balance':
                raise WalletError('insufficient_balance') from None
            raise
        return True

    def record_reward(self, order_id, inviter, amount_kopecks, revision=None, direction='credit', allow_refunded=False):
        """Internal: credit an approved policy result against a paid, attributed order."""
        with self.atomic():
            statuses = "('paid','refunded')" if allow_refunded else "('paid')"
            order = self.db.execute(f"SELECT * FROM purchase_orders WHERE id=? AND status IN {statuses} AND credited_at IS NOT NULL",(order_id,)).fetchone()
            if order is None:
                raise WalletError('purchase_unavailable')
            link = self.db.execute('SELECT inviter_owner FROM referral_attributions WHERE invitee_owner=?',(order['owner_id'],)).fetchone()
            if (link is None or link[0]!=inviter or inviter in self.excluded or order['owner_id'] in self.excluded
                    or self.routes.get(inviter,inviter)==self.routes.get(order['owner_id'],order['owner_id'])):
                raise WalletError('referral_unavailable')
            key = 'reward:'+order_id + (':'+str(revision) if revision is not None else '')
            return self._append(inviter,key,direction,amount_kopecks,'purchase_reward',order_id)

    def pay_for_pro(self, actor, request_key, terms):
        owner = self.owner(actor)
        order_id = self.request_id('pro',owner,request_key)
        with self.atomic():
            previous = self.db.execute("SELECT * FROM purchase_orders WHERE id=? AND owner_id=? AND provider='balance'",(order_id,owner)).fetchone()
            if previous:
                if previous['credited_at'] is None:
                    raise WalletError('purchase_unavailable')
                return dict(previous)
            if terms != TERMS_VERSION:
                raise WalletError('terms_unavailable')
            now = int(time.time())
            price = format(Decimal(self.price_kopecks)/100,'.2f')
            self.db.execute('INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status,invoice_id) '
                "VALUES(?,?,?,'balance',?,'RUB',?,?,?,'active',?)",(order_id,owner,actor,price,PERIOD_SECONDS,now,terms,order_id))
            self._append(owner,'pro:'+order_id,'debit',self.price_kopecks,'pro_purchase',order_id,actor)
            if not self.memberships.credit('balance',order_id,order_id,price,'RUB',now=now,commit=False):
                raise WalletError('purchase_unavailable')
            return dict(self.db.execute('SELECT * FROM purchase_orders WHERE id=?',(order_id,)).fetchone())

    def request_withdrawal(self, actor, request_key, amount_kopecks=None):
        owner = self.owner(actor)
        request_id = self.request_id('withdraw',owner,request_key)
        with self.atomic():
            previous = self.db.execute('SELECT * FROM referral_withdrawals WHERE id=? AND owner_id=?',(request_id,owner)).fetchone()
            if previous:
                if amount_kopecks is not None and amount_kopecks!=previous['amount_kopecks']:
                    raise WalletError('idempotency_mismatch')
                return dict(previous)
            amount = self.balance(owner) if amount_kopecks is None else amount_kopecks
            if type(amount) is not int or amount < MIN_WITHDRAWAL_KOPECKS:
                raise WalletError('withdrawal_below_minimum')
            now = int(time.time())
            self.db.execute("INSERT INTO referral_withdrawals VALUES(?,?,?,'requested',?,?)",(request_id,owner,amount,now,now))
            self._append(owner,'hold:'+request_id,'debit',amount,'withdrawal_hold',request_id,actor)
            self.db.execute("INSERT INTO referral_withdrawal_events(request_id,actor_id,previous_state,new_state,at,note) VALUES(?,?,NULL,'requested',?,'')",(request_id,actor,now))
            return dict(self.db.execute('SELECT * FROM referral_withdrawals WHERE id=?',(request_id,)).fetchone())

    def review_withdrawal(self, actor, request_id, decision, note=''):
        if actor not in self.operators:
            raise PermissionError('operator_required')
        if not isinstance(note,str) or len(note)>240:
            raise WalletError('invalid_note')
        with self.atomic():
            row = self.db.execute('SELECT * FROM referral_withdrawals WHERE id=?',(request_id,)).fetchone()
            if row is None:
                raise WalletError('withdrawal_unavailable')
            if row['state']==decision:
                return dict(row)
            allowed = {'requested':('approved','rejected'),'approved':('paid','rejected')}
            if decision not in allowed.get(row['state'],()):
                raise WalletError('invalid_transition')
            now = int(time.time())
            if decision=='rejected':
                self._append(row['owner_id'],'release:'+request_id,'credit',row['amount_kopecks'],'withdrawal_release',request_id,actor)
            self.db.execute('UPDATE referral_withdrawals SET state=?,updated_at=? WHERE id=?',(decision,now,request_id))
            self.db.execute('INSERT INTO referral_withdrawal_events(request_id,actor_id,previous_state,new_state,at,note) VALUES(?,?,?,?,?,?)',
                            (request_id,actor,row['state'],decision,now,note))
            return dict(self.db.execute('SELECT * FROM referral_withdrawals WHERE id=?',(request_id,)).fetchone())

    def withdrawals_for(self, actor):
        return [dict(r) for r in self.db.execute('SELECT * FROM referral_withdrawals WHERE owner_id=? ORDER BY created_at DESC,id DESC LIMIT 50',(self.owner(actor),))]
