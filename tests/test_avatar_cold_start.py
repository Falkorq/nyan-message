"""Avatar cold-start, multi-account fallback and card failure semantics."""
import asyncio
import sqlite3
import time
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from business_tools.avatars import AvatarCache
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from release_support import Harness
from test_webapp import signed, TOKEN

JPEG = b"\xff\xd8\xffavatar"


def png():
    image = BytesIO()
    Image.new("RGB", (64, 64), "red").save(image, format="PNG")
    return image.getvalue()


class AvatarCacheRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.bot = SimpleNamespace(
            get_user_profile_photos=AsyncMock(return_value=SimpleNamespace(photos=[])),
            get_file=AsyncMock(return_value=SimpleNamespace(file_path="photo", file_size=16)),
            download_file=AsyncMock(return_value=JPEG),
        )
        self.cache = AvatarCache(self.bot, self.h.db, job_interval=0, clock=lambda: self.h.now
                                 if hasattr(self.h, "now") else time.time())
        await self.cache.start()

    async def asyncTearDown(self):
        await self.cache.close()

    def test_missing_cache_row_is_retryable_not_an_infinite_pending_state(self):
        self.cache.worker = object()
        self.assertEqual(self.cache.state(100, 999), "retry")
        self.cache.worker = None
        self.assertEqual(self.cache.state(100, 999), "busy")

    async def test_first_request_transient_error_then_success(self):
        self.bot.get_user_profile_photos.side_effect = TimeoutError("synthetic")
        self.assertEqual(self.cache.request(1, 100, 200, "")[0], "pending")
        await asyncio.wait_for(self.cache.queue.join(), 2)
        self.assertEqual(self.cache.request(1, 100, 200, "")[0], "retry")
        self.bot.get_user_profile_photos.side_effect = None
        self.bot.get_user_profile_photos.return_value = SimpleNamespace(
            photos=[[SimpleNamespace(width=64, height=64, file_size=16, file_id="small")]])
        self.h.now = time.time() + 31
        self.assertEqual(self.cache.request(1, 100, 200, "")[0], "pending")
        await asyncio.wait_for(self.cache.queue.join(), 2)
        self.assertEqual(self.cache.request(1, 100, 200, "")[:2], ("ready", JPEG))

    async def test_two_parallel_consumers_share_one_download(self):
        gate = asyncio.Event()

        async def slow(*args, **kwargs):
            await gate.wait()
            return SimpleNamespace(photos=[[SimpleNamespace(width=64, height=64,
                                                             file_size=16, file_id="small")]])
        self.bot.get_user_profile_photos.side_effect = slow
        self.assertEqual(self.cache.request(1, 100, 200, "")[0], "pending")
        self.assertEqual(self.cache.request(1, 100, 200, "")[0], "pending")
        gate.set()
        await asyncio.wait_for(self.cache.queue.join(), 2)
        self.assertEqual(self.bot.get_user_profile_photos.await_count, 1)
        self.assertEqual(self.cache.request(1, 100, 200, "")[:2], ("ready", JPEG))

    async def test_combined_chat_can_use_another_owned_accounts_cached_photo(self):
        self.h.routes[101] = 1
        self.h.product.ensure(101, 1)
        self.h.repo.record_message(
            "c2", 101, 1, 1,
            dict(chat_id=200, chat_name="Same contact", sender_id=200,
                 type="text", text="synthetic", sent_at=int(time.time()), metadata={}))
        photo = png()
        self.cache._save((101, 200), photo, 86400)
        result = self.cache.request_any(1, 100, 200, "", [101])
        self.assertEqual(result[0], "ready")
        self.assertEqual(result[1], photo)

    async def test_request_any_does_not_use_an_account_that_does_not_know_the_chat(self):
        self.h.routes[101] = 1
        self.h.product.ensure(101, 1)
        self.cache._save((101, 999), png(), 86400)
        result = self.cache.request_any(1, 100, 200, "", [101])
        self.assertNotEqual(result[0], "ready")


class AvatarEndpointRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        self.h.routes[101] = 1
        self.h.product.ensure(101, 1)
        for account, connection in ((100, "c"), (101, "c2")):
            self.h.repo.record_message(
                connection, account, 1, 1,
                dict(chat_id=200, chat_name="Same contact", sender_id=200,
                     type="text", text="synthetic", sent_at=int(time.time()),
                     metadata={}))
        self.cache = AvatarCache(None, self.h.db, job_interval=0)
        self.cache._save((101, 200), png(), 86400)
        self.client = TestClient(TestServer(create_app(
            TOKEN, self.h.repo,
            BusinessToolsService(None, self.h.repo, None, {}),
            self.h.routes, self.cache)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def get(self, path, actor=100):
        return await self.client.get(path, headers={"Authorization": "tma " + signed(actor)})

    async def test_endpoint_uses_owned_alternate_account_and_rejects_foreign_account(self):
        response = await self.get("/api/avatars/200?account=100&accounts=100,101")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["X-Avatar-State"], "ready")
        self.assertEqual(await response.read(), png())
        foreign = await self.get("/api/avatars/200?account=100&accounts=300")
        self.assertEqual(foreign.status, 400)

    async def test_endpoint_rejects_an_unknown_chat(self):
        response = await self.get("/api/avatars/999?account=100&accounts=100,101")
        self.assertEqual(response.status, 404)

    async def test_pending_and_temporary_states_are_not_cached_as_absent(self):
        for result, status, retry_after in (("pending", 202, "3"), ("retry", 429, "10")):
            with patch.object(self.cache, "request_any", return_value=(result, None, None, result)):
                response = await self.get("/api/avatars/200?account=100&accounts=100,101")
            self.assertEqual(response.status, status)
            self.assertEqual(response.headers["X-Avatar-State"], result)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["Vary"], "Authorization, Cookie")
            self.assertEqual(response.headers["Retry-After"], retry_after)


class CardFailureSemanticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)
        for index in range(3):
            self.h.repo.record_message(
                "c", 100, 1, index + 1,
                dict(chat_id=200 + index, chat_name=f"Contact {index}",
                     sender_id=200 + index, type="text", text="synthetic",
                     sent_at=int(time.time()) - 1, metadata={}))
        self.bot = SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(
            username="SyntheticNyanBot")), send_photo=AsyncMock())
        self.cache = AvatarCache(self.bot, self.h.db, job_interval=0)
        self.client = TestClient(TestServer(create_app(
            TOKEN, self.h.repo,
            BusinessToolsService(self.bot, self.h.repo, None, {}),
            self.h.routes, self.cache)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_partial_failure_is_not_reported_as_telegram_absence(self):
        photos = {(100, 200): png()}
        with patch.object(self.cache, "collect", AsyncMock(
                return_value=(photos, 0, 1, 2))):
            response = await self.client.post(
                "/api/cards/preview?period=all",
                json={"template": "summary"},
                headers={"Authorization": "tma " + signed(100)})
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["X-Card-Missing-Avatars"], "1")
        self.assertEqual(response.headers["X-Card-Failed-Avatars"], "2")
        self.assertIn("X-Card-Token", response.headers)
        await response.read()
