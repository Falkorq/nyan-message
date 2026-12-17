"""Native Telegram Stars invoices using the shared Pro purchase ledger."""
from bot_design import premium_button
import asyncio
import logging
import hashlib
import os
import secrets
import time

from telebot import types
from memberships import PERIOD_SECONDS, TERMS_VERSION
from payment_providers import PaymentError, payment_url
from subscription_lifecycle import statistics_keyboard

log = logging.getLogger(__name__)


class StarsPayments:
    def __init__(self, bot, billing, amount=None, notices=None):
        if amount is None:
            amount = int(os.getenv('PRO_PRICE_STARS', '199'))
        if type(amount) is not int or not 1 <= amount <= 10000:
            raise ValueError('PRO_PRICE_STARS must be an integer between 1 and 10000')
        self.bot, self.billing, self.amount = bot, billing, amount
        self.notices = notices
        self.db = billing.db
        self._notified_orders = set()

    def active(self, owner):
        row = self.db.execute("SELECT * FROM star_subscriptions WHERE owner_id=? AND state='active' AND paid_until>? ORDER BY paid_until DESC LIMIT 1",
                              (owner, int(time.time()))).fetchone()
        return dict(row) if row else None

    async def show_invoice(self, actor, order):
        kb = types.InlineKeyboardMarkup()
        kb.row(premium_button('Включить автосписание · ' + order['amount'] + ' Stars', url=order['pay_url']))
        await self.bot.send_message(actor, 'Pro · ' + order['amount'] + ' Stars каждые 30 дней.\n'
            'Telegram продлевает подписку автоматически. Отключить автосписание можно в /subscription.', reply_markup=kb)

    async def create(self, actor, terms):
        owner = self.billing.routes.get(actor)
        if owner is None or terms != TERMS_VERSION or self.active(owner):
            raise PaymentError('purchase_unavailable')
        now = int(time.time())
        pending = self.db.execute("SELECT * FROM purchase_orders WHERE owner_id=? AND provider='stars' AND subscription_root=id "
            "AND credited_at IS NULL AND status='active' AND created_at>? ORDER BY created_at DESC LIMIT 1", (owner, now-3600)).fetchone()
        if pending:
            order = dict(pending)
            if order['payer_id'] != actor:
                raise PaymentError('purchase_unavailable')
            if not order['pay_url']:
                raise PaymentError('invoice_send_uncertain')
            await self.show_invoice(actor, order)
            return order
        count = self.db.execute("SELECT COUNT(*) FROM purchase_orders WHERE owner_id=? AND provider='stars' AND created_at>?",
                                (owner, now-3600)).fetchone()[0]
        if count >= 5:
            raise PaymentError('too_many_orders')
        order_id = secrets.token_hex(16)
        with self.db:
            self.db.execute('INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status,subscription_root) '
                "VALUES(?,?,?,'stars',?,'XTR',?,?,?,'active',?)",
                (order_id, owner, actor, str(self.amount), PERIOD_SECONDS, now, terms, order_id))
            self.db.execute('INSERT INTO star_subscriptions(invoice_payload,owner_id,payer_id) VALUES(?,?,?)', (order_id, owner, actor))
        try:
            url = await self.bot.create_invoice_link(title='Nyan Pro · 30 дней',
                description='Архив удалёнок, статистика и карточки. Telegram списывает оплату каждые 30 дней. Отмена в любой момент.',
                payload=order_id, provider_token='', currency='XTR',
                prices=[types.LabeledPrice('Nyan Pro · 30 дней', self.amount)], subscription_period=PERIOD_SECONDS)
            url = payment_url(url)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PaymentError('invoice_send_uncertain') from None
        self.db.execute('UPDATE purchase_orders SET issued_at=?,pay_url=? WHERE id=?', (int(time.time()), url, order_id))
        self.db.commit()
        order = self.billing.order(order_id)
        await self.show_invoice(actor, order)
        return order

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
        active = self.active(order['owner_id'])
        if order.get('subscription_root') and active and active['invoice_payload'] != order['id']:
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
            ok, error = False, 'Счёт недоступен, уже оплачен или истёк. Создай новый через /subscription.'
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

    def credit_recurring(self, root, payment):
        expiry = getattr(payment, 'subscription_expiration_date', None)
        if getattr(payment, 'is_recurring', False) is not True or type(expiry) is not int or expiry <= 0:
            raise PaymentError('payment_mismatch')
        charge = payment.telegram_payment_charge_id
        receipt = 'sub:' + hashlib.sha256((root['id'] + ':' + charge + ':' + str(expiry)).encode()).hexdigest()
        child_id = hashlib.sha256(receipt.encode()).hexdigest()[:32]
        with self.db:
            existing = self.db.execute("SELECT id,credited_at FROM purchase_orders WHERE provider='stars' AND invoice_id=?", (receipt,)).fetchone()
            if existing:
                return False
            if root['credited_at'] is None:
                order_id = root['id']
            else:
                order_id = child_id
                self.db.execute('INSERT OR IGNORE INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status,subscription_root,telegram_charge_id) '
                    "VALUES(?,?,?,'stars',?,'XTR',?,?,?,'active',?,?)",
                    (order_id, root['owner_id'], root['payer_id'], root['amount'], PERIOD_SECONDS, int(time.time()), root['terms_version'], root['id'], charge))
            sub = self.db.execute('SELECT * FROM star_subscriptions WHERE invoice_payload=?', (root['id'],)).fetchone()
            if sub is None:
                raise PaymentError('payment_mismatch')
            paid = self.db.execute('SELECT pro_until FROM memberships WHERE owner_id=?', (root['owner_id'],)).fetchone()
            bonus = self.db.execute('SELECT pro_until FROM membership_bonuses WHERE owner_id=?', (root['owner_id'],)).fetchone()
            referral = self.db.execute('SELECT pro_until FROM membership_referral_bonuses WHERE owner_id=?', (root['owner_id'],)).fetchone()
            manual = self.billing.memberships.manual(root['owner_id'])
            # A manual floor is time the operator promised on top of the
            # Telegram schedule. An exact manual date is superseded by the
            # recurring charge and is handled inside Memberships.credit.
            manual_until = manual['pro_until'] if manual and manual['mode'] == 'floor' else 0
            remaining_until = max(paid[0] if paid else 0, bonus[0] if bonus else 0, referral[0] if referral else 0,
                                  manual_until)
            # Keep pre-existing paid/trial days. Later manual purchases become
            # an offset to Telegram's schedule, rather than moving its billing date.
            offset = sub['entitlement_offset']
            if expiry > sub['paid_until']:
                baseline = sub['paid_until'] or (expiry - PERIOD_SECONDS)
                offset = max(offset, remaining_until - baseline, 0)
            paid_until = max(expiry, sub['paid_until'])
            changed = self.billing.memberships.credit('stars', receipt, order_id, payment.total_amount,
                payment.currency, entitlement_until=paid_until + offset, commit=False)
            self.db.execute('UPDATE purchase_orders SET telegram_charge_id=? WHERE id=?', (charge, order_id))
            self.db.execute("UPDATE star_subscriptions SET charge_id=COALESCE(charge_id,?),paid_until=?,entitlement_offset=?,"
                "state=CASE WHEN state='canceled' THEN state ELSE 'active' END,updated_at=? WHERE invoice_payload=?",
                (charge, paid_until, offset, int(time.time()), root['id']))
        return changed

    async def successful(self, message):
        payment = message.successful_payment
        order = self.billing.order(payment.invoice_payload)
        if (message.chat.type != 'private' or message.chat.id != message.from_user.id
                or order['provider'] != 'stars' or order['payer_id'] != message.from_user.id
                or payment.currency != 'XTR' or type(payment.total_amount) is not int
                or str(payment.total_amount) != order['amount'] or not isinstance(payment.telegram_payment_charge_id, str)
                or not payment.telegram_payment_charge_id):
            raise PaymentError('payment_mismatch')
        if order.get('subscription_root'):
            if order['subscription_root'] != order['id']:
                raise PaymentError('payment_mismatch')
            changed = self.credit_recurring(order, payment)
        else:
            # Old one-off invoices remain payable and idempotent after migration.
            changed = self.billing.memberships.credit('stars', payment.telegram_payment_charge_id,
                order['id'], payment.total_amount, payment.currency)
        notice_key = (order['id'], payment.telegram_payment_charge_id)
        if not changed and notice_key in self._notified_orders:
            return False
        if self.notices is not None:
            # Asynchronous notice delivery via subscription_notices keeps inbox.done()
            # decoupled from transient Telegram send failures.
            if changed:
                self._notified_orders.add(notice_key)
                if len(self._notified_orders) > 2048:
                    self._notified_orders.clear()
            return changed
        from product_copy import PRO_ACTIVATED
        await self.bot.send_message(message.chat.id, PRO_ACTIVATED, reply_markup=statistics_keyboard(False))
        self._notified_orders.add(notice_key)
        if len(self._notified_orders) > 2048:
            self._notified_orders.clear()
        return changed

    def refunded(self, message):
        refund = getattr(message, 'refunded_payment', None)
        if refund is None:
            return False
        charge_id = getattr(refund, 'telegram_payment_charge_id', None)
        payload = getattr(refund, 'invoice_payload', None)
        currency = getattr(refund, 'currency', None)
        if currency and currency != 'XTR':
            raise PaymentError('payment_mismatch')
        if not charge_id and not payload:
            raise PaymentError('payment_mismatch')
        return self.billing.memberships.refund(
            'stars',
            telegram_charge_id=charge_id,
            order_id=payload,
        )

    def subscription_changed(self, update, update_id):
        sub = self.db.execute('SELECT * FROM star_subscriptions WHERE invoice_payload=?', (update.invoice_payload,)).fetchone()
        if sub is None:
            log.warning('Stars subscription update for an unknown invoice')
            return
        if update.user.id != sub['payer_id'] or update.state not in ('active', 'canceled', 'failed'):
            raise PaymentError('payment_mismatch')
        self.db.execute('UPDATE star_subscriptions SET state=?,last_update_id=?,updated_at=? '
            'WHERE invoice_payload=? AND last_update_id<?',
            (update.state, update_id, int(time.time()), update.invoice_payload, update_id))
        self.db.commit()

    async def cancel(self, actor, invoice_payload):
        owner = self.billing.routes.get(actor)
        sub = self.db.execute('SELECT * FROM star_subscriptions WHERE invoice_payload=? AND owner_id=? AND payer_id=?',
                              (invoice_payload, owner, actor)).fetchone()
        if sub is None or not sub['charge_id']:
            raise PaymentError('purchase_unavailable')
        if sub['state'] != 'canceled':
            result = await self.bot.edit_user_star_subscription(actor, sub['charge_id'], is_canceled=True)
            if result is not True:
                raise PaymentError('provider_unavailable')
            # Revocation during the request must not discard a successful cancel.
            self.db.execute("UPDATE star_subscriptions SET state='canceled',updated_at=? WHERE invoice_payload=?",
                            (int(time.time()), invoice_payload))
            self.db.commit()

    def register(self):
        @self.bot.pre_checkout_query_handler(func=lambda query: True)
        async def checkout(query):
            await self.pre_checkout(query)

        @self.bot.message_handler(content_types=['successful_payment'])
        async def paid(message):
            await self.successful(message)
