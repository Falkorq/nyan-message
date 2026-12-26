"""Provider-neutral ordering, receipts and reconciliation for Pro purchases."""
import asyncio
import logging
import os
import re
import secrets
import time
from decimal import Decimal, InvalidOperation

from memberships import PERIOD_SECONDS, TERMS_VERSION
from payment_providers import CryptoPay, XRocket, Platega, PlategaCrypto, PaymentError, payment_url
from site_urls import web_url

log = logging.getLogger(__name__)


class Billing:
    def __init__(self, memberships, routes, providers=None, base_url='', amount='149'):
        self.memberships, self.db, self.routes = memberships, memberships.db, routes
        self.providers = providers or {}
        self.base_url = base_url.rstrip('/')
        self.amount = str(Decimal(amount).quantize(Decimal('.01')))
        if not Decimal(self.amount).is_finite() or not Decimal('1') <= Decimal(self.amount) <= Decimal('100000'):
            raise ValueError('Invalid PRO_PRICE_RUB')
        self.lock = asyncio.Lock()

    @classmethod
    def from_env(cls, memberships, routes):
        providers = {}
        if os.getenv('CRYPTO_PAYMENTS_ENABLED', '0') == '1':
            if os.getenv('CRYPTOPAY_TOKEN'):
                providers['cryptobot'] = CryptoPay(os.environ['CRYPTOPAY_TOKEN'], os.getenv('CRYPTOPAY_TESTNET', '0') == '1')
            if os.getenv('XROCKET_TOKEN') and os.getenv('XROCKET_WEBHOOK_SECRET'):
                providers['xrocket'] = XRocket(os.environ['XROCKET_TOKEN'], os.environ['XROCKET_WEBHOOK_SECRET'],
                                             os.getenv('XROCKET_TESTNET', '0') == '1')
        base = os.getenv('WEBAPP_URL', '').rstrip('/')
        return_base = web_url()
        if os.getenv('PLATEGA_PAYMENTS_ENABLED', '0') == '1':
            providers['platega'] = Platega(os.environ['PLATEGA_MERCHANT_ID'], os.environ['PLATEGA_SECRET'],
                os.getenv('PLATEGA_RETURN_URL') or return_base+'/payments/return', os.getenv('PLATEGA_FAILED_URL') or None,
                buyer_fee_percent=os.getenv('PLATEGA_BUYER_FEE_PERCENT', '0'))
            log.info('Platega configured buyer_fee_percent=%s', providers['platega'].buyer_fee_percent)
        if os.getenv('PLATEGA_CRYPTO_PAYMENTS_ENABLED', '0') == '1':
            providers['platega_crypto'] = PlategaCrypto(os.environ['PLATEGA_MERCHANT_ID'], os.environ['PLATEGA_SECRET'],
                os.getenv('PLATEGA_RETURN_URL') or return_base+'/payments/return', os.getenv('PLATEGA_FAILED_URL') or None,
                buyer_fee_percent=os.getenv('PLATEGA_CRYPTO_BUYER_FEE_PERCENT', '0'))
            log.info('Platega crypto configured buyer_fee_percent=%s', providers['platega_crypto'].buyer_fee_percent)
        if providers:
            payment_url(base)
        return cls(memberships, routes, providers, base, os.getenv('PRO_PRICE_RUB', '149'))

    def order(self, order_id, owner=None):
        row = self.db.execute('SELECT * FROM purchase_orders WHERE id=?', (order_id,)).fetchone()
        if not row or (owner is not None and row['owner_id'] != owner):
            raise PaymentError('order_unavailable')
        return dict(row)

    def accept(self, provider, invoice):
        if provider not in self.providers:
            raise PaymentError('provider_unavailable')
        order = self.order(invoice.order_id)
        if order['provider'] != provider:
            raise PaymentError('invoice_mismatch')
        invoice = self.validate_invoice(order, invoice)
        if invoice.status != 'paid':
            if invoice.status in ('expired', 'cancelled', 'failed'):
                if order['invoice_id'] and order['invoice_id'] != invoice.id:
                    raise PaymentError('invoice_mismatch')
                self.db.execute('UPDATE purchase_orders SET status=? WHERE id=? AND credited_at IS NULL',
                                (invoice.status, order['id']))
                self.db.commit()
            return False
        return self.memberships.credit(provider, invoice.id, invoice.order_id, invoice.amount, invoice.currency)

    def validate_invoice(self, order, invoice):
        provider = self.providers.get(order['provider'])
        if isinstance(provider, Platega):
            # A failed creation can predate configuring the buyer fee. Repair
            # only a zero-rate snapshot for which no payment link was issued.
            if (order.get('platega_buyer_fee_percent') == '0' and provider.buyer_fee_percent > 0
                    and order['status'] == 'creating' and not order.get('pay_url')
                    and order.get('issued_at') is None and order.get('credited_at') is None):
                fee = str(provider.buyer_fee_percent)
                self.db.execute("UPDATE purchase_orders SET platega_buyer_fee_percent=? WHERE id=? "
                                "AND status='creating' AND pay_url IS NULL AND issued_at IS NULL AND credited_at IS NULL",
                                (fee, order['id']))
                self.db.commit()
                order['platega_buyer_fee_percent'] = fee
            invoice = provider.normalize_invoice(order, invoice)
        try:
            valid = (invoice.order_id == order['id'] and Decimal(invoice.amount).is_finite()
                     and Decimal(invoice.amount) == Decimal(order['amount'])
                     and invoice.currency == order['currency'] and bool(invoice.id))
        except (InvalidOperation, TypeError, ValueError):
            valid = False
        if not valid:
            mismatches = []
            if invoice.order_id != order['id']:
                mismatches.append('payload')
            try:
                amount_matches = (Decimal(invoice.amount).is_finite()
                                  and Decimal(invoice.amount) == Decimal(order['amount']))
            except (InvalidOperation, TypeError, ValueError):
                amount_matches = False
            if not amount_matches:
                mismatches.append('amount')
            if invoice.currency != order['currency']:
                mismatches.append('currency')
            if not invoice.id:
                mismatches.append('invoice_id')
            # Never put arbitrary provider strings in logs. Monetary values
            # are useful here to distinguish a fee from a different order.
            received = str(invoice.amount)
            safe_received = received if re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,8})?', received) else '<invalid>'
            fee = order.get('platega_buyer_fee_percent')
            configured_fee = str(provider.buyer_fee_percent) if isinstance(provider, Platega) else '-'
            log.warning('Payment validation rejected provider=%s order=%s fields=%s expected_amount=%s received_amount=%s saved_buyer_fee_percent=%s configured_buyer_fee_percent=%s',
                        order['provider'], order['id'], ','.join(mismatches), order['amount'], safe_received, fee, configured_fee)
            raise PaymentError('invoice_mismatch')
        return invoice

    async def create(self, owner, provider, terms):
        if owner not in self.routes.values() or terms != TERMS_VERSION or provider not in self.providers:
            raise PaymentError('purchase_unavailable')
        async with self.lock:
            self.db.execute("UPDATE purchase_orders SET status='expired' WHERE owner_id=? AND provider=? "
                "AND credited_at IS NULL AND status='active' AND expires_at<=?", (owner, provider, int(time.time())))
            self.db.commit()
            row = self.db.execute("SELECT * FROM purchase_orders WHERE owner_id=? AND provider=? "
                "AND status IN ('creating','active') AND created_at>? ORDER BY created_at DESC LIMIT 1",
                (owner, provider, int(time.time())-3600)).fetchone()
            if row:
                order = dict(row)
                if order['pay_url']:
                    return order
                try:
                    invoice = await self.providers[provider].get(order)
                except PaymentError as exc:
                    if provider == 'xrocket' and exc.code == 'invoice_not_found' and not order['invoice_id']:
                        self.db.execute("UPDATE purchase_orders SET status='failed' WHERE id=? AND credited_at IS NULL", (order['id'],))
                        self.db.commit()
                        row = None
                    else:
                        raise
            if not row:
                # Bound invoice creation, including failed/ambiguous attempts.
                count = self.db.execute('SELECT COUNT(*) FROM purchase_orders WHERE owner_id=? AND created_at>?',
                                        (owner, int(time.time())-3600)).fetchone()[0]
                if count >= 5:
                    raise PaymentError('too_many_orders')
                order_id = secrets.token_hex(16)
                quote = getattr(self.providers[provider], 'quote', None)
                amount, currency = await quote(self.amount, 'RUB') if quote else (self.amount, 'RUB')
                fee = str(self.providers[provider].buyer_fee_percent) if isinstance(self.providers[provider], Platega) else None
                self.db.execute('INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,created_at,terms_version,platega_buyer_fee_percent) '
                    'VALUES(?,?,?,?,?,?,?,?,?)', (order_id, owner, provider, amount, currency, PERIOD_SECONDS,
                                               int(time.time()), terms, fee))
                self.db.commit()
                order = self.order(order_id)
                try:
                    invoice = await self.providers[provider].create(order, self.base_url+'/payments/webhooks/'+provider)
                except PaymentError as exc:
                    self.db.execute('UPDATE purchase_orders SET failure_code=? WHERE id=? AND credited_at IS NULL',
                                    (exc.code, order_id))
                    if exc.invoice_id:
                        self.db.execute('UPDATE purchase_orders SET invoice_id=COALESCE(invoice_id,?) WHERE id=?',
                                        (exc.invoice_id, order_id))
                    self.db.commit()
                    if exc.definitive:
                        self.db.execute("UPDATE purchase_orders SET status='failed',failure_code=? WHERE id=? AND credited_at IS NULL", (exc.code,order_id))
                        self.db.commit()
                    if exc.code == 'client_id_already_taken' and provider == 'xrocket':
                        invoice = await self.providers[provider].get(order)
                    else:
                        raise
            invoice = self.validate_invoice(order, invoice)
            if invoice.status in ('paid', 'cancelled', 'expired', 'failed'):
                self.accept(provider, invoice)
                return self.order(order['id'])
            url = payment_url(invoice.url)
            current = self.order(order['id'])
            if current['invoice_id'] is not None and current['invoice_id'] != invoice.id:
                raise PaymentError('invoice_mismatch')
            # A signed webhook can arrive while create() awaits the provider.
            self.db.execute("UPDATE purchase_orders SET invoice_id=?,pay_url=?,issued_at=COALESCE(issued_at,?),expires_at=?,status=CASE WHEN credited_at IS NOT NULL THEN 'paid' WHEN status IN ('cancelled','expired') THEN status ELSE 'active' END WHERE id=?",
                            (invoice.id, url, int(time.time()),invoice.expires_at,order['id']))
            self.db.commit()
            self.accept(provider, invoice)
            return self.order(order['id'])

    async def check(self, order_id, owner=None, force=False, poll=False):
        order = self.order(order_id, owner)
        if order['credited_at'] is not None:
            return order
        provider = self.providers.get(order['provider'])
        now = int(time.time())
        if not force and now < order['next_check_at']:
            return order
        if now-order['checked_at'] < (5 if poll else 10 if force else 60):
            return order
        self.db.execute('UPDATE purchase_orders SET checked_at=? WHERE id=?', (now, order_id))
        self.db.commit()
        try:
            if provider is None:
                raise PaymentError('provider_unavailable')
            invoice = await provider.get(order)
            invoice = self.validate_invoice(order, invoice)
            if invoice.order_id != order_id or (order['invoice_id'] is not None and invoice.id != order['invoice_id']):
                raise PaymentError('invoice_mismatch')
        except (PaymentError, ValueError, KeyError, TypeError, AttributeError) as exc:
            # A lookup failure says nothing about whether the buyer paid. Keep
            # the order and its receipt identifiers; a verified webhook can
            # still credit it while background checks back off across restarts.
            current = self.order(order_id)
            if current['credited_at'] is not None:
                return current
            error = exc if isinstance(exc, PaymentError) else PaymentError('invalid_invoice_response')
            failures = current['check_failures']+1
            base, ceiling = (900,21600) if error.code in ('invoice_not_found','invoice_creation_uncertain') else (60,3600)
            delay = min(ceiling,base*2**min(failures-1,10))
            self.db.execute('UPDATE purchase_orders SET check_failures=?,next_check_at=?,failure_code=? '
                            'WHERE id=? AND credited_at IS NULL',
                            (failures,int(time.time())+delay,error.code,order_id))
            self.db.commit()
            raise error from None
        self.accept(order['provider'], invoice)
        if isinstance(provider, Platega) and invoice.status == 'active' and invoice.url:
            # Restore a link from status lookup without another creation POST.
            self.db.execute("UPDATE purchase_orders SET pay_url=?,expires_at=?,issued_at=COALESCE(issued_at,?),"
                            "status='active' WHERE id=? AND status IN ('creating','active') AND credited_at IS NULL",
                            (payment_url(invoice.url), invoice.expires_at, now, order_id))
        self.db.execute('UPDATE purchase_orders SET check_failures=0,next_check_at=0,failure_code=NULL WHERE id=?',(order_id,))
        if invoice.status in ('expired', 'cancelled', 'failed'):
            self.db.execute('UPDATE purchase_orders SET status=? WHERE id=? AND credited_at IS NULL', (invoice.status, order_id))
        self.db.commit()
        return self.order(order_id)

    async def reconcile(self):
        """Supervise sweeps as well as individual orders; cancellation propagates."""
        while True:
            try:
                await self._reconcile_loop()
                log.error('Payment reconciliation exited; retry in 30s')
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.db.rollback()
                log.error('Payment reconciliation restarting code=%s',type(exc).__name__)
            await asyncio.sleep(30)

    async def _reconcile_loop(self):
        while True:
            rows = self.db.execute("SELECT id FROM purchase_orders WHERE credited_at IS NULL AND status IN ('creating','active') "
                "AND provider<>'stars' AND created_at>? AND checked_at<? AND next_check_at<=? ORDER BY checked_at LIMIT 30",
                (int(time.time())-3*86400, int(time.time())-60,int(time.time()))).fetchall()
            for row in rows:
                try:
                    await self.check(row[0])
                except PaymentError as exc:
                    self.db.rollback()
                    log.warning('Payment reconciliation deferred code=%s',exc.code)
                except Exception as exc:
                    self.db.rollback()
                    log.warning('Payment reconciliation deferred code=%s',type(exc).__name__)
                await asyncio.sleep(1)
            await asyncio.sleep(30)

    async def close(self):
        for provider in self.providers.values():
            closer = getattr(provider, 'close', None)
            if callable(closer):
                await closer()
