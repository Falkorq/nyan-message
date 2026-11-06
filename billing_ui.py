"""Compact subscription summary, payment choice and native invoice flow."""
import logging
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

    async def send(self, actor, text, keyboard):
        text=payment_text(text)
        if self.renderer is not None:
            return await self.renderer.send(actor, text, banner='menu', parse_mode='HTML', reply_markup=keyboard)
        return await self.bot.send_message(actor, text, parse_mode='HTML', reply_markup=keyboard)

    @staticmethod
    def button(text, action):
        return payment_button(text, action)

    def back(self, action='bill:menu', label='Назад'):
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
                kb.row(types.InlineKeyboardButton('Написать в поддержку', url=support_url()))
            return await self.send(actor, '<b>Доступ ограничен</b>\n\nНапиши в поддержку — поможем разобраться.', kb)
        status, active = self.status_line(actor)
        text = ('<b>Подписка</b>\n\nВаш тариф: <b>'+active+'</b>\n\n'
                '<b>Pro · '+self.price()+' / 30 дней</b>\n'
                'Подробная статистика, архив переписки, рейтинги, слова и импорт.\n\n'
                'Продление вручную, без автосписаний.')
        kb = types.InlineKeyboardMarkup()
        if status['plan']=='pro':
            from subscription_lifecycle import statistics_keyboard
            kb.row(statistics_keyboard().keyboard[0][0])
        if not status['complimentary']:
            kb.row(self.button(('Продлить Pro' if status['plan'] == 'pro' else 'Купить Pro')+' · '+self.price(), 'bill:pay'))
        secondary = [self.button('Что входит в Pro', 'bill:features')]
        if self.test_controls is not None and self.test_controls.authorized(actor):
            secondary.append(self.button('Тест', 'testsub:menu'))
        kb.row(*secondary)
        if self.lifecycle is not None and actor==self.billing.routes[actor] and not status['complimentary'] and self.lifecycle.bonus_available(self.billing.routes[actor]):
            kb.row(self.button('7 дней Pro за подписку на канал','bill:bonus'))
        kb.row(self.button('В меню', 'ny:menu'))
        return await self.send(actor, text, kb)

    async def features(self, actor):
        text = ('<b>Больше о ваших переписках</b>\n\n'
                '<b>Free</b>\nУведомления о правках и удалениях. Три общих счётчика за 7 дней.\n\n'
                '<b>Pro</b>\nСтатистика по чатам и периодам, архив сообщений с поиском и выгрузкой, рейтинги, слова, карточки и импорт.\n\n'
                'После окончания Pro бесплатные функции остаются.\n'
                'Вопросы по оплате: /paysupport')
        return await self.send(actor, text, self.back())

    async def payment_choices(self, actor):
        kb = types.InlineKeyboardMarkup()
        if not public_url('terms'):
            return await self.send(actor, '<b>Оплата пока недоступна</b>\n\nОператор ещё не опубликовал условия покупки.', self.back())
        text = '<b>Pro на 30 дней</b>\n\nВыберите способ оплаты.\n'
        platega = self.billing.providers.get('platega')
        text += 'СБП НСПК — <b>'+self.price()+'</b>'+('' if platega else ' · скоро')+'.\n'
        if platega:
            buyer_amount = getattr(platega, 'buyer_amount', None)
            if buyer_amount and buyer_amount({'amount': self.billing.amount}) != self.billing.amount:
                text += 'С комиссией СБП к оплате: <b>'+escape(buyer_amount({'amount': self.billing.amount}))+' ₽</b>.\n'
            kb.row(self.button('Оплатить • '+platega.label, 'bill:buy:platega'))
        if self.stars is not None:
            text += 'Telegram Stars — <b>'+str(self.stars.amount)+' ⭐</b>\n'
            kb.row(self.button('Оплатить • Telegram Stars', 'bill:stars:'+TERMS_VERSION))
        crypto = [p for p in self.billing.providers.values() if p.name != 'platega']
        if crypto:
            text += 'Криптовалюта — <b>'+self.billing.amount.removesuffix('.00')+' ₽</b> по курсу провайдера.\n'
            for provider in crypto:
                buyer_amount = getattr(provider, 'buyer_amount', None)
                if buyer_amount:
                    text += escape(provider.label)+': <b>'+escape(buyer_amount({'amount': self.billing.amount}))+' ₽</b> с учётом комиссии, по курсу Platega.\n'
                kb.row(self.button('Оплатить • '+provider.label, 'bill:buy:'+provider.name))
        if self.stars is None and not self.billing.providers:
            text += '\n<b>Сейчас нет доступных способов оплаты.</b> Попробуйте позже.\n'
        text += '\nБез автосписаний. При продлении оставшиеся дни сохраняются.\n\n'
        links = []
        for page, label in [('terms', 'Условия покупки'), ('privacy', 'Приватность')]:
            url = public_url(page)
            if url:
                links.append('<a href="'+escape(url, quote=True)+'">'+label+'</a>')
        text += ' · '.join(links)
        if self.stars is not None or self.billing.providers:
            text += '\nНажимая кнопку оплаты, вы принимаете условия.'
        kb.row(self.button('Назад', 'bill:menu'))
        return await self.send(actor, text, kb)

    async def invoice_screen(self, actor, order, notice=''):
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
            text += 'Оплата криптовалютой по курсу Platega. Монету, сеть и сумму проверьте на платёжной странице.\n'
        until=datetime.fromtimestamp(expires,timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M МСК')
        text+='Срок счёта: до '+until+'.\n\nЗаказ: <code>'+escape(order['id'])+'</code>'
        if notice:text+='\n\n'+escape(notice)
        if not expired and order['pay_url']:
            button_text = 'Оплатить криптовалютой' if order['provider']=='platega_crypto' else 'Оплатить '+total+' '+('₽' if order['currency']=='RUB' else order['currency'])
            kb.row(payment_button(button_text,url=order['pay_url'],provider=order['provider']))
        if not expired:
            kb.row(self.button('Проверить ещё раз' if notice else 'Проверить оплату','bill:check:'+order['id']))
        else:
            text+='\n\nВыберите способ оплаты, чтобы создать новый счёт.'
            kb.row(self.button('Создать новый счёт','bill:pay'))
        kb.row(self.button('Назад','bill:pay'))
        return await self.send(actor,text,kb)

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
            text += '\n\nЗаказ: <code>'+escape(pending['id'])+'</code>\nЕсли вы уже оплатили, проверьте этот заказ.'
            kb.row(self.button('Проверить оплату', 'bill:check:'+pending['id']))
        kb.row(self.button('Другой способ оплаты', 'bill:pay'))
        kb.row(self.button('К подписке', 'bill:menu'))
        if support_url():
            kb.row(types.InlineKeyboardButton('Написать в поддержку', url=support_url()))
        return await self.send(actor, text, kb)

    def register(self):
        @self.bot.message_handler(commands=['subscription', 'paysupport'])
        async def command(msg):
            if msg.chat.type != 'private' or msg.chat.id != msg.from_user.id:
                return
            if msg.text.split()[0].split('@')[0] == '/paysupport':
                return await self.bot.send_message(msg.chat.id, 'Поддержка платежей: '+support_contact()+
                    '\nПришлите номер заказа из счёта. Токены и ключи присылать не нужно.')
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
                if call.data == 'bill:menu':
                    return await self.screen(actor)
                if call.data == 'bill:features':
                    return await self.features(actor)
                if call.data in ('bill:bonus','bill:bonus_check') and self.lifecycle is not None:
                    text='<b>7 дней Pro в подарок</b>\n\nПодпишитесь на канал проекта и нажмите «Проверить подписку».\n\nБонус выдаётся один раз. Оплаченные дни сохраняются. Автосписаний нет.'
                    if call.data=='bill:bonus_check':
                        text='<b>Бонус Pro</b>\n\n'+escape(await self.lifecycle.claim(actor))
                    kb=types.InlineKeyboardMarkup()
                    if self.lifecycle.bonus_available(owner):
                        kb.row(payment_button('Подписаться на канал',url='https://t.me/'+self.lifecycle.channel.lstrip('@'),provider='bonus'))
                        kb.row(self.button('Проверить подписку','bill:bonus_check'))
                    else:
                        from subscription_lifecycle import statistics_keyboard
                        kb=statistics_keyboard()
                    kb.row(self.button('Назад','bill:menu'))
                    return await self.send(actor,text,kb)
                if call.data == 'bill:pay':
                    return await self.payment_choices(actor)
                if call.data in ('bill:rubles','bill:sbp','bill:platega'):
                    if 'platega' in self.billing.providers:
                        return await self.payment_choices(actor)
                    return await self.send(actor,
                        '<b>Оплата временно недоступна</b>\n\n'
                        'Pro — '+self.price()+' за 30 дней.\n'
                        'Попробуйте позже или выберите другой способ оплаты.',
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
                    await self.send(actor, '<b>Создаём счёт</b>\n\nФиксируем сумму у провайдера. Это может занять несколько секунд.',
                                    self.back('bill:pay'))
                    order = await self.billing.create(owner, provider, TERMS_VERSION)
                    return await self.invoice_screen(actor,order)
                if call.data.startswith('bill:check:'):
                    order_id = call.data.split(':')[2]
                    checking_order = self.billing.order(order_id, owner)
                    provider = checking_order['provider']
                    order = await self.billing.check(order_id, owner, force=True)
                    if order['credited_at'] is not None:
                        return await self.screen(actor)
                    return await self.invoice_screen(actor,order,'Провайдер пока не подтвердил платёж. Проверьте ещё раз через 10 секунд.')
            except PaymentError as exc:
                if checking_order is not None:
                    return await self.invoice_screen(actor,self.billing.order(checking_order['id'],owner),
                        'Проверка не подтверждена. '+payment_error_text(exc))
                return await self.failure(actor, exc, provider)
            except (ValueError, KeyError):
                return await self.failure(actor, PaymentError('invalid_invoice_response'), provider)
