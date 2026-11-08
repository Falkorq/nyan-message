"""Signed payment callbacks on the existing HTTPS server."""
import json
import logging
from html import escape
from aiohttp import web
from payment_providers import PaymentError, Platega
from public_pages import bot_link, support_url

log = logging.getLogger(__name__)


def register_billing(app, billing):
    async def payment_return(request):
        url = bot_link()
        button = '<a class="bot-link" href="' + escape(url, quote=True) + '">Открыть бота</a>' if url else '<p>Вернись в чат с Nyan message.</p>'
        support = support_url()
        if support:
            button += '<p><a href="' + escape(support, quote=True) + '">Написать в поддержку</a></p>'
        return web.Response(text='<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Проверка оплаты · Nyan message</title><link rel="stylesheet" href="/public.css?v=20261107-storage2">'
            '</head><body><main class="page"><h1>Оплата обрабатывается…</h1>'
            '<p>Как только платёж подтвердится, Pro включится автоматически. Вернись в бота — там появится результат.</p>'
            + button + '</main></body></html>', content_type='text/html', headers={'Cache-Control':'no-store'})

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
