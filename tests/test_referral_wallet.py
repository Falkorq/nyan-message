"""Financial invariants do not depend on the pending referral reward/day policy."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import time
import unittest

from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from referral_wallet import ReferralWallet, WalletError, kopecks


class ReferralWalletTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db)
        self.routes = {100:100,200:200,300:300,900:900,999:999}
        self.wallet = ReferralWallet(self.members,self.routes,{900},'149',excluded_ids={999})
        self.db.execute('INSERT INTO referral_attributions VALUES(200,100,?,?)',(int(time.time()),int(time.time())))
        self.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,status,invoice_id,credited_at) "
            "VALUES('funding',200,'platega','2500.00','RUB',?,?,?,'paid','synthetic-charge',?)",
            (PERIOD_SECONDS,int(time.time()),TERMS_VERSION,int(time.time())))
        self.db.commit()

    def fund(self):
        self.wallet.record_reward('funding',100,100000)

    def test_reward_requires_a_paid_attributed_purchase_and_is_idempotent(self):
        self.assertTrue(self.wallet.record_reward('funding',100,100000))
        self.assertFalse(self.wallet.record_reward('funding',100,100000))
        self.assertEqual(self.wallet.balance_for(100),100000)
        for order,inviter,amount in [('funding',300,100000),('missing',100,100000),('funding',100,1)]:
            with self.assertRaises(WalletError):
                self.wallet.record_reward(order,inviter,amount)
        self.assertEqual(self.wallet.balance(300),0)
        self.db.execute("UPDATE purchase_orders SET credited_at=NULL,status='active' WHERE id='funding'")
        self.db.commit()
        with self.assertRaises(WalletError):
            self.wallet.record_reward('funding',100,100000)

    def test_aliases_operator_and_test_ids_cannot_receive_rewards(self):
        self.routes[200] = 100
        with self.assertRaises(WalletError):
            self.wallet.record_reward('funding',100,100000)
        self.routes[200] = 200
        for owner in (900,999):
            self.db.execute('INSERT INTO referral_attributions VALUES(?,?,0,NULL)',(owner,100))
            self.db.execute('UPDATE purchase_orders SET owner_id=? WHERE id=?',(owner,'funding'))
            self.db.commit()
            with self.assertRaises(WalletError):
                self.wallet.record_reward('funding',100,100000)
        self.assertEqual(self.wallet.balance(100),0)

    def test_append_only_and_no_overdraft_are_enforced_in_sql(self):
        self.fund()
        for sql in ("UPDATE referral_wallet_entries SET amount_kopecks=1",'DELETE FROM referral_wallet_entries'):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)
            self.db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO referral_wallet_entries(owner_id,entry_key,direction,amount_kopecks,reason,reference,created_at) VALUES(100,'forged','debit',100001,'pro_purchase','test',0)")
        self.db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('UPDATE referral_attributions SET inviter_owner=300')
        self.db.rollback()
        self.assertEqual(self.wallet.balance(100),100000)

    def test_balance_purchase_is_atomic_idempotent_and_preserves_saved_price(self):
        self.fund()
        first = self.wallet.pay_for_pro(100,'buy-key-0001',TERMS_VERSION)
        until = self.members.status(100)['pro_until']
        self.assertTrue(self.members.pro(100))
        self.assertEqual(first['amount'],'149.00')
        self.assertEqual(first['provider'],'balance')
        self.assertEqual(self.wallet.balance(100),85100)
        self.wallet.price_kopecks = 19900
        again = self.wallet.pay_for_pro(100,'buy-key-0001','old-accepted-terms')
        self.assertEqual(again['id'],first['id'])
        self.assertEqual(again['amount'],'149.00')
        self.assertEqual(self.members.status(100)['pro_until'],until)
        self.assertEqual(self.wallet.balance(100),85100)
        with self.assertRaises(WalletError):
            self.wallet.pay_for_pro(100,'new-key-0001','old-accepted-terms')

    def test_insufficient_funds_and_credit_failure_leave_no_debit_or_order(self):
        with self.assertRaisesRegex(WalletError,'insufficient_balance'):
            self.wallet.pay_for_pro(100,'buy-key-0001',TERMS_VERSION)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM purchase_orders WHERE provider='balance'").fetchone()[0],0)
        self.fund()
        self.db.execute("CREATE TRIGGER deny_balance_credit BEFORE UPDATE ON purchase_orders WHEN NEW.provider='balance' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        self.db.commit()
        with self.assertRaises(sqlite3.DatabaseError):
            self.wallet.pay_for_pro(100,'buy-key-0002',TERMS_VERSION)
        self.assertEqual(self.wallet.balance(100),100000)
        self.assertFalse(self.members.pro(100))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM purchase_orders WHERE provider='balance'").fetchone()[0],0)

    def test_withdrawal_minimum_hold_rejection_and_audit_are_idempotent(self):
        self.fund()
        with self.assertRaisesRegex(WalletError,'withdrawal_below_minimum'):
            self.wallet.request_withdrawal(100,'withdraw-0001',89999)
        request = self.wallet.request_withdrawal(100,'withdraw-0001',90000)
        self.assertEqual(self.wallet.balance(100),10000)
        self.assertEqual(self.wallet.request_withdrawal(100,'withdraw-0001',90000)['id'],request['id'])
        with self.assertRaises(PermissionError):
            self.wallet.review_withdrawal(300,request['id'],'approved')
        self.wallet.review_withdrawal(900,request['id'],'approved')
        self.wallet.review_withdrawal(900,request['id'],'rejected','Не выполнено, резерв возвращён')
        self.wallet.review_withdrawal(900,request['id'],'rejected')
        self.assertEqual(self.wallet.balance(100),100000)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM referral_withdrawal_events').fetchone()[0],3)
        self.assertEqual(self.wallet.withdrawals_for(300),[])
        self.assertEqual(self.wallet.withdrawals_for(100)[0]['state'],'rejected')

    def test_paid_withdrawal_cannot_be_released_or_debited_twice(self):
        self.fund()
        request = self.wallet.request_withdrawal(100,'withdraw-0001')
        self.wallet.review_withdrawal(900,request['id'],'approved')
        self.wallet.review_withdrawal(900,request['id'],'paid','Выполнено вручную оператором')
        self.wallet.review_withdrawal(900,request['id'],'paid')
        with self.assertRaises(WalletError):
            self.wallet.review_withdrawal(900,request['id'],'rejected')
        self.assertEqual(self.wallet.balance(100),0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM referral_wallet_entries WHERE direction='debit'").fetchone()[0],1)

    def test_external_transaction_rollback_includes_the_wallet_reward(self):
        self.db.execute('BEGIN IMMEDIATE')
        self.wallet.record_reward('funding',100,100000)
        self.assertEqual(self.wallet.balance(100),100000)
        self.db.rollback()
        self.assertEqual(self.wallet.balance(100),0)

    def test_money_has_exact_kopecks_and_invalid_values_are_rejected(self):
        self.assertEqual(kopecks('59.60'),5960)
        for value in ('NaN','Infinity','1.001','0','-1',True):
            with self.assertRaises(WalletError):
                kopecks(value)


class WalletRestartTests(unittest.TestCase):
    def test_restart_and_two_connections_cannot_withdraw_the_same_money_twice(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'synthetic.sqlite3'
            db = sqlite3.connect(path)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA journal_mode=WAL')
            wallet = ReferralWallet(Memberships(db),{100:100,200:200},{900},'149')
            db.execute('INSERT INTO referral_attributions VALUES(200,100,0,0)')
            db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,status,credited_at) VALUES('fund',200,'platega','3000','RUB',1,0,'synthetic','paid',1)")
            db.commit()
            wallet.record_reward('fund',100,120000)
            db.close()
            barrier = Barrier(2)
            def withdraw(key):
                connection = sqlite3.connect(path,timeout=5)
                connection.row_factory = sqlite3.Row
                try:
                    current = ReferralWallet(Memberships(connection),{100:100,200:200},{900},'149')
                    barrier.wait(timeout=5)
                    try:
                        return current.request_withdrawal(100,key,90000)['state']
                    except WalletError as error:
                        return str(error)
                finally:
                    connection.close()
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(withdraw,key) for key in ('request-0001','request-0002')]
                results = [future.result(timeout=10) for future in futures]
            self.assertCountEqual(results,['requested','insufficient_balance'])
            with closing(sqlite3.connect(path)) as check:
                check.row_factory = sqlite3.Row
                restored = ReferralWallet(Memberships(check),{100:100,200:200},{900},'149')
                self.assertEqual(restored.balance(100),30000)
                self.assertEqual(check.execute('SELECT COUNT(*) FROM referral_withdrawals').fetchone()[0],1)
