"""Payment provider adapters; no withdrawals or transfers."""
import asyncio
import hashlib
import hmac
import logging
import time
import re
from decimal import Decimal, InvalidOperation, ROUND_UP, ROUND_HALF_UP
from dataclasses import dataclass, replace
from urllib.parse import urlsplit
from uuid import UUID

import aiohttp

log = logging.getLogger(__name__)


class PaymentError(Exception):
    """Safe error code; provider responses and credentials never enter logs."""
    def __init__(self, code, *, http_status=None, definitive=False, invoice_id=None):
        self.code = code if re.fullmatch(r'[a-z][a-z0-9_]{0,63}', str(code)) else 'provider_unavailable'
        self.http_status, self.definitive = http_status, definitive
        self.invoice_id = invoice_id
        super().__init__(self.code)


def payment_error_text(error):
    messages = {
        'unauthorized': 'Этот способ оплаты временно недоступен. Выбери другой или напиши в поддержку.',
        'forbidden': 'Этот способ оплаты временно недоступен. Напиши в поддержку.',
        'app_not_found': 'Не удалось открыть оплату. Выбери другой способ или напиши в поддержку.',
        'asset_not_found': 'Этот способ оплаты не поддерживает валюту счёта. Попробуй другой способ.',
        'invoice_not_found': 'Счёт не найден. Вернись к выбору оплаты и создай новый.',
        'invoice_mismatch': 'Данные платежа не совпадают с заказом. Обратись в поддержку и укажи номер заказа. Если уже оплатил, не оплачивай повторно.',
        'amount_invalid': 'Способ оплаты отклонил сумму счёта. Попробуй другой способ.',
        'rate_unavailable': 'Не удалось получить курс USDT. Попробуй чуть позже.',
        'rate_limit': 'Слишком много запросов подряд. Попробуй позже.',
        'too_many_orders': 'Слишком много счетов за час. Подожди перед следующей попыткой.',
        'not_implemented': 'Этот способ оплаты не поддерживает параметры счёта. Попробуй другой способ.',
        'invoice_creation_uncertain': 'Платёжный сервис пока не подтвердил создание счёта. Если уже оплатил, повторять оплату не нужно.',
        'no_requisites': 'СБП сейчас не выдал реквизиты для этой суммы. Попробуй позже или выбери другой способ оплаты.',
        'request_invalid': 'Платёжный сервис отклонил параметры счёта. Поддержке нужно проверить подключение магазина.',
        'provider_timeout': 'Платёжный сервис не ответил вовремя. Создание счёта пока не подтверждено. Если уже оплатил, повторять оплату не нужно.',
        'invoice_send_uncertain': 'Не удалось подтвердить отправку счёта. Проверь сообщения в чате: если счёт уже пришёл, создавать второй не нужно.',
    }
    return messages.get(error.code, 'Платёжный сервис временно недоступен. Попробуй другой способ оплаты или повтори позже.')


@dataclass(frozen=True)
class Invoice:
    id: str
    order_id: str
    amount: str
    currency: str
    status: str
    url: str = ''
    expires_at: int | None = None


def payment_url(value):
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise PaymentError('invalid_payment_url')
    return value


class _HttpSessionMixin:
    _timeout_seconds = 10

    def _init_session(self):
        self._session = None
        self._session_loop = None

    @staticmethod
    async def _close_session(session, session_loop):
        if session is None or session.closed:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if session_loop is None or session_loop is running:
            await session.close()
            return
        is_closed = getattr(session_loop, 'is_closed', None)
        is_running = getattr(session_loop, 'is_running', None)
        if not callable(is_closed) or not callable(is_running) or is_closed() or not is_running():
            # The owning loop is gone; release references without touching its transports.
            detach = getattr(session, 'detach', None)
            if callable(detach):
                detach()
            return
        future = asyncio.run_coroutine_threadsafe(session.close(), session_loop)
        await asyncio.wrap_future(future)

    async def _get_session(self):
        loop = asyncio.get_running_loop()
        session = getattr(self, '_session', None)
        session_loop = getattr(self, '_session_loop', None)
        if session is not None and not session.closed and session_loop is loop:
            return session
        if session is not None and not session.closed:
            await self._close_session(session, session_loop)
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self._timeout_seconds))
        self._session_loop = loop
        return self._session

    async def close(self):
        session = getattr(self, '_session', None)
        session_loop = getattr(self, '_session_loop', None)
        self._session = None
        self._session_loop = None
        await self._close_session(session, session_loop)


class Platega(_HttpSessionMixin):
    name = 'platega'
    label = 'СБП НСПК'
    payment_method = 2
    _timeout_seconds = 30

    def __init__(self, merchant_id, secret, return_url, failed_url=None, buyer_fee_percent='0'):
        self._init_session()
        self.merchant_id, self.secret = str(UUID(merchant_id)), secret
        if not secret:
            raise ValueError('PLATEGA_SECRET is required')
        self.return_url = payment_url(return_url)
        self.failed_url = payment_url(failed_url or return_url)
        try:
            self.buyer_fee_percent = Decimal(str(buyer_fee_percent))
            if not self.buyer_fee_percent.is_finite() or not 0 <= self.buyer_fee_percent <= 100:
                raise ValueError('fee')
        except (InvalidOperation, ValueError):
            raise ValueError('Invalid PLATEGA_BUYER_FEE_PERCENT') from None
        self.base = 'https://app.platega.io'

    def buyer_amount(self, order):
        # Old orders predate the snapshot; use the explicitly configured rate.
        saved = order.get('platega_buyer_fee_percent')
        fee = self.buyer_fee_percent if saved is None else Decimal(saved)
        return str((Decimal(order['amount'])*(1+fee/100)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))

    def normalize_invoice(self, order, invoice):
        # Some responses echo the original amount, others include the buyer's
        # fee. Only the exact configured gross amount can map to the base price.
        try:
            if Decimal(invoice.amount).is_finite() and Decimal(invoice.amount) == Decimal(self.buyer_amount(order)):
                return replace(invoice, amount=order['amount'])
        except (InvalidOperation, ValueError, TypeError):
            pass
        return invoice

    async def request(self, method, path, **params):
        try:
            session = await self._get_session()
            async with session.request(method, self.base+path,
                    headers={'X-MerchantId': self.merchant_id, 'X-Secret': self.secret},
                    allow_redirects=False, **({'json': params} if method == 'POST' else {})) as response:
                if not 200 <= response.status < 300:
                    code = {400: 'request_invalid', 401: 'unauthorized', 403: 'forbidden', 404: 'invoice_not_found',
                            429: 'rate_limit'}.get(response.status, 'provider_unavailable')
                    if response.status == 400:
                        try:
                            problem = await response.json()
                            if isinstance(problem, dict) and problem.get('message') == 'No available requisites':
                                code = 'no_requisites'
                        except (aiohttp.ContentTypeError, ValueError):
                            pass
                    # A timeout response may still leave a transaction at the provider.
                    raise PaymentError(code, http_status=response.status,
                                       definitive=400 <= response.status < 500 and response.status != 408)
                data = await response.json()
                if not isinstance(data, dict):
                    raise PaymentError('invalid_invoice_response')
                return data
        except TimeoutError:
            raise PaymentError('provider_timeout') from None
        except (aiohttp.ClientError, ValueError):
            raise PaymentError('provider_unavailable') from None

    @staticmethod
    def status(value):
        return {'CONFIRMED': 'paid', 'CANCELED': 'cancelled', 'EXPIRED': 'expired',
                'FAILED': 'failed', 'PENDING': 'active'}.get(value, 'pending')

    @staticmethod
    def transaction_id(value):
        try:
            return str(UUID(value))
        except (ValueError, TypeError, AttributeError):
            raise PaymentError('invalid_invoice_response') from None

    @staticmethod
    def expiry(value, *, fallback):
        """Accept TimeSpan fractional seconds; expiry metadata must not hide a valid URL."""
        duration = None
        if isinstance(value, str):
            match = re.fullmatch(r'(?:(\d{1,3})\.)?(\d{1,3}):([0-5]\d):([0-5]\d)(?:\.\d{1,9})?', value.strip())
            if match:
                days, hours, minutes, seconds = match.groups()
                duration = int(days or 0)*86400+int(hours)*3600+int(minutes)*60+int(seconds)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if 0 < value <= 7*86400:
                duration = int(value)
        if duration is not None and 0 < duration <= 7*86400:
            return int(time.time())+duration
        log.warning('Platega expiry metadata unavailable; retaining payment link with fallback expiry')
        return fallback

    async def create(self, order, callback_url):
        # Callback URL is configured in the merchant dashboard, not in this body.
        result = await self.request('POST', '/transaction/process', paymentMethod=self.payment_method,
            paymentDetails={'amount': float(Decimal(order['amount'])), 'currency': order['currency']},
            description='Nyan Pro — 30 дней', payload=order['id'],
            metadata={'userId': str(order['owner_id']),
                      'user_email': str(order['owner_id'])+'@telegram.org'},
            **{'return': self.return_url, 'failedUrl': self.failed_url})
        invoice_id = self.transaction_id(result.get('transactionId'))
        stage = 'payment_url'
        try:
            # Creation response has no payload or structured amount; the saved
            # order supplies them. Status GET and callbacks must echo both.
            return Invoice(invoice_id, order['id'], order['amount'],
                order['currency'], 'active', payment_url(result.get('redirect') or result['url']),
                self.expiry(result.get('expiresIn'), fallback=int(order.get('created_at', time.time()))+900))
        except PaymentError as exc:
            log.warning('Platega creation response rejected field=%s code=%s', stage, exc.code)
            raise PaymentError(exc.code, invoice_id=invoice_id) from None
        except (KeyError, TypeError, ValueError, AttributeError):
            log.warning('Platega creation response rejected field=%s code=invalid_invoice_response', stage)
            raise PaymentError('invalid_invoice_response', invoice_id=invoice_id) from None

    def parse(self, data, *, callback=False):
        try:
            details = data if callback else data['paymentDetails']
            if not isinstance(data['payload'], str) or not isinstance(details['currency'], str):
                raise ValueError('fields')
            return Invoice(self.transaction_id(data['id']), data['payload'], str(details['amount']),
                           details['currency'], self.status(data['status']))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise PaymentError('invalid_invoice_response') from None

    async def get(self, order):
        if not order['invoice_id']:
            # No documented idempotency key or lookup by payload. Never retry POST blindly.
            raise PaymentError('invoice_creation_uncertain')
        invoice_id = self.transaction_id(order['invoice_id'])
        data = await self.request('GET', '/transaction/'+invoice_id)
        invoice = self.parse(data)
        url = data.get('redirect') or data.get('url') or order.get('pay_url') or ''
        if url:
            url = payment_url(url)
        expiry = order.get('expires_at')
        if invoice.status == 'active':
            expiry = self.expiry(data.get('expiresIn'), fallback=expiry or int(order.get('created_at', time.time()))+900)
        return replace(invoice, url=url, expires_at=expiry)

    def verify(self, raw, headers):
        return (hmac.compare_digest(self.merchant_id.encode(), headers.get('X-MerchantId', '').encode())
                and hmac.compare_digest(self.secret.encode(), headers.get('X-Secret', '').encode()))

    def event(self, data):
        if data.get('status') not in ('CONFIRMED', 'CANCELED'):
            # Refunds/disputes are handled by the operator, as for other providers.
            return None
        return self.parse(data, callback=True)


class PlategaCrypto(Platega):
    name = 'platega_crypto'
    label = 'Platega · криптовалюта'
    payment_method = 13


class CryptoPay(_HttpSessionMixin):
    name = 'cryptobot'
    label = 'Crypto Bot'
    _timeout_seconds = 10

    def __init__(self, token, testnet=False):
        self._init_session()
        self.token = token
        self.base = 'https://testnet-pay.crypt.bot/api' if testnet else 'https://pay.crypt.bot/api'

    async def request(self, method, **params):
        try:
            session = await self._get_session()
            async with session.post(self.base+'/'+method, json=params,
                    headers={'Crypto-Pay-API-Token': self.token}, allow_redirects=False) as response:
                data = await response.json()
                if response.status != 200 or not data.get('ok'):
                    raise PaymentError('provider_unavailable')
                return data['result']
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError):
            raise PaymentError('provider_unavailable') from None

    def parse(self, data):
        if not isinstance(data, dict) or not all(k in data for k in ('invoice_id', 'amount', 'currency_type', 'fiat')):
            raise PaymentError('invalid_invoice_response')
        if data.get('currency_type') != 'fiat':
            raise PaymentError('unexpected_currency_type')
        invoice_id = data.get('invoice_id')
        if invoice_id is None or not str(invoice_id).strip():
            raise PaymentError('invalid_invoice_response')
        payload = data.get('payload')
        return Invoice(str(invoice_id).strip(), str(payload) if payload is not None else '', str(data['amount']),
                       str(data.get('fiat') or ''), str(data.get('status') or ''),
                       str(data.get('bot_invoice_url') or ''))

    async def create(self, order, callback_url):
        result = await self.request('createInvoice', currency_type='fiat', fiat=order['currency'],
            amount=order['amount'], accepted_assets='USDT,TON', payload=order['id'],
            description='Nyan Pro — 30 дней', expires_in=3600,
            allow_comments=False, allow_anonymous=False)
        return self.parse(result)

    async def get(self, order):
        if not order['invoice_id']:
            # Crypto Pay has no create-invoice idempotency key. Do not blindly
            # create a second invoice after an ambiguous request failure.
            raise PaymentError('invoice_creation_uncertain')
        data = await self.request('getInvoices', invoice_ids=order['invoice_id'])
        items = data['items'] if isinstance(data, dict) else data
        if len(items) != 1:
            raise PaymentError('invoice_unavailable')
        return self.parse(items[0])

    def verify(self, raw, headers):
        secret = hashlib.sha256(self.token.encode()).digest()
        expected = hmac.new(secret, raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), headers.get('crypto-pay-api-signature', '').encode())

    def event(self, data):
        if data.get('update_type') != 'invoice_paid':
            return None
        return self.parse(data['payload'])


class XRocket(_HttpSessionMixin):
    name = 'xrocket'
    label = 'xRocket'
    _timeout_seconds = 10

    def __init__(self, token, webhook_secret, testnet=False):
        self._init_session()
        self.token, self.webhook_secret = token, webhook_secret
        self.base = ('https://pay.api.testnet.xrocket.exchange' if testnet
                     else 'https://pay.api.xrocket.exchange')
        self.cooldown_until = 0

    async def request(self, method, path, **params):
        if time.monotonic() < self.cooldown_until:
            raise PaymentError('rate_limit', http_status=429, definitive=True)
        try:
            session = await self._get_session()
            async with session.request(method, self.base+path,
                    headers={'Authorization': 'Bearer '+self.token}, allow_redirects=False,
                    **({'params': params} if method == 'GET' else {'json': params})) as response:
                try:
                    data = await response.json()
                except (aiohttp.ContentTypeError, ValueError):
                    data = {}
                if not 200 <= response.status < 300:
                    problem = data.get('type', '') if isinstance(data, dict) else ''
                    match = re.fullmatch(r'/api/problems/([a-z][a-z0-9_]{0,63})', problem)
                    code = match[1] if match else {401: 'unauthorized', 403: 'forbidden', 429: 'rate_limit'}.get(response.status, 'provider_unavailable')
                    if response.status == 429:
                        code = 'rate_limit'
                        try: delay = min(3600, max(1, float(response.headers.get('Retry-After', '60'))))
                        except ValueError: delay = 60
                        self.cooldown_until = time.monotonic()+delay
                    raise PaymentError(code, http_status=response.status,
                                       definitive=400 <= response.status < 500 and code != 'client_id_already_taken')
                return data
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise PaymentError('provider_unavailable') from None

    async def quote(self, amount, currency):
        if currency != 'RUB':
            raise PaymentError('unexpected_currency_type')
        rates = await self.request('GET', '/api/v1/rates', base='RUB', assets='USDT')
        try:
            rate = Decimal(next(row['rate'] for row in rates if row.get('currency') == 'USDT'))
            if not rate.is_finite() or rate <= 0:
                raise ValueError('rate')
            total = (Decimal(amount)/rate).quantize(Decimal('0.000001'), rounding=ROUND_UP)
            if not total.is_finite() or total <= 0:
                raise ValueError('amount')
        except (InvalidOperation, StopIteration, ValueError, KeyError, TypeError, AttributeError):
            raise PaymentError('rate_unavailable') from None
        return str(total), 'USDT'

    def parse(self, data):
        if not isinstance(data, dict) or not all(k in data for k in ('id', 'priceAmount', 'priceCurrency')):
            raise PaymentError('invalid_invoice_response')
        invoice_id = data.get('id')
        if invoice_id is None or not str(invoice_id).strip():
            raise PaymentError('invalid_invoice_response')
        client_id = data.get('clientInvoiceId')
        links = data.get('links') if isinstance(data.get('links'), dict) else {}
        return Invoice(str(invoice_id).strip(), str(client_id) if client_id is not None else '', str(data['priceAmount']),
                       str(data['priceCurrency']), str(data.get('status') or ''),
                       str(links.get('telegramBotLink') or ''))

    async def create(self, order, callback_url):
        result = await self.request('POST', '/api/v1/invoices', priceAmount=order['amount'],
            priceCurrency=order['currency'], numPayments=1,
            clientInvoiceId=order['id'], description='Nyan Pro — 30 дней', expiresIn=3600000,
            callback={'callbackUrl': callback_url, 'payload': {'order_id': order['id']}})
        return self.parse(result)

    async def get(self, order):
        return self.parse(await self.request('GET', '/api/v1/invoice', clientInvoiceId=order['id']))

    def verify(self, raw, headers):
        timestamp = headers.get('Signature-Timestamp', '')
        if (headers.get('Signature-Version') != 'v1' or not timestamp.isdigit() or len(timestamp) > 16
                or abs(time.time()*1000-int(timestamp)) > 300000):
            return False
        expected = hmac.new(self.webhook_secret.encode(), timestamp.encode()+b'.'+raw,
                            hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), headers.get('Signature', '').encode())

    def event(self, data):
        if data.get('type') != 'invoice':
            return None
        event = data['data']
        if event.get('event') not in ('invoice_status_changed', 'payment_status_changed'):
            return None
        return self.parse(event['invoice'])
