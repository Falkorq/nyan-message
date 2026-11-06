"""Document revisions must not rewrite or invalidate previously created orders."""
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from billing import Billing
from memberships import Memberships,PERIOD_SECONDS,TERMS_VERSION
from stars_payments import StarsPayments


class TermsVersionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        self.members=Memberships(self.db)
        self.billing=Billing(self.members,{100:1})
        self.bot=SimpleNamespace(create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'), send_invoice=AsyncMock(),send_message=AsyncMock())
        self.stars=StarsPayments(self.bot,self.billing)

    async def test_new_invoice_stores_current_revision_and_old_invoice_still_pays(self):
        self.assertEqual(TERMS_VERSION,'2026-11-06.1')
        fresh=await self.stars.create(100,TERMS_VERSION)
        self.assertEqual(fresh['terms_version'],TERMS_VERSION)
        self.db.execute("INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status) VALUES('old',1,100,'stars','149','XTR',?,?,'2026-10-24.3','active')",(PERIOD_SECONDS,int(time.time())))
        self.db.commit()
        self.stars.validate_checkout(SimpleNamespace(id='old-checkout',invoice_payload='old',from_user=SimpleNamespace(id=100),currency='XTR',total_amount=149))
        await self.stars.successful(SimpleNamespace(chat=SimpleNamespace(id=100,type='private'),from_user=SimpleNamespace(id=100),successful_payment=SimpleNamespace(invoice_payload='old',currency='XTR',total_amount=149,telegram_payment_charge_id='old-charge')))
        saved=self.billing.order('old')
        self.assertEqual(saved['terms_version'],'2026-10-24.3')
        self.assertEqual((saved['amount'],saved['currency'],saved['period_seconds']),('149','XTR',PERIOD_SECONDS))
        self.assertIsNotNone(saved['credited_at'])
        Memberships(self.db)
        self.assertEqual(self.billing.order('old')['terms_version'],'2026-10-24.3')

    async def test_reused_crypto_invoice_preserves_its_saved_revision(self):
        self.billing.providers={'cryptobot':SimpleNamespace()}
        self.db.execute("INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,status,pay_url) VALUES('existing',1,'cryptobot','149.00','RUB',?,?,'2026-10-24.3','active','https://example.test/invoice')",(PERIOD_SECONDS,int(time.time())))
        self.db.commit()
        order=await self.billing.create(1,'cryptobot',TERMS_VERSION)
        self.assertEqual(order['id'],'existing')
        self.assertEqual(order['terms_version'],'2026-10-24.3')
        self.assertEqual(order['amount'],'149.00')
