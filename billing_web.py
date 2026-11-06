"""Signed payment callbacks on the existing HTTPS server."""
import json
import logging
from aiohttp import web
from payment_providers import PaymentError, Platega

log = logging.getLogger(__name__)


def register_billing(app, billing):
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
