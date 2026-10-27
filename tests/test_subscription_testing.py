import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from billing import Billing
from billing_ui import BillingUI
from memberships import Memberships
from test_subscription_ui import TestSubscriptionUI, DEFAULT_TEST_ACCOUNT

TEST = 101
OPERATOR = 100


class SubscriptionTestingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.members = Memberships(self.db, [TEST])
        self.billing = Billing(self.members, {TEST: TEST, OPERATOR: OPERATOR, 200: 200})
        self.bot = SimpleNamespace(send_message=AsyncMock(), answer_callback_query=AsyncMock())
        self.commands, self.callbacks = [], []
        def register(target):
            def decorator(function):
                target.append(function)
                return function
            return decorator
        self.bot.message_handler = lambda **kwargs: register(self.commands)
        self.bot.callback_query_handler = lambda **kwargs: register(self.callbacks)
        self.ui = TestSubscriptionUI(self.bot, self.billing, {OPERATOR}, test_account=TEST)
        self.ui.register()

    async def test_test_account_can_select_free_pro_and_restore_actual_access(self):
        paid_until = int(time.time())+86400
        self.db.execute('UPDATE memberships SET pro_until=? WHERE owner_id=?', (paid_until, TEST))
        self.db.commit()
        self.ui.change(TEST, 'free')
        self.assertFalse(self.members.pro(TEST))
        self.ui.change(TEST, 'pro', 300)
        self.assertTrue(self.members.pro(TEST))
        self.assertTrue(self.members.status(TEST)['test_mode'])
        actual = self.db.execute('SELECT pro_until,complimentary FROM memberships WHERE owner_id=?', (TEST,)).fetchone()
        self.assertEqual(tuple(actual), (paid_until, 1))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0], 0)
        self.ui.change(TEST, 'normal')
        self.assertNotIn('test_mode', self.members.status(TEST))
        self.assertTrue(self.members.pro(TEST))

    async def test_expiry_returns_free_even_with_legacy_complimentary_access(self):
        self.ui.change(TEST, 'pro', 300, now=1000)
        self.assertEqual(self.members.status(TEST, now=1299)['plan'], 'pro')
        self.assertEqual(self.members.status(TEST, now=1300)['plan'], 'free')
        restarted = Memberships(self.db, [TEST])
        self.assertEqual(restarted.status(TEST, now=1301)['plan'], 'free')
        self.ui.change(TEST, 'expire', now=1400)
        self.assertEqual(restarted.status(TEST, now=1400)['plan'], 'free')
        self.assertEqual(restarted.status(TEST, now=1400)['pro_until'], 1399)

    async def test_only_operator_and_fixed_test_account_can_change(self):
        with self.assertRaises(PermissionError):
            self.ui.change(200, 'pro', 86400)
        self.ui.change(OPERATOR, 'pro', 86400)
        self.assertTrue(self.members.pro(TEST))
        self.assertFalse(self.members.pro(OPERATOR))
        self.assertFalse(self.members.pro(200))
        audit = self.db.execute('SELECT actor_id,owner_id FROM membership_test_events').fetchone()
        self.assertEqual(tuple(audit), (OPERATOR, TEST))

    async def test_shared_owner_routing_is_rejected(self):
        self.billing.routes[TEST] = OPERATOR
        with self.assertRaises(ValueError):
            self.ui.change(TEST, 'free')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM membership_test_events').fetchone()[0], 0)

    async def test_disabled_controls_and_invalid_duration_do_not_write(self):
        disabled = TestSubscriptionUI(self.bot, self.billing, {OPERATOR}, test_account=0)
        self.assertFalse(disabled.authorized(OPERATOR))
        self.assertFalse(TestSubscriptionUI(self.bot, self.billing, {OPERATOR}).authorized(OPERATOR))
        with self.assertRaises(PermissionError):
            disabled.change(OPERATOR, 'pro', 300)
        for value in (0, 59, 366*86400, '300', True):
            with self.assertRaises(ValueError):
                self.ui.change(TEST, 'pro', value)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM membership_test_events').fetchone()[0], 0)

    async def test_commands_and_forged_callbacks_check_private_sender(self):
        def msg(actor, text, chat=None, kind='private'):
            return SimpleNamespace(from_user=SimpleNamespace(id=actor),
                chat=SimpleNamespace(id=actor if chat is None else chat, type=kind), text=text)
        await self.commands[0](msg(TEST, '/testsub pro 2'))
        self.assertTrue(self.members.pro(TEST))
        await self.commands[0](msg(TEST, '/testsub free'))
        self.assertFalse(self.members.pro(TEST))
        for actor, chat in [(200, 200), (TEST, 200)]:
            call = SimpleNamespace(from_user=SimpleNamespace(id=actor),
                message=msg(actor, '', chat), data='testsub:pro30', id='forged')
            await self.callbacks[0](call)
        self.assertFalse(self.members.pro(TEST))
        await self.commands[0](msg(TEST, '/testsub minutes 5'))
        self.assertTrue(self.members.pro(TEST))

    async def test_subscription_button_is_hidden_from_regular_users(self):
        ui = BillingUI(self.bot, self.billing)
        ui.test_controls = self.ui
        for actor, expected in [(TEST, True), (OPERATOR, True), (200, False)]:
            await ui.screen(actor)
            keyboard = self.bot.send_message.await_args.kwargs['reply_markup'].to_dict()['inline_keyboard']
            callbacks = [b.get('callback_data') for row in keyboard for b in row]
            self.assertEqual('testsub:menu' in callbacks, expected)
