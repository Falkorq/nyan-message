"""Owner-only Telegram admin console for Pro terms, support views and broadcasts.

All callbacks are private-chat only, require the sender to be a configured
operator, and every mutating callback consumes a one-shot nonce.  The module
does not import ``app.py``; the application injects the shared database,
``Memberships``, ``Billing``, ``Growth`` and ``DurableInbox`` instances.
"""
import asyncio
import logging
import time
from datetime import datetime
from html import escape

from telebot import types
from telebot.asyncio_handler_backends import ContinueHandling

from bot_design import ICONS, premium_button
from ui_text import ScreenHTML

from admin_broadcast import BroadcastService
from admin_store import AdminStore
from admin_texts import (
    ACTION_LABELS, MOSCOW, audience_label, fmt, short_id, source_lines,
    status_label,
)

log = logging.getLogger(__name__)


class AdminConsole:
    PREFIX = 'adm:'

    def __init__(self, bot, db, routes, memberships, billing, growth, access=None,
                 inbox=None, renderer=None, broadcast=None):
        self.bot, self.db, self.routes = bot, db, routes
        self.memberships, self.billing, self.growth = memberships, billing, growth
        self.access, self.inbox, self.renderer = access, inbox, renderer
        self.store = AdminStore(db)
        self.broadcast = broadcast or BroadcastService(
            db, routes, growth, memberships, self.store, bot
        )
        self.closed = False

    # -- small helpers ----------------------------------------------------
    def authorized(self, actor):
        return bool(actor and self.growth.authorized(actor))

    def cancel_session(self, actor):
        self.store.clear_session(actor)

    def button(self, label, action, icon='info'):
        return premium_button(label, callback_data=action,
                              icon_custom_emoji_id=ICONS[icon])

    def back_kb(self):
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('В админку', 'adm:home', 'home'))
        return kb

    async def close(self):
        self.closed = True

    async def run(self):
        try:
            self.broadcast.recover()
        except Exception:
            log.exception('Broadcast recovery deferred')
        next_cleanup = 0
        while not self.closed:
            try:
                delivered = await self.broadcast.deliver_one()
                if time.monotonic() >= next_cleanup:
                    self.store.cleanup()
                    next_cleanup = time.monotonic() + 3600
                await asyncio.sleep(.05 if delivered else 1)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception('Admin worker deferred')
                await asyncio.sleep(2)

    async def send(self, actor, text, keyboard=None):
        if not isinstance(text, ScreenHTML):
            text = ScreenHTML(text)
        if self.renderer is not None:
            return await self.renderer.send(actor, text, reply_markup=keyboard)
        return await self.bot.send_message(actor, text, parse_mode='HTML',
                                           reply_markup=keyboard)

    def _scalar(self, sql, args=(), default=0):
        try:
            row = self.db.execute(sql, args).fetchone()
            return row[0] if row and row[0] is not None else default
        except Exception:
            return default

    def _tables(self):
        return {row[0] for row in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}

    def _user_row(self, owner):
        row = self.db.execute('SELECT * FROM growth_users WHERE user_id=?', (owner,)).fetchone()
        if row:
            return dict(row)
        return dict(user_id=owner, username='', display_name='', registered_at=None,
                    last_ui=None, last_business=None, legacy=0, erased_at=None)

    def _owner(self, value):
        try:
            owner = int(value)
        except (TypeError, ValueError):
            raise ValueError('Нужен числовой Telegram ID.') from None
        if owner <= 0:
            raise ValueError('Telegram ID должен быть положительным.')
        resolved = self.routes.get(owner, owner)
        if resolved in self.routes.values():
            return resolved
        if self.db.execute('SELECT 1 FROM growth_users WHERE user_id=? AND erased_at IS NULL',
                           (resolved,)).fetchone():
            return resolved
        raise ValueError('Пользователь не найден среди зарегистрированных.')

    def _search_owners(self, query):
        query = str(query or '').strip()
        if not query or len(query) > 64:
            raise ValueError('Поиск: ID, @username или имя до 64 символов.')
        if query.lstrip('@').isdigit():
            return [self._owner(query.lstrip('@'))]
        needle = query.lstrip('@').casefold()
        rows = self.db.execute(
            'SELECT user_id,username,display_name FROM growth_users '
            'WHERE erased_at IS NULL ORDER BY COALESCE(last_ui,registered_at,known_since) DESC '
            'LIMIT 500'
        ).fetchall()
        exact, partial = [], []
        for row in rows:
            username = (row['username'] or '').casefold()
            name = (row['display_name'] or '').casefold()
            text = f"{row['user_id']} {username} {name}"
            if username and username == needle:
                exact.append(row['user_id'])
            elif needle in text:
                partial.append(row['user_id'])
        return list(dict.fromkeys(exact + partial))[:5]

    def _issue(self, actor, action, owner, payload=None):
        return self.store.issue_nonce(actor, action, owner, payload or {})

    def _consume(self, actor, action, owner, nonce):
        peek = self.store.peek_nonce(nonce, actor, action)
        if peek is None:
            raise ValueError('Действие уже выполнено или устарело. Открой карточку заново.')
        if peek.get('target_owner') is not None and peek['target_owner'] != owner:
            raise ValueError('Действие относится к другому пользователю.')
        if self.store.consume_nonce(nonce, actor, action) is None:
            raise ValueError('Действие уже выполнено или устарело. Открой карточку заново.')
        return peek.get('payload') or {}

    def _consume_broadcast(self, actor, action, job_id, nonce, kind=None,
                           require_version=False):
        # Validate the callback target before consuming the nonce: a forged or
        # stale callback must not burn the confirmation that belongs to another
        # job. The one-shot UPDATE still happens only after validation.
        peek = self.store.peek_nonce(nonce, actor, action)
        if peek is None:
            raise ValueError('Действие уже выполнено или устарело. Открой экран заново.')
        payload = peek.get('payload') or {}
        if str(payload.get('job')) != str(job_id):
            raise ValueError('Подтверждение относится к другой рассылке.')
        if kind is not None and payload.get('kind') != kind:
            raise ValueError('Подтверждение относится к другому типу повтора.')
        if require_version:
            version = payload.get('version')
            if not version:
                raise ValueError('В подтверждении нет версии черновика.')
            if self.broadcast.draft_version(job_id) != version:
                raise ValueError('Черновик изменился. Открой подтверждение заново.')
        if self.store.consume_nonce(nonce, actor, action) is None:
            raise ValueError('Действие уже выполнено или устарело. Открой экран заново.')
        return payload

    # -- registration -----------------------------------------------------
    def register(self):
        decorate = self.renderer.edit_current if self.renderer is not None else (lambda fn: fn)

        # These two handlers are registered before PublicUI in app.py. They
        # return ContinueHandling so the normal command/callback handler still
        # runs after the pending admin text session is discarded.
        @self.bot.message_handler(func=lambda msg: bool(msg.text and msg.text.startswith('/')))
        async def cancel_on_command(msg):
            return await self.cancel_on_command(msg)

        @self.bot.message_handler(commands=['cancel'])
        async def cancel_command(msg):
            await self.cancel_command(msg)

        @self.bot.callback_query_handler(func=lambda call: True)
        async def cancel_on_callback(call):
            return await self.cancel_on_callback(call)

        @self.bot.message_handler(func=lambda msg: self._is_text_session(msg))
        async def text(msg):
            await self.handle_text(msg)

        @self.bot.callback_query_handler(func=lambda call: bool(
            call.data and call.data.startswith(self.PREFIX)
        ))
        @decorate
        async def callback(call):
            await self.handle_callback(call)

    def _is_text_session(self, msg):
        user = getattr(msg, 'from_user', None)
        chat = getattr(msg, 'chat', None)
        if user is None or not getattr(msg, 'text', None):
            return False
        if getattr(chat, 'type', None) != 'private' or chat.id != user.id:
            return False
        if not self.authorized(user.id):
            return False
        if msg.text.startswith('/'):
            return False
        return self.store.peek_session(user.id) is not None

    async def cancel_on_command(self, msg):
        user = getattr(msg, 'from_user', None)
        chat = getattr(msg, 'chat', None)
        if (user is not None and getattr(chat, 'type', None) == 'private'
                and chat.id == user.id and self.authorized(user.id)):
            self.cancel_session(user.id)
        return ContinueHandling()

    async def cancel_command(self, msg):
        user = getattr(msg, 'from_user', None)
        chat = getattr(msg, 'chat', None)
        if (user is not None and getattr(chat, 'type', None) == 'private'
                and chat.id == user.id and self.authorized(user.id)):
            self.cancel_session(user.id)
            await self.send(user.id, '<b>Ввод отменён</b>', self.back_kb())

    async def cancel_on_callback(self, call):
        user = getattr(call, 'from_user', None)
        message = getattr(call, 'message', None)
        chat = getattr(message, 'chat', None)
        if (user is not None and message is not None and getattr(chat, 'type', None) == 'private'
                and chat.id == user.id and self.authorized(user.id)):
            self.cancel_session(user.id)
        return ContinueHandling()

    async def handle_callback(self, call):
        actor = call.from_user.id
        message = getattr(call, 'message', None)
        chat = getattr(message, 'chat', None)
        if message is None or getattr(chat, 'type', None) != 'private' or chat.id != actor:
            return
        if not self.authorized(actor):
            return await self.bot.answer_callback_query(call.id, 'Нет доступа.', show_alert=True)
        await self.bot.answer_callback_query(call.id)
        # Any admin callback leaves a pending text scenario. A specific screen
        # may open a new session below.
        self.cancel_session(actor)
        try:
            await self.dispatch(actor, call.data)
        except ValueError as exc:
            await self.send(actor, '<b>Не получилось</b>\n\n' + escape(str(exc)), self.back_kb())
        except Exception:
            log.exception('Admin callback failed')
            await self.send(actor, '<b>Не получилось</b>\n\nПовтори действие.', self.back_kb())

    async def handle_text(self, msg):
        actor = msg.from_user.id
        if not self.authorized(actor):
            return
        session = self.store.pop_session(actor)
        if session is None:
            return
        kind, owner = session['kind'], session.get('target_owner')
        try:
            if kind == 'search':
                await self._show_search(actor, msg.text)
            elif kind == 'pro_date':
                await self._set_exact(actor, owner, msg.text, session['nonce'])
            elif kind == 'bcast_text':
                self.broadcast.update_text(owner, msg.text)
                await self.screen_draft(actor, owner)
            elif kind == 'pay_search':
                await self._show_order_search(actor, msg.text)
            else:
                raise ValueError('Неизвестный ввод.')
        except ValueError as exc:
            self.store.set_session(actor, kind, owner, session.get('payload'), ttl=600)
            await self.send(actor, '<b>Не получилось</b>\n\n' + escape(str(exc)),
                            self.back_kb())

    # -- navigation -------------------------------------------------------
    async def dispatch(self, actor, data):
        parts = data.split(':')
        if not parts or parts[0] != 'adm':
            return
        section = parts[1] if len(parts) > 1 else 'home'
        if section == 'home':
            return await self.screen_home(actor)
        if section == 'users':
            if len(parts) == 2:
                return await self.screen_users(actor)
            if parts[2] == 'find':
                self.store.set_session(actor, 'search', None, {})
                return await self.send(
                    actor,
                    '<b>Поиск пользователя</b>\n\n'
                    'Пришли Telegram ID, @username или имя одним сообщением. '
                    'Поиск не показывает тексты переписки.',
                    self.back_kb(),
                )
        if section == 'u':
            return await self.screen_user(actor, self._owner(parts[2]))
        if section == 'pro':
            return await self.handle_pro(actor, parts)
        if section == 'hist':
            owner = int(parts[2]) if len(parts) > 2 else 0
            offset = int(parts[3]) if len(parts) > 3 else 0
            return await self.screen_history(actor, owner or None, offset)
        if section == 'ops':
            return await self.handle_ops(actor, parts)
        if section == 'pay':
            return await self.handle_pay(actor, parts)
        if section == 'bcast':
            return await self.handle_broadcast(actor, parts)
        if section == 'access':
            return await self.screen_access(actor)
        raise ValueError('Неизвестный раздел админки.')

    def add_home_buttons(self, kb):
        kb.row(self.button('Пользователи', 'adm:users', 'user'),
               self.button('Рассылка', 'adm:bcast', 'share'))
        kb.row(self.button('Очереди', 'adm:ops', 'list'),
               self.button('Журнал', 'adm:hist:0:0', 'history'))

    async def screen_home(self, actor):
        users = self._scalar('SELECT COUNT(*) FROM growth_users WHERE erased_at IS NULL')
        outbox = self._scalar('SELECT COUNT(*) FROM outbox WHERE failed=0')
        failed = self._scalar('SELECT COUNT(*) FROM outbox WHERE failed<>0')
        incoming = self._scalar('SELECT COUNT(*) FROM incoming_updates '
                                'WHERE done_at IS NULL AND quarantined_at IS NULL')
        quarantine = self._scalar('SELECT COUNT(*) FROM incoming_updates '
                                  'WHERE quarantined_at IS NOT NULL')
        active = self.broadcast.active_count()
        text = (
            '<b>Админка</b>\n\n'
            f'Пользователей: <b>{users}</b>\n'
            f'Очередь уведомлений: <b>{outbox}</b> · ошибки: <b>{failed}</b>\n'
            f'Входящие: <b>{incoming}</b> · карантин: <b>{quarantine}</b>\n'
            f'Активные рассылки: <b>{active}</b>'
        )
        kb = types.InlineKeyboardMarkup()
        self.add_home_buttons(kb)
        kb.row(self.button('Доступы', 'adm:access', 'link'),
               self.button('Платежи', 'adm:pay:0', 'payment'))
        await self.send(actor, text, kb)

    # -- users ------------------------------------------------------------
    async def screen_users(self, actor, notice=''):
        rows = self.db.execute(
            'SELECT user_id,username,display_name,last_ui FROM growth_users '
            'WHERE erased_at IS NULL ORDER BY COALESCE(last_ui,registered_at,known_since) DESC '
            'LIMIT 5'
        ).fetchall()
        text = '<b>Пользователи</b>\n\n'
        if notice:
            text += escape(notice) + '\n\n'
        text += ('Найди по ID, @username или имени. '
                 'Карточка показывает доступ, Pro, платежи и очередь.')
        kb = types.InlineKeyboardMarkup()
        for row in rows:
            name = row['display_name'] or row['username'] or str(row['user_id'])
            label = f"{name[:28]} · {row['user_id']}"
            kb.row(self.button(label, f"adm:u:{row['user_id']}", 'user'))
        kb.row(self.button('Найти пользователя', 'adm:users:find', 'user'))
        kb.row(self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, text, kb)

    async def _show_search(self, actor, query):
        owners = self._search_owners(query)
        if not owners:
            return await self.send(
                actor,
                '<b>Ничего не найдено</b>\n\n'
                'Проверь ID или username. Пользователь должен хотя бы раз отправить /start.',
                self.back_kb(),
            )
        if len(owners) == 1:
            return await self.screen_user(actor, owners[0])
        kb = types.InlineKeyboardMarkup()
        for owner in owners:
            user = self._user_row(owner)
            name = user['display_name'] or user['username'] or str(owner)
            kb.row(self.button(f'{name[:28]} · {owner}', f'adm:u:{owner}', 'user'))
        kb.row(self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, '<b>Найдено несколько</b>\n\nВыбери пользователя.', kb)

    def _access(self, owner):
        tables = self._tables()
        invited = (self.db.execute('SELECT 1 FROM invited_accounts WHERE user_id=?', (owner,)).fetchone()
                   if 'invited_accounts' in tables else None)
        blocked = (self.db.execute('SELECT blocked_at FROM blocked_accounts WHERE user_id=?', (owner,)).fetchone()
                   if 'blocked_accounts' in tables else None)
        available = owner in self.routes.values()
        return dict(available=available, invited=bool(invited), blocked=dict(blocked) if blocked else None)

    async def screen_user(self, actor, owner, notice=''):
        user = self._user_row(owner)
        status = self.memberships.status(owner)
        access = self._access(owner)
        pays = self.db.execute(
            'SELECT COUNT(*) AS n,MAX(created_at) AS last FROM purchase_orders WHERE owner_id=?',
            (owner,),
        ).fetchone()
        last = self.db.execute(
            'SELECT provider,amount,currency,status FROM purchase_orders WHERE owner_id=? '
            'ORDER BY created_at DESC LIMIT 1', (owner,)
        ).fetchone()
        accounts = [account for account, destination in self.routes.items() if destination == owner]
        connected = 0
        if accounts:
            marks = ','.join('?' for _ in accounts)
            connected = self._scalar(
                f'SELECT COUNT(*) FROM connections WHERE enabled=1 AND account_id IN ({marks})',
                tuple(accounts),
            )
        queue = self._scalar('SELECT COUNT(*) FROM outbox WHERE recipient_id=? AND failed=0', (owner,))
        failed = self._scalar('SELECT COUNT(*) FROM outbox WHERE recipient_id=? AND failed<>0', (owner,))
        lines = [
            '<b>Пользователь</b>',
            '',
            'ID: <code>' + str(owner) + '</code>',
            'Имя: ' + escape(user.get('display_name') or '—'),
            'Username: ' + (('@' + escape(user['username'])) if user.get('username') else '—'),
            'Доступ к боту: <b>' + ('есть' if access['available'] else 'нет') + '</b>'
            + (' · приглашён' if access['invited'] else '')
            + (' · заблокирован' if access['blocked'] else ''),
            'Подписка: <b>' + escape(status_label(status)) + '</b>',
            'Подключено аккаунтов: <b>' + str(connected) + '</b>',
            'Очередь: <b>' + str(queue) + '</b> · ошибки: <b>' + str(failed) + '</b>',
            'Платежи: <b>' + str(pays['n']) + '</b>'
            + (f" · последний {escape(str(last['provider']))} {escape(str(last['amount']))} {escape(str(last['currency']))} · {escape(str(last['status']))}" if last else ''),
            'Последняя активность: ' + fmt(user.get('last_ui')),
        ]
        if user.get('registered_at'):
            lines.append('Зарегистрирован: ' + fmt(user['registered_at']))
        lines.append('')
        lines.extend(escape(line) for line in source_lines(status))
        if notice:
            lines.insert(2, 'Готово: ' + escape(notice))
        text = '\n'.join(lines)
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('Управлять Pro', f'adm:pro:{owner}', 'pro'),
               self.button('Платежи', f'adm:pay:u:{owner}:0', 'payment'))
        kb.row(self.button('История', f'adm:hist:{owner}:0', 'history'),
               self.button('Очереди', 'adm:ops', 'list'))
        if failed:
            nonce = self._issue(actor, 'outbox_retry', owner)
            kb.row(self.button(f'Повторить ошибки · {failed}', f'adm:ops:retry:{owner}:{nonce}', 'check'))
        if status.get('manual_mode'):
            nonce = self._issue(actor, 'pro_restore', owner)
            kb.row(self.button('Вернуть расчётный срок', f'adm:pro:r:{owner}:{nonce}', 'check'))
        if status.get('plan') == 'pro' or status.get('manual_mode') or status.get('gift'):
            nonce = self._issue(actor, 'pro_revoke', owner)
            kb.row(self.button('Отозвать Pro', f'adm:pro:x:{owner}:{nonce}', 'cancel'))
        kb.row(self.button('Назад', 'adm:users', 'back'))
        await self.send(actor, text, kb)

    # -- Pro --------------------------------------------------------------
    async def handle_pro(self, actor, parts):
        if len(parts) == 3:
            return await self.screen_pro(actor, self._owner(parts[2]))
        action = parts[2]
        owner = self._owner(parts[3])
        if action == 'd':
            self.store.set_session(actor, 'pro_date', owner, {'action': 'pro_set_until'})
            return await self.send(
                actor,
                '<b>Точная дата окончания Pro</b>\n\n'
                'Пришли дату в формате <code>ДД.ММ.ГГГГ</code> или '
                '<code>ДД.ММ.ГГГГ ЧЧ:ММ</code>. Время — московское. '
                'Дата в прошлом отзывает Pro.',
                self.back_kb(),
            )
        if action == 'r':
            nonce = parts[4]
            self._consume(actor, 'pro_restore', owner, nonce)
            self.store.clear_manual_term(owner, actor, 'pro_restore',
                                         reason='restored', request_id=nonce)
            return await self.screen_user(actor, owner, 'Ручная правка снята')
        if action == 'x':
            return await self.screen_revoke(actor, owner, parts[4])
        if action == 'x2':
            nonce = parts[4]
            self._consume(actor, 'pro_revoke', owner, nonce)
            self.store.set_manual_term(owner, 'exact', 0, actor, 'pro_revoke',
                                       reason='revoked', request_id=nonce)
            return await self.screen_user(actor, owner, 'Pro отозван локально')
        if action in ('g', 's'):
            days = int(parts[4])
            nonce = parts[5]
            name = 'pro_grant' if action == 'g' else 'pro_shorten'
            payload = self._consume(actor, name, owner, nonce)
            if int(payload.get('days', 0)) != days:
                raise ValueError('Параметры действия изменились.')
            return await self._apply_days(actor, owner, days, negative=action == 's',
                                          request_id=nonce)
        raise ValueError('Неизвестное действие Pro.')

    async def screen_pro(self, actor, owner, notice=''):
        status = self.memberships.status(owner)
        user = self._user_row(owner)
        lines = [
            '<b>Pro пользователя</b>',
            '',
            'ID: <code>' + str(owner) + '</code> · ' + escape(user.get('display_name') or user.get('username') or '—'),
            'Сейчас: <b>' + escape(status_label(status)) + '</b>',
            '',
        ]
        lines.extend(escape(line) for line in source_lines(status))
        if status.get('gift'):
            lines.append('Пожизненный Pro: ручная дата может временно скрыть его, но не отменяет приглашение.')
        if status.get('test_mode'):
            lines.append('Включён тестовый режим: сначала выключи его командой /testsub normal.')
        if notice:
            lines.insert(2, 'Готово: ' + escape(notice))
        text = '\n'.join(lines)
        kb = types.InlineKeyboardMarkup()
        if (not status.get('gift') or status.get('manual_mode') == 'exact') and not status.get('test_mode'):
            for days in (7, 30, 90):
                nonce = self._issue(actor, 'pro_grant', owner, {'days': days})
                kb.row(self.button(f'+{days} дней', f'adm:pro:g:{owner}:{days}:{nonce}', 'pro'))
            for days in (7, 30):
                nonce = self._issue(actor, 'pro_shorten', owner, {'days': days})
                kb.row(self.button(f'−{days} дней', f'adm:pro:s:{owner}:{days}:{nonce}', 'time'))
        if not status.get('test_mode'):
            kb.row(self.button('Назначить точную дату', f'adm:pro:d:{owner}', 'time'))
        if status.get('manual_mode'):
            nonce = self._issue(actor, 'pro_restore', owner)
            kb.row(self.button('Вернуть расчётный срок', f'adm:pro:r:{owner}:{nonce}', 'check'))
        if status.get('plan') == 'pro' or status.get('manual_mode') or status.get('gift'):
            nonce = self._issue(actor, 'pro_revoke', owner)
            kb.row(self.button('Отозвать Pro', f'adm:pro:x:{owner}:{nonce}', 'cancel'))
        kb.row(self.button('К пользователю', f'adm:u:{owner}', 'back'))
        await self.send(actor, text, kb)

    async def screen_revoke(self, actor, owner, nonce):
        status = self.memberships.status(owner)
        stars = self.db.execute(
            "SELECT state,paid_until FROM star_subscriptions WHERE owner_id=? AND state='active' "
            'AND paid_until>? ORDER BY paid_until DESC LIMIT 1', (owner, int(time.time()))
        ).fetchone()
        text = (
            '<b>Отозвать Pro?</b>\n\n'
            f'Сейчас: <b>{escape(status_label(status))}</b>\n\n'
            'Pro будет скрыт локально. Оплаченные дни, бонусы и реферальные дни '
            'останутся в базе, но перестанут давать доступ. Следующая оплата '
            'снова включит Pro от даты оплаты.\n'
        )
        if stars:
            text += ('\nВнимание: автосписание Telegram Stars активно. Ручной отзыв '
                     '<b>не отменяет</b> следующее списание; отключить его может '
                     'только пользователь в /subscription.')
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('Отозвать Pro', f'adm:pro:x2:{owner}:{nonce}', 'cancel'))
        kb.row(self.button('Оставить как есть', f'adm:pro:{owner}', 'back'))
        await self.send(actor, text, kb)

    async def _apply_days(self, actor, owner, days, negative=False, request_id=None):
        status = self.memberships.status(owner)
        if status.get('test_mode'):
            raise ValueError('Включён тестовый режим. Сначала /testsub normal.')
        if type(days) is not int or not 1 <= days <= 3650:
            raise ValueError('Срок: от 1 до 3650 дней.')
        now = int(time.time())
        exact = status.get('manual_mode') == 'exact'
        if negative:
            if status.get('gift') and not exact:
                raise ValueError('Пожизненный Pro нельзя уменьшить днями; используй отзыв.')
            if status['pro_until'] <= now:
                raise ValueError('Pro уже не активен.')
            until = max(0, status['pro_until'] - days * 86400)
            if until <= now:
                until = 0
            mode = 'exact'
            action = 'pro_shorten'
            reason = f'−{days} дн.'
        else:
            if status.get('gift') and not exact:
                raise ValueError('У пользователя пожизненный Pro; срок не нужен. Отзыв — отдельной кнопкой.')
            # An existing exact correction stays authoritative. Adding days
            # extends the visible exact date instead of reviving paid days that
            # the operator intentionally hid. A revoked term (0) starts from
            # now, not from the hidden original payment.
            until = max(now, status['pro_until']) + days * 86400
            mode = 'exact' if exact else 'floor'
            action = 'pro_grant'
            reason = f'+{days} дн.'
        self.store.set_manual_term(owner, mode, until, actor, action,
                                   reason=reason, request_id=request_id)
        await self.screen_user(actor, owner, f'{action.replace("pro_", "")}: {reason}')

    async def _set_exact(self, actor, owner, raw, request_id):
        status = self.memberships.status(owner)
        if status.get('test_mode'):
            raise ValueError('Включён тестовый режим. Сначала /testsub normal.')
        stamp = self._parse_date(raw)
        until = stamp if stamp > int(time.time()) else 0
        self.store.set_manual_term(owner, 'exact', until, actor, 'pro_set_until',
                                   reason=('до ' + fmt(stamp)) if until else 'дата в прошлом',
                                   request_id=request_id)
        await self.screen_user(actor, owner, 'Дата окончания обновлена')

    @staticmethod
    def _parse_date(raw):
        value = str(raw or '').strip()
        parsed = None
        for pattern in ('%d.%m.%Y %H:%M', '%d.%m.%Y', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
            try:
                parsed = datetime.strptime(value, pattern)
                if '%H' not in pattern:
                    parsed = parsed.replace(hour=23, minute=59, second=59)
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError('Нужна дата ДД.ММ.ГГГГ или ДД.ММ.ГГГГ ЧЧ:ММ.')
        parsed = parsed.replace(tzinfo=MOSCOW)
        stamp = int(parsed.timestamp())
        now = int(time.time())
        if stamp < now - 86400:
            raise ValueError('Дата в прошлом. Для отзыва используй отдельную кнопку.')
        if stamp > now + 10 * 365 * 86400:
            raise ValueError('Дата слишком далеко: не более 10 лет.')
        return stamp

    # -- history ----------------------------------------------------------
    async def screen_history(self, actor, owner, offset=0):
        page = self.store.audit_page(offset=offset, target_owner=owner)
        title = '<b>История действий</b>'
        if owner:
            title += ' · пользователь <code>' + str(owner) + '</code>'
        lines = [title, '']
        if not page['rows']:
            lines.append('Записей нет.')
        for row in page['rows']:
            label = escape(str(ACTION_LABELS.get(row['action'], row['action'])))
            target = f" · {row['target_owner']}" if row.get('target_owner') else ''
            lines.append(f"{fmt(row['created_at'])} · {row['actor_id']} · {label}{target} · {escape(str(row['result']))}")
        text = '\n'.join(lines)
        kb = types.InlineKeyboardMarkup()
        if offset > 0:
            kb.row(self.button('Новее', f'adm:hist:{owner or 0}:{max(0, offset - 10)}', 'back'))
        if offset + 10 < page['total']:
            kb.row(self.button('Старее', f'adm:hist:{owner or 0}:{offset + 10}', 'next'))
        kb.row(self.button('К пользователю' if owner else 'В админку',
                           f'adm:u:{owner}' if owner else 'adm:home', 'back'))
        await self.send(actor, text, kb)

    # -- operations -------------------------------------------------------
    async def handle_ops(self, actor, parts):
        if len(parts) == 2:
            return await self.screen_ops(actor)
        action = parts[2]
        if action == 'iq':
            update_id = int(parts[3])
            nonce = parts[4]
            self._consume(actor, 'inbox_retry', None, nonce)
            if self.inbox is None:
                raise ValueError('Очередь входящих недоступна.')
            self.inbox.retry(update_id)
            self.store.audit(actor, 'inbox_retry', target_actor=None,
                             after={'update_id': update_id}, request_id=nonce)
            self.db.commit()
            return await self.screen_ops(actor)
        if action == 'retry':
            owner = self._owner(parts[3])
            nonce = parts[4]
            self._consume(actor, 'outbox_retry', owner, nonce)
            with self.db:
                changed = self.db.execute(
                    'UPDATE outbox SET failed=0,attempts=0,retry_at=0,last_error=NULL '
                    'WHERE recipient_id=? AND failed<>0', (owner,)
                ).rowcount
                self.store.audit(actor, 'outbox_retry', target_owner=owner,
                                 after={'count': changed}, request_id=nonce)
            return await self.screen_user(actor, owner, f'Повторно в очереди: {changed}')
        raise ValueError('Неизвестное действие очередей.')

    async def screen_ops(self, actor):
        health = self.inbox.health() if self.inbox is not None else {}
        outbox = self._scalar('SELECT COUNT(*) FROM outbox WHERE failed=0')
        failed = self._scalar('SELECT COUNT(*) FROM outbox WHERE failed<>0')
        active_pay = self._scalar(
            "SELECT COUNT(*) FROM purchase_orders WHERE credited_at IS NULL AND status IN ('creating','active')"
        )
        notices = self._scalar("SELECT COUNT(*) FROM subscription_notices WHERE state='retry'")
        cooldowns = self._scalar('SELECT COUNT(*) FROM delivery_cooldowns WHERE until_at>?',
                                 (time.time(),))
        active = self.broadcast.active_count()
        lines = [
            '<b>Очереди и доставка</b>',
            '',
            f"Входящие: <b>{health.get('pending', 0)}</b> · карантин: <b>{health.get('quarantined', 0)}</b>"
            + (f" · ожидают: {health.get('oldest_seconds', 0)} с" if health.get('oldest_seconds') else ''),
            f'Уведомления: <b>{outbox}</b> · ошибки: <b>{failed}</b>',
            f'Платежи в работе: <b>{active_pay}</b>',
            f'Повторы подписочных уведомлений: <b>{notices}</b>',
            f'Паузы доставки: <b>{cooldowns}</b>',
            f'Активные рассылки: <b>{active}</b>',
        ]
        kb = types.InlineKeyboardMarkup()
        rows = self.db.execute(
            'SELECT update_id,attempts,last_error FROM incoming_updates '
            'WHERE quarantined_at IS NOT NULL ORDER BY update_id LIMIT 5'
        ).fetchall()
        if rows:
            lines.append('')
            lines.append('<b>Карантин входящих</b>')
            for row in rows:
                lines.append(f"#{row['update_id']} · попыток {row['attempts']} · {escape(str(row['last_error'] or '—'))}")
                nonce = self._issue(actor, 'inbox_retry', None, {'update_id': row['update_id']})
                kb.row(self.button(f"Повторить #{row['update_id']}", f"adm:ops:iq:{row['update_id']}:{nonce}", 'check'))
        kb.row(self.button('Обновить', 'adm:ops', 'check'),
               self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, '\n'.join(lines), kb)

    # -- payments ---------------------------------------------------------
    async def handle_pay(self, actor, parts):
        if len(parts) >= 3 and parts[2] == 'o':
            return await self.screen_order(actor, parts[3])
        if len(parts) >= 3 and parts[2] == 'find':
            self.store.set_session(actor, 'pay_search', None, {})
            return await self.send(actor, '<b>Поиск платежа</b>\n\nПришли ID заказа или его начало.',
                                   self.back_kb())
        if len(parts) >= 4 and parts[2] == 'u':
            return await self.screen_payments(actor, self._owner(parts[3]), int(parts[4]))
        offset = int(parts[2]) if len(parts) > 2 else 0
        return await self.screen_payments(actor, None, offset)

    async def screen_payments(self, actor, owner, offset=0):
        offset = max(0, offset)
        if owner is None:
            total = self._scalar('SELECT COUNT(*) FROM purchase_orders')
            rows = self.db.execute(
                'SELECT * FROM purchase_orders ORDER BY created_at DESC LIMIT 10 OFFSET ?',
                (offset,)
            ).fetchall()
            title = '<b>Платежи</b>'
        else:
            total = self._scalar('SELECT COUNT(*) FROM purchase_orders WHERE owner_id=?', (owner,))
            rows = self.db.execute(
                'SELECT * FROM purchase_orders WHERE owner_id=? ORDER BY created_at DESC LIMIT 10 OFFSET ?',
                (owner, offset)
            ).fetchall()
            title = f'<b>Платежи</b> · <code>{owner}</code>'
        lines = [title, '', f'Всего: <b>{total}</b>']
        kb = types.InlineKeyboardMarkup()
        for row in rows:
            label = f"{short_id(row['id'], 8)} · {row['provider']} · {row['amount']} {row['currency']} · {row['status']}"
            kb.row(self.button(label[:64], f"adm:pay:o:{row['id']}", 'payment'))
        if offset > 0:
            if owner is None:
                kb.row(self.button('Новее', f'adm:pay:{max(0, offset - 10)}', 'back'))
            else:
                kb.row(self.button('Новее', f'adm:pay:u:{owner}:{max(0, offset - 10)}', 'back'))
        if offset + 10 < total:
            if owner is None:
                kb.row(self.button('Старее', f'adm:pay:{offset + 10}', 'next'))
            else:
                kb.row(self.button('Старее', f'adm:pay:u:{owner}:{offset + 10}', 'next'))
        kb.row(self.button('Найти заказ', 'adm:pay:find', 'info'))
        kb.row(self.button('К пользователю' if owner else 'В админку',
                           f'adm:u:{owner}' if owner else 'adm:home', 'back'))
        await self.send(actor, '\n'.join(lines), kb)

    async def _show_order_search(self, actor, query):
        query = str(query or '').strip()
        if len(query) < 6 or len(query) > 64:
            raise ValueError('Введи ID заказа или первые 6–64 символа.')
        rows = self.db.execute(
            "SELECT id FROM purchase_orders WHERE id LIKE ? ORDER BY created_at DESC LIMIT 5",
            (query + '%',)
        ).fetchall()
        if not rows:
            raise ValueError('Заказ не найден.')
        if len(rows) == 1:
            return await self.screen_order(actor, rows[0][0])
        kb = types.InlineKeyboardMarkup()
        for row in rows:
            kb.row(self.button(short_id(row[0], 12), f'adm:pay:o:{row[0]}', 'payment'))
        kb.row(self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, '<b>Найдено несколько заказов</b>', kb)

    async def screen_order(self, actor, order_id):
        order = self.billing.order(order_id)
        settlement = self.db.execute(
            'SELECT net_rub,at FROM growth_settlements WHERE order_id=?', (order_id,)
        ).fetchone()
        lines = [
            '<b>Платёж</b>',
            '',
            'Заказ: <code>' + escape(order['id']) + '</code>',
            'Пользователь: <code>' + str(order['owner_id']) + '</code>',
            f"Провайдер: <b>{escape(str(order['provider']))}</b>",
            f"Сумма: <b>{escape(str(order['amount']))} {escape(str(order['currency']))}</b>",
            f"Статус: <b>{escape(str(order['status']))}</b>",
            'Создан: ' + fmt(order['created_at']),
            'Счёт выдан: ' + fmt(order.get('issued_at')),
            'Истекает: ' + fmt(order.get('expires_at')),
            'Подтверждён: ' + fmt(order.get('credited_at')),
            'Проверок: <b>' + str(order.get('check_failures') or 0) + '</b>',
        ]
        if order.get('failure_code'):
            lines.append('Код ошибки: <code>' + escape(str(order['failure_code'])) + '</code>')
        if order.get('platega_buyer_fee_percent') is not None:
            lines.append('Комиссия Platega: ' + escape(str(order['platega_buyer_fee_percent'])) + '%')
        if settlement:
            lines.append('Чистая выручка: <b>' + escape(str(settlement['net_rub'])) + ' ₽</b> · ' + fmt(settlement['at']))
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('Платежи пользователя', f"adm:pay:u:{order['owner_id']}:0", 'payment'))
        kb.row(self.button('К пользователю', f"adm:u:{order['owner_id']}", 'user'))
        kb.row(self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, '\n'.join(lines), kb)

    # -- access overview --------------------------------------------------
    async def screen_access(self, actor):
        tables = self._tables()
        invited = (self.db.execute('SELECT user_id,label,granted_at FROM invited_accounts '
                                   'ORDER BY granted_at DESC,user_id LIMIT 10').fetchall()
                   if 'invited_accounts' in tables else [])
        blocked = self._scalar('SELECT COUNT(*) FROM blocked_accounts') if 'blocked_accounts' in tables else 0
        public = self._scalar('SELECT COUNT(*) FROM public_accounts') if 'public_accounts' in tables else 0
        lines = [
            '<b>Доступы</b>',
            '',
            f'Публичных регистраций: <b>{public}</b>',
            f'Приглашено вручную: <b>{len(invited)}</b>',
            f'Заблокировано: <b>{blocked}</b>',
            '',
            'Доступ к боту и Pro — разные вещи:',
            '/grant ID — доступ и пожизненный Pro;',
            '/revoke ID — отзыв доступа, но не оплаченного срока и не автосписания;',
            'Pro в этой админке меняется отдельно в карточке пользователя.',
        ]
        if invited:
            lines.append('')
            lines.append('<b>Последние приглашения</b>')
            for row in invited:
                lines.append(f"• {escape(str(row['label']))} ({row['user_id']}) · {fmt(row['granted_at'])}")
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, '\n'.join(lines), kb)

    # -- broadcast --------------------------------------------------------
    async def handle_broadcast(self, actor, parts):
        if len(parts) == 2:
            return await self.screen_broadcast(actor)
        action = parts[2]
        if action == 'list':
            return await self.screen_broadcast_jobs(actor)
        if action == 'new':
            job = self.broadcast.create_draft(actor)
            return await self.screen_draft(actor, job['id'])
        job_id = parts[3] if len(parts) > 3 else None
        if action == 'd':
            return await self.screen_draft(actor, job_id)
        if action == 'text':
            self.store.set_session(actor, 'bcast_text', job_id, {})
            return await self.send(
                actor,
                '<b>Текст рассылки</b>\n\nПришли обычный текст одним сообщением. '
                f'До {3500} символов. Разметка не применяется.',
                self.back_kb(),
            )
        if action == 'audmenu':
            return await self.screen_audience(actor, job_id)
        if action == 'aud':
            self.broadcast.set_audience(job_id, parts[4])
            return await self.screen_draft(actor, job_id)
        if action == 'prev':
            return await self.screen_preview(actor, job_id)
        if action == 'start':
            return await self.screen_start_broadcast(actor, job_id)
        if action == 'go':
            nonce = parts[4]
            payload = self._consume_broadcast(actor, 'broadcast_start', job_id, nonce,
                                              require_version=True)
            job = self.broadcast.start(job_id, actor, request_id=nonce,
                                       expected_version=payload['version'])
            return await self.screen_progress(actor, job['id'])
        if action == 'view':
            return await self.screen_progress(actor, job_id)
        if action == 'pause':
            nonce = parts[4]
            self._consume_broadcast(actor, 'broadcast_pause', job_id, nonce)
            self.broadcast.pause(job_id, actor, request_id=nonce)
            return await self.screen_progress(actor, job_id)
        if action == 'resume':
            nonce = parts[4]
            self._consume_broadcast(actor, 'broadcast_resume', job_id, nonce)
            self.broadcast.resume(job_id, actor, request_id=nonce)
            return await self.screen_progress(actor, job_id)
        if action == 'cancel':
            nonce = parts[4]
            self._consume_broadcast(actor, 'broadcast_cancel', job_id, nonce)
            self.broadcast.cancel(job_id, actor, request_id=nonce)
            return await self.screen_progress(actor, job_id)
        if action == 'retry':
            kind, nonce = parts[4], parts[5]
            self._consume_broadcast(actor, 'broadcast_retry', job_id, nonce, kind=kind)
            self.broadcast.retry(job_id, kind, actor, request_id=nonce)
            return await self.screen_progress(actor, job_id)
        if action == 'del':
            nonce = parts[4]
            payload = self._consume_broadcast(actor, 'broadcast_delete', job_id, nonce,
                                              require_version=True)
            self.broadcast.delete_draft(job_id, expected_version=payload['version'])
            return await self.screen_broadcast(actor)
        if action == 'test':
            nonce = parts[4]
            self._consume_broadcast(actor, 'broadcast_test', job_id, nonce,
                                    require_version=True)
            job = self.broadcast.get(job_id)
            if not str(job['text'] or '').strip():
                raise ValueError('Сначала добавь текст.')
            await self.bot.send_message(actor, job['text'])
            self.store.audit(actor, 'broadcast_test', after={'job': job_id}, request_id=nonce)
            self.db.commit()
            return await self.send(actor, '<b>Тест отправлен</b>\n\nПроверь сообщение выше.',
                                   self.back_kb())
        raise ValueError('Неизвестное действие рассылки.')

    async def screen_broadcast(self, actor):
        draft = self.broadcast.draft_for(actor)
        jobs = self.broadcast.list_jobs(actor, limit=5)
        lines = ['<b>Рассылка</b>', '']
        if draft:
            count = self.broadcast.count(draft['audience'])
            lines.append(f"Черновик: <b>{escape(str(draft['text'] or 'без текста')[:80])}</b>")
            lines.append(f"Аудитория: {audience_label(draft['audience'])} · {count}")
        else:
            lines.append('Черновика нет.')
        if jobs:
            lines.append('')
            lines.append('<b>Последние</b>')
            for job in jobs:
                lines.append(f"{job['id']} · {job['status']} · {job['sent']}/{job['total']}")
        kb = types.InlineKeyboardMarkup()
        if draft:
            kb.row(self.button('Продолжить черновик', f"adm:bcast:d:{draft['id']}", 'share'))
        kb.row(self.button('Новая рассылка', 'adm:bcast:new', 'share'))
        if jobs:
            kb.row(self.button('Все рассылки', 'adm:bcast:list', 'list'))
        kb.row(self.button('В админку', 'adm:home', 'home'))
        await self.send(actor, '\n'.join(lines), kb)

    async def screen_broadcast_jobs(self, actor):
        jobs = self.broadcast.list_jobs(actor, limit=10)
        lines = ['<b>Рассылки</b>', '']
        if not jobs:
            lines.append('Рассылок нет.')
        kb = types.InlineKeyboardMarkup()
        for job in jobs:
            lines.append(f"{job['id']} · {job['status']} · {job['sent']}/{job['total']} · {audience_label(job['audience'])}")
            target = f"adm:bcast:d:{job['id']}" if job['status'] == 'draft' else f"adm:bcast:view:{job['id']}"
            kb.row(self.button(f"{job['id']} · {job['status']}", target, 'share'))
        kb.row(self.button('Назад', 'adm:bcast', 'back'))
        await self.send(actor, '\n'.join(lines), kb)

    async def screen_draft(self, actor, job_id):
        job = self.broadcast.get(job_id)
        if job['status'] != 'draft':
            return await self.screen_progress(actor, job_id)
        count = self.broadcast.count(job['audience'])
        preview = str(job['text'] or '').strip() or 'Текст ещё не добавлен.'
        if len(preview) > 700:
            preview = preview[:700] + '…'
        text = (
            '<b>Черновик рассылки</b>\n\n'
            f"Аудитория: <b>{escape(audience_label(job['audience']))}</b> · {count}\n\n"
            '<b>Текст</b>\n' + escape(preview)
        )
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('Изменить текст', f'adm:bcast:text:{job_id}', 'settings'))
        kb.row(self.button('Аудитория', f'adm:bcast:audmenu:{job_id}', 'user'))
        kb.row(self.button('Предпросмотр', f'adm:bcast:prev:{job_id}', 'check'))
        if count:
            kb.row(self.button('Запустить', f'adm:bcast:start:{job_id}', 'share'))
        else:
            text += '\n\nВ выбранной аудитории пока нет получателей.'
        version = self.broadcast.draft_version(job_id)
        nonce = self._issue(actor, 'broadcast_delete', None, {'job': job_id, 'version': version})
        kb.row(self.button('Удалить черновик', f'adm:bcast:del:{job_id}:{nonce}', 'delete'))
        kb.row(self.button('К рассылкам', 'adm:bcast', 'back'))
        await self.send(actor, text, kb)

    async def screen_audience(self, actor, job_id):
        job = self.broadcast.get(job_id)
        kb = types.InlineKeyboardMarkup()
        lines = ['<b>Аудитория</b>', '', 'Получатели — владельцы аккаунтов, один раз на человека.', '']
        for key in ('all', 'pro', 'free', 'active7', 'inactive30', 'buyers'):
            count = self.broadcast.count(key)
            lines.append(f'{audience_label(key)}: <b>{count}</b>')
            if key != job['audience']:
                kb.row(self.button(f'{audience_label(key)} · {count}', f'adm:bcast:aud:{job_id}:{key}', 'user'))
        kb.row(self.button('К черновику', f'adm:bcast:d:{job_id}', 'back'))
        await self.send(actor, '\n'.join(lines), kb)

    async def screen_preview(self, actor, job_id):
        job = self.broadcast.get(job_id)
        count = self.broadcast.count(job['audience'])
        text = (
            '<b>Предпросмотр</b>\n\n'
            f"Аудитория: <b>{escape(audience_label(job['audience']))}</b> · {count}\n\n"
            '<b>Сообщение</b>\n' + escape(job['text'] or '')
        )
        kb = types.InlineKeyboardMarkup()
        version = self.broadcast.draft_version(job_id)
        nonce = self._issue(actor, 'broadcast_test', None, {'job': job_id, 'version': version})
        kb.row(self.button('Отправить тест себе', f'adm:bcast:test:{job_id}:{nonce}', 'check'))
        if count:
            kb.row(self.button('Запустить', f'adm:bcast:start:{job_id}', 'share'))
        else:
            text += '\n\nПолучателей нет. Выбери другую аудиторию.'
        kb.row(self.button('К черновику', f'adm:bcast:d:{job_id}', 'back'))
        await self.send(actor, text, kb)

    async def screen_start_broadcast(self, actor, job_id):
        job = self.broadcast.get(job_id)
        count = self.broadcast.count(job['audience'])
        if not count:
            return await self.send(actor, '<b>Нет получателей</b>\n\nВыбери другую аудиторию.',
                                   self.back_kb())
        version = self.broadcast.draft_version(job_id)
        nonce = self._issue(actor, 'broadcast_start', None, {'job': job_id, 'version': version})
        text = (
            '<b>Запустить рассылку?</b>\n\n'
            f"Аудитория: <b>{escape(audience_label(job['audience']))}</b>\n"
            f'Получателей сейчас: <b>{count}</b>\n\n'
            '<b>Текст</b>\n' + escape(job['text'] or '') + '\n\n'
            'Отправка начнётся сразу. Уже отправленные сообщения нельзя отозвать. '
            'При ошибке сети результат одной отправки может быть неизвестен.'
        )
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button(f'Отправить {count}', f'adm:bcast:go:{job_id}:{nonce}', 'share'))
        kb.row(self.button('Отмена', f'adm:bcast:d:{job_id}', 'back'))
        await self.send(actor, text, kb)

    async def screen_progress(self, actor, job_id):
        data = self.broadcast.progress(job_id)
        job, counts = data['job'], data['counts']
        status = {'running': 'идёт', 'paused': 'на паузе', 'done': 'завершена',
                  'cancelled': 'отменена', 'draft': 'черновик'}.get(job['status'], job['status'])
        lines = [
            '<b>Рассылка ' + job['id'] + '</b>',
            '',
            f'Статус: <b>{escape(status)}</b>',
            f"Отправлено: <b>{counts['sent']}</b> из <b>{counts['total']}</b>",
            f"Ошибки: <b>{counts['failed']}</b> · неизвестно: <b>{counts['unknown']}</b> · повтор: <b>{counts['retry']}</b>",
            f"Пропущено: <b>{counts['skipped']}</b>",
        ]
        if job.get('last_error'):
            lines.append('Последняя ошибка: <code>' + escape(str(job['last_error'])) + '</code>')
        if job['status'] in ('done', 'cancelled') and (counts['failed'] or counts['unknown']):
            lines.append('')
            lines.append('Повтор может создать дубль, если Telegram уже принял сообщение.')
        kb = types.InlineKeyboardMarkup()
        if job['status'] == 'running':
            nonce = self._issue(actor, 'broadcast_pause', None, {'job': job_id})
            kb.row(self.button('Пауза', f'adm:bcast:pause:{job_id}:{nonce}', 'pause'))
            nonce = self._issue(actor, 'broadcast_cancel', None, {'job': job_id})
            kb.row(self.button('Отменить', f'adm:bcast:cancel:{job_id}:{nonce}', 'cancel'))
        elif job['status'] == 'paused':
            nonce = self._issue(actor, 'broadcast_resume', None, {'job': job_id})
            kb.row(self.button('Продолжить', f'adm:bcast:resume:{job_id}:{nonce}', 'check'))
            nonce = self._issue(actor, 'broadcast_cancel', None, {'job': job_id})
            kb.row(self.button('Отменить', f'adm:bcast:cancel:{job_id}:{nonce}', 'cancel'))
        if counts['unknown']:
            nonce = self._issue(actor, 'broadcast_retry', None, {'job': job_id, 'kind': 'unknown'})
            kb.row(self.button(f"Повторить неизвестные · {counts['unknown']}", f'adm:bcast:retry:{job_id}:unknown:{nonce}', 'history'))
        if counts['failed']:
            nonce = self._issue(actor, 'broadcast_retry', None, {'job': job_id, 'kind': 'failed'})
            kb.row(self.button(f"Повторить ошибки · {counts['failed']}", f'adm:bcast:retry:{job_id}:failed:{nonce}', 'history'))
        kb.row(self.button('Обновить', f'adm:bcast:view:{job_id}', 'check'),
               self.button('К рассылкам', 'adm:bcast', 'back'))
        await self.send(actor, '\n'.join(lines), kb)
