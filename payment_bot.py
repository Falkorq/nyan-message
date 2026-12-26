"""Dedicated subscription payment bot sharing the main Nyan message SQLite database.

Run standalone (`python payment_bot.py`) or alongside `app.py` (`PAYMENT_BOT_EMBEDDED=1`).
Handles Pro subscription checkout (Telegram Stars, Platega СБП/Crypto, CryptoPay, xRocket),
7-day channel trial, order verification, Stars auto-renewal cancellation, refunds and /paysupport
using its own Telegram polling checkpoint so it never collides with the main Business bot.
"""
import asyncio
import json
import logging
import os
import re
import sqlite3
import time
from pathlib import Path

from dotenv import load_dotenv
from telebot import types
from telebot.asyncio_helper import ApiTelegramException
from telebot.async_telebot import AsyncTeleBot
from telebot import asyncio_helper

from access_control import AccessManager
from billing import Billing
from billing_ui import BillingUI
from bot_design import premium_button
from memberships import Memberships, TERMS_VERSION
from product_state import ProductState
from public_pages import public_url
from safe_logging import install as install_safe_logging
from stars_payments import StarsPayments
from startup_config import InstanceLock, tighten_permissions
from subscription_lifecycle import SubscriptionLifecycle
from test_subscription_ui import TestSubscriptionUI, DEFAULT_TEST_ACCOUNT

log = logging.getLogger(__name__)

PAYMENT_ALLOWED_UPDATES = ['message', 'callback_query', 'pre_checkout_query', 'subscription']
# A critical payment update that keeps failing deterministically must not stall the
# whole payment bot forever: after this many attempts it is dead-lettered and skipped.
CRITICAL_UPDATE_MAX_ATTEMPTS = 3


def payment_bot_url(start_param='pay'):
    name = os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@')
    if not re.fullmatch(r'[A-Za-z0-9_]{5,32}', name):
        return ''
    return f'https://t.me/{name}?start={start_param}' if start_param else f'https://t.me/{name}'


def payment_bot_commands():
    return [
        types.BotCommand('start', 'Оформление подписки Pro'),
        types.BotCommand('subscription', 'Тариф и продление Pro'),
        types.BotCommand('paysupport', 'Помощь с оплатой'),
    ]


class PaymentBotApp:
    """Self-contained payment-only bot operating on the shared database and billing ledger."""

    def __init__(self, token, db, routes, memberships, billing, *, access=None, product=None,
                 admin_ids=(), test_user_id=0, stars_enabled=True, main_bot_username=''):
        self.token = token
        self.db = db
        self.routes = routes
        self.memberships = memberships
        self.billing = billing
        self.access = access
        self.product = product
        self.admin_ids = set(admin_ids)
        self.main_bot_username = (main_bot_username or os.getenv('BOT_USERNAME', '')).strip().lstrip('@')
        self.bot = AsyncTeleBot(token)
        self.notices = SubscriptionLifecycle(self.bot, billing)
        self.stars = StarsPayments(self.bot, billing, notices=self.notices) if stars_enabled else None
        self.ui = BillingUI(self.bot, billing, self.stars)
        self.ui.lifecycle = self.notices
        self.ui.payment_bot_mode = True
        self.ui.main_bot_username = self.main_bot_username
        if test_user_id or self.admin_ids:
            self.test_controls = TestSubscriptionUI(self.bot, billing, self.admin_ids, int(test_user_id or 0))
            self.ui.test_controls = self.test_controls
        else:
            self.test_controls = None
        self._init_checkpoint_table()
        self._dead_letters = self._load_dead_letters()
        self._critical_attempts = {}
        self._register_handlers()

    def _init_checkpoint_table(self):
        self.db.execute(
            'CREATE TABLE IF NOT EXISTS payment_bot_checkpoint('
            'id INTEGER PRIMARY KEY CHECK(id=1), offset INTEGER, updated_at INTEGER NOT NULL DEFAULT 0)'
        )
        self.db.execute(
            'CREATE TABLE IF NOT EXISTS payment_bot_dead_letters('
            'update_id INTEGER PRIMARY KEY, error TEXT NOT NULL, created_at INTEGER NOT NULL)'
        )
        self.db.commit()

    def _load_dead_letters(self):
        return {int(row[0]) for row in self.db.execute('SELECT update_id FROM payment_bot_dead_letters')}

    def _dead_letter(self, update_id, exc):
        uid = int(update_id)
        self.db.execute(
            'INSERT OR REPLACE INTO payment_bot_dead_letters(update_id, error, created_at) VALUES(?,?,?)',
            (uid, f'{type(exc).__name__}: {exc}'[:500], int(time.time())),
        )
        self.db.commit()
        self._dead_letters.add(uid)
        self._critical_attempts.pop(uid, None)

    def _offset(self):
        row = self.db.execute('SELECT offset FROM payment_bot_checkpoint WHERE id=1').fetchone()
        return row[0] if row else None

    def _save_offset(self, value):
        self.db.execute(
            'INSERT OR REPLACE INTO payment_bot_checkpoint(id, offset, updated_at) VALUES(1, ?, ?)',
            (int(value), int(time.time())),
        )
        self.db.commit()

    def _ensure_registered(self, actor_id):
        if actor_id in self.routes:
            return True
        if self.access is not None and os.getenv('PUBLIC_REGISTRATION', '1') == '1':
            if self.access.join(actor_id):
                if self.product is not None:
                    self.product.ensure(actor_id, actor_id)
                return True
        return actor_id in self.routes

    def _register_handlers(self):
        @self.bot.message_handler(commands=['start'])
        async def on_start(msg):
            if msg.chat.type != 'private' or msg.chat.id != msg.from_user.id:
                return
            actor = msg.from_user.id
            self._ensure_registered(actor)
            parts = (msg.text or '').split(maxsplit=1)
            payload = parts[1].strip() if len(parts) > 1 else ''
            if payload in ('pay', 'pro', 'buy'):
                return await self.ui.payment_choices(actor)
            if payload.startswith('order_'):
                order_id = payload[6:].strip()
                owner = self.routes.get(actor)
                if owner is not None and re.fullmatch(r'[A-Za-z0-9_-]{8,64}', order_id):
                    try:
                        order = self.billing.order(order_id, owner)
                        return await self.ui.invoice_screen(actor, order, auto=False)
                    except Exception:
                        pass
            return await self.ui.screen(actor)

        @self.bot.callback_query_handler(func=lambda c: c.data == 'ny:menu')
        async def on_back_to_main(call):
            if not call.message or call.message.chat.type != 'private' or call.message.chat.id != call.from_user.id:
                return
            await self.bot.answer_callback_query(call.id)
            kb = types.InlineKeyboardMarkup()
            if re.fullmatch(r'[A-Za-z0-9_]{5,32}', self.main_bot_username):
                kb.row(premium_button('Вернуться в основного бота', url=f'https://t.me/{self.main_bot_username}'))
            web_url = public_url('') or os.getenv('WEBAPP_URL', '').strip().rstrip('/')
            if web_url:
                kb.row(premium_button('Открыть статистику на сайте', url=web_url.rstrip('/') + '/app'))
            kb.row(self.ui.button('К подписке', 'bill:menu'))
            await self.bot.send_message(
                call.from_user.id,
                '<b>Платёжный бот Nyan message</b>\n\nЗдесь оформляется и продлевается подписка Pro. '
                'Уведомления и статистика работают в основном боте и на сайте.',
                parse_mode='HTML',
                reply_markup=kb,
            )

        self.ui.register()
        if self.stars is not None:
            self.stars.register()
        if self.test_controls is not None:
            self.test_controls.register()

    @staticmethod
    def _is_payment_critical(raw):
        if not isinstance(raw, dict):
            return False
        if raw.get('subscription'):
            return True
        msg = raw.get('message')
        return isinstance(msg, dict) and bool(msg.get('successful_payment') or msg.get('refunded_payment'))

    async def process_raw_update(self, raw):
        if raw.get('pre_checkout_query') and self.stars is not None:
            await self.stars.pre_checkout(types.PreCheckoutQuery.de_json(raw['pre_checkout_query']))
            return
        if (raw.get('message') or {}).get('successful_payment') and self.stars is not None:
            await self.stars.successful(types.Message.de_json(raw['message']))
            return
        if (raw.get('message') or {}).get('refunded_payment') and self.stars is not None:
            self.stars.refunded(types.Message.de_json(raw['message']))
            return
        if raw.get('subscription') and self.stars is not None:
            self.stars.subscription_changed(
                types.BotSubscriptionUpdated.de_json(raw['subscription']),
                int(raw.get('update_id', 0)),
            )
            return
        await self.bot.process_new_updates([types.Update.de_json(raw)])

    async def poll(self):
        try:
            await self.bot.set_my_commands(payment_bot_commands())
            await self.bot.set_my_commands(payment_bot_commands(), scope=types.BotCommandScopeAllPrivateChats())
            await self.bot.set_my_commands(payment_bot_commands(), scope=types.BotCommandScopeAllPrivateChats(), language_code='ru')
        except Exception as exc:
            log.warning('Команды платёжного бота не обновлены (%s); продолжаю запуск', type(exc).__name__)
        log.info('Платёжный бот запущен')
        while True:
            try:
                batch = await asyncio_helper.get_updates(
                    self.token,
                    offset=self._offset(),
                    limit=100,
                    timeout=25,
                    allowed_updates=PAYMENT_ALLOWED_UPDATES,
                    request_timeout=35,
                )
                if not batch:
                    continue
                ordered = sorted(batch, key=lambda u: int(u.get('update_id', 0)))
                batch_failed = False
                for raw in ordered:
                    uid = int(raw['update_id'])
                    if uid in self._dead_letters:
                        log.error('Платёжное событие update_id=%s пропущено: ранее помечено как необратимое', uid)
                        self._save_offset(uid + 1)
                        continue
                    if raw.get('pre_checkout_query'):
                        # Answer strictly after earlier updates in this batch succeeded;
                        # answering later queries upfront replayed answers on batch retry.
                        try:
                            if self.stars is not None:
                                await self.process_raw_update(raw)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            if self.db.in_transaction:
                                self.db.rollback()
                            log.warning(
                                'Ответ на pre_checkout_query update_id=%s не отправлен (%s)',
                                uid, type(exc).__name__,
                            )
                        self._save_offset(uid + 1)
                        continue
                    critical = self._is_payment_critical(raw)
                    try:
                        await self.process_raw_update(raw)
                    except asyncio.CancelledError:
                        raise
                    except sqlite3.Error as exc:
                        if self.db.in_transaction:
                            self.db.rollback()
                        log.error(
                            'Ошибка БД при обработке события платёжного бота update_id=%s (%s)',
                            uid, getattr(exc, 'sqlite_errorname', type(exc).__name__),
                        )
                        batch_failed = True
                        break
                    except Exception as exc:
                        if self.db.in_transaction:
                            self.db.rollback()
                        if critical:
                            attempts = self._critical_attempts.get(uid, 0) + 1
                            self._critical_attempts[uid] = attempts
                            if attempts >= CRITICAL_UPDATE_MAX_ATTEMPTS:
                                log.error(
                                    'Платёжное событие update_id=%s помечено необратимым после %s попыток (%s)',
                                    uid, attempts, type(exc).__name__,
                                )
                                self._dead_letter(uid, exc)
                                self._save_offset(uid + 1)
                                continue
                            log.error(
                                'Ошибка обработки платёжного события update_id=%s (%s); попытка %s/%s',
                                uid, type(exc).__name__, attempts, CRITICAL_UPDATE_MAX_ATTEMPTS,
                            )
                            batch_failed = True
                            break
                        log.error(
                            'Ошибка обработки события платёжного бота update_id=%s (%s)',
                            uid, type(exc).__name__,
                        )
                    else:
                        self._critical_attempts.pop(uid, None)
                    self._save_offset(uid + 1)
                if batch_failed:
                    await asyncio.sleep(2)
            except asyncio.CancelledError:
                raise
            except ApiTelegramException as exc:
                if self.db.in_transaction:
                    self.db.rollback()
                if exc.error_code == 409:
                    log.error('409 Conflict в платёжном боте: запущен второй экземпляр PAYMENT_BOT_TOKEN; пауза 15с')
                    await asyncio.sleep(15)
                else:
                    log.error('Ошибка polling платёжного бота (HTTP %s)', exc.error_code)
                    await asyncio.sleep(5)
            except Exception as exc:
                if self.db.in_transaction:
                    self.db.rollback()
                log.error('Polling платёжного бота приостановлен (%s)',
                          getattr(exc, 'sqlite_errorname', type(exc).__name__))
                await asyncio.sleep(5)

    async def close(self):
        await self.ui.close()
        if hasattr(self.billing, 'close'):
            await self.billing.close()
        try:
            await self.bot.close_session()
        except AttributeError:
            if getattr(asyncio_helper.session_manager, 'session', None) is not None:
                raise


def _parse_ids(name, required=False):
    raw = os.getenv(name, '').strip()
    if not raw:
        if required:
            raise SystemExit(f'Заполни {name} в .env')
        return []
    return [int(x.strip()) for x in raw.split(',') if x.strip()]


async def run_standalone():
    env_path = Path(__file__).with_name('.env')
    load_dotenv(env_path)
    if os.getenv('PAYMENT_BOT_EMBEDDED') == '1':
        raise SystemExit(
            'PAYMENT_BOT_EMBEDDED=1: платёжный бот уже запускается внутри app.py. '
            'Останови отдельный сервис nyan-payment.service или установи PAYMENT_BOT_EMBEDDED=0.'
        )
    token = os.getenv('PAYMENT_BOT_TOKEN', '').strip()
    if not token:
        raise SystemExit('Заполни PAYMENT_BOT_TOKEN в .env для запуска платёжного бота.')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    install_safe_logging()
    my_chat_id = int(os.getenv('MY_CHAT_ID', '0') or '0')
    my_account_ids = _parse_ids('MY_ACCOUNT_IDS', required=True)
    second_chat_id = int(os.getenv('SECOND_CHAT_ID', '0') or '0')
    second_account_ids = _parse_ids('SECOND_ACCOUNT_IDS')
    routes = {a: my_chat_id for a in my_account_ids}
    routes.update({a: second_chat_id for a in second_account_ids})
    account_labels = {a: f'Аккаунт · {str(a)[-4:]}' for a in routes}

    db_path = Path(os.getenv('DB_PATH', 'messages.sqlite3'))
    lock = InstanceLock(db_path.with_name(db_path.name + '.payment.lock')).acquire()
    db = sqlite3.connect(db_path, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        from sqlite_pragmas import configure_sqlite
        configure_sqlite(db, wal=True, busy_timeout_ms=15000)
    except ImportError:
        db.execute('PRAGMA busy_timeout=15000')
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA cache_size=-65536')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA secure_delete=ON')
    wal_path = Path(str(db_path) + '-wal')
    shm_path = Path(str(db_path) + '-shm')
    tighten_permissions(db_path, wal_path, shm_path, env_path)

    try:
        access = AccessManager(db, routes, account_labels, set(routes))
        try:
            product = ProductState(db, routes, manage_intervals=False)
        except TypeError:
            product = ProductState(db, routes)
        legacy = set(access.protected_ids) | {row['user_id'] for row in access.list()}
        memberships = Memberships(db, {routes[a] for a in legacy if a in routes})
        product.memberships = memberships
        billing = Billing.from_env(memberships, routes)
        app = PaymentBotApp(
            token, db, routes, memberships, billing,
            access=access, product=product,
            admin_ids=set(my_account_ids),
            test_user_id=int(os.getenv('SUBSCRIPTION_TEST_USER_ID') or str(DEFAULT_TEST_ACCOUNT)),
            stars_enabled=os.getenv('STARS_PAYMENTS_ENABLED', '1') == '1',
            main_bot_username=os.getenv('BOT_USERNAME', ''),
        )
        reconcile_task = asyncio.create_task(billing.reconcile())
        notice_task = asyncio.create_task(app.notices.run())
        try:
            await app.poll()
        finally:
            reconcile_task.cancel()
            notice_task.cancel()
            await asyncio.gather(reconcile_task, notice_task, return_exceptions=True)
            await app.close()
    finally:
        db.close()
        tighten_permissions(db_path, wal_path, shm_path, env_path)
        lock.release()


if __name__ == '__main__':
    from shutdown_signals import run_with_signals
    asyncio.run(run_with_signals(run_standalone))
