"""Explicit Free/Pro overrides for one configured test account, without payments."""
import time
from datetime import datetime, timedelta, timezone
from telebot import types
from billing_icons import payment_button, payment_text

DEFAULT_TEST_ACCOUNT = 0


class TestSubscriptionUI:
    def __init__(self, bot, billing, operators, test_account=DEFAULT_TEST_ACCOUNT):
        if type(test_account) is not int or not 0 <= test_account < 2**63:
            raise ValueError('Invalid SUBSCRIPTION_TEST_USER_ID')
        self.bot, self.billing, self.operators = bot, billing, set(operators)
        self.test_account = test_account  # 0 disables all test controls.
        self.renderer = None

    def authorized(self, actor):
        return bool(self.test_account and (actor == self.test_account or actor in self.operators))

    def change(self, actor, mode, seconds=0, now=None):
        if not self.authorized(actor):
            raise PermissionError('Нет доступа к тестовым подпискам.')
        target = self.test_account
        # Never affect another account sharing the operator's routing destination.
        if self.billing.routes.get(target) != target:
            raise ValueError('Тестовый аккаунт должен сначала отправить /start и иметь собственный доступ.')
        if mode not in ('pro', 'free', 'normal', 'expire'):
            raise ValueError('Неизвестное действие.')
        if mode == 'pro' and (type(seconds) is not int or not 60 <= seconds <= 365*86400):
            raise ValueError('Тестовый срок: от 1 минуты до 365 дней.')
        now = int(time.time()) if now is None else int(now)
        until = now+seconds if mode == 'pro' else now-1 if mode == 'expire' else 0
        with self.billing.db:
            if mode == 'normal':
                self.billing.db.execute('DELETE FROM membership_test_overrides WHERE owner_id=?', (target,))
            else:
                self.billing.db.execute('INSERT INTO membership_test_overrides VALUES(?,?,?,?,?) '
                    'ON CONFLICT(owner_id) DO UPDATE SET mode=excluded.mode,pro_until=excluded.pro_until,'
                    'updated_by=excluded.updated_by,updated_at=excluded.updated_at',
                    (target, 'pro' if mode == 'expire' else mode, until, actor, now))
            self.billing.db.execute('INSERT INTO membership_test_events(actor_id,owner_id,mode,pro_until,created_at) '
                                   'VALUES(?,?,?,?,?)', (actor, target, mode, until, now))

    async def screen(self, actor):
        if not self.authorized(actor):
            return
        status = self.billing.memberships.status(self.test_account)
        label = 'Pro' if status['plan'] == 'pro' else 'Free'
        if status.get('test_mode'):
            label += ' · тестовый режим'
        else:
            label += ' · обычный тариф'
        if status['pro_until']:
            label += '\nСрок: '+datetime.fromtimestamp(status['pro_until'], timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M:%S МСК')
        text = (f'<b>Тест подписки</b>\n\n{self.test_account}\n<b>{label}</b>\n\n'
                'Бесплатное переключение тарифа. История и покупки сохраняются. '
                'После переключения обнови Приложение.')
        kb = types.InlineKeyboardMarkup()
        for row in [[('Pro · 30 дней', 'pro30'), ('Pro · 5 минут', 'pro5m')],
                    [('Free', 'free'), ('Завершить срок', 'expire')], [('Обычный тариф', 'normal')]]:
            kb.row(*(payment_button(label, 'testsub:'+action) for label, action in row))
        kb.row(payment_button('Назад', 'bill:menu'))
        text=payment_text(text)
        if self.renderer is not None:
            return await self.renderer.send(actor, text, banner='menu', parse_mode='HTML', reply_markup=kb)
        await self.bot.send_message(actor, text, parse_mode='HTML', reply_markup=kb)

    def register(self):
        @self.bot.message_handler(commands=['testsub'])
        async def command(msg):
            actor = msg.from_user.id
            if msg.chat.type != 'private' or msg.chat.id != actor or not self.authorized(actor):
                return
            parts = (msg.text or '').split()
            try:
                if len(parts) > 1:
                    action = parts[1].lower()
                    if action == 'pro' and len(parts) in (2, 3):
                        self.change(actor, 'pro', int(parts[2] if len(parts) == 3 else 30)*86400)
                    elif action == 'minutes' and len(parts) == 3:
                        self.change(actor, 'pro', int(parts[2])*60)
                    elif action in ('free', 'expire', 'normal') and len(parts) == 2:
                        self.change(actor, action)
                    else:
                        raise ValueError('Команды: /testsub pro 30, /testsub minutes 5, /testsub free, /testsub expire, /testsub normal')
                await self.screen(actor)
            except ValueError as exc:
                await self.bot.send_message(actor, str(exc))

        decorate = self.renderer.edit_current if self.renderer is not None else lambda function: function

        @self.bot.callback_query_handler(func=lambda c: bool(c.data and c.data.startswith('testsub:')))
        @decorate
        async def callback(call):
            actor = call.from_user.id
            if not call.message or call.message.chat.type != 'private' or call.message.chat.id != actor:
                return
            if not self.authorized(actor):
                return await self.bot.answer_callback_query(call.id, 'Нет доступа.', show_alert=True)
            await self.bot.answer_callback_query(call.id)
            try:
                action = call.data.split(':', 1)[1]
                if action in ('pro30', 'pro5m'):
                    self.change(actor, 'pro', 30*86400 if action == 'pro30' else 300)
                elif action in ('free', 'expire', 'normal'):
                    self.change(actor, action)
                elif action != 'menu':
                    raise ValueError('Неизвестное действие.')
                await self.screen(actor)
            except ValueError as exc:
                await self.bot.send_message(actor, str(exc))
