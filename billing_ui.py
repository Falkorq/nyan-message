"""Compact subscription summary, payment choice and native invoice flow."""
from bot_design import premium_button,menu_keyboard
import logging
import asyncio
import os
import re
import time
from datetime import datetime, timedelta, timezone
from html import escape
from telebot import types
from memberships import TERMS_VERSION
from payment_providers import PaymentError, payment_error_text
from public_pages import public_url, support_contact, support_url
from billing_icons import payment_button, payment_text

log = logging.getLogger(__name__)


class BillingUI:
    def __init__(self, bot, billing, stars=None):
        self.bot, self.billing, self.stars = bot, billing, stars
        self.test_controls, self.renderer = None, None
        self.lifecycle = None
        self.invoice_tasks = {}
        self.referrals = None
        self.payment_bot_mode = False
        self.main_bot_username = ''

    def external_payment_bot_url(self, start_param='pay'):
        if self.payment_bot_mode:
            return ''
        name = os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@')
        if not re.fullmatch(r'[A-Za-z0-9_]{5,32}', name):
            return ''
        return f'https://t.me/{name}?start={start_param}' if start_param else f'https://t.me/{name}'

    def web_checkout_url(self):
        base = os.getenv('WEBAPP_URL', '').strip().rstrip('/')
        return (base + '/pay') if base.startswith('https://') else ''

    async def send(self, actor, text, keyboard, banner=None):
        keyboard=menu_keyboard(keyboard)
        text=payment_text(text)
        if self.renderer is not None:
            return await self.renderer.send(actor, text, banner=banner, parse_mode='HTML', reply_markup=keyboard)
        return await self.bot.send_message(actor, text, parse_mode='HTML', reply_markup=keyboard)

    async def activated(self, actor):
        from product_copy import PRO_ACTIVATED
        from subscription_lifecycle import statistics_keyboard
        return await self.send(actor, PRO_ACTIVATED, statistics_keyboard(False))

    async def payment_support(self, actor):
        kb=types.InlineKeyboardMarkup()
        if support_url():kb.row(premium_button('Написать в поддержку',url=support_url()))
        kb.row(self.button('Подписка','bill:menu'))
        owner=self.billing.routes.get(actor)
        rows=self.billing.db.execute('SELECT id,status FROM purchase_orders WHERE owner_id=? ORDER BY created_at DESC LIMIT 3',(owner,)).fetchall() if owner is not None else []
        text='Помощь с оплатой\n\nНапиши в поддержку — проверим платёж.'
        for row in rows:text+='\nЗаказ: '+row['id']
        return await self.send(actor,text,kb)

    @staticmethod
    def button(text, action):
        return payment_button(text, action)

    def back(self, action='bill:menu', label='К подписке'):
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button(label, action))
        return kb

    def status_line(self, actor):
        status = self.billing.memberships.status(self.billing.routes[actor])
        if status['complimentary']:
            label = 'Pro · по приглашению'
        elif status['plan'] == 'pro':
            until = datetime.fromtimestamp(status['pro_until'], timezone(timedelta(hours=3))).strftime('%d.%m.%Y')
            label = 'Pro до '+until
        else:
            label = 'Free'
        if status.get('test_mode'):
            label += ' · тест'
        return status, escape(label)

    def price(self):
        return self.billing.amount.removesuffix('.00')+' ₽'

    async def screen(self, actor):
        if actor not in self.billing.routes:
            kb = types.InlineKeyboardMarkup()
            if support_url():
                kb.row(premium_button('Написать в поддержку', url=support_url()))
            return await self.send(actor, '<b>Доступ ограничен</b>\n\nНапиши в поддержку — поможем разобраться.', kb)
        status, active = self.status_line(actor)
        owner = self.billing.routes[actor]
        text = '<b>Подписка</b>\nТвой тариф: <b>' + active + '</b>'
        kb = types.InlineKeyboardMarkup()
        if self.lifecycle is not None and actor == owner and not status['complimentary'] and self.lifecycle.bonus_available(owner):
            text += ('\n\n<b>Пробник Pro · 7 дней</b>\nОткрой архив сохранённых сообщений, '
                     'подробную статистику и карточки.\nСтатистика учитывает сохранённую и импортированную историю. '
                     'После пробника статистика сохранится, а подробные разделы будут доступны с Pro.')
            kb.row(self.button('Активировать пробник', 'bill:bonus'))
        sub = self.stars.active(owner) if self.stars is not None else None
        if sub:
            amount = self.billing.order(sub['invoice_payload'])['amount']
            text += '\n\nTelegram Stars · ' + amount + ' Stars каждые 30 дней. Автосписание включено.'
            if sub['payer_id'] == actor:
                kb.row(self.button('Отключить автосписание', 'bill:cancel:' + sub['invoice_payload']))
        elif status['plan'] == 'pro':
            text += '\n\nДоступ сохранится до указанной даты. Продлить можно ниже.'
            canceled = self.billing.db.execute("SELECT 1 FROM star_subscriptions WHERE owner_id=? AND state='canceled' AND paid_until>?",
                                               (owner,int(time.time()))).fetchone()
            if canceled:
                text += '\nАвтосписание Stars отключено.'
        else:
            text += '\n\nУведомления бесплатны. Pro откроет архив удалённых сообщений, подробную статистику и карточки.'
        if not status['complimentary']:
            kb.row(self.button('Продлить' if status['plan'] == 'pro' else 'Выбрать Pro', 'bill:pay'))
        secondary = [self.button('Что откроет Pro', 'bill:features')]
        if self.test_controls is not None and self.test_controls.authorized(actor):
            secondary.append(self.button('Тест', 'testsub:menu'))
        kb.row(*secondary)
        if self.referrals is not None and self.referrals.available(actor):
            kb.row(self.button('Приглашай','ref:menu'))
        kb.row(self.button('В меню', 'ny:menu'))
        return await self.send(actor, text, kb)

    async def features(self, actor):
        from product_copy import pro_features_text,trial_available
        text=pro_features_text(trial_available(self.billing.db,self.billing.routes[actor],actor))
        kb=self.back()
        kb.row(self.button('Помощь с оплатой','bill:support'))
        return await self.send(actor, text, kb, banner='pro')

    async def payment_choices(self, actor):
        kb = types.InlineKeyboardMarkup()
        if not public_url('terms'):
            return await self.send(actor, '<b>Оплата пока недоступна</b>\n\nПопробуй позже или напиши в поддержку.', self.back())
        pay_bot = self.external_payment_bot_url('pay')
        web_pay = self.web_checkout_url()
        if pay_bot:
            stars_price = os.getenv('PRO_PRICE_STARS', '199').strip() or '199'
            text = (
                '<b>Pro на 30 дней</b>\n\n'
                'Оплата и продление подписки вынесены в отдельного платёжного бота и на сайт. '
                'После подтверждения оплаты Pro включится в этом боте автоматически.\n\n'
                f'• Сайт / СБП и крипто: <b>{self.price()}</b> за 30 дней, без автосписаний.\n'
                f'• Telegram Stars в платёжном боте: <b>{escape(stars_price)} Stars</b> каждые 30 дней.\n'
            )
            kb.row(premium_button('Оплатить в платёжном боте', url=pay_bot))
            if web_pay:
                kb.row(premium_button('Оплатить на сайте · ' + self.price(), url=web_pay))
            links = []
            for page, label in [('terms', 'Условия покупки'), ('privacy', 'Приватность')]:
                url = public_url(page)
                if url:
                    links.append('<a href="' + escape(url, quote=True) + '">' + label + '</a>')
            if links:
                text += '\n' + ' · '.join(links)
            kb.row(self.button('К подписке', 'bill:menu'))
            return await self.send(actor, text, kb)
        text = '<b>Pro на 30 дней</b>\n\nВыбери способ оплаты.\n'
        platega = self.billing.providers.get('platega')
        if platega:
            text += 'СБП · <b>' + self.price() + '</b> / 30 дней, без автосписаний.\n'
            buyer_amount = getattr(platega, 'buyer_amount', None)
            total = buyer_amount({'amount': self.billing.amount}) if buyer_amount else self.billing.amount
            if total != self.billing.amount:
                text += 'С комиссией СБП к оплате: <b>' + escape(total) + ' ₽</b>.\n'
            kb.row(self.button('СБП · ' + escape(total.removesuffix('.00')) + ' ₽', 'bill:buy:platega'))
        if self.stars is not None:
            sub = self.stars.active(self.billing.routes[actor])
            if sub:
                text += 'Telegram Stars · автосписание уже включено. Управление — в подписке.\n'
            else:
                text += 'Telegram Stars · <b>' + str(self.stars.amount) + ' Stars</b> каждые 30 дней, с автосписанием.\n'
                kb.row(self.button('Включить автосписание · ' + str(self.stars.amount) + ' Stars', 'bill:stars:' + TERMS_VERSION))
        for provider in self.billing.providers.values():
            if provider.name == 'platega':
                continue
            text += escape(provider.label) + ' · <b>' + self.price() + '</b> по курсу на платёжной странице, без автосписаний.\n'
            buyer_amount = getattr(provider, 'buyer_amount', None)
            if buyer_amount:
                text += 'С учётом комиссии: <b>' + escape(buyer_amount({'amount': self.billing.amount})) + ' ₽</b>.\n'
            kb.row(self.button(provider.label, 'bill:buy:' + provider.name))
        if self.stars is None and not self.billing.providers:
            text += '\nСейчас нет доступных способов оплаты. Попробуй позже.\n'
        if web_pay and self.payment_bot_mode:
            kb.row(premium_button('Оплатить на сайте', url=web_pay))
        links = []
        for page, label in [('terms', 'Условия покупки'), ('privacy', 'Приватность')]:
            url = public_url(page)
            if url:
                links.append('<a href="' + escape(url, quote=True) + '">' + label + '</a>')
        text += '\n' + ' · '.join(links)
        kb.row(self.button('К подписке', 'bill:menu'))
        return await self.send(actor, text, kb)

    async def invoice_screen(self, actor, order, notice='', auto=True):
        """Render the same order after creation/check, including failed checks."""
        expires=order.get('expires_at') or (order['issued_at'] or order['created_at'])+3600
        expired=order['status'] in ('expired','cancelled','failed') or time.time()>=expires
        kb=types.InlineKeyboardMarkup()
        title='Счёт отменён' if order['status']=='cancelled' else 'Счёт истёк' if expired else 'Pro на 30 дней'
        provider = self.billing.providers.get(order['provider'])
        buyer_amount = getattr(provider, 'buyer_amount', None)
        total = buyer_amount(order) if buyer_amount else order['amount']
        amount_label = 'Эквивалент к оплате' if order['provider']=='platega_crypto' else 'К оплате'
        text='<b>'+title+'</b>\n\n'+amount_label+': <b>'+escape(total)+' '+escape(order['currency'])+'</b>\n'
        if total != order['amount']:
            fee_label = 'Platega' if order['provider']=='platega_crypto' else 'СБП'
            text += 'Включая комиссию '+fee_label+'. Стоимость Pro: '+escape(order['amount'])+' ₽.\n'
        if order['provider']=='platega_crypto':
            text += 'Оплата криптовалютой по курсу Platega. Монету, сеть и сумму проверь на платёжной странице.\n'
        until=datetime.fromtimestamp(expires,timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M МСК')
        text+='Срок счёта: до '+until+'.'
        if notice:text+='\n\n'+escape(notice)
        if not expired and order['pay_url']:
            button_text = 'Оплатить криптовалютой' if order['provider']=='platega_crypto' else 'Оплатить '+total+' '+('₽' if order['currency']=='RUB' else order['currency'])
            kb.row(payment_button(button_text,url=order['pay_url'],provider=order['provider']))
        watching = auto and not expired and order['provider'] == 'platega'
        if watching:
            text += '\n\nПроверяю оплату каждые 5 секунд — до 2 минут. После подтверждения Pro включится автоматически.'
        elif not expired:
            kb.row(self.button('Проверить ещё раз' if notice else 'Проверить оплату','bill:check:'+order['id']))
        else:
            text+='\n\nВыбери способ оплаты, чтобы создать новый счёт.'
            kb.row(self.button('Создать новый счёт','bill:pay'))
        kb.row(self.button('К способам оплаты','bill:pay'))
        kb.row(self.button('Помощь с оплатой','bill:support'))
        if notice and support_url():
            kb.row(premium_button('Написать в поддержку', url=support_url()))
        revision = self.renderer.send_revisions.get(actor, 0) + 1 if self.renderer is not None else None
        message = await self.send(actor,text,kb)
        if watching and type(getattr(message, 'message_id', None)) is int:
            if self.renderer is not None and self.renderer.send_revisions.get(actor) != revision:
                return message
            key = (actor, order['id'])
            previous = self.invoice_tasks.get(key)
            if previous is not None and not previous.done():
                previous.cancel()
                await asyncio.gather(previous, return_exceptions=True)
            self.invoice_tasks[key] = asyncio.create_task(self.poll_invoice(actor, order['owner_id'], order['id'], message, revision))
        return message

    async def poll_invoice(self, actor, owner, order_id, message, revision):
        def current():
            return (self.billing.routes.get(actor) == owner and
                (self.renderer is None or self.renderer.send_revisions.get(actor) == revision))
        try:
            for _ in range(24):
                await asyncio.sleep(5)
                if not current():
                    return
                try:
                    order = await self.billing.check(order_id, owner, poll=True)
                except PaymentError:
                    # Provider backoff is stored by Billing; the timer must not bypass it.
                    continue
                if not current():
                    return
                if order['credited_at'] is not None or order['status'] in ('expired','cancelled','failed'):
                    token = self.renderer.current_message.set(message) if self.renderer is not None else None
                    try:
                        if order['credited_at'] is not None:
                            await self.activated(actor)
                        else:
                            await self.invoice_screen(actor, order, auto=False)
                    finally:
                        if self.renderer is not None:
                            self.renderer.current_message.reset(token)
                    return
            if current():
                token = self.renderer.current_message.set(message) if self.renderer is not None else None
                try:
                    await self.invoice_screen(actor, self.billing.order(order_id, owner),
                        'Пока нет подтверждения. Можно проверить ещё раз или написать в поддержку.', auto=False)
                finally:
                    if self.renderer is not None:
                        self.renderer.current_message.reset(token)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning('Invoice status polling stopped order=%s', order_id, exc_info=True)
        finally:
            key = (actor, order_id)
            if self.invoice_tasks.get(key) is asyncio.current_task():
                self.invoice_tasks.pop(key, None)

    async def close(self):
        tasks = list(self.invoice_tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.invoice_tasks.clear()

    async def failure(self, actor, error, provider='payment'):
        log.warning('Payment request failed provider=%s code=%s http=%s', provider, error.code, error.http_status)
        text = '<b>Счёт не готов</b>\n\n'+escape(payment_error_text(error))
        if self.test_controls is not None and self.test_controls.authorized(actor):
            text += '\n\nКод: <code>'+escape(provider+'/'+error.code)+'</code>'
        kb = types.InlineKeyboardMarkup()
        if error.definitive and provider in self.billing.providers:
            kb.row(self.button('Попробовать ещё раз', 'bill:buy:'+provider))
        owner = self.billing.routes.get(actor)
        pending = self.billing.db.execute("SELECT id FROM purchase_orders WHERE owner_id=? AND provider=? "
            "AND status IN ('creating','active') AND credited_at IS NULL ORDER BY created_at DESC LIMIT 1",
            (owner, provider)).fetchone()
        if pending:
            text += '\n\nЕсли ты уже оплатил, проверь оплату кнопкой ниже.'
            kb.row(self.button('Проверить оплату', 'bill:check:'+pending['id']))
        kb.row(self.button('Другой способ оплаты', 'bill:pay'))
        kb.row(self.button('К подписке', 'bill:menu'))
        if support_url():
            kb.row(premium_button('Написать в поддержку', url=support_url()))
        return await self.send(actor, text, kb)

    def register(self):
        @self.bot.message_handler(commands=['subscription', 'paysupport'])
        async def command(msg):
            if msg.chat.type != 'private' or msg.chat.id != msg.from_user.id:
                return
            if msg.text.split()[0].split('@')[0] == '/paysupport':
                kb = types.InlineKeyboardMarkup()
                if support_url():
                    kb.row(premium_button('Написать в поддержку',url=support_url()))
                if self.referrals is not None and self.referrals.available(msg.from_user.id):
                    kb.row(self.button('Приглашай','ref:menu'))
                return await self.payment_support(msg.from_user.id)
            await self.screen(msg.from_user.id)

        decorate = self.renderer.edit_current if self.renderer is not None else lambda function: function

        @self.bot.callback_query_handler(func=lambda c: bool(c.data and c.data.startswith('bill:')))
        @decorate
        async def callback(call):
            if not call.message or call.message.chat.type != 'private' or call.message.chat.id != call.from_user.id:
                return
            await self.bot.answer_callback_query(call.id)
            actor, provider = call.from_user.id, 'payment'
            checking_order = None
            if actor not in self.billing.routes:
                return await self.screen(actor)
            owner = self.billing.routes[actor]
            try:
                if call.data == 'bill:support':
                    return await self.payment_support(actor)
                if call.data == 'bill:menu':
                    return await self.screen(actor)
                if call.data == 'bill:features':
                    return await self.features(actor)
                if call.data in ('bill:bonus','bill:bonus_check') and self.lifecycle is not None:
                    text='<b>Пробник Pro · 7 дней</b>\n\nПодпишись на @nyanPJ и нажми «Проверить подписку».\nОткрой архив сохранённых сообщений и подробную статистику. Пробник выдаётся один раз, без автосписаний.'
                    text=text.replace('@nyanPJ',escape(self.lifecycle.channel))
                    if call.data=='bill:bonus_check':
                        if hasattr(self.lifecycle, 'claim_result'):
                            granted, result = await self.lifecycle.claim_result(actor)
                        else:
                            result = await self.lifecycle.claim(actor)
                            granted = 'добавлены 7 дней' in result
                        if granted:
                            return await self.activated(actor)
                        text='<b>Пробник Pro</b>\n\n'+escape(result)
                    kb=types.InlineKeyboardMarkup()
                    if self.lifecycle.bonus_available(owner):
                        kb.row(payment_button('Подписаться на канал',url='https://t.me/'+self.lifecycle.channel.lstrip('@'),provider='bonus'))
                        kb.row(self.button('Проверить подписку','bill:bonus_check'))
                    else:
                        from subscription_lifecycle import statistics_keyboard
                        kb=statistics_keyboard()
                    kb.row(self.button('К подписке','bill:menu'))
                    return await self.send(actor,text,kb)
                if call.data.startswith('bill:cancel:'):
                    root = call.data.split(':', 2)[2]
                    sub = self.billing.db.execute('SELECT * FROM star_subscriptions WHERE invoice_payload=? AND owner_id=? AND payer_id=?', (root, owner, actor)).fetchone()
                    if sub is None:
                        raise PaymentError('purchase_unavailable')
                    kb = self.back()
                    kb.row(self.button('Да, отключить автосписание', 'bill:cancel_confirm:' + root))
                    return await self.send(actor, '<b>Отключить автосписание?</b>\n\nPro останется до конца оплаченного срока. Новых списаний не будет.', kb)
                if call.data.startswith('bill:cancel_confirm:'):
                    if self.stars is None:
                        raise PaymentError('purchase_unavailable')
                    await self.stars.cancel(actor, call.data.split(':', 2)[2])
                    return await self.screen(actor)
                if call.data == 'bill:pay':
                    return await self.payment_choices(actor)
                if call.data in ('bill:rubles','bill:sbp','bill:platega'):
                    if 'platega' in self.billing.providers:
                        return await self.payment_choices(actor)
                    return await self.send(actor,
                        '<b>Оплата временно недоступна</b>\n\n'
                        'Pro — '+self.price()+' за 30 дней.\n'
                        'Попробуй позже или выбери другой способ оплаты.',
                        self.back('bill:pay','К способам оплаты'))
                if call.data.startswith('bill:stars:'):
                    provider = 'stars'
                    if self.stars is None or not public_url('terms'):
                        raise PaymentError('purchase_unavailable')
                    await self.stars.create(actor, call.data.split(':', 2)[2])
                    return
                if call.data.startswith('bill:buy:'):
                    provider = call.data.split(':')[2]
                    if not public_url('terms'):
                        raise PaymentError('terms_unavailable')
                    await self.send(actor, '<b>Создаём счёт</b>\n\nГотовим платёжную ссылку. Это может занять несколько секунд.',
                                    self.back('bill:pay'))
                    order = await self.billing.create(owner, provider, TERMS_VERSION)
                    return await self.invoice_screen(actor,order)
                if call.data.startswith('bill:check:'):
                    order_id = call.data.split(':')[2]
                    checking_order = self.billing.order(order_id, owner)
                    provider = checking_order['provider']
                    order = await self.billing.check(order_id, owner, force=True)
                    if order['credited_at'] is not None:
                        return await self.activated(actor)
                    return await self.invoice_screen(actor,order,'Оплата пока не подтверждена. Проверь ещё раз через 10 секунд.')
            except PaymentError as exc:
                if checking_order is not None:
                    return await self.invoice_screen(actor,self.billing.order(checking_order['id'],owner),
                        'Проверка не подтверждена. '+payment_error_text(exc))
                return await self.failure(actor, exc, provider)
            except (ValueError, KeyError):
                return await self.failure(actor, PaymentError('invalid_invoice_response'), provider)
