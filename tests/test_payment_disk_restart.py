"""Disk-backed purchase recovery with synthetic provider receipts; no real charges."""
import sqlite3
import time
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from billing import Billing
from memberships import Memberships, PERIOD_SECONDS, TERMS_VERSION
from payment_providers import CryptoPay, XRocket, Platega, Invoice
from stars_payments import StarsPayments


class PaymentDiskRestartTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_providers_restart_before_and_after_payment_and_renewal(self):
        for name in ('stars','cryptobot','xrocket','platega'):
            with self.subTest(provider=name), tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/'synthetic.sqlite3'
                bot=SimpleNamespace(create_invoice_link=AsyncMock(return_value='https://t.me/$synthetic'), send_invoice=AsyncMock(),send_message=AsyncMock())
                provider=XRocket('synthetic','synthetic') if name=='xrocket' else CryptoPay('synthetic')
                if name=='platega':
                    provider=Platega('11111111-1111-4111-8111-111111111111','synthetic','https://example.test/help')
                if name=='xrocket':
                    provider.quote=AsyncMock(return_value=('1.490000','USDT'))
                serial=iter(('first','second'))
                provider.create=AsyncMock(side_effect=lambda order,_:Invoice(next(serial),order['id'],
                    order['amount'],order['currency'],'active','https://t.me/test'))
                db=None
                def reopen():
                    nonlocal db
                    if db is not None:
                        db.close()
                    db=sqlite3.connect(path)
                    db.row_factory=sqlite3.Row
                    billing=Billing(Memberships(db),{100:100},{name:provider},'https://example.test')
                    return billing,StarsPayments(bot,billing)
                try:
                    billing,stars=reopen()
                    previous=0
                    expiry=int(time.time())+PERIOD_SECONDS
                    root_order=None
                    for index in range(2):
                        if name=='stars':
                            if root_order is None:root_order=await stars.create(100,TERMS_VERSION)
                            order=root_order
                        else:order=await billing.create(100,name,TERMS_VERSION)
                        self.assertEqual(order['terms_version'],TERMS_VERSION)
                        billing,stars=reopen()  # Process died after issuing the invoice.
                        receipt=Invoice(order['invoice_id'],order['id'],order['amount'],order['currency'],'paid')
                        async def confirm():
                            if name=='stars':
                                await stars.successful(SimpleNamespace(chat=SimpleNamespace(id=100,type='private'),
                                    from_user=SimpleNamespace(id=100),successful_payment=SimpleNamespace(
                                        invoice_payload=order['id'],currency='XTR',total_amount=199,
                                        is_recurring=True,subscription_expiration_date=expiry+index*PERIOD_SECONDS,
                                        telegram_payment_charge_id='synthetic-'+str(index))))
                            else:
                                billing.accept(name,receipt)
                        await confirm()
                        until=billing.memberships.status(100)['pro_until']
                        self.assertTrue(billing.memberships.pro(100))
                        if previous:
                            self.assertEqual(until,previous+PERIOD_SECONDS)
                        billing,stars=reopen()  # Process died after committing the payment.
                        await confirm()  # Provider delivered the same receipt again.
                        self.assertEqual(billing.memberships.status(100)['pro_until'],until)
                        self.assertEqual(billing.order(order['id'])['status'],'paid')
                        self.assertEqual(billing.order(order['id'])['terms_version'],TERMS_VERSION)
                        previous=until
                finally:
                    if db is not None:
                        db.close()
