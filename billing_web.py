"""Signed payment callbacks and authenticated website checkout API on the HTTPS server."""
import json
import logging
import os
import re
from html import escape
from aiohttp import web
from business_tools.web_keys import ACTOR_KEY, OWNER_KEY
from memberships import TERMS_VERSION
from payment_providers import PaymentError, Platega, payment_error_text
from public_pages import bot_link, public_url, support_url

log = logging.getLogger(__name__)


def _payment_bot_link(start_param='pay'):
    name = os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@')
    if re.fullmatch(r'[A-Za-z0-9_]{5,32}', name):
        return f'https://t.me/{name}?start={start_param}'
    fallback = bot_link()
    return f'{fallback}?start=subscription' if fallback else ''


def _serialize_order(billing, order):
    provider = billing.providers.get(order['provider'])
    buyer_amount = getattr(provider, 'buyer_amount', None)
    total = buyer_amount(order) if buyer_amount else order['amount']
    return {
        'id': order['id'],
        'provider': order['provider'],
        'provider_label': getattr(provider, 'label', order['provider']),
        'amount': order['amount'],
        'buyer_amount': total,
        'currency': order['currency'],
        'status': order['status'],
        'pay_url': order.get('pay_url') or '',
        'created_at': order['created_at'],
        'expires_at': order.get('expires_at') or (order.get('issued_at') or order['created_at']) + 3600,
        'credited_at': order.get('credited_at'),
    }


def register_billing(app, billing):
    async def payment_return(request):
        url = bot_link()
        actions = '<p><a class="bot-link" href="/chats">Открыть статистику на сайте</a></p>'
        if url:
            actions += '<p><a class="bot-link" href="' + escape(url, quote=True) + '">Открыть бота в Telegram</a></p>'
        else:
            actions += '<p>Вернись в чат с Nyan message.</p>'
        actions += '<p><a href="/pay">Проверить статус заказа на сайте</a></p>'
        support = support_url()
        if support:
            actions += '<p><a href="' + escape(support, quote=True) + '">Написать в поддержку</a></p>'
        return web.Response(text='<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Проверка оплаты · Nyan message</title><link rel="stylesheet" href="/public.css?v=20261217-v3">'
            '</head><body><main class="page"><h1>Оплата обрабатывается…</h1>'
            '<p>Как только платёж подтвердится, Pro включится автоматически в боте и на сайте.</p>'
            + actions + '</main></body></html>', content_type='text/html', headers={'Cache-Control':'no-store'})

    async def billing_status(request):
        owner = request[OWNER_KEY]
        membership = billing.memberships.status(owner)
        trial_available = False
        channel = os.getenv('PRO_BONUS_CHANNEL', '@nyanPJ').strip()
        if channel and not membership.get('complimentary'):
            row = billing.db.execute('SELECT 1 FROM membership_bonuses WHERE owner_id=?', (owner,)).fetchone()
            trial_available = row is None
        providers = []
        for name, prov in billing.providers.items():
            buyer_amount = getattr(prov, 'buyer_amount', None)
            total = buyer_amount({'amount': billing.amount}) if buyer_amount else billing.amount
            providers.append({
                'id': name,
                'label': getattr(prov, 'label', name),
                'amount': billing.amount,
                'buyer_amount': total,
                'currency': 'RUB',
                'fee_percent': str(getattr(prov, 'buyer_fee_percent', '0')),
            })
        rows = billing.db.execute(
            'SELECT * FROM purchase_orders WHERE owner_id=? ORDER BY created_at DESC LIMIT 5',
            (owner,),
        ).fetchall()
        stars_enabled = os.getenv('STARS_PAYMENTS_ENABLED', '1') == '1'
        stars_price = int(os.getenv('PRO_PRICE_STARS', '199') or '199')
        return web.json_response({
            'membership': membership,
            'price_rub': billing.amount,
            'price_stars': stars_price,
            'stars_enabled': stars_enabled,
            'period_days': 30,
            'terms_version': TERMS_VERSION,
            'trial_available': trial_available,
            'providers': providers,
            'payment_bot_url': _payment_bot_link('pay'),
            'payment_bot_username': os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@'),
            'bot_url': bot_link(),
            'terms_url': public_url('terms') or '/terms',
            'privacy_url': public_url('privacy') or '/privacy',
            'support_url': support_url(),
            'recent_orders': [_serialize_order(billing, dict(r)) for r in rows],
        })

    async def billing_create_order(request):
        try:
            body = await request.json()
        except Exception:
            return web.json_response({'error': 'Некорректный формат запроса.', 'code': 'invalid_request'}, status=400)
        provider_name = str(body.get('provider') or '').strip()
        terms = str(body.get('terms_version') or '').strip()
        if provider_name not in billing.providers:
            return web.json_response({'error': 'Выбранный способ оплаты сейчас недоступен.', 'code': 'provider_unavailable'}, status=400)
        if terms != TERMS_VERSION:
            return web.json_response({'error': 'Подтверди актуальную версию условий покупки.', 'code': 'terms_required'}, status=400)
        try:
            order = await billing.create(request[OWNER_KEY], provider_name, terms)
        except PaymentError as exc:
            status = 429 if exc.code in ('too_many_orders', 'rate_limit') else 400 if exc.definitive else 503
            return web.json_response({'error': payment_error_text(exc), 'code': exc.code}, status=status)
        return web.json_response({
            'order': _serialize_order(billing, order),
            'membership': billing.memberships.status(request[OWNER_KEY]),
        })

    async def billing_check_order(request):
        order_id = request.match_info['order_id']
        if not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', order_id):
            return web.json_response({'error': 'Некорректный номер заказа.', 'code': 'invalid_order'}, status=400)
        try:
            order = await billing.check(order_id, request[OWNER_KEY], poll=True)
        except PaymentError as exc:
            status = 404 if exc.code == 'order_unavailable' else 400
            return web.json_response({'error': payment_error_text(exc), 'code': exc.code}, status=status)
        return web.json_response({
            'order': _serialize_order(billing, order),
            'membership': billing.memberships.status(request[OWNER_KEY]),
        })

    async def webhook(request):
        provider = billing.providers.get(request.match_info['provider'])
        if provider is None and request.match_info['provider'] == 'platega':
            provider = billing.providers.get('platega_crypto')
        if provider is None:
            raise web.HTTPNotFound()
        if request.content_length is not None and request.content_length > 65536:
            raise web.HTTPRequestEntityTooLarge(max_size=65536, actual_size=request.content_length)
        raw = bytearray()
        async for chunk in request.content.iter_chunked(8192):
            raw.extend(chunk)
            if len(raw) > 65536:
                raise web.HTTPRequestEntityTooLarge(max_size=65536, actual_size=len(raw))
        if not provider.verify(bytes(raw), request.headers):
            raise web.HTTPUnauthorized(text='Invalid signature')
        try:
            data = json.loads(raw)
            if isinstance(provider, Platega) and isinstance(data, dict) and data.get('status') in ('CONFIRMED', 'CANCELED'):
                order = billing.order(data.get('payload'))
                target = billing.providers.get(order['provider'])
                if not isinstance(target, Platega) or not target.verify(bytes(raw), request.headers):
                    raise PaymentError('invoice_mismatch')
                if data.get('paymentMethod') != target.payment_method:
                    raise PaymentError('invoice_mismatch')
                provider = target
            invoice = provider.event(data)
            if invoice:
                billing.accept(provider.name, invoice)
        except (ValueError, KeyError, TypeError, AttributeError, PaymentError) as exc:
            log.warning('Payment webhook rejected provider=%s code=%s', provider.name,
                        exc.code if isinstance(exc, PaymentError) else 'invalid_event_format')
            raise web.HTTPBadRequest(text='Invalid payment event') from None
        return web.json_response({'ok': True})

    app.router.add_post('/payments/webhooks/{provider}', webhook)
    app.router.add_get('/payments/return', payment_return)
    app.router.add_get('/api/billing/status', billing_status)
    app.router.add_post('/api/billing/orders', billing_create_order)
    app.router.add_post('/api/billing/orders/{order_id}/check', billing_check_order)
