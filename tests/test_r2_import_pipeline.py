"""Isolated tests for R2 / M1B import pipeline, upload limits, and off-loop batching."""
import asyncio
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
from business_tools import cache_revision
from business_tools.chat_export import ExportError, MAX_BYTES, inspect_export
from business_tools.export_import import EncryptedUpload, IMPORT_BATCH_SIZE, ImportWorker, import_batch
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app
from release_support import Harness
from test_chat_export import export, source
from test_webapp import TOKEN, signed


class ImportPipelineR2Tests(unittest.IsolatedAsyncioTestCase):
    def auth(self, actor=100):
        return {'Authorization': 'tma ' + signed(actor)}

    async def poll_until_not(self, client, bad_state, timeout_steps=200):
        for _ in range(timeout_steps):
            resp = await client.get('/api/import', headers=self.auth())
            self.assertEqual(resp.status, 200, await resp.text())
            data = await resp.json()
            if data.get('state') != bad_state:
                return data
            await asyncio.sleep(0.05)
        self.fail(f'Job stayed in state {bad_state!r}')

    def test_limits_and_ui_copy(self):
        self.assertEqual(MAX_BYTES, 95 * 1024 * 1024)
        self.assertEqual(IMPORT_BATCH_SIZE, 500)
        root = Path(__file__).resolve().parents[1] / 'business_tools' / 'web'
        html = (root / 'index.html').read_text(encoding='utf-8')
        js = (root / 'import.js').read_text(encoding='utf-8')
        self.assertIn('до 95 МБ', html)
        self.assertNotIn('128 МБ', html)
        self.assertIn('/import.js?v=20261218-v12', html)
        self.assertIn('95*1024*1024', js)
        self.assertIn('95 МБ', js)
        self.assertNotIn('128 МБ', js)
        self.assertIn('Не удалось проверить экспорт.', js)
        self.assertIn("job.state==='reading'?1000:3500", js)

    def test_encrypted_upload_reader_aborts_on_cancel_check(self):
        raw = source(export(400)).read()
        upload = EncryptedUpload()
        self.addCleanup(upload.close)
        for offset in range(0, len(raw), 4096):
            upload.write(raw[offset:offset + 4096])
        cancelled = False

        def cancel_check():
            return cancelled

        reader = upload.reader(cancel_check=cancel_check)
        first = reader.read(16)
        self.assertEqual(len(first), 16)
        cancelled = True
        with self.assertRaises(ExportError):
            reader.read(65536)

    async def test_oversized_upload_rejected_cleanly_without_chunked_upload(self):
        h = Harness()
        self.addCleanup(h.close)
        client = TestClient(TestServer(create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        # Streaming payload larger than MAX_BYTES (patched for fast isolated test)
        payload = source(export(10)).read()
        self.assertGreater(len(payload), 256)
        with (
            patch('business_tools.chat_export.MAX_BYTES', 256),
            patch('business_tools.export_import.MAX_BYTES', 256),
            patch('business_tools.export_web.MAX_BYTES', 256),
        ):
            resp = await client.post('/api/import/preview?account=100', data=payload, headers=self.auth())
            self.assertEqual(resp.status, 400)
            body = await resp.json()
            self.assertIn('95 МБ', body['error'])
        self.assertEqual(await (await client.get('/api/import', headers=self.auth())).json(), {})

        # Valid upload works cleanly immediately afterwards
        ok = await client.post('/api/import/preview?account=100', data=source(export(2)).read(), headers=self.auth())
        self.assertEqual(ok.status, 202)
        job = await self.poll_until_not(client, 'reading')
        self.assertEqual(job['state'], 'preview')

    async def test_async_preview_returns_202_while_inspect_blocks(self):
        h = Harness()
        self.addCleanup(h.close)
        client = TestClient(TestServer(create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        entered = threading.Event()
        release = threading.Event()

        def gated_inspect(src, account_id):
            entered.set()
            release.wait(timeout=5)
            return inspect_export(src, account_id)

        with patch('business_tools.export_web.inspect_export', side_effect=gated_inspect):
            started = time.monotonic()
            resp = await client.post('/api/import/preview?account=100', data=source(export(5)).read(), headers=self.auth())
            elapsed = time.monotonic() - started
            self.assertEqual(resp.status, 202)
            self.assertLess(elapsed, 0.5)
            body = await resp.json()
            self.assertEqual(body['state'], 'reading')

            # Worker is actively blocked inside inspect_export; GET /api/import still reports reading
            for _ in range(50):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(entered.is_set())
            cur = await (await client.get('/api/import', headers=self.auth())).json()
            self.assertEqual(cur['state'], 'reading')

            release.set()
            done = await self.poll_until_not(client, 'reading')
            self.assertEqual(done['state'], 'preview')
            self.assertEqual(done['preview']['messages'], 5)

    async def test_cancel_and_erasure_invalidation_during_reading(self):
        h = Harness()
        self.addCleanup(h.close)
        client = TestClient(TestServer(create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        entered = threading.Event()
        release = threading.Event()

        def slow_inspect(src, account_id):
            entered.set()
            release.wait(timeout=5)
            return inspect_export(src, account_id)

        # 1) Explicit DELETE /api/import/{job} during 'reading' frees owner immediately
        with patch('business_tools.export_web.inspect_export', side_effect=slow_inspect):
            resp = await client.post('/api/import/preview?account=100', data=source(export(3)).read(), headers=self.auth())
            self.assertEqual(resp.status, 202)
            job = await resp.json()
            for _ in range(50):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(entered.is_set())

            del_resp = await client.delete('/api/import/' + job['id'], headers=self.auth())
            self.assertEqual(del_resp.status, 200)
            self.assertEqual(await (await client.get('/api/import', headers=self.auth())).json(), {})
            self.assertEqual((await client.post('/api/import/' + job['id'] + '/start', headers=self.auth())).status, 404)
            release.set()

        # Immediately starting a new upload succeeds without 'Предыдущий импорт ещё открыт'
        resp2 = await client.post('/api/import/preview?account=100', data=source(export(3)).read(), headers=self.auth())
        self.assertEqual(resp2.status, 202)
        preview2 = await self.poll_until_not(client, 'reading')
        self.assertEqual(preview2['state'], 'preview')
        await client.delete('/api/import/' + preview2['id'], headers=self.auth())

        # 2) Erasure while 'reading' invalidates the job cleanly
        entered.clear()
        release.clear()
        with patch('business_tools.export_web.inspect_export', side_effect=slow_inspect):
            resp3 = await client.post('/api/import/preview?account=100', data=source(export(3)).read(), headers=self.auth())
            self.assertEqual(resp3.status, 202)
            job3 = await resp3.json()
            for _ in range(50):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            h.product.erase(1, h.inbox)
            self.assertEqual((await client.post('/api/import/' + job3['id'] + '/start', headers=self.auth())).status, 404)
            self.assertEqual((await client.delete('/api/import/' + job3['id'], headers=self.auth())).status, 404)
            self.assertEqual(await (await client.get('/api/import', headers=self.auth())).json(), {})
            release.set()
            await asyncio.sleep(0.05)
            self.assertEqual(await (await client.get('/api/import', headers=self.auth())).json(), {})

    async def test_file_backed_import_runs_off_loop_with_pragmas_and_concurrent_ticks(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        db_path = Path(tmpdir) / 'import_test.sqlite3' if isinstance(tmpdir, (str, Path)) else Path(tmpdir.name) / 'import_test.sqlite3'
        h = Harness(str(db_path))
        h.db.execute('PRAGMA journal_mode=WAL')
        h.db.execute('PRAGMA busy_timeout=15000')
        h.db.commit()
        self.addCleanup(h.close)

        client = TestClient(TestServer(create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        # Verify ImportWorker opens DB with exact required SQLite pragmas
        worker = ImportWorker(str(db_path), h.routes, h.cipher)
        self.addCleanup(worker.close)
        worker_repo = worker._ensure_repository()
        self.assertEqual(worker_repo.db.execute('PRAGMA synchronous').fetchone()[0], 2)
        self.assertEqual(worker_repo.db.execute('PRAGMA cache_size').fetchone()[0], -65536)
        self.assertGreaterEqual(worker_repo.db.execute('PRAGMA busy_timeout').fetchone()[0], 15000)
        self.assertEqual(worker_repo.db.execute('PRAGMA temp_store').fetchone()[0], 2)
        self.assertEqual(worker_repo.db.execute('PRAGMA secure_delete').fetchone()[0], 1)
        worker.close()

        data = export(1200)
        resp = await client.post('/api/import/preview?account=100', data=source(data).read(), headers=self.auth())
        self.assertEqual(resp.status, 202)
        job = await self.poll_until_not(client, 'reading')
        self.assertEqual(job['state'], 'preview')

        loop_thread_id = threading.get_ident()
        batch_calls = []
        real_import_batch = import_batch

        def spy_import_batch(repository, owner, account, batch):
            batch_calls.append((threading.get_ident(), len(batch)))
            # Simulate slight DB work so concurrent loop ticks are observable
            time.sleep(0.02)
            return real_import_batch(repository, owner, account, batch)

        ticks = []
        stop_ticks = False

        async def ticker():
            while not stop_ticks:
                count = h.db.execute('SELECT COUNT(*) FROM business_chat_stats').fetchone()[0]
                ticks.append((time.monotonic(), count))
                await asyncio.sleep(0.005)

        rev_before = cache_revision.current(h.db)
        with patch('business_tools.export_web.import_batch', side_effect=spy_import_batch):
            tick_task = asyncio.create_task(ticker())
            try:
                start_resp = await client.post('/api/import/' + job['id'] + '/start', headers=self.auth())
                self.assertEqual(start_resp.status, 200)
                final_job = await self.poll_until_not(client, 'importing', timeout_steps=500)
            finally:
                stop_ticks = True
                await tick_task

        self.assertEqual(final_job['state'], 'done')
        self.assertEqual(final_job['added'], 1200)
        self.assertEqual(final_job['processed'], 1200)
        # The worker commits in bounded chunks (<= COMMIT_CHUNK) to limit how long it
        # holds SQLite's single write lock while the event loop keeps serving requests.
        self.assertEqual(sum(size for _, size in batch_calls), 1200)
        self.assertTrue(batch_calls)
        self.assertTrue(all(0 < size <= 50 for _, size in batch_calls), batch_calls)
        self.assertTrue(all(tid != loop_thread_id for tid, _ in batch_calls),
                        f'Expected off-loop worker thread != {loop_thread_id}, got {batch_calls}')
        self.assertGreaterEqual(len(ticks), 4)
        self.assertEqual(h.repo.stat(1, 100, 200)[0]['total_messages'], 1200)
        self.assertIsNotNone(
            h.db.execute('SELECT 1 FROM business_import_sources WHERE account_id=100 AND chat_id=200').fetchone()
        )
        self.assertGreater(cache_revision.current(h.db), rev_before)

    async def test_async_preview_polling_during_long_inspect_does_not_exhaust_stats_rate_limit(self):
        """import.js polls GET /api/import every 1s during 'reading'; >=40s inspect must not hit 429 or block /start."""
        h = Harness()
        self.addCleanup(h.close)
        client = TestClient(TestServer(create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        entered = threading.Event()
        release = threading.Event()

        def slow_inspect(src, account_id):
            entered.set()
            release.wait(timeout=5)
            return inspect_export(src, account_id)

        self.assertEqual((await client.get('/api/overview', headers=self.auth())).status, 200)

        with patch('business_tools.export_web.inspect_export', side_effect=slow_inspect):
            try:
                resp = await client.post('/api/import/preview?account=100', data=source(export(3)).read(), headers=self.auth())
                self.assertEqual(resp.status, 202)
                for _ in range(50):
                    if entered.is_set():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set())

                # Simulate 45s of import.js 1000ms polling inside a single 60s window
                poll_statuses = []
                for _ in range(45):
                    poll_resp = await client.get('/api/import', headers=self.auth())
                    poll_statuses.append(poll_resp.status)
                self.assertTrue(
                    all(status == 200 for status in poll_statuses),
                    f'GET /api/import polling hit non-200 during reading: {set(poll_statuses)}',
                )
            finally:
                release.set()

        job = await self.poll_until_not(client, 'reading')
        self.assertEqual(job['state'], 'preview')
        start_resp = await client.post('/api/import/' + job['id'] + '/start', headers=self.auth())
        self.assertEqual(start_resp.status, 200)
        overview_resp = await client.get('/api/overview', headers=self.auth())
        self.assertEqual(overview_resp.status, 200)


if __name__ == '__main__':
    unittest.main()
