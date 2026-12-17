"""Regression tests for the logical archive feed (no live Telegram, temp DB only)."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

import business_tools.archive_feed as archive_feed
from business_tools.archive_feed import feed_chats, feed_page
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from memberships import Memberships
from release_support import Harness
from test_webapp import signed, TOKEN


class LogicalFeedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness()
        self.now = int(time.time())
        self.addCleanup(self.h.close)

    async def send(self, mid=1, text="синтетическое сообщение", *, connection="c",
                   chat=200, date=None, edit=None, uid=None):
        date = self.now + 10 if date is None else date
        raw = self.h.message(uid or mid, text=text, mid=mid, date=date,
                             edit=edit)
        if edit is None:
            raw["business_message"]["business_connection_id"] = connection
            raw["business_message"]["chat"]["id"] = chat
        else:
            raw["edited_business_message"]["business_connection_id"] = connection
            raw["edited_business_message"]["chat"]["id"] = chat
        await self.h.feed(raw)

    async def delete(self, mid, *, connection="c", chat=200, uid=900):
        await self.h.feed(dict(
            update_id=uid,
            deleted_business_messages=dict(
                business_connection_id=connection,
                chat=dict(id=chat, type="private", first_name="Synthetic"),
                message_ids=[mid],
            ),
        ))

    def page(self, **kwargs):
        return feed_page(self.h.db, self.h.routes, self.h.cipher, 1, **kwargs)

    @staticmethod
    def record(text, chat=200):
        return dict(type="text", text=text, chat_id=chat, sender_id=chat,
                    sent_at=5000, metadata={})

    def add_current(self, mid, text, created_at, chat=200):
        self.h.db.execute(
            "INSERT INTO messages VALUES(?,?,?,?,?)",
            ("c", chat, mid,
             self.h.cipher.seal_record_blob(self.record(text, chat)), created_at))

    def add_archive(self, mid, text, observed_at, *, chat=200, kind="edit",
                    event=None):
        self.h.db.execute(
            "INSERT OR IGNORE INTO archive_messages"
            "(owner_id,account_id,chat_id,message_id,created_at) VALUES(?,?,?,?,?)",
            (1, 100, chat, mid, observed_at))
        entry = self.h.db.execute(
            "SELECT id FROM archive_messages "
            "WHERE account_id=? AND chat_id=? AND message_id=?",
            (100, chat, mid)).fetchone()[0]
        data = (None if text is None else
                self.h.cipher.seal_record_blob(self.record(text, chat)))
        self.h.db.execute(
            "INSERT OR IGNORE INTO archive_versions"
            "(entry_id,event_key,kind,observed_at,data) VALUES(?,?,?,?,?)",
            (entry, event or f"{kind}:{mid}:{observed_at}:{text}", kind,
             observed_at, data))
        if kind == "delete":
            self.h.db.execute(
                "UPDATE archive_messages SET deleted_at=? WHERE id=?",
                (observed_at, entry))

    def walk(self, **kwargs):
        items, cursor, pages, cursors = [], None, 0, set()
        limit = kwargs.get("limit", 40)
        while True:
            data = self.page(cursor=cursor, **kwargs)
            pages += 1
            self.assertLessEqual(len(data["items"]), limit)
            items.extend(data["items"])
            cursor = data["cursor"]
            if not data["has_more"]:
                break
            self.assertIsNotNone(cursor)
            self.assertNotIn(cursor, cursors)
            cursors.add(cursor)
            self.assertLess(pages, 80)
        return items, pages

    def counted_page(self, **kwargs):
        calls = 0
        original = archive_feed._open_record

        def counting(*args, **inner):
            nonlocal calls
            calls += 1
            return original(*args, **inner)

        with patch.object(archive_feed, "_open_record", counting):
            data = self.page(**kwargs)
        return data, calls

    async def test_all_shows_plain_edited_and_deleted_once(self):
        await self.send(1, "обычное", date=self.now+10)
        await self.send(2, "до правки", date=self.now+20)
        await self.send(2, "после правки", date=self.now+20, edit=self.now+30, uid=20)
        await self.send(3, "удалённое", date=self.now+40)
        await self.delete(3)
        data = self.page(chat=200, limit=40)
        items = {item["message_id"]: item for item in data["items"]}
        self.assertEqual(set(items), {1, 2, 3})
        self.assertEqual(items[1]["state"], "message")
        self.assertTrue(items[1]["body_is_current"])
        self.assertEqual(items[1]["record"]["text"], "обычное")
        self.assertEqual(items[2]["state"], "edited")
        self.assertEqual(items[2]["record"]["text"], "после правки")
        self.assertEqual(items[2]["versions"], 1)
        self.assertTrue(items[2]["history_available"])
        self.assertIsNotNone(items[2]["history_entry"])
        self.assertEqual(items[3]["state"], "deleted")
        self.assertFalse(items[3]["body_is_current"])
        self.assertEqual(items[3]["body_source"], "archive_delete")
        self.assertEqual(items[3]["record"]["text"], "удалённое")
        chats = feed_chats(self.h.db, self.h.routes, 1)
        self.assertEqual(len(chats["chats"]), 1)
        self.assertEqual(chats["chats"][0]["messages"], 3)
        self.assertEqual(chats["chats"][0]["deleted"], 1)
        self.assertEqual(chats["chats"][0]["edited"], 1)

    async def test_equal_timestamps_paginate_without_gaps_or_duplicates(self):
        for mid in range(1, 8):
            record = dict(type="text", text=f"msg {mid}", chat_id=200,
                          sender_id=200, sent_at=5000, metadata={})
            self.h.db.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?)",
                ("c", 200, mid, self.h.cipher.seal_record_blob(record), 5000))
        self.h.db.commit()
        seen, cursor, pages = [], None, 0
        while True:
            data = self.page(chat=200, limit=2, cursor=cursor)
            pages += 1
            self.assertLessEqual(len(data["items"]), 2)
            seen.extend((i["account_id"], i["chat_id"], i["message_id"])
                        for i in data["items"])
            cursor = data["cursor"]
            if not data["has_more"]:
                break
            self.assertIsNotNone(cursor)
            self.assertLess(pages, 10)
        self.assertEqual(len(seen), 7)
        self.assertEqual(len(set(seen)), 7)
        self.assertEqual({item[2] for item in seen}, set(range(1, 8)))

    async def test_chat_list_paginates_without_repeating_a_chat(self):
        for chat in range(200, 205):
            record = dict(type="text", text=f"chat {chat}", chat_id=chat,
                          sender_id=chat, sent_at=5000, metadata={})
            self.h.db.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?)",
                ("c", chat, 1, self.h.cipher.seal_record_blob(record), 5000))
        self.h.db.commit()
        seen, cursor = [], None
        while True:
            data = feed_chats(self.h.db, self.h.routes, 1, cursor=cursor, limit=2)
            seen.extend(chat["chat_id"] for chat in data["chats"])
            cursor = data["cursor"]
            if not data["has_more"]:
                break
            self.assertIsNotNone(cursor)
        self.assertEqual(sorted(seen), list(range(200, 205)))
        self.assertEqual(len(seen), len(set(seen)))

    async def test_owner_account_and_chat_boundaries_are_enforced(self):
        await self.send(1, "owner one", connection="c", chat=200)
        await self.send(1, "owner three", connection="d", chat=201)
        data = self.page(chat=200)
        self.assertEqual([(i["account_id"], i["chat_id"]) for i in data["items"]],
                         [(100, 200)])
        with self.assertRaises(LookupError):
            self.page(account=300)
        self.assertEqual(self.page(chat=201)["items"], [])
        with self.assertRaises(LookupError):
            feed_page(self.h.db, self.h.routes, self.h.cipher, 3, account=100)

    async def test_filters_and_search_keep_current_body_and_history_distinct(self):
        await self.send(1, "обычное needle", date=self.now+10)
        await self.send(2, "старое needle", date=self.now+20)
        await self.send(2, "новое", date=self.now+20, edit=self.now+30, uid=20)
        await self.send(3, "удалённое needle", date=self.now+40)
        await self.delete(3)
        found = self.page(chat=200, query="needle")
        by_id = {item["message_id"]: item for item in found["items"]}
        self.assertEqual(set(by_id), {1, 2, 3})
        self.assertEqual(by_id[2]["record"]["text"], "новое")
        self.assertEqual(by_id[2]["match"]["text"], "старое needle")
        self.assertTrue(by_id[2]["match"]["in_history"])
        self.assertEqual(by_id[3]["match"]["text"], "удалённое needle")
        deleted = self.page(chat=200, mode="deleted")
        self.assertEqual([i["message_id"] for i in deleted["items"]], [3])
        edited = self.page(chat=200, mode="edited")
        self.assertEqual([i["message_id"] for i in edited["items"]], [2])
        only_old = self.page(chat=200, query="старое")
        self.assertEqual([i["message_id"] for i in only_old["items"]], [2])
        self.assertEqual(self.page(chat=200, query="нет такого")["items"], [])

    async def test_page_decrypts_only_the_scanned_batch(self):
        for mid in range(1, 61):
            record = dict(type="text", text=f"batch {mid}", chat_id=200,
                          sender_id=200, sent_at=5000, metadata={})
            self.h.db.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?)",
                ("c", 200, mid, self.h.cipher.seal_record_blob(record), 5000 + mid))
        self.h.db.commit()
        import business_tools.archive_feed as archive_feed
        calls = 0
        original = archive_feed._open_record

        def counting(*args, **kwargs):
            nonlocal calls
            calls += 1
            return original(*args, **kwargs)

        with patch.object(archive_feed, "_open_record", counting):
            data = self.page(chat=200, limit=5)
        self.assertEqual(len(data["items"]), 5)
        self.assertLessEqual(calls, 40)

    async def test_search_pagination_does_not_repeat_logical_messages(self):
        for mid in range(1, 8):
            record = dict(type="text", text=f"needle {mid}", chat_id=200,
                          sender_id=200, sent_at=5000, metadata={})
            self.h.db.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?)",
                ("c", 200, mid, self.h.cipher.seal_record_blob(record), 5000))
        self.h.db.commit()
        seen, cursor, pages = [], None, 0
        while True:
            data = self.page(chat=200, query="needle", limit=2, cursor=cursor)
            pages += 1
            seen.extend(item["message_id"] for item in data["items"])
            cursor = data["cursor"]
            if not data["has_more"]:
                break
            self.assertIsNotNone(cursor)
            self.assertLess(pages, 10)
        self.assertEqual(sorted(seen), list(range(1, 8)))
        self.assertEqual(len(seen), len(set(seen)))

    async def test_archive_only_revision_is_not_labelled_as_current(self):
        self.h.repo.archive.record(
            1, 100, ("c", 200, 1), "synthetic-edit", "edit",
            dict(type="text", text="старая версия", chat_id=200,
                 sender_id=200, sent_at=1000), now=2000)
        self.h.db.commit()
        item = self.page(chat=200)["items"][0]
        self.assertEqual(item["state"], "edited")
        self.assertFalse(item["body_is_current"])
        self.assertEqual(item["body_source"], "archive_version")
        self.assertEqual(item["record"]["text"], "старая версия")

    async def test_missing_cipher_is_a_lookup_error_not_a_500(self):
        await self.send(1, "без ключа", date=self.now+10)
        with self.assertRaises(LookupError):
            feed_page(self.h.db, self.h.routes, None, 1, chat=200)

    async def test_erasure_removes_current_and_archived_rows(self):
        await self.send(1, "стираемое", date=self.now+10)
        self.h.product.erase(1, self.h.inbox)
        self.assertEqual(self.page(chat=200)["items"], [])
        self.assertEqual(feed_chats(self.h.db, self.h.routes, 1)["chats"], [])

    async def test_history_scan_is_bounded_and_reports_truncation(self):
        for index in range(105):
            self.h.repo.archive.record(
                1, 100, ("c", 200, 1), f"many:{index}", "edit",
                dict(type="text", text=f"version {index}", chat_id=200,
                     sender_id=200, sent_at=1000), now=2000 + index)
        self.h.db.commit()
        data = self.page(chat=200, query="never-found")
        self.assertEqual(data["items"], [])
        self.assertTrue(data["search_truncated"])

    async def test_reading_feed_does_not_change_schema_or_bodies(self):
        await self.send(1, "неизменяемое", date=self.now+10)
        before_messages = tuple(self.h.db.execute("PRAGMA table_info(messages)"))
        before_archive = tuple(self.h.db.execute("PRAGMA table_info(archive_messages)"))
        before_body = bytes(self.h.db.execute("SELECT data FROM messages").fetchone()[0])
        self.page(chat=200)
        self.assertEqual(tuple(self.h.db.execute("PRAGMA table_info(messages)")),
                         before_messages)
        self.assertEqual(tuple(self.h.db.execute("PRAGMA table_info(archive_messages)")),
                         before_archive)
        self.assertEqual(bytes(self.h.db.execute("SELECT data FROM messages").fetchone()[0]),
                         before_body)

    async def test_review_filtered_reproduction_returns_rare_archive_edit(self):
        for mid in range(2, 131):
            self.add_current(mid, "plain", 10_000)
        self.add_current(1, "plain", 10_000)
        self.add_archive(1, "rare edit", 12_000)
        self.add_archive(999, "old rare edit", 5_000)
        self.h.db.commit()
        data = self.page(chat=200, mode="edited", limit=40)
        self.assertEqual([item["message_id"] for item in data["items"]], [1, 999])
        self.assertFalse(data["has_more"])
        self.assertIsNone(data["cursor"])

    async def test_filtered_pages_cover_more_than_one_batch_from_both_sources(self):
        rare_current = {2, 17, 44, 73, 101, 130}
        rare_archive = {1003, 1019, 1047, 1075, 1102, 1129}
        for mid in range(1, 131):
            self.add_current(mid, "plain", 20_000 + mid * 2)
        for mid in range(1, 131):
            self.add_archive(1000 + mid, "plain archive", 20_000 + mid * 2 + 1,
                             kind="message")
        for mid in rare_current:
            self.add_archive(mid, "needle current", 30_000 + mid)
        for mid in rare_archive:
            self.add_archive(mid, "needle archive", 30_000 + mid)
        self.h.db.commit()
        items, pages = self.walk(chat=200, mode="edited", limit=5)
        seen = [item["message_id"] for item in items]
        self.assertEqual(sorted(seen), sorted(rare_current | rare_archive))
        self.assertEqual(len(seen), len(set(seen)))
        self.assertGreater(pages, 2)

    async def test_equal_timestamps_mixed_sources_paginate_exactly_once(self):
        for chat, current_base, archive_base in ((200, 1, 1001),
                                                 (201, 1001, 1)):
            for index in range(130):
                self.add_current(current_base + index, f"current {index}",
                                 50_000, chat=chat)
                self.add_archive(archive_base + index, f"archive {index}",
                                 50_000, chat=chat, kind="message")
        self.h.db.commit()
        expected_ids = set(range(1, 131)) | set(range(1001, 1131))
        for chat in (200, 201):
            items, pages = self.walk(chat=chat, limit=13)
            keys = [(item["account_id"], item["chat_id"], item["message_id"])
                    for item in items]
            self.assertEqual(len(items), 260)
            self.assertEqual(len(set(keys)), 260)
            self.assertEqual({key[2] for key in keys}, expected_ids)
            self.assertGreater(pages, 2)

    async def test_search_pages_cover_more_than_one_batch_from_both_sources(self):
        current_hits = {1, 29, 57, 84, 112, 130}
        archive_hits = {1002, 1028, 1056, 1083, 1111, 1129}
        for mid in range(1, 131):
            text = "needle current" if mid in current_hits else "plain"
            self.add_current(mid, text, 20_000 + mid * 2)
        for mid in range(1, 131):
            text = ("needle archive" if 1000 + mid in archive_hits
                    else "plain archive")
            self.add_archive(1000 + mid, text, 20_000 + mid * 2 + 1,
                             kind="message")
        self.h.db.commit()
        items, pages = self.walk(chat=200, query="needle", limit=5)
        seen = [item["message_id"] for item in items]
        self.assertEqual(sorted(seen), sorted(current_hits | archive_hits))
        self.assertEqual(len(seen), len(set(seen)))
        self.assertGreater(pages, 2)

    async def test_search_without_matches_above_max_batch_is_budgeted(self):
        for mid in range(1, 351):
            self.add_current(mid, "ordinary", 20_000 + mid)
        for mid in range(1, 351):
            self.add_archive(2000 + mid, "ordinary archive", 30_000 + mid,
                             kind="message")
        self.h.db.commit()
        data, calls = self.counted_page(
            chat=200, query="absent needle", limit=5)
        self.assertEqual(data["items"], [])
        self.assertLessEqual(calls, archive_feed.MAX_SCAN)
        self.assertTrue(data["has_more"])
        self.assertIsNotNone(data["cursor"])
        self.assertTrue(data["search_truncated"])
        previous, pages, seen_cursors = data["cursor"], 1, {data["cursor"]}
        while data["has_more"]:
            data, calls = self.counted_page(
                chat=200, query="absent needle", limit=5, cursor=previous)
            pages += 1
            self.assertLessEqual(calls, archive_feed.MAX_SCAN)
            self.assertEqual(data["items"], [])
            if data["has_more"]:
                self.assertIsNotNone(data["cursor"])
                self.assertNotEqual(data["cursor"], previous)
                self.assertNotIn(data["cursor"], seen_cursors)
                seen_cursors.add(data["cursor"])
            previous = data["cursor"]
            self.assertLess(pages, 30)
        self.assertIsNone(data["cursor"])
        self.assertGreater(pages, 1)

    async def test_global_budget_resumes_inside_one_message_history(self):
        for mid in range(1, 251):
            self.add_current(mid, "ordinary", 20_000 + mid)
        for version in range(100):
            text = "needle oldest" if version == 0 else f"absent {version}"
            self.add_archive(999, text, 10_000 + version, kind="message",
                             event=f"history:{version}")
        self.h.db.commit()
        data, calls = self.counted_page(
            chat=200, query="needle", limit=1)
        self.assertEqual(data["items"], [])
        self.assertLessEqual(calls, archive_feed.MAX_SCAN)
        self.assertIsNotNone(data["cursor"])
        self.assertTrue(data["search_truncated"])
        previous, pages, seen = data["cursor"], 1, []
        cursors = {previous}
        while data["has_more"]:
            data, calls = self.counted_page(
                chat=200, query="needle", limit=1, cursor=previous)
            pages += 1
            self.assertLessEqual(calls, archive_feed.MAX_SCAN)
            seen.extend(data["items"])
            if data["has_more"]:
                self.assertIsNotNone(data["cursor"])
                self.assertNotEqual(data["cursor"], previous)
                self.assertNotIn(data["cursor"], cursors)
                cursors.add(data["cursor"])
            previous = data["cursor"]
            self.assertLess(pages, 20)
        self.assertEqual([item["message_id"] for item in seen], [999])
        self.assertEqual(seen[0]["match"]["text"], "needle oldest")
        self.assertTrue(seen[0]["match"]["in_history"])
        self.assertGreater(pages, 1)


class LogicalFeedApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = Harness()
        self.now = int(time.time())
        self.addCleanup(self.h.close)
        await self.h.feed(self.h.message(1, text="обычное", date=self.now+10))
        await self.h.feed(self.h.message(2, "до", mid=2, date=self.now+20))
        await self.h.feed(self.h.message(20, "после", mid=2, date=self.now+20,
                                        edit=self.now+30))
        self.members = Memberships(self.h.db)
        self.members.complimentary(1, True)
        self.client = TestClient(TestServer(create_app(
            TOKEN, self.h.repo,
            BusinessToolsService(self.h.bot, self.h.repo, None, {}),
            self.h.routes, product=self.h.product, memberships=self.members)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def get(self, path, actor=100):
        return await self.client.get(path, headers={"Authorization": "tma " + signed(actor)})

    async def test_logical_feed_contract_and_history_entry(self):
        response = await self.get("/api/archive?feed=logical&chat=200")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        data = await response.json()
        self.assertEqual(data["feed"], "logical")
        self.assertIn("retention_days", data)
        by_id = {item["message_id"]: item for item in data["items"]}
        self.assertEqual(by_id[1]["state"], "message")
        self.assertEqual(by_id[2]["state"], "edited")
        self.assertTrue(by_id[2]["history_available"])
        history = await self.get(
            "/api/archive/" + str(by_id[2]["history_entry"]) + "/history")
        self.assertEqual(history.status, 200)
        self.assertEqual([row["kind"] for row in (await history.json())["items"]],
                         ["edit"])
        plain_history = await self.get(
            "/api/archive/" + str(by_id[1]["history_entry"] or 999999) + "/history")
        self.assertEqual(plain_history.status, 404)

    async def test_disk_backed_logical_feed_uses_read_only_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            h = Harness(str(Path(folder) / "synthetic.sqlite3"))
            try:
                now = int(time.time())
                await h.feed(h.message(1, text="disk plain", date=now + 10))
                await h.feed(h.message(2, "disk old", mid=2, date=now + 20))
                await h.feed(h.message(20, "disk new", mid=2, date=now + 20,
                                        edit=now + 30))
                members = Memberships(h.db, [1])
                members.complimentary(1, True)
                app = create_app(
                    TOKEN, h.repo,
                    BusinessToolsService(h.bot, h.repo, None, {}),
                    h.routes, product=h.product, memberships=members)
                async with TestClient(TestServer(app)) as client:
                    response = await client.get(
                        "/api/archive?feed=logical&chat=200",
                        headers={"Authorization": "tma " + signed(100)})
                    self.assertEqual(response.status, 200)
                    items = (await response.json())["items"]
                    by_id = {item["message_id"]: item for item in items}
                    self.assertEqual(by_id[1]["record"]["text"], "disk plain")
                    self.assertEqual(by_id[2]["record"]["text"], "disk new")
                    self.assertTrue(by_id[2]["history_available"])
                h.cipher.validate_database_key(h.db)
            finally:
                h.close()

    async def test_logical_chat_list_and_account_denial(self):
        response = await self.get("/api/archive?feed=logical")
        self.assertEqual(response.status, 200)
        chats = (await response.json())["chats"]
        self.assertEqual(chats[0]["messages"], 2)
        denied = await self.get("/api/archive?feed=logical&account=300")
        self.assertEqual(denied.status, 400)
        no_chat = await self.get("/api/archive?feed=logical&q=needle")
        self.assertEqual(no_chat.status, 400)
        self.members.complimentary(3, True)
        other = await self.get("/api/archive?feed=logical&chat=200", actor=300)
        self.assertEqual(other.status, 200)
        self.assertEqual((await other.json())["items"], [])
