"""Native Telegram Stars invoices using the shared Pro purchase ledger."""
import asyncio
import logging
import secrets
import time

from telebot import types
from memberships import PERIOD_SECONDS, TERMS_VERSION
from payment_providers import PaymentError
from subscription_lifecycle import statistics_keyboard

log = logging.getLogger(__name__)


class StarsPayments:
    def __init__(self, bot, billing, amount=149):
        if type(amount) is not int or not 1 <= amount <= 10000:
            raise ValueError('PRO_PRICE_STARS must be an integer between 1 and 10000')
        self.bot, self.billing, self.amount = bot, billing, amount
        self.db = billing.db

    async def create(self, actor, terms):
        owner = self.billing.routes.get(actor)
        if owner is None or terms != TERMS_VERSION:
            raise PaymentError('purchase_unavailable')
        now = int(time.time())
        count = self.db.execute('SELECT COUNT(*) FROM purchase_orders WHERE owner_id=? AND provider=? AND created_at>?',
                                (owner, 'stars', now-3600)).fetchone()[0]
        if count >= 5:
            raise PaymentError('too_many_orders')
        order_id = secrets.token_hex(16)
        # Persist before the network call. Even an ambiguous sendInvoice timeout
        # leaves a valid order for a later successful_payment update.
        self.db.execute('INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status) '
            "VALUES(?,?,?,'stars',?,'XTR',?,?,?,'active')",
            (order_id, owner, actor, str(self.amount), PERIOD_SECONDS, now, terms))
        self.db.commit()
        try:
            await self.bot.send_invoice(actor, title='Nyan Pro · 30 дней',
                description='Расширенная статистика, рейтинги, слова, карточки и импорт истории. '
                            'Разовая покупка на 30 дней без автоматических списаний.',
                invoice_payload=order_id, provider_token='', currency='XTR',
                prices=[types.LabeledPrice('Nyan Pro · 30 дней', self.amount)], start_parameter='nyan-pro')
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PaymentError('invoice_send_uncertain') from None
        self.db.execute('UPDATE purchase_orders SET issued_at=? WHERE id=?',(int(time.time()),order_id))
        self.db.commit()
        return self.billing.order(order_id)

    def validate_checkout(self, query):
        order = self.billing.order(query.invoice_payload)
        if (order['provider'] != 'stars' or order['currency'] != 'XTR' or query.currency != 'XTR'
                or type(query.total_amount) is not int or str(query.total_amount) != order['amount']
                or order['payer_id'] != query.from_user.id
                or self.billing.routes.get(query.from_user.id) != order['owner_id']
                or order['credited_at'] is not None or order['status'] != 'active'
                or int(time.time())-order['created_at'] >= 3600
                or (order['checkout_id'] is not None and order['checkout_id'] != query.id)):
            raise PaymentError('checkout_unavailable')
        # Reserve this invoice for one checkout. If two copies of the same invoice
        # are opened concurrently, they cannot both charge for a single order.
        self.db.execute('UPDATE purchase_orders SET checkout_id=? WHERE id=?', (query.id, order['id']))
        self.db.commit()

    async def pre_checkout(self, query):
        try:
            self.validate_checkout(query)
            ok, error = True, None
        except (PaymentError, ValueError, KeyError):
            ok, error = False, 'Счёт недоступен, уже оплачен или истёк. Создайте новый через /subscription.'
        # This path bypasses notification queues and per-recipient cooldowns.
        # Telegram requires a response within 10 seconds.
        try:
            await asyncio.wait_for(self.bot.answer_pre_checkout_query(query.id, ok=ok, error_message=error), timeout=5)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A replay can refer to an already answered/expired query. It must
            # not poison the durable control lane or grant an entitlement.
            log.warning('Stars checkout response unavailable')

    async def prioritize(self, updates):
        queries = [types.PreCheckoutQuery.de_json(raw['pre_checkout_query'])
                   for raw in updates if raw.get('pre_checkout_query')]
        if queries:
            await asyncio.gather(*(self.pre_checkout(query) for query in queries))

    async def successful(self, message):
        payment = message.successful_payment
        order = self.billing.order(payment.invoice_payload)
        if (message.chat.type != 'private' or message.chat.id != message.from_user.id
                or order['provider'] != 'stars' or order['payer_id'] != message.from_user.id
                or payment.currency != 'XTR' or type(payment.total_amount) is not int
                or str(payment.total_amount) != order['amount'] or not payment.telegram_payment_charge_id):
            raise PaymentError('payment_mismatch')
        # Credit the saved buyer even if access was revoked between checkout and
        # payment. Charging and then silently discarding the receipt is unsafe.
        self.billing.memberships.credit('stars', payment.telegram_payment_charge_id,
            order['id'], payment.total_amount, payment.currency)
        await self.bot.send_message(message.chat.id,
            'Оплата '+order['amount']+' ⭐ подтверждена. Pro продлён на 30 дней.\n'
            'Заказ: '+order['id']+'\nСрок подписки: /subscription',reply_markup=statistics_keyboard())

    def register(self):
        @self.bot.pre_checkout_query_handler(func=lambda query: True)
        async def checkout(query):
            await self.pre_checkout(query)

        @self.bot.message_handler(content_types=['successful_payment'])
        async def paid(message):
            await self.successful(message)
