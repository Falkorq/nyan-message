"""Crypto Pay and current xRocket Pay API adapters; no withdrawals or transfers."""
import hashlib
import hmac
import time
import re
from decimal import Decimal, InvalidOperation, ROUND_UP
from dataclasses import dataclass
from urllib.parse import urlsplit

import aiohttp


class PaymentError(Exception):
    """Safe error code; provider responses and credentials never enter logs."""
    def __init__(self, code, *, http_status=None, definitive=False):
        self.code = code if re.fullmatch(r'[a-z][a-z0-9_]{0,63}', str(code)) else 'provider_unavailable'
        self.http_status, self.definitive = http_status, definitive
        super().__init__(self.code)


def payment_error_text(error):
    messages = {
        'unauthorized': 'Провайдер не принял API-токен. Оператору нужно проверить токен и режим testnet.',
        'forbidden': 'Провайдер ограничил доступ приложению. Нужна проверка настроек оператором.',
        'app_not_found': 'Платёжное приложение не найдено. Оператору нужно проверить токен и режим testnet.',
        'asset_not_found': 'Провайдер не поддерживает валюту счёта. Попробуйте другой способ оплаты.',
        'invoice_not_found': 'Счёт не найден у провайдера. Вернитесь к выбору оплаты и создайте новый.',
        'amount_invalid': 'Провайдер отклонил сумму счёта. Попробуйте другой способ оплаты.',
        'rate_unavailable': 'Не удалось получить курс USDT. Попробуйте чуть позже.',
        'rate_limit': 'Провайдер ограничил частоту запросов. Попробуйте позже.',
        'too_many_orders': 'Слишком много счетов за час. Подождите перед следующей попыткой.',
        'not_implemented': 'Провайдер не поддерживает параметры счёта. Попробуйте другой способ оплаты.',
        'invoice_creation_uncertain': 'Провайдер пока не подтвердил создание счёта. Если уже оплатили, повторять оплату не нужно.',
        'invoice_send_uncertain': 'Не удалось подтвердить отправку счёта. Проверьте сообщения в чате: если счёт уже пришёл, создавать второй не нужно.',
    }
    return messages.get(error.code, 'Платёжный сервис временно недоступен. Попробуйте другой способ оплаты или повторите позже.')


@dataclass(frozen=True)
class Invoice:
    id: str
    order_id: str
    amount: str
    currency: str
    status: str
    url: str = ''


def payment_url(value):
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise PaymentError('invalid_payment_url')
    return value


class CryptoPay:
    name = 'cryptobot'
    label = 'Crypto Bot'

    def __init__(self, token, testnet=False):
        self.token = token
        self.base = 'https://testnet-pay.crypt.bot/api' if testnet else 'https://pay.crypt.bot/api'

    async def request(self, method, **params):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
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
        return Invoice(str(data['invoice_id']), data.get('payload', ''), str(data['amount']),
                       data.get('fiat', ''), data.get('status', ''),
                       data.get('bot_invoice_url', ''))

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


class XRocket:
    name = 'xrocket'
    label = 'xRocket'

    def __init__(self, token, webhook_secret, testnet=False):
        self.token, self.webhook_secret = token, webhook_secret
        self.base = ('https://pay.api.testnet.xrocket.exchange' if testnet
                     else 'https://pay.api.xrocket.exchange')
        self.cooldown_until = 0

    async def request(self, method, path, **params):
        if time.monotonic() < self.cooldown_until:
            raise PaymentError('rate_limit', http_status=429, definitive=True)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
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
        return Invoice(str(data['id']), data.get('clientInvoiceId', ''), str(data['priceAmount']),
                       data['priceCurrency'], data.get('status', ''),
                       data.get('links', {}).get('telegramBotLink', ''))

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
