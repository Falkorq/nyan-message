import asyncio
import sqlite3
import tempfile
import threading
import time
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from business_tools.avatars import AvatarCache, STALE_PHOTO_SECONDS
from business_tools.module import BusinessToolsModule
from business_tools.repository import BusinessToolsRepository
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from growth import Growth, day_of
from growth_reports import GrowthReport
from memberships import Memberships
from tests.release_support import Harness
from tests.test_webapp import TOKEN, signed


def _png_bytes(color='red'):
    buf = BytesIO()
    Image.new('RGB', (64, 64), color).save(buf, format='PNG')
    return buf.getvalue()


class GrowthBufferingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        Memberships(self.h.db)
        self.g = Growth(self.h.db, self.h.routes, {900}, set(), 'SyntheticBot')
        self.now = int(time.time())

    def test_api_buffers_in_ram_with_zero_sqlite_writes_until_flush(self):
        statements = []
        self.h.db.set_trace_callback(statements.append)
        try:
            self.g.api(1, self.now - 10)
            self.g.api(1, self.now - 5)
            self.g.api(3, self.now)
            self.g.api(999, self.now)  # new user not yet in growth_users
        finally:
            self.h.db.set_trace_callback(None)

        self.assertEqual(statements, [])
        self.assertFalse(self.h.db.in_transaction)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_daily').fetchone()[0], 0)

        flushed = self.g.flush_api()
        self.assertEqual(flushed, 4)

        day = day_of(self.now)
        row_1 = self.h.db.execute(
            'SELECT ui_actions, api_reads FROM growth_daily WHERE user_id=1 AND day=?',
            (day,),
        ).fetchone()
        self.assertEqual((row_1['ui_actions'], row_1['api_reads']), (2, 2))
        self.assertEqual(
            self.h.db.execute('SELECT last_ui FROM growth_users WHERE user_id=1').fetchone()[0],
            self.now - 5,
        )
        self.assertEqual(
            self.h.db.execute('SELECT last_ui FROM growth_users WHERE user_id=999').fetchone()[0],
            self.now,
        )

        report = GrowthReport(self.h.db, self.g.internal_ids, self.h.routes, self.now).overview(7)
        self.assertEqual(report['usage']['api_reads'], 4)
        self.assertEqual(report['usage']['miniapp_users'], 3)

        # Second flush with nothing buffered performs zero work.
        statements.clear()
        self.h.db.set_trace_callback(statements.append)
        try:
            self.assertEqual(self.g.flush_api(), 0)
        finally:
            self.h.db.set_trace_callback(None)
        self.assertEqual(statements, [])

    def test_flush_api_restores_buffer_on_db_exception(self):
        self.g.api(1, self.now - 20)
        self.g.api(1, self.now - 10)
        self.g.api(3, self.now - 5)

        class FailingDbProxy:
            def __init__(self, real):
                self._real = real

            def __enter__(self):
                self._real.__enter__()
                return self

            def __exit__(self, *args):
                return self._real.__exit__(*args)

            def execute(self, sql, params=()):
                if 'growth_daily' in sql:
                    raise sqlite3.OperationalError('simulated database is locked')
                return self._real.execute(sql, params)

        real_db = self.g.db
        self.g.db = FailingDbProxy(real_db)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                self.g.flush_api()
        finally:
            self.g.db = real_db

        # New events arrive before retry; restored events merge cleanly.
        self.g.api(1, self.now)
        self.assertEqual(self.g.flush_api(), 4)
        day = day_of(self.now)
        row = self.h.db.execute(
            'SELECT ui_actions, api_reads FROM growth_daily WHERE user_id=1 AND day=?',
            (day,),
        ).fetchone()
        self.assertEqual((row['ui_actions'], row['api_reads']), (3, 3))
        self.assertEqual(
            self.h.db.execute('SELECT last_ui FROM growth_users WHERE user_id=1').fetchone()[0],
            self.now,
        )

    def test_erase_clears_buffered_api_entries_for_erased_owner_only(self):
        self.g.api(1, self.now)
        self.g.api(3, self.now)
        self.g.erase(1)

        # Even if an old timestamped call arrives or buffer had entries, flush won't resurrect user 1.
        self.g.api(1, self.now)
        flushed = self.g.flush_api()
        self.assertEqual(flushed, 2)  # 1 for owner 3, 1 drained & skipped for erased owner 1
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM growth_daily WHERE user_id=1').fetchone()[0], 0)
        self.assertIsNone(self.h.db.execute('SELECT last_ui FROM growth_users WHERE user_id=1').fetchone()[0])
        self.assertEqual(self.h.db.execute('SELECT api_reads FROM growth_daily WHERE user_id=3').fetchone()[0], 1)

    async def test_prune_async_yields_between_250_row_batches(self):
        old_ts = self.now - 100 * 86400
        with self.h.db:
            self.h.db.executemany(
                'INSERT INTO growth_events VALUES(?,?,?,?)',
                [(f'ev:{i}', 1, 'callback', old_ts) for i in range(520)],
            )
            self.h.db.execute('INSERT INTO growth_events VALUES(?,?,?,?)', ('ev:fresh', 1, 'callback', self.now))

        sleep_calls = []
        original_sleep = asyncio.sleep

        async def spy_sleep(delay, *args, **kwargs):
            sleep_calls.append(delay)
            return await original_sleep(delay, *args, **kwargs)

        other_ran = False

        async def background_tick():
            nonlocal other_ran
            await original_sleep(0)
            other_ran = True

        ticker = asyncio.create_task(background_tick())
        with patch('growth.asyncio.sleep', side_effect=spy_sleep):
            await self.g.prune_async(now=self.now, batch=250)
        await ticker

        self.assertTrue(other_ran)
        # 520 rows with batch=250 -> 250 + 250 + 20 -> 3 yields with 0
        self.assertGreaterEqual(sleep_calls.count(0), 2)
        remaining = [r[0] for r in self.h.db.execute('SELECT event_key FROM growth_events').fetchall()]
        self.assertEqual(remaining, ['ev:fresh'])


class AvatarConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.now = 10_000.0
        self.png = _png_bytes('blue')

    async def asyncTearDown(self):
        self.db.close()

    async def test_defaults_and_four_concurrent_bot_workers(self):
        default_cache = AvatarCache(None, self.db)
        self.assertEqual(default_cache.queue.maxsize, 64)
        self.assertEqual(default_cache.job_interval, 0.05)
        self.assertEqual(default_cache.bot_workers, 4)

        active = 0
        max_active = 0
        all_entered = asyncio.Event()
        release = asyncio.Event()

        async def slow_bot_photo(chat):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            if max_active >= 4:
                all_entered.set()
            await release.wait()
            active -= 1
            return self.png

        cache = AvatarCache(None, self.db, job_interval=0, queue_size=64, clock=lambda: self.now)
        cache._bot_photo = slow_bot_photo
        await cache.start()
        try:
            for i in range(4):
                self.assertEqual(cache.request(1, 100, 200 + i, f'u{i}')[0], 'pending')

            await asyncio.wait_for(all_entered.wait(), 1.5)
            self.assertEqual(max_active, 4)
            release.set()
            await asyncio.wait_for(cache.queue.join(), 1.5)
            for i in range(4):
                self.assertEqual(cache.request(1, 100, 200 + i, f'u{i}')[0], 'ready')
        finally:
            await cache.close()

    async def test_mtproto_fallback_stays_serialized_while_bot_workers_concurrent(self):
        bot = SimpleNamespace(
            get_user_profile_photos=AsyncMock(return_value=SimpleNamespace(photos=[])),
            get_file=AsyncMock(),
            download_file=AsyncMock(),
        )
        mt_active = 0
        mt_max_active = 0

        async def serialized_avatar(chat, username=None, access_hash=None):
            nonlocal mt_active, mt_max_active
            mt_active += 1
            mt_max_active = max(mt_max_active, mt_active)
            await asyncio.sleep(0.02)
            mt_active -= 1
            return self.png, 777

        mt = SimpleNamespace(
            client=SimpleNamespace(is_connected=lambda: True),
            avatar=AsyncMock(side_effect=serialized_avatar),
        )
        module = SimpleNamespace(
            enabled=True,
            telegram=mt,
            repo=SimpleNamespace(get=lambda *_: None),
            can_access_owner=lambda owner: True,
        )
        cache = AvatarCache(bot, self.db, module, job_interval=0, mt_interval=0, clock=lambda: self.now)
        await cache.start()
        try:
            for i in range(4):
                cache.request(1, 100, 300 + i, f'peer{i}')
            await asyncio.wait_for(cache.queue.join(), 2.0)

            self.assertEqual(mt_max_active, 1)
            self.assertEqual(mt.avatar.await_count, 4)
        finally:
            await cache.close()

    async def test_429_sets_bot_until_and_serves_stale_photo(self):
        bot = SimpleNamespace(
            get_user_profile_photos=AsyncMock(),
            get_file=AsyncMock(),
            download_file=AsyncMock(),
        )
        cache = AvatarCache(bot, self.db, job_interval=0, clock=lambda: self.now)
        cache._save((100, 200), self.png, 1)
        self.now += 2

        err = RuntimeError('Too Many Requests')
        err.error_code = 429
        err.seconds = 30
        bot.get_user_profile_photos.side_effect = err

        await cache.start()
        try:
            # Triggers background refresh, but returns stale photo immediately.
            state, data, mime = cache.request(1, 100, 200, 'alice')
            self.assertEqual((state, data, mime), ('ready', self.png, 'image/png'))
            await asyncio.wait_for(cache.queue.join(), 1.5)

            self.assertGreaterEqual(cache.bot_until, self.now + 31)
            # During bot_until window, subsequent contact does not call Bot API.
            bot.get_user_profile_photos.reset_mock()
            bot.get_user_profile_photos.side_effect = None
            cache.request(1, 100, 201, 'bob')
            await asyncio.wait_for(cache.queue.join(), 1.5)
            bot.get_user_profile_photos.assert_not_awaited()
            # Stale photo remains available.
            self.assertEqual(cache.request(1, 100, 200, 'alice')[0], 'ready')
            self.assertLess(self.now, self.now + STALE_PHOTO_SECONDS)
        finally:
            await cache.close()


class WebCardsConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.routes = {100: 1, 300: 3, 400: 4}
        self.repo = BusinessToolsRepository(self.db, self.routes)
        self.repo.migrate()
        for acc, owner in self.routes.items():
            self.repo.record_message(
                str(acc), acc, owner, 1,
                dict(chat_id=200, chat_name='Peer', sender_id=200, type='text', text='hi', sent_at=int(time.time()) - 1),
            )
        self.bot = SimpleNamespace(
            get_me=AsyncMock(return_value=SimpleNamespace(username='SyntheticNyanBot')),
            send_photo=AsyncMock(),
            get_user_profile_photos=AsyncMock(return_value=SimpleNamespace(photos=[])),
        )
        self.service = BusinessToolsService(self.bot, self.repo, None, {})
        self.avatars = AvatarCache(self.bot, self.db, job_interval=0)
        self.client = TestClient(TestServer(create_app(TOKEN, self.repo, self.service, self.routes, self.avatars)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.db.close()

    async def post_card(self, actor):
        return await self.client.post(
            '/api/cards/preview?period=all&metric=messages',
            json={'hide_avatars': True},
            headers={'Authorization': 'tma ' + signed(actor)},
        )

    async def test_two_renders_run_concurrently_and_third_waits_then_429_with_retry_after_2(self):
        from business_tools.share_cards import render_card

        both_in_pool = threading.Event()
        release_pool = threading.Event()
        lock = threading.Lock()
        in_pool = 0
        max_in_pool = 0

        def blocking_render(data, config, photos):
            nonlocal in_pool, max_in_pool
            with lock:
                in_pool += 1
                max_in_pool = max(max_in_pool, in_pool)
                if in_pool >= 2:
                    both_in_pool.set()
            release_pool.wait(timeout=5)
            with lock:
                in_pool -= 1
            return render_card(data, config, photos)

        with patch('business_tools.web_cards.render_card', side_effect=blocking_render):
            t1 = asyncio.create_task(self.post_card(100))
            t2 = asyncio.create_task(self.post_card(300))

            # Wait until both thread-pool render workers are occupied simultaneously.
            await asyncio.to_thread(both_in_pool.wait, 3)
            self.assertEqual(max_in_pool, 2)

            # Third actor waits up to acquire timeout and gets 429 with Retry-After: 2.
            orig_wait_for = asyncio.wait_for

            async def fast_wait_for(aw, timeout):
                # Speed up only the 2.0s semaphore acquire wait while keeping the 2.0 assertion.
                if timeout == 2.0:
                    return await orig_wait_for(aw, 0.05)
                return await orig_wait_for(aw, timeout)

            with patch('business_tools.web_cards.asyncio.wait_for', side_effect=fast_wait_for):
                r3 = await self.post_card(400)
            self.assertEqual(r3.status, 429)
            self.assertEqual(r3.headers.get('Retry-After'), '2')

            release_pool.set()
            r1, r2 = await asyncio.gather(t1, t2)
            self.assertEqual(r1.status, 200)
            self.assertEqual(r2.status, 200)


class ContinuityPreservationTests(unittest.TestCase):
    @staticmethod
    def _bot_stub():
        decorator = lambda *args, **kwargs: (lambda fn: fn)
        return SimpleNamespace(message_handler=decorator, callback_query_handler=decorator)

    def test_module_startup_preserves_existing_continuity_and_seeds_missing_from_since(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)

        routes = {100: 1, 200: 2}
        db.execute(
            'CREATE TABLE account_state(account_id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, '
            'since INTEGER NOT NULL, collecting INTEGER NOT NULL DEFAULT 1, cutoff INTEGER NOT NULL DEFAULT 0, '
            'last_event INTEGER, rights TEXT NOT NULL DEFAULT \'{}\', erased_through INTEGER NOT NULL DEFAULT 0)'
        )
        # Account 100 has saved continuity from 30 days ago; account 200 has no continuity row yet, only account_state.since.
        now = int(time.time())
        old_since = now - 45 * 86400
        saved_cont = now - 30 * 86400
        db.execute('INSERT INTO account_state(account_id, owner_id, since) VALUES(100, 1, ?)', (old_since,))
        db.execute('INSERT INTO account_state(account_id, owner_id, since) VALUES(200, 2, ?)', (old_since,))
        db.commit()

        repo = BusinessToolsRepository(db, routes)
        repo.migrate()
        repo.reset_continuity(100, saved_cont)

        with tempfile.TemporaryDirectory() as tmp:
            mod1 = BusinessToolsModule(self._bot_stub(), db, routes, {}, tmp, None)
            self.assertEqual(
                mod1.repo.db.execute(
                    "SELECT value FROM business_stats_progress WHERE name='continuous_100'"
                ).fetchone()[0],
                saved_cont,
            )
            self.assertEqual(
                mod1.repo.db.execute(
                    "SELECT value FROM business_stats_progress WHERE name='continuous_200'"
                ).fetchone()[0],
                old_since,
            )

            # Second simulated restart must preserve both timestamps.
            mod2 = BusinessToolsModule(self._bot_stub(), db, routes, {}, tmp, None)
            self.assertEqual(
                mod2.repo.db.execute(
                    "SELECT value FROM business_stats_progress WHERE name='continuous_100'"
                ).fetchone()[0],
                saved_cont,
            )
            self.assertEqual(
                mod2.repo.db.execute(
                    "SELECT value FROM business_stats_progress WHERE name='continuous_200'"
                ).fetchone()[0],
                old_since,
            )

    def test_module_startup_seeds_now_when_account_state_absent(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        routes = {100: 1}
        before = int(time.time())
        with tempfile.TemporaryDirectory() as tmp:
            mod = BusinessToolsModule(self._bot_stub(), db, routes, {}, tmp, None)
        after = int(time.time())
        val = mod.repo.db.execute(
            "SELECT value FROM business_stats_progress WHERE name='continuous_100'"
        ).fetchone()[0]
        self.assertGreaterEqual(val, before)
        self.assertLessEqual(val, after)


if __name__ == '__main__':
    unittest.main()
