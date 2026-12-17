"""Targeted regression tests for audit fixes FIX-01..FIX-48 (excluding intentional FIX-05)."""
import asyncio
import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telebot import types
from telebot.asyncio_helper import ApiTelegramException

from billing import Billing
from bot_design import premium_button, strip_button_icons
from business_tools.export_import import import_batch
from erasure_guard import ErasureGuard
from memberships import Memberships, TERMS_VERSION
from payment_providers import CryptoPay, Invoice, PaymentError, XRocket
from profile_monitor.access import MTProtoAccess
from profile_monitor.ui import ProfileUI
from public_ui import PublicUI
from referral_wallet import ReferralWallet
from referrals import Referrals
from reliable import DurableInbox
from release_support import Harness
from startup_config import preflight


class AuditFixRegressionTests(unittest.IsolatedAsyncioTestCase):
    def test_fix01_crypto_defaults_off_and_preflight_blocks_prod_testnet(self):
        h = Harness()
        self.addCleanup(h.close)
        members = Memberships(h.db)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Billing.from_env(members, h.routes).providers, {})
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text('MESSAGE_ENCRYPTION_KEY=' + 'a' * 64 + '\n', encoding='utf-8')
            base = {
                'BOT_TOKEN': '123456:synthetic',
                'MY_CHAT_ID': '1',
                'MY_ACCOUNT_IDS': '100',
                'BOT_USERNAME': 'NyanTestBot',
                'WEBAPP_URL': 'https://prod.example.test',
                'CRYPTO_PAYMENTS_ENABLED': '1',
                'CRYPTOPAY_TOKEN': 'synthetic-token',
                'CRYPTOPAY_TESTNET': '1',
            }
            with self.assertRaises(SystemExit):
                preflight(env_file, base)
            preflight(env_file, dict(base, ALLOW_PAYMENT_TESTNET='1'))

    def test_fix03_stars_refund_recomputes_pro_and_reverses_referral_safely(self):
        from growth import Growth
        h = Harness()
        self.addCleanup(h.close)
        members = Memberships(h.db)
        growth = Growth(h.db, h.routes, {999})
        refs = Referrals(members, growth, h.routes, {999}, '149')
        wallet = refs.wallet
        members.referrals = refs
        now = int(time.time())
        h.db.execute('INSERT INTO referral_attributions(invitee_owner,inviter_owner,created_at,activated_at) VALUES(3,1,?,?)', (now - 100, now - 50))
        order_id = 'ord-stars-refund-1'
        h.db.execute(
            "INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status,subscription_root) "
            "VALUES(?,3,300,'stars','199','XTR',2592000,?,?, 'active',?)",
            (order_id, now, TERMS_VERSION, order_id),
        )
        h.db.commit()
        self.assertTrue(members.credit('stars', 'chg-1', order_id, '199', 'XTR', now=now))
        self.assertTrue(members.pro(3))
        growth.settlement(999, order_id, '149.00')
        self.assertEqual(wallet.balance(1), 5960)
        self.assertTrue(members.refund('stars', 'chg-1', order_id, now=now + 10))
        self.assertFalse(members.pro(3))
        self.assertEqual(wallet.balance(1), 0)
        self.assertFalse(members.refund('stars', 'chg-1', order_id, now=now + 20))

    def test_fix06_import_batch_commits_cleanly(self):
        h = Harness()
        self.addCleanup(h.close)
        batch = [(500, {
            'chat_id': 200,
            'chat_name': 'Alice',
            'chat_username': '',
            'sender_id': 200,
            'sent_at': int(time.time()) - 60,
            'type': 'text',
            'text': 'hello export',
            'metadata': {},
        })]
        added, skipped = import_batch(h.repo, 1, 100, batch)
        self.assertEqual((added, skipped), (1, 0))
        self.assertFalse(h.db.in_transaction)

    async def test_fix07_control_lanes_isolated_and_429_does_not_burn_attempts(self):
        h = Harness()
        self.addCleanup(h.close)
        inbox = DurableInbox(h.db, h.cipher)
        lane_a = inbox._control_lane({'message': {'chat': {'id': 111}, 'from': {'id': 111}}})
        lane_b = inbox._control_lane({'message': {'chat': {'id': 222}, 'from': {'id': 222}}})
        self.assertEqual(lane_a, 'control:111')
        self.assertEqual(lane_b, 'control:222')
        self.assertNotEqual(lane_a, lane_b)

        raw_upd = {'update_id': 1, 'message': {'chat': {'id': 111}, 'from': {'id': 111}}}
        inbox.persist([raw_upd], lambda u: {'kind': 'raw', 'raw': u})
        hit = asyncio.Event()

        async def handler(row, payload):
            hit.set()
            raise ApiTelegramException('sendMessage', SimpleNamespace(status_code=429, text='{"ok":false,"error_code":429,"description":"Too Many Requests","parameters":{"retry_after":30}}'), {'ok': False, 'error_code': 429, 'description': 'Too Many Requests', 'parameters': {'retry_after': 30}})

        task = asyncio.create_task(inbox.work(handler))
        await asyncio.wait_for(hit.wait(), 2)
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        row = h.db.execute('SELECT attempts, done_at, quarantined_at FROM incoming_updates WHERE update_id=1').fetchone()
        self.assertEqual(row['attempts'], 0)
        self.assertIsNone(row['done_at'])
        self.assertIsNone(row['quarantined_at'])

    async def test_fix08_chatstats_with_args_returns_continue_handling(self):
        from telebot.async_telebot import ContinueHandling
        h = Harness()
        self.addCleanup(h.close)
        ui = PublicUI(h.bot, h.routes, None, h.product, h.inbox, None, None, None, None)
        handlers = []
        h.bot.message_handler = lambda **kw: (lambda f: handlers.append((kw, f)) or f)
        h.bot.callback_query_handler = lambda **kw: (lambda f: f)
        ui.register()
        chatstats_handler = next(f for kw, f in handlers if 'chatstats' in (kw.get('commands') or []))
        msg = SimpleNamespace(
            message_id=42,
            chat=SimpleNamespace(id=100, type='private'),
            from_user=SimpleNamespace(id=100),
            text='/chatstats @alice',
        )
        res = await chatstats_handler(msg)
        self.assertIsInstance(res, ContinueHandling)

    def test_fix09_my_chat_id_operator_authorized_even_outside_accounts(self):
        policy = MTProtoAccess({100: 999}, {999})
        self.assertTrue(policy.actor(999))
        self.assertEqual(policy.owner_for(999), 999)

    def test_fix16_checkmark_preserved_without_custom_emoji_and_on_strip_fallback(self):
        btn_plain = premium_button('Активно ✓', callback_data='x', icons_enabled=False)
        self.assertTrue(btn_plain.text.endswith('✓'))
        btn_icon = premium_button('Активно ✓', callback_data='x', icons_enabled=True)
        self.assertFalse(btn_icon.text.endswith('✓'))
        kb = types.InlineKeyboardMarkup()
        kb.row(btn_icon)
        stripped = strip_button_icons(kb)
        self.assertTrue(stripped.keyboard[0][0].text.endswith('✓'))

    def test_fix20_cryptopay_and_xrocket_validate_invoice_id_and_billing_accept(self):
        cp = CryptoPay('tok')
        with self.assertRaises(PaymentError):
            cp.parse({'status': 'paid', 'amount': '149', 'asset': 'RUB', 'payload': 'ord'})
        xr = XRocket('tok', 'secret')
        with self.assertRaises(PaymentError):
            xr.parse({'status': 'paid', 'amount': '149', 'currency': 'RUB', 'payload': 'ord'})

        h = Harness()
        self.addCleanup(h.close)
        members = Memberships(h.db)
        billing = Billing(members, h.routes, {'cryptobot': cp}, 'https://example.test', amount='149')
        order_id = 'ord-crypto-val-1'
        h.db.execute(
            "INSERT INTO purchase_orders(id,owner_id,payer_id,provider,amount,currency,period_seconds,created_at,terms_version,status) "
            "VALUES(?,1,100,'cryptobot','149.00','RUB',2592000,1000,?,'pending')",
            (order_id, TERMS_VERSION),
        )
        h.db.commit()
        with self.assertRaises(PaymentError):
            billing.accept('cryptobot', Invoice('inv-1', order_id, '1', 'RUB', 'paid'))

    def test_fix21_retention_queries_use_indexes(self):
        h = Harness()
        self.addCleanup(h.close)
        from business_tools.avatars import AvatarCache
        from growth import Growth
        from profile_monitor.repository import ProfileRepository
        AvatarCache(None, h.db)
        growth = Growth(h.db, h.routes, set())
        ProfileRepository(h.db)
        Referrals(Memberships(h.db), growth, h.routes, set(), '149')
        queries = [
            "EXPLAIN QUERY PLAN DELETE FROM growth_events WHERE at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM growth_visits WHERE at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM business_stats_side_words WHERE day < '2025-01-01'",
            "EXPLAIN QUERY PLAN DELETE FROM business_stats_ui WHERE updated_at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM business_avatar_cache WHERE expires_at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM profile_changes WHERE created_at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM profile_photos WHERE created_at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM data_confirmations WHERE expires_at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM referral_day_grants WHERE granted_at < 100",
            "EXPLAIN QUERY PLAN DELETE FROM referral_ui_requests WHERE expires_at < 100",
        ]
        for sql in queries:
            plan = ' '.join(str(r[-1]) for r in h.db.execute(sql).fetchall())
            self.assertIn('INDEX', plan.upper(), f'{sql} -> {plan}')

    def test_fix23_erasure_guard_rejects_rollback_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness()
            self.addCleanup(h.close)
            g1 = ErasureGuard(Path(tmp) / 'guard.json', h.cipher)
            g1.initialize(h.db, allow_empty=True)
            g1.record(100, 1000)
            snapshot = (Path(tmp) / 'guard.json').read_bytes()
            g1.record(100, 2000)
            # Roll back sidecar file to older sequence while DB has newer seq -> must reject!
            (Path(tmp) / 'guard.json').write_bytes(snapshot)
            g2 = ErasureGuard(Path(tmp) / 'guard.json', h.cipher)
            with self.assertRaises(RuntimeError):
                g2.initialize(h.db)

    async def test_fix28_profile_ui_pending_add_ttl_expires(self):
        h = Harness()
        self.addCleanup(h.close)
        with tempfile.TemporaryDirectory() as tmp:
            ui = ProfileUI(h.bot, SimpleNamespace(), SimpleNamespace(), h.routes, tmp)
            handlers = []
            h.bot.message_handler = lambda **kw: (lambda f: handlers.append((kw, f)) or f)
            h.bot.callback_query_handler = lambda **kw: (lambda f: f)
            ui.register()
            # Expired pending_add entry must not match the pending_add filter.
            ui.pending_add[100] = {'owner': 1, 'at': time.monotonic() - 400}
            pending_filter = next(kw['func'] for kw, _ in handlers if 'func' in kw)
            msg = SimpleNamespace(chat=SimpleNamespace(id=100, type='private'), from_user=SimpleNamespace(id=100), text='@alice')
            self.assertFalse(pending_filter(msg))
            self.assertNotIn(100, ui.pending_add)


if __name__ == '__main__':
    unittest.main()
