import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from public_ui import PublicUI
from billing_ui import BillingUI
from billing import Billing
from memberships import Memberships
from release_support import Harness


class BillingNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_callback_edits_existing_menu_instead_of_adding_new_messages(self):
        h = Harness()
        self.addCleanup(h.close)
        members = Memberships(h.db)
        bot = h.bot
        bot.answer_callback_query = AsyncMock()
        bot.edit_message_media = AsyncMock()
        bot.edit_message_caption = AsyncMock()
        callbacks = []
        def register(function):
            callbacks.append(function)
            return function
        bot.callback_query_handler = lambda **kwargs: register
        bot.message_handler = lambda **kwargs: lambda function: function
        ui = BillingUI(bot, Billing(members, h.routes))
        ui.renderer = PublicUI(bot, h.db, h.routes, {}, h.product, h.inbox, None, None, None)
        ui.register()
        call = SimpleNamespace(id='callback', from_user=SimpleNamespace(id=100), data='bill:features',
            message=SimpleNamespace(chat=SimpleNamespace(id=100, type='private'), message_id=10,
                                    photo=[SimpleNamespace(file_id='synthetic-photo')]))
        await callbacks[0](call)
        self.assertEqual(bot.edit_message_media.await_count + bot.edit_message_caption.await_count, 1)
        bot.send_message.assert_not_awaited()
        bot.send_photo.assert_not_awaited()
