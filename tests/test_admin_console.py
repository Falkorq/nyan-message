"""Admin console permission, nonce, date and audit tests with a fake bot."""
import os
import sqlite3
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


from access_control import AccessManager
from admin_console import AdminConsole
from admin_texts import MOSCOW
from billing import Billing
from growth import Growth
from memberships import Memberships, PERIOD_SECONDS

ADMIN = 100
TARGET = 200
OTHER = 300


class FakeBot:
    def __init__(self):
        self.send_message = AsyncMock(return_value=SimpleNamespace(message_id=1))
        self.answer_callback_query = AsyncMock()
        self.message_handlers = []
        self.callback_handlers = []

    def message_handler(self, **kwargs):
        def register(function):
            self.message_handlers.append((kwargs, function))
            return function
        return register

    def callback_query_handler(self, **kwargs):
        def register(function):
            self.callback_handlers.append((kwargs, function))
            return function
        return register


def call(data, actor=ADMIN, chat=None):
    return SimpleNamespace(
        id='callback-1', data=data, from_user=SimpleNamespace(id=actor),
        message=SimpleNamespace(chat=SimpleNamespace(id=actor if chat is None else chat, type='private'),
                                message_id=1),
    )


def msg(actor, text, chat=None):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=actor),
        chat=SimpleNamespace(id=actor if chat is None else chat, type='private'),
        text=text,
    )


class AdminConsoleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS outbox(
            id INTEGER PRIMARY KEY AUTOINCREMENT, recipient_id INTEGER NOT NULL, data TEXT NOT NULL,
            created_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            retry_at INTEGER NOT NULL DEFAULT 0, deferred INTEGER NOT NULL DEFAULT 0,
            media_sent INTEGER NOT NULL DEFAULT 0, text_parts_sent INTEGER NOT NULL DEFAULT 0,
            failed INTEGER NOT NULL DEFAULT 0, last_error TEXT);
          CREATE TABLE IF NOT EXISTS incoming_updates(
            update_id INTEGER PRIMARY KEY, payload TEXT, received_at INTEGER NOT NULL,
            done_at INTEGER, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
            quarantined_at INTEGER);
        ''')
        self.routes = {ADMIN: ADMIN, TARGET: TARGET, OTHER: OTHER}
        self.access = AccessManager(self.db, self.routes, {}, set(self.routes))
        self.members = Memberships(self.db)
        self.billing = Billing(self.members, self.routes)
        self.growth = Growth(self.db, self.routes, {ADMIN}, (), 'SyntheticBot')
        self.growth.start(TARGET, '', 'start:target', username='target', display_name='Target User',
                          now=int(time.time()))
        self.db.execute('UPDATE growth_users SET registered_at=?,legacy=0 WHERE user_id=?',
                        (int(time.time()), TARGET))
        self.db.commit()
        self.bot = FakeBot()
        self.console = AdminConsole(self.bot, self.db, self.routes, self.members,
                                    self.billing, self.growth)
        self.console.register()

    def grant_callback(self, days=30):
        nonce = self.console.store.issue_nonce(ADMIN, 'pro_grant', TARGET, {'days': days})
        return f'adm:pro:g:{TARGET}:{days}:{nonce}'

    async def test_registered_command_wrapper_continues_for_admin_and_regular_user(self):
        from telebot.asyncio_handler_backends import ContinueHandling
        options, handler = self.bot.message_handlers[0]
        for actor in (ADMIN, TARGET):
            for command in ('/menu', '/admin', '/start', '/cancel'):
                message = msg(actor, command)
                self.assertTrue(options['func'](message))
                result = await handler(message)
                self.assertIsInstance(result, ContinueHandling)

    async def test_non_admin_and_foreign_chat_cannot_change_pro(self):
        data = self.grant_callback()
        await self.console.handle_callback(call(data, actor=OTHER))
        self.assertIsNone(self.members.manual(TARGET))
        await self.console.handle_callback(call(data, actor=ADMIN, chat=OTHER))
        self.assertIsNone(self.members.manual(TARGET))
        await self.console.handle_callback(call(data, actor=ADMIN))
        self.assertIsNotNone(self.members.manual(TARGET))
        self.assertEqual(self.members.manual(TARGET)['mode'], 'floor')

    async def test_repeated_callback_is_idempotent_and_audited_once(self):
        data = self.grant_callback()
        await self.console.handle_callback(call(data))
        before = self.members.manual(TARGET)
        await self.console.handle_callback(call(data))
        self.assertEqual(self.members.manual(TARGET), before)
        page = self.console.store.audit_page(target_owner=TARGET)
        self.assertEqual(page['total'], 1)

    async def test_exact_date_session_and_history(self):
        target = datetime.now(MOSCOW) + timedelta(days=10)
        self.console.store.set_session(ADMIN, 'pro_date', TARGET, {'action': 'pro_set_until'})
        await self.console.handle_text(msg(ADMIN, target.strftime('%d.%m.%Y %H:%M')))
        manual = self.members.manual(TARGET)
        self.assertEqual(manual['mode'], 'exact')
        expected = int(target.replace(second=0, microsecond=0).timestamp())
        self.assertEqual(manual['pro_until'], expected)
        page = self.console.store.audit_page(target_owner=TARGET)
        self.assertEqual(page['rows'][0]['action'], 'pro_set_until')

    async def test_revoke_needs_confirmation_and_does_not_cancel_stars(self):
        self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(?,?)',
                        (TARGET, int(time.time()) + 30 * 86400))
        self.db.execute(
            'INSERT INTO star_subscriptions(invoice_payload,owner_id,payer_id,state,paid_until) '
            "VALUES('sub',? ,?,'active',?)", (TARGET, TARGET, int(time.time()) + 30 * 86400)
        )
        self.db.commit()
        nonce = self.console.store.issue_nonce(ADMIN, 'pro_revoke', TARGET)
        await self.console.handle_callback(call(f'adm:pro:x:{TARGET}:{nonce}'))
        self.assertIsNone(self.members.manual(TARGET))
        text = self.bot.send_message.await_args.args[1]
        self.assertIn('не отменяет', text)
        await self.console.handle_callback(call(f'adm:pro:x2:{TARGET}:{nonce}'))
        self.assertEqual(self.members.manual(TARGET)['pro_until'], 0)
        row = self.db.execute("SELECT state,paid_until FROM star_subscriptions WHERE invoice_payload='sub'").fetchone()
        self.assertEqual(row['state'], 'active')
        self.assertGreater(row['paid_until'], int(time.time()))

    async def test_search_card_and_outbox_retry(self):
        self.db.execute(
            'INSERT INTO outbox(recipient_id,data,created_at,attempts,failed,last_error) '
            "VALUES(?, '{}', ?, 3, 1, 'synthetic')", (TARGET, int(time.time()))
        )
        self.db.commit()
        self.console.store.set_session(ADMIN, 'search', None, {})
        await self.console.handle_text(msg(ADMIN, '@target'))
        self.assertTrue(self.bot.send_message.await_args)
        card = self.bot.send_message.await_args.args[1]
        self.assertIn(str(TARGET), card)
        failed = self.console._scalar('SELECT COUNT(*) FROM outbox WHERE recipient_id=? AND failed<>0', (TARGET,))
        self.assertEqual(failed, 1)
        nonce = self.console.store.issue_nonce(ADMIN, 'outbox_retry', TARGET)
        await self.console.handle_callback(call(f'adm:ops:retry:{TARGET}:{nonce}'))
        failed = self.console._scalar('SELECT COUNT(*) FROM outbox WHERE recipient_id=? AND failed<>0', (TARGET,))
        self.assertEqual(failed, 0)

    async def test_shorten_then_add_keeps_exact_authority(self):
        now = int(time.time())
        self.db.execute('INSERT OR REPLACE INTO memberships(owner_id,pro_until,complimentary) '
                        'VALUES(?,?,0)', (TARGET, now + 100 * 86400))
        self.db.commit()
        self.console.store.set_manual_term(TARGET, 'exact', now + 10 * 86400,
                                           ADMIN, 'pro_shorten', now=now)
        await self.console._apply_days(ADMIN, TARGET, 7)
        until = self.members.status(TARGET, now=now)['pro_until']
        self.assertLessEqual(abs(until - (now + 17 * 86400)), 10)

    async def test_revoke_then_grant_starts_from_now_not_hidden_term(self):
        now = int(time.time())
        self.db.execute('INSERT OR REPLACE INTO memberships(owner_id,pro_until,complimentary) '
                        'VALUES(?,?,0)', (TARGET, now + 100 * 86400))
        self.db.commit()
        self.console.store.set_manual_term(TARGET, 'exact', 0, ADMIN, 'pro_revoke', now=now)
        await self.console._apply_days(ADMIN, TARGET, 7)
        until = self.members.status(TARGET, now=now)['pro_until']
        self.assertLessEqual(abs(until - (now + 7 * 86400)), 10)

    def test_admin_cancel_handlers_are_registered_before_public_ui(self):
        base = Path(__file__).resolve().parents[1]
        source = (base / 'app.py').read_text(encoding='utf-8')
        self.assertLess(source.index('admin_console.register()'),
                        source.index('public_ui.register()'))
        self.assertLess(source.index('admin_console.register()'),
                        source.index('referral_ui.register()'))

    def test_admin_copy_has_no_decorative_emoji(self):
        source = (Path(__file__).resolve().parents[1] / 'admin_console.py').read_text(encoding='utf-8')
        self.assertNotIn('✅', source)
        self.assertNotIn('⚠️', source)

    def _draft(self, text='Approved text'):
        job = self.console.broadcast.create_draft(ADMIN)
        self.console.broadcast.update_text(job['id'], text)
        return job['id']

    def _last_callbacks(self):
        keyboard = self.bot.send_message.await_args.kwargs['reply_markup']
        return [button.callback_data for row in keyboard.keyboard for button in row
                if getattr(button, 'callback_data', None)]

    async def test_start_nonce_is_bound_to_job(self):
        first = self._draft('Approved text')
        second = self._draft('Different text')
        await self.console.screen_start_broadcast(ADMIN, first)
        go = next(data for data in self._last_callbacks()
                  if data.startswith(f'adm:bcast:go:{first}:'))
        await self.console.handle_callback(call(go.replace(first, second)))
        self.assertEqual(self.console.broadcast.get(first)['status'], 'draft')
        self.assertEqual(self.console.broadcast.get(second)['status'], 'draft')
        # The forged click did not burn the legitimate confirmation.
        await self.console.handle_callback(call(go))
        self.assertEqual(self.console.broadcast.get(first)['status'], 'running')
        self.assertEqual(self.console.broadcast.get(second)['status'], 'draft')

    async def test_start_nonce_is_invalidated_by_draft_edit(self):
        job = self._draft('Before edit')
        await self.console.screen_start_broadcast(ADMIN, job)
        go = next(data for data in self._last_callbacks()
                  if data.startswith(f'adm:bcast:go:{job}:'))
        self.console.broadcast.update_text(job, 'After edit')
        await self.console.handle_callback(call(go))
        self.assertEqual(self.console.broadcast.get(job)['status'], 'draft')
        await self.console.screen_start_broadcast(ADMIN, job)
        go = next(data for data in self._last_callbacks()
                  if data.startswith(f'adm:bcast:go:{job}:'))
        await self.console.handle_callback(call(go))
        self.assertEqual(self.console.broadcast.get(job)['status'], 'running')

    async def test_start_nonce_is_invalidated_by_audience_edit(self):
        job = self._draft('Audience test')
        await self.console.screen_start_broadcast(ADMIN, job)
        go = next(data for data in self._last_callbacks()
                  if data.startswith(f'adm:bcast:go:{job}:'))
        self.console.broadcast.set_audience(job, 'pro')
        await self.console.handle_callback(call(go))
        self.assertEqual(self.console.broadcast.get(job)['status'], 'draft')

    async def test_all_broadcast_action_nonces_bind_job_and_kind(self):
        first = self._draft('First')
        second = self._draft('Second')
        self.console.broadcast.start(first, ADMIN, request_id='start-first')
        self.console.broadcast.start(second, ADMIN, request_id='start-second')

        # pause: a nonce for first must not pause second
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_pause', None, {'job': first})
        await self.console.handle_callback(call(f'adm:bcast:pause:{second}:{nonce}'))
        self.assertEqual(self.console.broadcast.get(first)['status'], 'running')
        self.assertEqual(self.console.broadcast.get(second)['status'], 'running')
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_pause', None, {'job': first})
        await self.console.handle_callback(call(f'adm:bcast:pause:{first}:{nonce}'))
        self.assertEqual(self.console.broadcast.get(first)['status'], 'paused')

        # resume: same binding
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_resume', None, {'job': first})
        await self.console.handle_callback(call(f'adm:bcast:resume:{second}:{nonce}'))
        self.assertEqual(self.console.broadcast.get(second)['status'], 'running')
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_resume', None, {'job': first})
        await self.console.handle_callback(call(f'adm:bcast:resume:{first}:{nonce}'))
        self.assertEqual(self.console.broadcast.get(first)['status'], 'running')

        # cancel: same binding
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_cancel', None, {'job': first})
        await self.console.handle_callback(call(f'adm:bcast:cancel:{second}:{nonce}'))
        self.assertEqual(self.console.broadcast.get(second)['status'], 'running')
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_cancel', None, {'job': first})
        await self.console.handle_callback(call(f'adm:bcast:cancel:{first}:{nonce}'))
        self.assertEqual(self.console.broadcast.get(first)['status'], 'cancelled')

        # retry kind: unknown nonce must not retry failed rows
        third = self._draft('Third')
        self.console.broadcast.start(third, ADMIN, request_id='start-third')
        self.db.execute(
            "UPDATE broadcast_recipients SET state='unknown' WHERE job_id=? AND owner_id=?",
            (third, TARGET),
        )
        self.db.commit()
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_retry', None,
                                               {'job': third, 'kind': 'unknown'})
        await self.console.handle_callback(call(f'adm:bcast:retry:{third}:failed:{nonce}'))
        row = self.db.execute(
            'SELECT state FROM broadcast_recipients WHERE job_id=? AND owner_id=?',
            (third, TARGET),
        ).fetchone()
        self.assertEqual(row['state'], 'unknown')
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_retry', None,
                                               {'job': third, 'kind': 'unknown'})
        await self.console.handle_callback(call(f'adm:bcast:retry:{third}:unknown:{nonce}'))
        row = self.db.execute(
            'SELECT state FROM broadcast_recipients WHERE job_id=? AND owner_id=?',
            (third, TARGET),
        ).fetchone()
        self.assertEqual(row['state'], 'pending')

        # delete: nonce for first must not delete a different draft
        delete_job = self._draft('Delete me')
        self.bot.send_message.reset_mock()
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_delete', None,
                                               {'job': first,
                                                'version': self.console.broadcast.draft_version(first)})
        await self.console.handle_callback(call(f'adm:bcast:del:{delete_job}:{nonce}'))
        self.assertIsNotNone(self.console.broadcast.get(delete_job))
        nonce = self.console.store.issue_nonce(ADMIN, 'broadcast_delete', None,
                                               {'job': delete_job,
                                                'version': self.console.broadcast.draft_version(delete_job)})
        await self.console.handle_callback(call(f'adm:bcast:del:{delete_job}:{nonce}'))
        with self.assertRaises(ValueError):
            self.console.broadcast.get(delete_job)

    async def test_test_send_nonce_binds_job_and_version(self):
        first = self._draft('First approved text')
        second = self._draft('Second approved text')
        self.bot.send_message.reset_mock()
        nonce = self.console.store.issue_nonce(
            ADMIN, 'broadcast_test', None,
            {'job': first, 'version': self.console.broadcast.draft_version(first)},
        )
        await self.console.handle_callback(call(f'adm:bcast:test:{second}:{nonce}'))
        sent = [call_.args[1] for call_ in self.bot.send_message.await_args_list]
        self.assertNotIn('First approved text', sent)
        self.assertNotIn('Second approved text', sent)
        nonce = self.console.store.issue_nonce(
            ADMIN, 'broadcast_test', None,
            {'job': first, 'version': self.console.broadcast.draft_version(first)},
        )
        await self.console.handle_callback(call(f'adm:bcast:test:{first}:{nonce}'))
        sent = [call_.args[1] for call_ in self.bot.send_message.await_args_list]
        self.assertIn('First approved text', sent)

    async def test_cancel_clears_every_input_session_kind(self):
        for kind in ('search', 'pro_date', 'bcast_text', 'pay_search'):
            self.console.store.set_session(ADMIN, kind, TARGET, {})
            await self.console.cancel_on_callback(
                SimpleNamespace(id='cb', data='ny:menu', from_user=SimpleNamespace(id=ADMIN),
                                message=SimpleNamespace(chat=SimpleNamespace(id=ADMIN, type='private')))
            )
            self.assertIsNone(self.console.store.peek_session(ADMIN), kind)

    async def test_menu_and_cancel_commands_clear_session(self):
        from telebot.asyncio_handler_backends import ContinueHandling
        for command in ('/menu', '/admin'):
            self.console.store.set_session(ADMIN, 'bcast_text', TARGET, {})
            result = await self.console.cancel_on_command(msg(ADMIN, command))
            self.assertIsInstance(result, ContinueHandling)
            self.assertIsNone(self.console.store.peek_session(ADMIN))
        self.console.store.set_session(ADMIN, 'pro_date', TARGET, {})
        await self.console.cancel_command(msg(ADMIN, '/cancel'))
        self.assertIsNone(self.console.store.peek_session(ADMIN))
        self.assertIn('Ввод отменён', self.bot.send_message.await_args.args[1])

    async def test_non_admin_callback_does_not_clear_admin_session(self):
        self.console.store.set_session(ADMIN, 'bcast_text', TARGET, {})
        await self.console.cancel_on_callback(
            SimpleNamespace(id='cb', data='ny:menu', from_user=SimpleNamespace(id=OTHER),
                            message=SimpleNamespace(chat=SimpleNamespace(id=OTHER, type='private')))
        )
        self.assertIsNotNone(self.console.store.peek_session(ADMIN))

    async def test_invalid_input_keeps_session_only_while_in_scenario(self):
        self.console.store.set_session(ADMIN, 'pro_date', TARGET, {})
        await self.console.handle_text(msg(ADMIN, 'not-a-date'))
        self.assertIsNotNone(self.console.store.peek_session(ADMIN))
        await self.console.cancel_on_command(msg(ADMIN, '/menu'))
        self.assertIsNone(self.console.store.peek_session(ADMIN))

    async def test_read_only_screens_smoke(self):
        for data, needle in (
            ('adm:home', 'Админка'),
            ('adm:ops', 'Очереди'),
            ('adm:access', 'Доступы'),
            ('adm:pay:0', 'Платежи'),
            ('adm:hist:0:0', 'История'),
            ('adm:bcast', 'Рассылка'),
        ):
            await self.console.handle_callback(call(data))
            text = self.bot.send_message.await_args.args[1]
            self.assertIn(needle, text, data)

    async def test_broadcast_wizard_start_progress_and_view(self):
        job = self.console.broadcast.create_draft(ADMIN)
        self.console.broadcast.update_text(job['id'], 'Привет')
        await self.console.handle_callback(call(f"adm:bcast:d:{job['id']}"))
        draft_text = self.bot.send_message.await_args.args[1]
        self.assertIn('Черновик', draft_text)
        await self.console.handle_callback(call(f"adm:bcast:audmenu:{job['id']}"))
        await self.console.handle_callback(call(f"adm:bcast:aud:{job['id']}:all"))
        await self.console.handle_callback(call(f"adm:bcast:start:{job['id']}"))
        keyboard = self.bot.send_message.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
        go = next(button['callback_data'] for row in keyboard for button in row
                  if button.get('callback_data', '').startswith('adm:bcast:go:'))
        await self.console.handle_callback(call(go))
        self.assertEqual(self.console.broadcast.get(job['id'])['status'], 'running')
        await self.console.broadcast.deliver_one()
        await self.console.handle_callback(call(f"adm:bcast:view:{job['id']}"))
        progress = self.bot.send_message.await_args.args[1]
        self.assertIn('Отправлено', progress)
        self.assertIn('1', progress)

    async def test_purchase_order_view_is_read_only(self):
        order_id = 'a' * 32
        self.db.execute(
            'INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,'
            "created_at,terms_version,status) VALUES(?,?,?,?,?,?,?,?,'paid')",
            (order_id, TARGET, 'cryptobot', '149', 'RUB', PERIOD_SECONDS, int(time.time()), 'test'),
        )
        self.db.commit()
        await self.console.handle_callback(call(f'adm:pay:o:{order_id}'))
        text = self.bot.send_message.await_args.args[1]
        self.assertIn(order_id, text)
        self.assertIn('cryptobot', text)
