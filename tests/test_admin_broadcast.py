"""Broadcast audience, dedupe, retry and restart tests without Telegram."""
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


from access_control import AccessManager
from admin_broadcast import BroadcastService
from admin_store import AdminStore
from billing import Billing
from growth import Growth
from memberships import Memberships
from telebot.asyncio_helper import ApiTelegramException

NOW = 1_800_000_000
DAY = 86400
OPERATOR = 99


class BroadcastTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.routes = {10: 1, 11: 1, 2: 2, 3: 3, 4: 4}
        self.access = AccessManager(self.db, self.routes, {}, set(self.routes))
        self.members = Memberships(self.db)
        self.billing = Billing(self.members, self.routes)
        self.growth = Growth(self.db, self.routes, {OPERATOR}, (), 'SyntheticBot')
        for actor, name in ((10, 'one'), (2, 'two'), (3, 'three'), (4, 'four')):
            self.growth.start(actor, '', f'start:{actor}', username=name,
                              display_name=name.title(), now=NOW)
        self.db.execute('UPDATE growth_users SET registered_at=?,legacy=0 '
                        'WHERE user_id IN (1,2,3,4)', (NOW,))
        self.db.commit()
        self.store = AdminStore(self.db)
        self.bot = SimpleNamespace(send_message=AsyncMock(
            return_value=SimpleNamespace(message_id=777)))
        self.service = BroadcastService(self.db, self.routes, self.growth,
                                        self.members, self.store, self.bot)

    def draft(self, text='Привет', audience='all'):
        job = self.service.create_draft(OPERATOR, now=NOW)
        self.service.update_text(job['id'], text, now=NOW)
        self.service.set_audience(job['id'], audience, now=NOW)
        return job['id']

    def test_audience_deduplicates_owner_routes_and_skips_blocked(self):
        self.assertEqual([r['user_id'] for r in self.service.candidates('all', NOW)],
                         [1, 2, 3, 4])
        self.db.execute('INSERT INTO blocked_accounts VALUES(3,?)', (NOW,))
        self.db.execute('INSERT INTO broadcast_optouts VALUES(4,?,?)', ('manual', NOW))
        self.db.commit()
        self.assertEqual([r['user_id'] for r in self.service.candidates('all', NOW)], [1, 2])

    def test_pro_filter_and_paid_filter(self):
        self.db.execute('INSERT INTO memberships(owner_id,pro_until) VALUES(2,?)', (NOW + DAY,))
        self.db.execute(
            'INSERT INTO purchase_orders(id,owner_id,provider,amount,currency,period_seconds,'
            "created_at,terms_version,credited_at) VALUES('p',3,'cryptobot','149','RUB',?,?, 't',?)",
            (30 * DAY, NOW, NOW),
        )
        self.db.commit()
        self.assertEqual([r['user_id'] for r in self.service.candidates('pro', NOW)], [2])
        self.assertEqual([r['user_id'] for r in self.service.candidates('buyers', NOW)], [3])

    async def test_start_snapshot_and_pause_resume_cancel(self):
        job_id = self.draft()
        job = self.service.start(job_id, OPERATOR, request_id='start-1', now=NOW)
        self.assertEqual(job['status'], 'running')
        self.assertEqual(job['total'], 4)
        self.service.pause(job_id, OPERATOR, request_id='pause-1', now=NOW)
        self.assertIsNone(self.service.claim(NOW))
        self.service.resume(job_id, OPERATOR, request_id='resume-1', now=NOW)
        item = self.service.claim(NOW)
        self.assertEqual(item['owner_id'], 1)
        self.service._set_state(item, 'sent', None, 0, 777, now=NOW)
        self.service.cancel(job_id, OPERATOR, request_id='cancel-1', now=NOW)
        self.assertEqual(self.service.get(job_id)['status'], 'cancelled')
        counts = self.service.counts(job_id)
        self.assertEqual(counts['skipped'], 3)
        self.assertEqual(counts['sent'], 1)

    async def test_successful_delivery_and_429_retry(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-2', now=NOW)
        self.assertTrue(await self.service.deliver_one(now=NOW))
        self.assertEqual(self.service.counts(job_id)['sent'], 1)
        self.assertEqual(self.bot.send_message.await_args.kwargs, {})
        self.bot.send_message.side_effect = ApiTelegramException(
            'sendMessage', None,
            {'error_code': 429, 'description': 'synthetic',
             'parameters': {'retry_after': 120}},
        )
        await self.service.deliver_one(now=NOW + 1)
        counts = self.service.counts(job_id)
        self.assertEqual(counts['retry'], 1)
        retry_row = self.db.execute(
            "SELECT retry_at FROM broadcast_recipients WHERE state='retry'"
        ).fetchone()
        self.assertEqual(retry_row['retry_at'], NOW + 1 + 120)
        self.bot.send_message.side_effect = None
        await self.service.deliver_one(now=NOW + 121)
        self.assertEqual(self.service.counts(job_id)['sent'], 2)

    async def test_ambiguous_send_is_not_retried_and_can_be_retried_explicitly(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-3', now=NOW)
        self.bot.send_message.side_effect = TimeoutError()
        await self.service.deliver_one(now=NOW)
        self.assertEqual(self.service.counts(job_id)['unknown'], 1)
        self.bot.send_message.side_effect = None
        await self.service.deliver_one(now=NOW + 1)
        self.assertEqual(self.service.counts(job_id)['unknown'], 1)
        self.assertEqual(self.service.counts(job_id)['sent'], 1)
        self.service.retry(job_id, 'unknown', OPERATOR, request_id='retry-1', now=NOW + 2)
        self.assertEqual(self.service.counts(job_id)['pending'], 3)
        await self.service.deliver_one(now=NOW + 3)
        self.assertEqual(self.service.counts(job_id)['sent'], 2)

    async def test_recover_marks_sending_unknown_and_finishes_job(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-4', now=NOW)
        self.db.execute(
            "UPDATE broadcast_recipients SET state='sent' WHERE job_id=? AND owner_id IN (1,2,3)",
            (job_id,),
        )
        self.db.execute(
            "UPDATE broadcast_recipients SET state='sending' WHERE job_id=? AND owner_id=4",
            (job_id,),
        )
        self.db.commit()
        self.service.recover(now=NOW + 5)
        counts = self.service.counts(job_id)
        self.assertEqual(counts['unknown'], 1)
        self.assertEqual(self.service.get(job_id)['status'], 'done')

    async def test_optout_after_start_skips_every_recipient(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-op', now=NOW)
        for owner in (1, 2, 3, 4):
            self.service.add_optout(owner, 'after queue start')
        for _ in range(4):
            await self.service.deliver_one(now=NOW)
        self.assertEqual(self.bot.send_message.await_count, 0)
        counts = self.service.counts(job_id)
        self.assertEqual(counts['sent'], 0)
        self.assertEqual(counts['skipped'], 4)

    async def test_blocked_erased_revoked_and_optout_are_skipped_before_send(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-elig', now=NOW)
        self.db.execute('INSERT INTO blocked_accounts VALUES(1,?)', (NOW,))
        self.db.execute('UPDATE growth_users SET erased_at=? WHERE user_id=2', (NOW,))
        self.routes.pop(3)
        self.service.add_optout(4, 'manual')
        self.db.commit()
        for _ in range(4):
            await self.service.deliver_one(now=NOW)
        self.assertEqual(self.bot.send_message.await_count, 0)
        self.assertEqual(self.service.counts(job_id)['skipped'], 4)

    async def test_optout_while_paused_is_skipped_after_resume(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-pause', now=NOW)
        self.service.pause(job_id, OPERATOR, request_id='pause-opt', now=NOW)
        for owner in (1, 2, 3, 4):
            self.service.add_optout(owner, 'during pause')
        self.service.resume(job_id, OPERATOR, request_id='resume-opt', now=NOW)
        for _ in range(4):
            await self.service.deliver_one(now=NOW)
        self.assertEqual(self.bot.send_message.await_count, 0)
        self.assertEqual(self.service.counts(job_id)['skipped'], 4)

    async def test_optout_before_retry_never_reenables_send(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-retry-opt', now=NOW)
        self.bot.send_message.side_effect = TimeoutError()
        await self.service.deliver_one(now=NOW)
        self.bot.send_message.side_effect = None
        self.service.add_optout(1, 'after ambiguous send')
        self.service.retry(job_id, 'unknown', OPERATOR, request_id='retry-opt', now=NOW + 1)
        await self.service.deliver_one(now=NOW + 2)
        self.assertEqual(self.bot.send_message.await_count, 1)
        row = self.db.execute(
            'SELECT state FROM broadcast_recipients WHERE job_id=? AND owner_id=1', (job_id,)
        ).fetchone()
        self.assertEqual(row['state'], 'skipped')

    async def test_recover_uses_only_global_429_cooldown(self):
        job_id = self.draft()
        self.service.start(job_id, OPERATOR, request_id='start-cooldown', now=NOW)
        self.db.execute(
            "UPDATE broadcast_recipients SET state='retry',retry_at=? "
            'WHERE job_id=? AND owner_id=1', (NOW + 10000, job_id)
        )
        self.db.commit()
        self.service._save_global_retry(NOW + 120)
        self.service.recover(now=NOW)
        self.assertEqual(self.service.retry_after, NOW + 120)
        self.bot.send_message.side_effect = ApiTelegramException(
            'sendMessage', None,
            {'error_code': 429, 'description': 'synthetic',
             'parameters': {'retry_after': 90}},
        )
        await self.service.deliver_one(now=NOW + 121)
        persisted = self.db.execute(
            'SELECT retry_after FROM broadcast_runtime WHERE id=1'
        ).fetchone()[0]
        self.assertGreaterEqual(persisted, NOW + 121 + 90)
        restarted = BroadcastService(self.db, self.routes, self.growth,
                                     self.members, self.store, self.bot)
        restarted.recover(now=NOW + 121)
        self.assertGreaterEqual(restarted.retry_after, NOW + 121 + 90)

    async def test_text_and_audience_validation(self):
        job_id = self.draft()
        with self.assertRaises(ValueError):
            self.service.update_text(job_id, '')
        with self.assertRaises(ValueError):
            self.service.update_text(job_id, 'x' * 3501)
        with self.assertRaises(ValueError):
            self.service.update_text(job_id, '😀' * 1800)
        with self.assertRaises(ValueError):
            self.service.set_audience(job_id, 'everyone')
        empty = self.service.create_draft(OPERATOR, now=NOW)
        with self.assertRaises(ValueError):
            self.service.start(empty['id'], OPERATOR, request_id='start-5', now=NOW)
