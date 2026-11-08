import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from telebot.asyncio_helper import ApiTelegramException
from notification_capabilities import probe
from notification_health import report_drops,silence_note
from release_support import Harness


class NotificationHealthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.h.db.execute('CREATE TABLE IF NOT EXISTS notification_drops(recipient_id INTEGER PRIMARY KEY,count INTEGER NOT NULL,last_at INTEGER NOT NULL)')

    async def test_daily_drop_notice_counts_only_new_losses(self):
        h=self.h
        h.db.execute('INSERT INTO notification_drops(recipient_id,count,last_at) VALUES(1,3,1)')
        with patch('notification_health.time.time',return_value=100000):
            await report_drops(h.db,h.bot,h.routes)
            h.db.execute('UPDATE notification_drops SET count=5')
            await report_drops(h.db,h.bot,h.routes)
        self.assertEqual(h.bot.send_message.await_count,1)
        self.assertIn('3 уведомления',h.bot.send_message.await_args.args[1])
        with patch('notification_health.time.time',return_value=186400):
            await report_drops(h.db,h.bot,h.routes)
        self.assertEqual(h.bot.send_message.await_count,2)
        self.assertIn('2 уведомления',h.bot.send_message.await_args.args[1])

    async def test_ambiguous_drop_send_does_not_spam_retries(self):
        h=self.h;h.bot.send_message.side_effect=TimeoutError('synthetic')
        h.db.execute('INSERT INTO notification_drops(recipient_id,count,last_at) VALUES(1,2,1)')
        await report_drops(h.db,h.bot,h.routes);await report_drops(h.db,h.bot,h.routes)
        h.bot.send_message.assert_awaited_once()

    async def test_drop_warning_respects_pause_without_losing_pending_count(self):
        h=self.h
        h.db.execute('INSERT INTO notification_drops(recipient_id,count,last_at) VALUES(1,3,1)')
        h.db.execute('INSERT INTO notification_preferences(owner_id,paused) VALUES(1,1)')
        await report_drops(h.db,h.bot,h.routes)
        h.bot.send_message.assert_not_awaited()
        self.assertEqual(h.db.execute('SELECT reported_count FROM notification_drops WHERE recipient_id=1').fetchone()[0],0)
        h.db.execute('UPDATE notification_preferences SET paused=0 WHERE owner_id=1')
        await report_drops(h.db,h.bot,h.routes)
        h.bot.send_message.assert_awaited_once()
        self.assertIn('3 уведомления',h.bot.send_message.await_args.args[1])

    async def test_probe_is_quiet_and_cleans_up_own_message(self):
        h=self.h;h.bot.delete_message=AsyncMock()
        h.bot.send_message.return_value=SimpleNamespace(message_id=42,entities=[SimpleNamespace(type='custom_emoji')])
        await probe(h.bot,h.db,1)
        self.assertTrue(h.bot.send_message.await_args.kwargs['disable_notification'])
        h.bot.delete_message.assert_awaited_once_with(1,42)
        self.assertEqual(h.db.execute('SELECT emoji_state FROM notification_capabilities').fetchone()[0],'available')

    async def test_probe_records_rejection_and_transient_uncertainty(self):
        h=self.h
        for error,state in [(ApiTelegramException('synthetic',None,{'error_code':400,'description':'CUSTOM_EMOJI_NOT_ALLOWED'}),'unavailable'),(TimeoutError(),'unknown')]:
            h.bot.send_message.side_effect=error
            await probe(h.bot,h.db,1)
            self.assertEqual(h.db.execute('SELECT emoji_state FROM notification_capabilities').fetchone()[0],state)

    def test_pause_note_does_not_claim_collection_is_running(self):
        h=self.h;h.product.collection(1,False)
        h.db.execute('INSERT INTO notification_preferences(owner_id,paused) VALUES(1,1)')
        note=silence_note(h.db,1)
        self.assertEqual(note,'Уведомления на паузе — поэтому тихо. Включить?')
        self.assertNotIn('сохранение',note.lower())
