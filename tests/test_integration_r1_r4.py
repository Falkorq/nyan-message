"""End-to-end integration tests for R1-R4 wiring in app.py, webapp.py, and deploy/ artifacts."""
import ast
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer

from business_tools import cache_revision
from business_tools.export_import import import_batch
from business_tools.seed_history import seed_for_import
from business_tools.service import BusinessToolsService
from business_tools import webapp
from growth import Growth
from memberships import Memberships
from product_state import ERASE_BATCH_SIZE
from release_support import Harness
from sqlite_pragmas import configure_sqlite
from test_chat_export import export, source
from test_webapp import TOKEN, signed


ROOT = Path(__file__).resolve().parents[1]


class AppAndWebappIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_app_and_webapp_sqlite_pragmas_and_seed_peer_history_timeout(self):
        app_src = (ROOT / 'app.py').read_text(encoding='utf-8')
        self.assertIn('from sqlite_pragmas import configure_sqlite', app_src)
        self.assertIn('configure_sqlite(db, wal=True)', app_src)
        self.assertNotIn('PRAGMA synchronous=FULL', app_src)
        self.assertNotIn('PRAGMA secure_delete=ON', app_src)

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db_path = Path(folder.name) / 'integrated.sqlite3'
        h = Harness(str(db_path))
        configure_sqlite(h.db, wal=True)
        self.addCleanup(h.close)

        # Verify runtime pragmas configured by configure_sqlite(db, wal=True)
        self.assertEqual(h.db.execute('PRAGMA synchronous').fetchone()[0], 2)
        self.assertEqual(h.db.execute('PRAGMA cache_size').fetchone()[0], -65536)
        self.assertGreaterEqual(h.db.execute('PRAGMA busy_timeout').fetchone()[0], 15000)
        self.assertEqual(h.db.execute('PRAGMA temp_store').fetchone()[0], 2)
        self.assertEqual(h.db.execute('PRAGMA secure_delete').fetchone()[0], 1)
        self.assertEqual(h.db.execute('PRAGMA journal_mode').fetchone()[0].lower(), 'wal')
        self.assertEqual(
            h.db.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'web_revision_%'"
            ).fetchone()[0],
            0,
        )

        # Capture pragmas applied by webapp.py's RO pool and seed_peer_history RW connection
        seen_connections = []
        real_connect = sqlite3.connect

        def spy_connect(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            seen_connections.append((args, kwargs, conn))
            return conn

        await h.feed(h.message(1, 'hello', date=int(time.time())))

        async def fake_prepare_peer_seeds(worker, owner, **kwargs):
            seen_connections.append(('seed_pragmas', {
                'synchronous': worker.db.execute('PRAGMA synchronous').fetchone()[0],
                'cache_size': worker.db.execute('PRAGMA cache_size').fetchone()[0],
                'busy_timeout': worker.db.execute('PRAGMA busy_timeout').fetchone()[0],
                'temp_store': worker.db.execute('PRAGMA temp_store').fetchone()[0],
                'secure_delete': worker.db.execute('PRAGMA secure_delete').fetchone()[0],
            }))

        ro_pragmas = {}
        real_web_chats = webapp.web_chats

        def spy_web_chats(repo, *args, **kwargs):
            if repo.db is not h.db:
                ro_pragmas.update({
                    'query_only': repo.db.execute('PRAGMA query_only').fetchone()[0],
                    'cache_size': repo.db.execute('PRAGMA cache_size').fetchone()[0],
                    'busy_timeout': repo.db.execute('PRAGMA busy_timeout').fetchone()[0],
                    'temp_store': repo.db.execute('PRAGMA temp_store').fetchone()[0],
                })
            return real_web_chats(repo, *args, **kwargs)

        with patch('business_tools.webapp.sqlite3.connect', side_effect=spy_connect), \
             patch('business_tools.seed_history.prepare_peer_seeds', side_effect=fake_prepare_peer_seeds), \
             patch('business_tools.webapp.web_chats', side_effect=spy_web_chats):
            app = webapp.create_app(
                TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
            )
            client = TestClient(TestServer(app))
            await client.start_server()
            try:
                resp = await client.get('/api/overview', headers={'Authorization': 'tma ' + signed(100)})
                self.assertEqual(resp.status, 200)
            finally:
                await client.close()

        rw_calls = [c for c in seen_connections if isinstance(c, tuple) and len(c) == 3 and 'mode=rw' in str(c[0])]
        ro_calls = [c for c in seen_connections if isinstance(c, tuple) and len(c) == 3 and 'mode=ro' in str(c[0])]
        self.assertTrue(rw_calls)
        self.assertEqual(rw_calls[0][1].get('timeout'), 15.0)
        self.assertTrue(ro_calls)
        self.assertEqual(ro_calls[0][1].get('timeout'), 15.0)

        seed_pragmas = next(c[1] for c in seen_connections if isinstance(c, tuple) and c[0] == 'seed_pragmas')
        self.assertEqual(seed_pragmas['synchronous'], 2)
        self.assertEqual(seed_pragmas['cache_size'], -65536)
        self.assertGreaterEqual(seed_pragmas['busy_timeout'], 15000)
        self.assertEqual(seed_pragmas['temp_store'], 2)
        self.assertEqual(seed_pragmas['secure_delete'], 1)

        self.assertEqual(ro_pragmas['query_only'], 1)
        self.assertEqual(ro_pragmas['cache_size'], -65536)
        self.assertGreaterEqual(ro_pragmas['busy_timeout'], 15000)
        self.assertEqual(ro_pragmas['temp_store'], 2)

    async def test_maintain_storage_prunes_new_policies_and_growth_events_async(self):
        h = Harness()
        self.addCleanup(h.close)
        Memberships(h.db)
        growth = Growth(h.db, h.routes, {900})
        h.product.growth = growth

        now = int(time.time())
        old_31d = now - 31 * 86400
        old_601d = now - 601 * 86400
        old_91d = now - 91 * 86400
        fresh = now - 3600

        # message_versions: deleted=0 (>30d pruned, fresh kept), deleted=1 (>600d pruned, <600d kept)
        h.db.execute("INSERT INTO message_versions VALUES('c',1,1,1,1,0,?)", (old_31d,))
        h.db.execute("INSERT INTO message_versions VALUES('c',1,2,1,2,0,?)", (fresh,))
        h.db.execute("INSERT INTO message_versions VALUES('c',1,3,1,3,1,?)", (old_601d,))
        h.db.execute("INSERT INTO message_versions VALUES('c',1,4,1,4,1,?)", (old_31d,))

        # business_stats_imported: >600d pruned, fresh kept
        h.db.execute("INSERT INTO business_stats_imported VALUES(100,200,1,'nyan-export:100',?)", (old_601d,))
        h.db.execute("INSERT INTO business_stats_imported VALUES(100,200,2,'nyan-export:100',?)", (fresh,))

        # observation_intervals: closed >600d pruned; open (NULL) & recent closed kept
        h.db.execute('DELETE FROM observation_intervals')
        h.db.execute('INSERT INTO observation_intervals VALUES(100,?,?)', (old_601d - 100, old_601d))
        h.db.execute('INSERT INTO observation_intervals VALUES(100,?,?)', (old_31d - 100, old_31d))
        h.db.execute('INSERT INTO observation_intervals VALUES(100,?,NULL)', (fresh,))

        # delivery_cooldowns: expired >1d pruned, fresh/future kept
        h.db.execute('INSERT INTO delivery_cooldowns VALUES(10,?)', (now - 86401,))
        h.db.execute('INSERT INTO delivery_cooldowns VALUES(20,?)', (now + 60,))

        # growth_events: >90d pruned via prune_async(), recent kept
        h.db.execute("INSERT INTO growth_events VALUES('old-ev',1,'command',?)", (old_91d,))
        h.db.execute("INSERT INTO growth_events VALUES('new-ev',1,'command',?)", (fresh,))
        h.db.commit()

        tree = ast.parse((ROOT / 'app.py').read_text(encoding='utf-8'))
        function = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'maintain_storage')
        ctx = dict(
            h.ctx,
            retention_days=30,
            archive_retention_days=20,
            stats_detail_retention_days=600,
            datetime=datetime,
            timedelta=timedelta,
            timezone=timezone,
            cache_revision=cache_revision,
        )
        exec(compile(ast.Module(body=[function], type_ignores=[]), 'integrated-maintenance', 'exec'), ctx)

        original_sleep = asyncio.sleep

        async def stop_after_one_cycle(delay):
            if delay >= 60:
                raise asyncio.CancelledError()
            await original_sleep(0)

        revision_before = cache_revision.current(h.db, 1)
        with patch('profile_monitor.retention.cleanup_files'), patch('asyncio.sleep', new=stop_after_one_cycle):
            with self.assertRaises(asyncio.CancelledError):
                await ctx['maintain_storage']()
        self.assertGreater(cache_revision.current(h.db, 1), revision_before)

        self.assertEqual(
            [r[0] for r in h.db.execute('SELECT message_id FROM message_versions ORDER BY message_id')],
            [2, 4],
        )
        self.assertEqual(
            [r[0] for r in h.db.execute('SELECT message_id FROM business_stats_imported')],
            [2],
        )
        self.assertEqual(
            [r[0] for r in h.db.execute('SELECT end_at FROM observation_intervals ORDER BY start_at')],
            [old_31d, None],
        )
        self.assertEqual(
            [r[0] for r in h.db.execute('SELECT recipient_id FROM delivery_cooldowns')],
            [20],
        )
        self.assertEqual(
            [r[0] for r in h.db.execute('SELECT event_key FROM growth_events')],
            ['new-ev'],
        )

    async def test_per_owner_cache_invalidation_and_app_cache_bumps(self):
        h = Harness()
        self.addCleanup(h.close)
        await h.feed(h.message(1, 'owner1 msg', date=int(time.time())))
        raw2 = h.message(2, 'owner3 msg', date=int(time.time()))
        raw2['business_message']['business_connection_id'] = 'd'
        raw2['business_message']['chat']['id'] = 400
        await h.feed(raw2)

        client = TestClient(TestServer(webapp.create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        headers1 = {'Authorization': 'tma ' + signed(100)}
        headers3 = {'Authorization': 'tma ' + signed(300)}

        with patch.object(webapp, 'web_chats', wraps=webapp.web_chats) as calls:
            self.assertEqual((await client.get('/api/overview', headers=headers1)).status, 200)
            self.assertEqual((await client.get('/api/overview', headers=headers3)).status, 200)
            self.assertEqual(calls.call_count, 2)

            # Cached for both owners
            await client.get('/api/overview', headers=headers1)
            await client.get('/api/overview', headers=headers3)
            self.assertEqual(calls.call_count, 2)

            # store_connection for owner 1 (account 100) invalidates owner 1 ONLY
            conn = SimpleNamespace(id='c', user=SimpleNamespace(id=100), is_enabled=True, rights=None)
            await h.ctx['store_connection'](conn)

            await client.get('/api/overview', headers=headers3)
            self.assertEqual(calls.call_count, 2)  # Owner 3 remained cached!

            await client.get('/api/overview', headers=headers1)
            self.assertEqual(calls.call_count, 3)  # Owner 1 recalculated!

        # Verify refresh_saved_routes and on_access in app.py also contain cache_revision.bump
        app_src = (ROOT / 'app.py').read_text(encoding='utf-8')
        self.assertIn('cache_revision.bump(db, owner_id', app_src)
        self.assertIn('cache_revision.bump(db, revoked_owner)', app_src)
        self.assertIn('cache_revision.bump(db, recipient_id)', app_src)
        self.assertIn('await closer()', app_src)
        self.assertIn('tracker.flush_api()', app_src)
        self.assertIn('flush_growth_api', app_src)

    async def test_main_shutdown_flushes_growth_and_closes_billing(self):
        tree = ast.parse((ROOT / 'app.py').read_text(encoding='utf-8'))
        main_fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'main')

        events = []

        async def background():
            await asyncio.Event().wait()

        growth = SimpleNamespace(flush_api=lambda: events.append('growth_flush'))
        product = SimpleNamespace(growth=growth)
        billing = SimpleNamespace(
            reconcile=background,
            close=AsyncMock(side_effect=lambda: events.append('billing_close')),
        )
        db = SimpleNamespace(close=lambda: events.append('db_close'), rollback=lambda: None)
        bot = SimpleNamespace(
            set_my_commands=AsyncMock(),
            close_session=AsyncMock(side_effect=lambda: events.append('bot_close')),
        )
        ctx = {
            'asyncio': asyncio,
            'os': SimpleNamespace(getenv=lambda _: None),
            'bot': bot,
            'types': SimpleNamespace(BotCommandScopeAllPrivateChats=lambda: None),
            'profile_monitor': SimpleNamespace(start=AsyncMock(), close=AsyncMock()),
            'db': db,
            'growth_admin': SimpleNamespace(close=lambda: None),
            'db_path': Path('synthetic.sqlite3'),
            'message_cipher': None,
            'my_chat_id': 1,
            'product': product,
            'business_tools': SimpleNamespace(recover_history=background),
            'billing': billing,
            'subscription_notices': SimpleNamespace(run=background),
            'admin_console': SimpleNamespace(run=background, close=AsyncMock()),
            'subscription_ui': SimpleNamespace(close=AsyncMock()),
            'supervise_outbox': background,
            'maintain_storage': background,
            'durable_polling': AsyncMock(return_value=None),
            'log': SimpleNamespace(info=lambda *a: None, warning=lambda *a: None, error=lambda *a: None),
        }
        exec(compile(ast.Module(body=[main_fn], type_ignores=[]), 'integrated-main', 'exec'), ctx)
        with patch('notification_capabilities.probe', AsyncMock()), \
             patch('offsite_backup.backup_loop', side_effect=lambda *a, **kw: background()):
            await ctx['main']()
        self.assertEqual(events, ['growth_flush', 'billing_close', 'bot_close', 'db_close'])

    async def test_concurrent_api_growth_buffering_and_off_loop_import_no_stalls_or_429(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        db_path = Path(tmpdir.name) / 'concurrent.sqlite3'
        h = Harness(str(db_path))
        configure_sqlite(h.db, wal=True)
        Memberships(h.db)
        growth = Growth(h.db, h.routes, {900})
        h.product.growth = growth
        self.addCleanup(h.close)

        await h.feed(h.message(1, 'seed msg', date=int(time.time())))

        client = TestClient(TestServer(webapp.create_app(
            TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product
        )))
        await client.start_server()

        headers1 = {'Authorization': 'tma ' + signed(100)}
        headers3 = {'Authorization': 'tma ' + signed(300)}

        # Start async export preview + off-loop import while concurrently hitting /api/overview
        data = export(600)
        prev = await client.post('/api/import/preview?account=100', data=source(data).read(), headers=headers1)
        self.assertEqual(prev.status, 202)
        job = await prev.json()
        for _ in range(100):
            r = await client.get('/api/import', headers=headers1)
            job = await r.json()
            if job.get('state') != 'reading':
                break
            await asyncio.sleep(0.02)
        self.assertEqual(job['state'], 'preview')

        real_import_batch = import_batch

        def slow_offloop_batch(repository, owner, account, batch):
            time.sleep(0.03)
            return real_import_batch(repository, owner, account, batch)

        max_tick_gap = 0.0
        stop_probe = False

        async def loop_latency_probe():
            nonlocal max_tick_gap
            last = time.monotonic()
            while not stop_probe:
                await asyncio.sleep(0.01)
                now = time.monotonic()
                max_tick_gap = max(max_tick_gap, now - last)
                last = now

        api_statuses = []
        with patch('business_tools.export_web.import_batch', side_effect=slow_offloop_batch):
            probe_task = asyncio.create_task(loop_latency_probe())
            try:
                start_resp = await client.post('/api/import/' + job['id'] + '/start', headers=headers1)
                self.assertEqual(start_resp.status, 200)

                async def hit_api(headers):
                    for _ in range(6):
                        res = await client.get('/api/overview', headers=headers)
                        api_statuses.append(res.status)
                        await asyncio.sleep(0.005)

                await asyncio.gather(hit_api(headers1), hit_api(headers3))

                for _ in range(200):
                    st = await (await client.get('/api/import', headers=headers1)).json()
                    if st.get('state') != 'importing':
                        break
                    await asyncio.sleep(0.02)
                self.assertEqual(st['state'], 'done')
            finally:
                stop_probe = True
                await probe_task

        self.assertTrue(api_statuses)
        self.assertTrue(all(status == 200 for status in api_statuses), f'Unexpected non-200 statuses: {api_statuses}')
        self.assertLess(max_tick_gap, 0.25, f'Event loop stalled for {max_tick_gap:.3f}s')

        # Before cleanup/flush, buffered API reads were not committed synchronously
        self.assertEqual(h.db.execute('SELECT COALESCE(SUM(api_reads), 0) FROM growth_daily').fetchone()[0], 0)

        # Closing client triggers on_cleanup which flushes buffered growth.api() writes
        await client.close()
        total_api_reads = h.db.execute('SELECT COALESCE(SUM(api_reads), 0) FROM growth_daily').fetchone()[0]
        self.assertGreaterEqual(total_api_reads, len(api_statuses))


class DeployArtifactsValidationTests(unittest.TestCase):
    def test_deploy_files_and_offsite_docs_exist_with_valid_contracts(self):
        expected = [
            'deploy/nginx-nyan.conf',
            'deploy/nyan-payment.service',
            'deploy/nyan-backup.sh',
            'deploy/nyan-disk-alert.sh',
            'deploy/nyan-disk-alert.service',
            'deploy/nyan-disk-alert.timer',
            'deploy/needrestart-nyan.conf',
            'deploy/offsite-backup.env.example',
            'deploy/yuki-memory.conf',
            'docs/OFFSITE_BACKUP.md',
        ]
        for rel in expected:
            path = ROOT / rel
            self.assertTrue(path.is_file(), f'Missing {rel}')
            raw = path.read_bytes()
            self.assertNotIn(b'\r\n', raw, f'CRLF found in {rel}')

        nginx = (ROOT / 'deploy/nginx-nyan.conf').read_text(encoding='utf-8')
        self.assertIn('listen 443 ssl http2;', nginx)
        self.assertIn('server_name stats.nyaaa.moe;', nginx)
        self.assertIn('/etc/nginx/ssl/nyan/origin.pem', nginx)
        self.assertIn('/etc/nginx/ssl/nyan/origin.key', nginx)
        self.assertIn('client_max_body_size 96m;', nginx)
        self.assertIn('proxy_request_buffering on;', nginx)
        self.assertIn('proxy_read_timeout 120s;', nginx)
        self.assertIn('root /var/www/nyan;', nginx)
        self.assertIn('try_files $uri @backend;', nginx)
        self.assertIn('proxy_pass http://127.0.0.1:8080;', nginx)

        pay_unit = (ROOT / 'deploy/nyan-payment.service').read_text(encoding='utf-8')
        for snippet in ('User=nyan', 'Group=nyan', 'WorkingDirectory=/opt/nyan',
                        'ExecStart=/opt/nyan/.venv/bin/python payment_bot.py',
                        'After=network-online.target nyan.service',
                        'ProtectSystem=strict', 'ReadWritePaths=/opt/nyan'):
            self.assertIn(snippet, pay_unit)

        backup_sh = (ROOT / 'deploy/nyan-backup.sh').read_text(encoding='utf-8')
        self.assertIn('PRAGMA busy_timeout=15000;', backup_sh)
        self.assertIn('zstd -3', backup_sh)
        self.assertIn('zstd -t', backup_sh)
        self.assertLess(backup_sh.index('zstd -t'), backup_sh.index('.sqlite3.gz'))
        self.assertIn('/etc/nyan/offsite-backup.env', backup_sh)

        disk_sh = (ROOT / 'deploy/nyan-disk-alert.sh').read_text(encoding='utf-8')
        self.assertNotRegex(disk_sh, re.compile(r'^\s*(?:source|\.)\s+.*env', re.M))
        self.assertIn('--threshold', disk_sh)
        self.assertIn('--test', disk_sh)
        self.assertIn('logger ', disk_sh)
        self.assertIn('api.telegram.org/bot', disk_sh)

        needrestart = (ROOT / 'deploy/needrestart-nyan.conf').read_text(encoding='utf-8')
        for svc in ('nyan', 'nyan-payment', 'nyan-backup', 'nyan-disk-alert'):
            self.assertIn(svc, needrestart)
            self.assertIn('$nrconf{override_rc}', needrestart)

        yuki = (ROOT / 'deploy/yuki-memory.conf').read_text(encoding='utf-8')
        self.assertIn('[Service]', yuki)
        self.assertIn('MemoryHigh=2500M', yuki)
        self.assertIn('MemoryMax=3200M', yuki)
        self.assertIn('MemorySwapMax=512M', yuki)


class AcceptanceCoverageGapTests(unittest.IsolatedAsyncioTestCase):
    def test_seed_history_actual_queries_explain_plan_clean(self):
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time()) - 10 * 86400
        batch = []
        for idx in range(130):
            sender = 100 if idx % 2 == 0 else 300
            suffix = ''.join(chr(97 + (idx // (26 ** p)) % 26) for p in range(3))
            batch.append((
                idx + 1,
                dict(chat_id=300, sender_id=sender, sent_at=now + idx, text=f'kw{suffix}', type='text'),
            ))
        import_batch(h.repo, 1, 100, batch)

        traced = []
        h.db.set_trace_callback(traced.append)
        try:
            for _ in range(20):
                seed_for_import(h.repo, 100, 300, now=now + 5 * 86400)
                row = h.db.execute(
                    'SELECT state, words_state FROM business_history_seeds WHERE account_id=300 AND chat_id=100'
                ).fetchone()
                if row and row['state'] == 'complete' and row['words_state'] == 'snapshot':
                    break
            else:
                self.fail('seed_for_import did not reach complete/snapshot')
        finally:
            h.db.set_trace_callback(None)

        seen_selects = [
            q for q in traced
            if 'FROM business_stats_seen' in q and q.lstrip().upper().startswith('SELECT')
        ]
        side_word_selects = [
            q for q in traced
            if 'FROM business_stats_side_words' in q and q.lstrip().upper().startswith('SELECT')
        ]
        self.assertTrue(seen_selects)
        self.assertTrue(side_word_selects)
        for q in traced:
            self.assertNotIn('NOT INDEXED', q.upper())

        for q in seen_selects:
            if 'ORDER BY s.rowid' in q:
                plan = ' | '.join(r[3] for r in h.db.execute('EXPLAIN QUERY PLAN ' + q).fetchall())
                self.assertIn('business_seen_seed_cursor', plan)
                self.assertNotIn('USE TEMP B-TREE FOR ORDER BY', plan)

        for q in side_word_selects:
            plan = ' | '.join(r[3] for r in h.db.execute('EXPLAIN QUERY PLAN ' + q).fetchall())
            self.assertIn('sqlite_autoindex_business_stats_side_words_1', plan)
            self.assertNotIn('USE TEMP B-TREE FOR ORDER BY', plan)

    def test_sync_product_erase_batches_and_preserves_other_owners(self):
        h = Harness()
        self.addCleanup(h.close)
        now = int(time.time())
        count = ERASE_BATCH_SIZE + 150
        h.db.executemany(
            'INSERT INTO messages VALUES(?,?,?,?,?)',
            [('c', 200, i, '{}', now) for i in range(1, count + 1)],
        )
        h.db.executemany(
            'INSERT INTO business_stats_seen(connection_id,chat_id,message_id,observed_at,account_id) VALUES(?,?,?,?,?)',
            [('c', 200, i, now, 100) for i in range(1, count + 1)],
        )
        h.db.executemany(
            'INSERT INTO archive_messages(owner_id,account_id,chat_id,message_id,created_at) VALUES(1,100,200,?,?)',
            [(i, now) for i in range(1, count + 1)],
        )
        h.db.execute("INSERT INTO messages VALUES('d',400,1,'{}',?)", (now,))
        h.db.execute('INSERT INTO archive_messages(owner_id,account_id,chat_id,message_id,created_at) VALUES(3,300,400,1,?)', (now,))
        h.db.commit()

        from product_state import delete_batches_sync as real_sync_batches
        batch_tables = []

        def spy_sync(db, table, where, args=(), batch_size=500):
            batch_tables.append((table, batch_size))
            return real_sync_batches(db, table, where, args, batch_size=batch_size)

        with patch('product_state.delete_batches_sync', side_effect=spy_sync):
            stamp = now * 1000 + 500
            h.product.erase(1, h.inbox, stamp=stamp)

        self.assertIn(('messages', ERASE_BATCH_SIZE), batch_tables)
        self.assertIn(('archive_messages', ERASE_BATCH_SIZE), batch_tables)
        self.assertEqual(h.db.execute("SELECT COUNT(*) FROM messages WHERE connection_id='c'").fetchone()[0], 0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_messages WHERE owner_id=1').fetchone()[0], 0)
        self.assertGreaterEqual(
            h.db.execute('SELECT erased_through FROM account_state WHERE account_id=100').fetchone()[0],
            stamp,
        )
        self.assertEqual(h.db.execute("SELECT COUNT(*) FROM messages WHERE connection_id='d'").fetchone()[0], 1)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_messages WHERE owner_id=3').fetchone()[0], 1)

    async def test_webapp_four_concurrent_worker_slots_and_semaphore_timeout(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        db_path = Path(tmpdir.name) / 'slots.sqlite3'
        h = Harness(str(db_path))
        configure_sqlite(h.db, wal=True)
        self.addCleanup(h.close)

        h.routes.update({200: 2, 400: 4, 500: 5})
        now = int(time.time()) - 5
        for acc, owner in h.routes.items():
            h.repo.record_message(
                f'c{acc}', acc, owner, 1,
                dict(chat_id=900, sender_id=900, sent_at=now, text='hi', type='text'),
            )

        app = webapp.create_app(TOKEN, h.repo, BusinessToolsService(h.bot, h.repo, None, {}), h.routes, product=h.product)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        lock = threading.Lock()
        active = 0
        max_active = 0
        four_entered = threading.Event()
        release = threading.Event()
        real_web_chats = webapp.web_chats

        def blocking_web_chats(worker_repo, owner, *args, **kwargs):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
                if active >= 4:
                    four_entered.set()
            release.wait(timeout=5)
            with lock:
                active -= 1
            return real_web_chats(worker_repo, owner, *args, **kwargs)

        orig_wait_for = asyncio.wait_for
        observed_timeouts = []

        async def fast_wait_for(aw, timeout):
            observed_timeouts.append(timeout)
            if timeout == 2.0:
                return await orig_wait_for(aw, 0.05)
            return await orig_wait_for(aw, timeout)

        with patch('business_tools.webapp.web_chats', side_effect=blocking_web_chats):
            tasks = [
                asyncio.create_task(client.get('/api/overview', headers={'Authorization': 'tma ' + signed(acc)}))
                for acc in (100, 200, 300, 400)
            ]
            entered = await asyncio.to_thread(four_entered.wait, 3)
            self.assertTrue(entered, f'Expected 4 concurrent workers, saw max_active={max_active}')
            self.assertEqual(max_active, 4)

            with patch('business_tools.webapp.asyncio.wait_for', side_effect=fast_wait_for):
                fifth = await client.get('/api/overview', headers={'Authorization': 'tma ' + signed(500)})
            self.assertEqual(fifth.status, 429)
            self.assertEqual(fifth.headers.get('Retry-After'), '3')
            self.assertIn(2.0, observed_timeouts)

            release.set()
            responses = await asyncio.gather(*tasks)
            self.assertTrue(all(r.status == 200 for r in responses), [r.status for r in responses])


if __name__ == '__main__':
    unittest.main()
