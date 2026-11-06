import asyncio
from pathlib import Path
import signal
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from handler_errors import InteractiveBot
from shutdown_signals import run_with_signals
from startup_config import preflight


class PreflightTests(unittest.TestCase):
    def test_all_missing_names_reported_without_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit) as caught:
                preflight(Path(tmp) / '.env', {})
            for key in ('BOT_TOKEN', 'BOT_USERNAME', 'MY_CHAT_ID', 'MY_ACCOUNT_IDS', 'MESSAGE_ENCRYPTION_KEY'):
                self.assertIn(key, str(caught.exception))

    def test_cipher_key_must_be_in_file_and_username_has_no_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '.env'
            env = dict(BOT_TOKEN='secret', MY_CHAT_ID='1', MY_ACCOUNT_IDS='1',
                       BOT_USERNAME='@my_bot', MESSAGE_ENCRYPTION_KEY='process-only')
            with self.assertRaisesRegex(SystemExit, 'MESSAGE_ENCRYPTION_KEY'):
                preflight(path, env)
            path.write_text('MESSAGE_ENCRYPTION_KEY=synthetic\n', encoding='utf-8')
            self.assertEqual(preflight(path, env), 'my_bot')
            env['BOT_USERNAME'] = 'https://t.me/foreign'
            with self.assertRaisesRegex(SystemExit, 'BOT_USERNAME'):
                preflight(path, env)


class HandlerSafetyTests(unittest.IsolatedAsyncioTestCase):
    def bot(self):
        bot = InteractiveBot('123456:synthetic-token')
        bot.send_message = AsyncMock()
        bot.answer_callback_query = AsyncMock()
        return bot

    def event(self):
        return SimpleNamespace(id='cb', from_user=SimpleNamespace(id=123),
            chat=SimpleNamespace(id=123, type='private'))

    async def test_command_failure_is_visible_and_logged(self):
        bot = self.bot()
        @bot.message_handler(commands=['test'])
        async def command(message):
            raise RuntimeError('synthetic failure')
        with self.assertLogs('handler_errors', level='ERROR') as logs:
            await bot.message_handlers[0]['function'](self.event())
        self.assertIn('Traceback', '\n'.join(logs.output))
        self.assertIn('попробуй ещё раз', bot.send_message.await_args.args[1])
        self.assertIn('https://t.me/', str(bot.send_message.await_args.kwargs['reply_markup'].to_dict()))

    async def test_callback_failure_and_group_privacy(self):
        bot = self.bot()
        @bot.callback_query_handler(func=lambda call: True)
        async def callback(call):
            raise RuntimeError('synthetic failure')
        event = self.event()
        event.message = SimpleNamespace(chat=event.chat)
        with self.assertLogs('handler_errors'):
            await bot.callback_query_handlers[0]['function'](event)
        bot.answer_callback_query.assert_awaited_once()
        bot.send_message.reset_mock()
        event.message.chat.type = 'group'
        with self.assertLogs('handler_errors'):
            await bot.callback_query_handlers[0]['function'](event)
        bot.send_message.assert_not_awaited()

    async def test_receipt_errors_still_propagate(self):
        bot = self.bot()
        @bot.message_handler(content_types=['successful_payment'])
        async def receipt(message):
            raise RuntimeError('must retry')
        with self.assertRaisesRegex(RuntimeError, 'must retry'):
            await bot.message_handlers[0]['function'](self.event())

    async def test_sigterm_finishes_cleanup_and_restores_handlers(self):
        ready, closed = asyncio.Event(), asyncio.Event()
        previous = signal.getsignal(signal.SIGTERM)
        async def main():
            try:
                ready.set()
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                closed.set()
        running = asyncio.create_task(run_with_signals(main))
        await ready.wait()
        handler = signal.getsignal(signal.SIGTERM)
        handler(signal.SIGTERM, None)
        handler(signal.SIGTERM, None)
        await asyncio.wait_for(running, 2)
        self.assertTrue(closed.is_set())
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
