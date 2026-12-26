"""Личный журнал правок и удалений для Telegram Business аккаунтов."""

from runtime_version import require_python
require_python()

import asyncio
from contextvars import ContextVar
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from dotenv import load_dotenv
from telebot import types
from handler_errors import InteractiveBot
from telebot import asyncio_helper
from reliable import AtomicConnection, DurableInbox, DeliveryBudget, ensure_outbox_indexes
from product_state import ProductState
from erasure_guard import ErasureGuard
from telebot.asyncio_helper import ApiTelegramException
from telebot.util import content_type_media, content_type_service

from access_control import AccessManager
from message_crypto import MessageCipher, EncryptionError, is_record_blob
from business_notifications import chat_identity
from business_tools import BusinessToolsModule, cache_revision
from sqlite_pragmas import configure_sqlite
from profile_monitor import ProfileMonitorModule
from profile_monitor.access import MTProtoAccess


load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
from safe_logging import install as install_safe_logging
install_safe_logging()
log = logging.getLogger(__name__)

from startup_config import preflight
preflight(Path(__file__).with_name('.env'))

try:
    message_cipher = MessageCipher.from_env(Path(__file__).with_name('.env'))
except EncryptionError as exc:
    raise SystemExit(str(exc)) from None


def required_int(name):
    try:
        return int(os.environ[name])
    except (KeyError, ValueError) as exc:
        raise SystemExit(f"Укажите числовое значение {name} в .env") from exc


TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN or TOKEN == "123456:replace_me":
    raise SystemExit("Укажите BOT_TOKEN в .env")

my_chat_id = required_int("MY_CHAT_ID")
try:
    my_account_ids = [int(item.strip()) for item in os.environ["MY_ACCOUNT_IDS"].split(",") if item.strip()]
except (KeyError, ValueError) as exc:
    raise SystemExit("Укажите числовые ID в MY_ACCOUNT_IDS (через запятую)") from exc
if not my_account_ids or len(set(my_account_ids)) != len(my_account_ids):
    raise SystemExit("MY_ACCOUNT_IDS должен содержать хотя бы один уникальный ID")

second_chat_id = None
second_account_ids = []
if os.getenv("SECOND_ACCOUNT_IDS"):
    if os.getenv("SECOND_CHAT_ID") is None:
        raise SystemExit("Укажите SECOND_CHAT_ID вместе с SECOND_ACCOUNT_IDS")
    second_chat_id = required_int("SECOND_CHAT_ID")
    try:
        second_account_ids = [int(item.strip()) for item in os.environ["SECOND_ACCOUNT_IDS"].split(",") if item.strip()]
    except ValueError as exc:
        raise SystemExit("SECOND_ACCOUNT_IDS должен содержать числовые ID через запятую") from exc
    if not second_account_ids or len(set(second_account_ids)) != len(second_account_ids):
        raise SystemExit("SECOND_ACCOUNT_IDS должен содержать хотя бы один уникальный ID")
    if second_chat_id == my_chat_id:
        raise SystemExit("MY_CHAT_ID и SECOND_CHAT_ID должны быть разными, чтобы уведомления не смешивались")
    overlap = set(second_account_ids) & set(my_account_ids)
    if overlap:
        raise SystemExit(f"SECOND_ACCOUNT_IDS не должен пересекаться с MY_ACCOUNT_IDS: {sorted(overlap)}")

def retention_env(name, default):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise SystemExit(name + " должен быть числом") from exc
    if value < 1:
        raise SystemExit(name + " должен быть положительным")
    return value


retention_days = retention_env("RETENTION_DAYS", 30)
archive_retention_days = retention_env("ARCHIVE_RETENTION_DAYS", 20)
stats_detail_retention_days = retention_env("STATS_DETAIL_RETENTION_DAYS", 600)


def parse_account_labels(all_account_ids):
    """ACCOUNT_LABELS вида '111111:Home,222222:Work' — необязательные подписи аккаунтов."""
    labels = {}
    for chunk in os.getenv("ACCOUNT_LABELS", "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        account, _, label = chunk.partition(":")
        try:
            labels[int(account.strip())] = label.strip()
        except ValueError as exc:
            raise SystemExit("ACCOUNT_LABELS должен иметь вид 'ID:подпись,ID:подпись'") from exc
    return {account_id: labels.get(account_id, f"Аккаунт · {str(account_id)[-4:]}") for account_id in all_account_ids}


routes = {account_id: my_chat_id for account_id in my_account_ids}
routes.update({account_id: second_chat_id for account_id in second_account_ids})
account_labels = parse_account_labels(my_account_ids + second_account_ids)
admin_ids = set(my_account_ids)
db_path = Path(os.getenv("DB_PATH", "messages.sqlite3"))
db_path.parent.mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(db_path, factory=AtomicConnection)
db.row_factory = sqlite3.Row
configure_sqlite(db, wal=True)
try:
    from startup_config import tighten_permissions
    tighten_permissions(db_path, Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm"),
                        Path(__file__).with_name(".env"))
except OSError:
    pass
try:
    message_cipher.validate_database_key(db)
except EncryptionError as exc:
    db.close()
    raise SystemExit(str(exc)) from None
erasure_guard = ErasureGuard(db_path.with_name('erasure-guard.aes'), message_cipher)
erasure_guard.initialize(db, allow_empty=os.getenv('ALLOW_EMPTY_ERASURE_LEDGER')=='1')
from business_tools.backup import backup_database
if not db.execute("SELECT 1 FROM sqlite_master WHERE name='business_stats_progress'").fetchone():
    backup_database(db, "before-update", cipher=message_cipher)
db.executescript("""
CREATE TABLE IF NOT EXISTS connections (
    connection_id TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL,
    enabled INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    connection_id TEXT NOT NULL,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    data TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (connection_id, chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS messages_created_at ON messages(created_at);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipient_id INTEGER NOT NULL,
    data TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    retry_at INTEGER NOT NULL DEFAULT 0,
    deferred INTEGER NOT NULL DEFAULT 0,
    media_sent INTEGER NOT NULL DEFAULT 0,
    text_parts_sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    recipient_id INTEGER PRIMARY KEY,
    only_others INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS style_emojis (
    recipient_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    emoji_id TEXT NOT NULL,
    alt TEXT NOT NULL,
    PRIMARY KEY (recipient_id, event)
);
CREATE TABLE IF NOT EXISTS notification_storm (
    outbox_id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, account_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL, at INTEGER NOT NULL, buffered INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS storm_chat ON notification_storm(owner_id,account_id,chat_id,at);
CREATE TABLE IF NOT EXISTS unseen_deletions (
    owner_id INTEGER NOT NULL, account_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
    last_at INTEGER NOT NULL, pending_id INTEGER, PRIMARY KEY(owner_id,account_id,chat_id)
);
CREATE INDEX IF NOT EXISTS unseen_deletions_last_at ON unseen_deletions(last_at);
CREATE TABLE IF NOT EXISTS notification_unseen_stats (
    owner_id INTEGER PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS notification_ui_state (
    owner_id INTEGER PRIMARY KEY,
    first_delivered_at INTEGER NOT NULL,
    first_event_at INTEGER
);
""")
outbox_columns = {row[1] for row in db.execute("PRAGMA table_info(outbox)")}
for column, definition in {
    "media_sent": "INTEGER NOT NULL DEFAULT 0",
    "text_parts_sent": "INTEGER NOT NULL DEFAULT 0",
    "failed": "INTEGER NOT NULL DEFAULT 0",
    "deferred": "INTEGER NOT NULL DEFAULT 0",
    "last_error": "TEXT",
}.items():
    if column not in outbox_columns:
        db.execute(f"ALTER TABLE outbox ADD COLUMN {column} {definition}")
ensure_outbox_indexes(db)
if 'pending_id' not in {row[1] for row in db.execute('PRAGMA table_info(unseen_deletions)')}:
    db.execute('ALTER TABLE unseen_deletions ADD COLUMN pending_id INTEGER')
if db.execute("PRAGMA user_version").fetchone()[0] < 1:
    # Новое оформление заменяет сохранённые ранее значки заголовков один раз.
    db.execute("DELETE FROM style_emojis WHERE event IN ('delete', 'edit')")
    db.execute("PRAGMA user_version=1")
# Older builds may have left events in a storm buffer.  They are delivered
# immediately by this build, without waiting for a digest window.
db.execute('UPDATE outbox SET retry_at=0,deferred=0 WHERE deferred=1')
db.execute('DELETE FROM notification_storm')
db.commit()
access = AccessManager(db, routes, account_labels, set(routes))
try:
    mtproto_access = MTProtoAccess(routes, set(my_account_ids) | {my_chat_id},
                                  os.getenv("MTPROTO_ALLOWED_USER_IDS", ""))
except ValueError as exc:
    raise SystemExit(str(exc)) from None
bot = InteractiveBot(TOKEN)
inbox = DurableInbox(db, message_cipher)
# Seed explicitly configured friends once; /revoke remains effective across restarts.
db.execute('CREATE TABLE IF NOT EXISTS initial_access_seeds(user_id INTEGER PRIMARY KEY)')
for invited_id in mtproto_access.allowed_ids - mtproto_access.operator_ids:
    if not db.execute('SELECT 1 FROM initial_access_seeds WHERE user_id=?',(invited_id,)).fetchone():
        if invited_id not in routes:
            access.grant(invited_id)
        db.execute('INSERT INTO initial_access_seeds VALUES(?)',(invited_id,))
db.commit()
product = ProductState(db, routes)
from memberships import Memberships
from billing import Billing
from billing_ui import BillingUI
from stars_payments import StarsPayments
legacy_accounts = set(access.protected_ids) | {row['user_id'] for row in access.list()}
memberships = Memberships(db, {routes[a] for a in legacy_accounts if a in routes})
product.memberships = memberships
billing = Billing.from_env(memberships, routes)
from subscription_lifecycle import SubscriptionLifecycle
subscription_notices = SubscriptionLifecycle(bot, billing)
stars_payments = StarsPayments(bot, billing, notices=subscription_notices)
from growth import Growth
growth = Growth(db, routes, admin_ids,
    {int(os.getenv('SUBSCRIPTION_TEST_USER_ID') or '0')}, os.getenv('BOT_USERNAME',''))
from referrals import Referrals
from test_subscription_ui import DEFAULT_TEST_ACCOUNT
try:
    referral_test_ids = {int(value.strip()) for value in os.getenv('REFERRAL_TEST_USER_IDS','').split(',') if value.strip()}
except ValueError:
    raise SystemExit('REFERRAL_TEST_USER_IDS должен содержать числовые ID через запятую') from None
referrals = Referrals(memberships,growth,routes,admin_ids,billing.amount,
    referral_test_ids | growth.internal_ids | {DEFAULT_TEST_ACCOUNT,int(os.getenv('SUBSCRIPTION_TEST_USER_ID') or '0')})
product.growth = growth
product.erasure_guard = erasure_guard
mtproto_access.collection_check = lambda owner: any(product.allows(a) for a,o in routes.items() if o==owner)
delivery_budget = DeliveryBudget(db)
current_delivery = ContextVar('current_delivery', default=None)


def paced_send(method):
    async def send(recipient, *args, **kwargs):
        from ui_messages import with_icon_keyboard
        async def deliver(*values,**options):return await limited_send(method,*values,**options)
        return await with_icon_keyboard(deliver,recipient,*args,**kwargs)
    send._nyan_paced = True
    return send


for method_name in ('send_message','send_photo','send_voice','send_video','send_video_note',
                    'send_animation','send_sticker','send_document','send_audio','send_media_group'):
    setattr(bot, method_name, paced_send(getattr(bot, method_name)))


def paced_edit(method, recipient_position=1):
    async def edit(*args, **kwargs):
        recipient = kwargs.get('chat_id', args[recipient_position] if len(args)>recipient_position else None)
        if recipient is not None:
            await delivery_budget.take(recipient)
        try:
            return await method(*args, **kwargs)
        except ApiTelegramException as exc:
            if recipient is not None and exc.error_code == 429:
                delay = int((exc.result_json or {}).get('parameters',{}).get('retry_after',1))
                delivery_budget.postpone(recipient, max(1,delay))
            raise
    return edit


for method_name in ('edit_message_media','edit_message_caption','edit_message_text','edit_message_reply_markup'):
    setattr(bot, method_name, paced_edit(getattr(bot, method_name), 0 if method_name=='edit_message_reply_markup' else 1))


def notification_target(payload):
    if payload.get('digest'):
        return next((target for item in payload['digest'] if (target := notification_target(item)) is not None), None)
    if payload.get('event') not in ('edit','delete','profile_change','text_notification'):
        return None
    if payload.get('event')=='text_notification' and payload.get('source')!='business_tools':
        return None
    if not product.notifications(payload.get("owner_id") or routes.get(payload.get("account_id")), payload.get("event"), ((payload.get("old") or payload.get("new") or {}).get("sender_id")==payload.get("account_id")) if payload.get("account_id") is not None else None):
        return None
    if payload.get('account_id') is not None and only_others_enabled(routes.get(payload['account_id'])) and (payload.get('old') or payload.get('new') or {}).get('sender_id') == payload['account_id']:
        return None
    if payload.get("account_id") is not None and not product.allows(payload["account_id"]):
        return None
    if payload.get("event") == "profile_change" and not mtproto_access.owner(payload.get("owner_id")):
        return None
    if payload.get("event") in ("profile_change", "text_notification"):
        owner_id = payload.get("owner_id")
        return owner_id if owner_id in routes.values() else None
    return routes.get(payload.get("account_id"))


def route_target(payload):
    """Resolve destination based strictly on active access/route/source (ignoring temporary pauses)."""
    if payload.get('digest'):
        return next((target for item in payload['digest'] if (target := route_target(item)) is not None), None)
    if payload.get('event') not in ('edit', 'delete', 'profile_change', 'text_notification'):
        return None
    if payload.get('event') == 'text_notification' and payload.get('source') != 'business_tools':
        return None
    if payload.get('event') == 'profile_change':
        owner_id = payload.get('owner_id')
        return owner_id if mtproto_access.owner(owner_id) and owner_id in routes.values() else None
    if payload.get('event') == 'text_notification':
        owner_id = payload.get('owner_id')
        return owner_id if owner_id in routes.values() else None
    return routes.get(payload.get('account_id'))


def refresh_saved_routes():
    """Apply the current allowlist to connections and queued notifications."""
    affected_owners = set()
    for row in db.execute("SELECT connection_id, account_id, recipient_id FROM connections").fetchall():
        recipient_id = routes.get(row["account_id"])
        new_recipient = recipient_id or 0
        if row["recipient_id"] != new_recipient:
            if row["recipient_id"]:
                affected_owners.add(row["recipient_id"])
            if new_recipient:
                affected_owners.add(new_recipient)
        db.execute(
            "UPDATE connections SET recipient_id=? WHERE connection_id=?",
            (new_recipient, row["connection_id"]),
        )
    for row in db.execute("SELECT id, recipient_id, data FROM outbox").fetchall():
        try:
            payload = json.loads(row["data"])
        except (ValueError, KeyError, TypeError):
            payload = {}
        recipient_id = route_target(payload)
        if recipient_id is None:
            db.execute("UPDATE outbox SET failed=1, last_error=? WHERE id=?", ("Доступ или источник уведомления не подтверждён", row["id"]))
        else:
            if row["recipient_id"] != recipient_id:
                if row["recipient_id"]:
                    affected_owners.add(row["recipient_id"])
                affected_owners.add(recipient_id)
            db.execute("UPDATE outbox SET recipient_id=? WHERE id=?", (recipient_id, row["id"]))
    for owner_id in affected_owners:
        cache_revision.bump(db, owner_id, commit=False)
    db.commit()


refresh_saved_routes()


def message_key(msg):
    return (msg.business_connection_id, msg.chat.id, msg.message_id)


def record_from_message(msg, reply_markup=None):
    kind = msg.content_type or (
        "paid_media" if getattr(msg, "paid_media", None) else
        "checklist" if getattr(msg, "checklist", None) else "unknown"
    )
    media = getattr(msg, kind, None)
    if kind == "photo":
        media = media[-1] if media else None
    chat = msg.chat
    chat_name = getattr(chat, "title", None) or " ".join(
        part for part in (getattr(chat, "first_name", None), getattr(chat, "last_name", None)) if part
    )
    chat_name = chat_name or getattr(chat, "username", None) or str(chat.id)
    from notification_content import capture_inline_keyboard, capture_metadata, entity_fingerprint
    keyboard_fingerprint, keyboard = capture_inline_keyboard(reply_markup, message_cipher)
    return {
        "_notification_metadata": capture_metadata(msg, message_cipher, keyboard),
        "_inline_keyboard_fingerprint": keyboard_fingerprint,
        "name": (msg.from_user.first_name if msg.from_user else "Пользователь"),
        "sender_id": (msg.from_user.id if msg.from_user else None),
        "username": (getattr(msg.from_user, "username", None) if msg.from_user else None),
        "type": kind,
        "text": msg.text if kind == "text" else None,
        "caption": msg.caption if kind != "text" else None,
        "details": message_details(msg),
        "file_id": getattr(media, "file_id", None),
        "file_unique_id": getattr(media, "file_unique_id", None),
        "chat_id": chat.id,
        "chat_name": chat_name,
        "chat_username": getattr(chat, "username", None),
        "sent_at": getattr(msg, "date", None),
        "edit_at": getattr(msg, "edit_date", None),
        "metadata": {
            "duration": getattr(media, "duration", None),
            **({"entities_fingerprint": fingerprint} if (fingerprint := entity_fingerprint(msg)) else {}),
        },
    }


def message_details(msg):
    kind = msg.content_type
    if kind == "contact" and msg.contact:
        contact = msg.contact
        name = " ".join(part for part in (contact.first_name, contact.last_name) if part)
        return f"{name}\nТелефон: {contact.phone_number}"
    if kind in ("location", "venue"):
        location = msg.location if kind == "location" else getattr(msg.venue, "location", None)
        if location:
            coordinates = f"{location.latitude}, {location.longitude}"
            if kind == "venue" and msg.venue:
                return f"{msg.venue.title}\n{msg.venue.address}\n{coordinates}"
            return coordinates
    if kind == "poll" and msg.poll:
        options = "\n".join(f"• {option.text}" for option in msg.poll.options)
        return f"{msg.poll.question}\n{options}"
    if kind == "dice" and msg.dice:
        return f"{msg.dice.emoji}: {msg.dice.value}"
    if getattr(msg, "checklist", None):
        checklist = msg.checklist
        return getattr(checklist, "title", None)
    if getattr(msg, "paid_media", None):
        return "Платное медиа (содержимое может быть недоступно боту)"
    return None


def only_others_enabled(recipient_id):
    row = db.execute("SELECT only_others FROM settings WHERE recipient_id=?", (recipient_id,)).fetchone()
    return bool(row["only_others"]) if row else True


def is_own_message(connection_id, record):
    return record.get("sender_id") == account_for(connection_id)


def custom_emoji_from_message(msg):
    for source in (msg, getattr(msg, "reply_to_message", None)):
        if source is None:
            continue
        value = getattr(source, "text", None) or getattr(source, "caption", None) or ""
        entities = getattr(source, "entities", None) or getattr(source, "caption_entities", None) or []
        encoded = value.encode("utf-16-le")
        for entity in entities:
            emoji_id = str(getattr(entity, "custom_emoji_id", "") or "")
            if entity.type != "custom_emoji" or not emoji_id.isdigit():
                continue
            start = entity.offset * 2
            end = start + entity.length * 2
            try:
                alt = encoded[start:end].decode("utf-16-le")
            except UnicodeDecodeError:
                continue
            if alt and len(alt) <= 16:
                return emoji_id, alt
    return None


def saved_emoji(recipient_id, event):
    return db.execute(
        "SELECT emoji_id, alt FROM style_emojis WHERE recipient_id=? AND event=?",
        (recipient_id, event),
    ).fetchone()


def save_message(key, record):
    db.execute(
        "INSERT INTO messages VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(connection_id, chat_id, message_id) DO UPDATE SET data=excluded.data",
        (*key, message_cipher.seal_record_blob(record), int(time.time())),
    )
    db.commit()


def load_message(key):
    row = db.execute(
        "SELECT data FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?", key
    ).fetchone()
    if not row:
        return None
    data = row["data"]
    if is_record_blob(data):
        return message_cipher.open_record_blob(data)
    # Transitional fallback for databases created before storage v2.
    record = json.loads(data)
    message_cipher.validate_record(record)
    return message_cipher.open_payload({'old': record})['old']


def enqueue(recipient_id, payload):
    if not product.notifications(recipient_id, payload.get("event"), ((payload.get("old") or payload.get("new") or {}).get("sender_id")==payload.get("account_id")) if payload.get("account_id") is not None else None):
        return
    if (db.execute("SELECT COUNT(*) FROM outbox WHERE recipient_id=? AND failed=0", (recipient_id,)).fetchone()[0] >= 2000
            or db.execute("SELECT COUNT(*) FROM outbox WHERE failed=0").fetchone()[0] >= 20000):
        db.execute('CREATE TABLE IF NOT EXISTS notification_drops(recipient_id INTEGER PRIMARY KEY,count INTEGER NOT NULL,last_at INTEGER NOT NULL)')
        db.execute('INSERT INTO notification_drops(recipient_id,count,last_at) VALUES(?,1,?) ON CONFLICT(recipient_id) DO UPDATE SET count=count+1,last_at=excluded.last_at', (recipient_id,int(time.time())))
        log.warning('Уведомление пропущено: очередь доставки заполнена; событие сохраняется')
        return
    cursor = db.execute(
        "INSERT INTO outbox(recipient_id, data, created_at) VALUES (?, ?, ?)",
        (recipient_id, json.dumps(message_cipher.protect_payload(payload), ensure_ascii=False), int(time.time())),
    )
    # Every deletion/edit is delivered immediately.  No memory buffers, digest
    # windows or coalescing: the durable outbox is the only queue.
    return cursor.lastrowid


async def recipient_for(connection_id):
    row = db.execute(
        "SELECT account_id, enabled FROM connections WHERE connection_id=?", (connection_id,)
    ).fetchone()
    if row:
        return routes.get(row["account_id"]) if row["enabled"] else None
    for attempt in range(3):
        try:
            connection = await bot.get_business_connection(connection_id)
            break
        except Exception:
            log.error("Не удалось получить бизнес-подключение (попытка %s)", attempt + 1)
            if attempt == 2:
                raise RuntimeError("connection_unavailable") from None
            await asyncio.sleep(attempt + 1)
    await store_connection(connection)
    return routes.get(connection.user.id) if connection.is_enabled else None


async def store_connection(connection, telemetry_key=None):
    account_id = connection.user.id
    recipient_id = routes.get(account_id)
    known = db.execute("SELECT enabled FROM connections WHERE connection_id=?", (connection.id,)).fetchone()
    if recipient_id is None and not known:
        log.info("Подключение аккаунта %s сохранено; ожидается регистрация через /start", account_id)
    db.execute(
        "INSERT INTO connections VALUES (?, ?, ?, ?) "
        "ON CONFLICT(connection_id) DO UPDATE SET account_id=excluded.account_id, "
        "recipient_id=excluded.recipient_id, enabled=excluded.enabled",
        (connection.id, account_id, recipient_id or 0, int(connection.is_enabled)),
    )
    db.commit()
    if recipient_id is not None:
        product.ensure(account_id, recipient_id)
        product.observe(account_id,connection.is_enabled)
        rights = getattr(connection, 'rights', None)
        db.execute('UPDATE account_state SET rights=? WHERE account_id=?',
                   (json.dumps({name:bool(getattr(rights,name,False)) for name in ('can_reply','can_read_messages','can_delete_sent_messages','can_delete_all_messages')} if rights else {}), account_id))
        db.commit()
        from business_tools import cache_revision
        cache_revision.bump(db, recipient_id)
        if not known or known['enabled'] != int(connection.is_enabled):
            tracker = getattr(product, 'growth', None)
            if tracker is not None:
                tracker.connected(recipient_id,connection.is_enabled,
                    'connection:'+str(telemetry_key or (connection.id+':'+str(int(time.time())))))
            business_tools.repo.reset_continuity(account_id)
        log.info("Состояние Business-подключения обновлено")
        if not known or known['enabled'] != int(connection.is_enabled):
            from notification_actions import connection_notice
            text, markup = connection_notice(connection.is_enabled)
            enqueue(recipient_id, dict(event='text_notification', source='business_tools', owner_id=recipient_id,
                text=text, parse_mode='HTML', keyboard=markup.to_dict()))
            db.commit()


@bot.business_connection_handler()
async def on_connection(connection):
    await store_connection(connection)


from public_ui import PublicUI
public_ui = PublicUI(bot, db, routes, account_labels, product, inbox, lambda: business_tools,
                     lambda: profile_monitor, mtproto_access)
def register_public_user(actor):
    if os.getenv('PUBLIC_REGISTRATION', '1') != '1' or not access.join(actor):
        return False
    product.ensure(actor, routes[actor])
    db.execute('UPDATE connections SET recipient_id=? WHERE account_id=?', (routes[actor], actor))
    db.commit()
    # A BusinessConnection can arrive before the first private /start.
    # Restore coverage from that saved connection without resuming a user's pause.
    enabled = db.execute('SELECT MAX(enabled) FROM connections WHERE account_id=?', (actor,)).fetchone()[0]
    product.observe(actor, bool(enabled))
    return True

public_ui.join = register_public_user
public_ui.growth = growth
public_ui.referrals = referrals
from web_auth import WebAuth
web_auth = WebAuth(db, routes, TOKEN, join_callback=register_public_user)
public_ui.web_auth = web_auth
subscription_ui = BillingUI(bot, billing, stars_payments if os.getenv('STARS_PAYMENTS_ENABLED', '1') == '1' else None)
from test_subscription_ui import TestSubscriptionUI, DEFAULT_TEST_ACCOUNT
test_subscriptions = TestSubscriptionUI(bot, billing, admin_ids,
    int(os.getenv('SUBSCRIPTION_TEST_USER_ID') or str(DEFAULT_TEST_ACCOUNT)))
subscription_ui.test_controls = test_subscriptions
subscription_ui.renderer = public_ui
subscription_ui.lifecycle = subscription_notices
subscription_ui.referrals = referrals
# Register before every other callback/message module: the cancel handlers
# must run first and return ContinueHandling so a pending admin text input
# never survives /menu, /admin or a navigation callback.
from admin_console import AdminConsole
admin_console = AdminConsole(bot, db, routes, memberships, billing, growth, access, inbox, public_ui)
admin_console.register()
from referral_ui import ReferralUI
referral_ui = ReferralUI(bot,referrals,public_ui)
referral_ui.register()
test_subscriptions.renderer = public_ui
public_ui.subscription = subscription_ui.screen
public_ui.register()
subscription_ui.register()
stars_payments.register()
test_subscriptions.register()
from growth_admin import GrowthAdmin
growth_admin = GrowthAdmin(growth,bot,public_ui)
growth_admin.register()
growth_admin.admin = admin_console


@bot.message_handler(commands=["grant", "revoke", "access"])
async def on_access(msg):
    if msg.chat.type != "private" or msg.chat.id != msg.from_user.id or msg.from_user.id not in admin_ids:
        return
    command, *args = (msg.text or "").split(maxsplit=2)
    command = command.split("@")[0]
    if command == "/access":
        rows = access.list()
        lines = [f"• {row['label']} ({row['user_id']})" for row in rows]
        await bot.send_message(msg.chat.id, "Доступ выдан:\n" + ("\n".join(lines) if lines else "никому"))
        return
    if not args:
        usage = "/grant user_id [имя]" if command == "/grant" else "/revoke user_id"
        await bot.send_message(msg.chat.id, f"Использование: {usage}")
        return
    try:
        user_id = int(args[0])
        if command == "/grant":
            newly_admitted = user_id not in routes
            access.grant(user_id, args[1] if len(args) > 1 else None)
            memberships.complimentary(user_id, True)
            refresh_saved_routes()
            product.ensure(user_id, user_id)
            if newly_admitted:
                product.collection(user_id, True)
                business_tools.repo.reset_continuity(user_id)
            cache_revision.bump(db, routes.get(user_id, user_id))
            try:
                await public_ui.welcome(user_id, invited=True)
            except Exception:
                pass
            await bot.send_message(
                msg.chat.id,
                f"Доступ для {user_id} выдан. Другу нужно отправить боту /start, "
                "затем открыть «Подключение». Уведомления придут в его личный чат.",
            )
        else:
            revoked_owner = routes.get(user_id, user_id)
            removed = access.revoke(user_id)
            if removed:
                memberships.complimentary(user_id, False)
                product.observe(user_id,False)
                db.execute('UPDATE account_state SET collecting=0,cutoff=? WHERE account_id=?',(int(time.time()*1000),user_id))
                db.commit()
                business_tools.repo.reset_continuity(user_id)
                refresh_saved_routes()
                cache_revision.bump(db, revoked_owner)
            await bot.send_message(msg.chat.id, "Доступ отозван" if removed else "ID не найден в списке")
    except ValueError as exc:
        await bot.send_message(msg.chat.id, str(exc))


@bot.message_handler(commands=["status", "retry_failed", "only_others", "style", "setemoji"])
async def on_control(msg):
    if msg.chat.type != "private" or msg.chat.id != msg.from_user.id:
        return
    recipient_id = routes.get(msg.from_user.id)
    command, *args = (msg.text or "").split()
    command = command.split("@")[0]
    if command == "/status":
        return await public_ui.page(msg.from_user.id,"status")
    if recipient_id is None:
        return
    if command == "/retry_failed":
        retried = 0
        for row in db.execute(
            "SELECT id, data FROM outbox WHERE recipient_id=? AND failed=1 AND created_at>?", (recipient_id,int(time.time())-7*86400)
        ).fetchall():
            try:
                payload = json.loads(row["data"])
            except (ValueError, KeyError, TypeError):
                continue
            target = notification_target(payload)
            if target != recipient_id:
                continue
            db.execute(
                "UPDATE outbox SET failed=0, attempts=0, retry_at=0, last_error=NULL WHERE id=?",
                (row["id"],),
            )
            retried += 1
        db.commit()
        await bot.send_message(msg.chat.id, f"Повторно поставлено в очередь: {retried}")
        return
    if command == "/setemoji":
        if not args or args[0].lower() not in ("delete", "edit"):
            await bot.send_message(msg.chat.id, "Добавь премиум-эмодзи к /setemoji delete для удалений или /setemoji edit для правок. Или ответь командой на сообщение с ним.")
            return
        found = custom_emoji_from_message(msg)
        if found is None:
            await bot.send_message(msg.chat.id, "Не вижу премиум-эмодзи. Добавь его к команде или ответь командой на сообщение с ним.")
            return
        emoji_id, alt = found
        db.execute(
            "INSERT INTO style_emojis VALUES (?, ?, ?, ?) "
            "ON CONFLICT(recipient_id, event) DO UPDATE SET emoji_id=excluded.emoji_id, alt=excluded.alt",
            (recipient_id, args[0].lower(), emoji_id, alt),
        )
        db.commit()
        await bot.send_message(msg.chat.id, "Эмодзи сохранён. Посмотри пример: /style")
        return
    if command == "/style":
        await bot.send_message(
            msg.chat.id,
            "Отправь /setemoji delete с премиум-эмодзи для удалений и /setemoji edit с другим эмодзи для правок. "
            "Или ответь командой на сообщение с нужным эмодзи. Это оформление только твоих уведомлений.\n\nПример:",
        )
        example = {"name": "Пример", "sender_id": None, "username": None, "sent_at": int(time.time())}
        example_account_id = next(a for a,o in routes.items() if o==recipient_id)
        example.update({"chat_id": 123456789, "chat_name": "Пример чата"})
        await send_rich_text(msg.chat.id, "delete", "Удалено сообщение", example_account_id, example, "Текст удалённого сообщения")
        await send_rich_text(msg.chat.id, "edit", "Изменено сообщение", example_account_id, example, "старый текст", "новый текст")
        return
    if command == "/only_others":
        if len(args) != 1 or args[0].lower() not in ("on", "off"):
            await bot.send_message(msg.chat.id, "Использование: /only_others on или /only_others off")
            return
        enabled = args[0].lower() == "on"
        db.execute(
            "INSERT INTO settings(recipient_id, only_others) VALUES (?, ?) "
            "ON CONFLICT(recipient_id) DO UPDATE SET only_others=excluded.only_others",
            (recipient_id, int(enabled)),
        )
        db.commit()
        await bot.send_message(
            msg.chat.id,
            "Уведомления о своих сообщениях выключены" if enabled else "Уведомления о своих сообщениях включены",
        )
        return


def enqueue_html_notification(recipient_id, text):
    enqueue(recipient_id, {
        "event": "text_notification", "source":"business_tools", "owner_id": recipient_id,
        "text": text, "parse_mode": "HTML",
    })
    db.commit()


def enqueue_profile_notification(recipient_id, text):
    if mtproto_access.owner(recipient_id):
        enqueue(recipient_id, {
            "event": "profile_change", "owner_id": recipient_id,
            "text": text, "parse_mode": "HTML",
        })
        db.commit()


profile_monitor = ProfileMonitorModule(
    bot, db, routes, os.getenv("PROFILE_DATA_DIR", "profile_data"), enqueue_profile_notification,
    os.getenv("UI_BANNER_PATH", "banner.jpg"),
    access_policy=mtproto_access,
)
business_tools = BusinessToolsModule(
    bot, db, routes, account_labels, os.getenv("PROFILE_DATA_DIR", "profile_data"),
    enqueue_html_notification, os.getenv("UI_BANNER_PATH", "banner.jpg"), message_cipher=message_cipher,
)
business_tools.ui.memberships = memberships


product.erasure_guard.apply(product, inbox)
business_tools.repo.archive.seed_existing()

CONTENT_TYPES = list(dict.fromkeys(
    content_type_media + content_type_service + ["paid_media", "checklist", "live_photo", "rich_message", None]
))


def account_for(connection_id):
    row = db.execute("SELECT account_id FROM connections WHERE connection_id=?", (connection_id,)).fetchone()
    return row[0] if row else None


def normalize_update(raw):
    for kind in ('business_message', 'edited_business_message'):
        if kind in raw:
            message = raw[kind]
            msg = types.Message.de_json(message)
            return {'kind': kind, 'connection_id': msg.business_connection_id,
                    'account_id': account_for(msg.business_connection_id), 'chat_id': msg.chat.id,
                    'message_id': msg.message_id, 'received_at': int(time.time()*1000),
                    'event_at': (msg.edit_date or msg.date) if kind=='edited_business_message' else msg.date,
                    'record': record_from_message(msg, message.get('reply_markup'))}
    if 'deleted_business_messages' in raw:
        event = raw['deleted_business_messages']
        return dict(kind='delete', connection_id=event['business_connection_id'],
                    account_id=account_for(event['business_connection_id']),
                    chat_id=event['chat']['id'], chat_name=event['chat'].get('title') or event['chat'].get('first_name') or 'чат',
                    message_ids=event['message_ids'], received_at=int(time.time()*1000))
    return {'kind': 'control', 'raw': raw}


def apply_business(uid, payload, recipient):
    connection, chat = payload['connection_id'], payload['chat_id']
    account = account_for(connection)
    record = payload.get('record') or {}
    event_at = (payload['received_at']//1000 if payload['kind']=='delete' else
                payload.get('event_at', record.get('edit_at') or record.get('sent_at')))
    if event_at is None or not product.allows(account, event_at):
        return
    state = db.execute('SELECT since,erased_through FROM account_state WHERE account_id=?',(account,)).fetchone()
    if payload['kind'] == 'delete':
        accepted_deletions = 0
        unseen = 0
        for mid in dict.fromkeys(payload['message_ids']):
            key = (connection, chat, mid)
            old = load_message(key)
            if not old:
                version=db.execute('SELECT deleted FROM message_versions WHERE connection_id=? AND chat_id=? AND message_id=?',key).fetchone()
                if version and version[0]:continue
                unseen += 1
                continue
            if (old.get('sent_at') or 0)*1000 < state['erased_through']:
                continue
            if not inbox.accept_version(key, old or {}, uid, deleted=True):
                continue
            accepted_deletions += 1
            db.execute('UPDATE account_state SET last_event=? WHERE account_id=?', (event_at, account))
            business_tools.repo.archive.record(recipient,account,key,str(uid),'delete',old)
            self_deleted = business_tools.consume_self_deleted(*key)
            business_tools.service.record_deletion(recipient, account, key, old, self_deleted)
            if old and not self_deleted and not (only_others_enabled(recipient) and old.get('sender_id') == account):
                enqueue(recipient, dict(event='delete', old=old, account_id=account, deleted_at=event_at))
            db.execute('DELETE FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?', key)
        # Deletions of messages whose body was never saved are ignored: they
        # are mostly old history cleanup before connection and would be spam.
        # A passive counter is shown in /status, without any push.
        if unseen and not state['erased_through']:
            from notification_unseen import record_unseen
            record_unseen(db, recipient, unseen, event_at)
        tracker = getattr(product, 'growth', None)
        if tracker is not None and accepted_deletions:
            tracker.business(recipient,uid,'delete',accepted_deletions,now=payload['received_at']//1000)
        return
    key = (connection, chat, payload['message_id'])
    new = payload['record']
    old = load_message(key)
    subject = (old or new) if payload['kind']=='edited_business_message' else new
    subject_at = subject.get('sent_at') or 0
    if subject_at*1000 < state['erased_through']:
        return
    if payload['kind']=='edited_business_message' and not old and subject_at < state['since']:
        return
    if not inbox.accept_version(key, new, uid):
        tombstone=db.execute('SELECT deleted FROM message_versions WHERE connection_id=? AND chat_id=? AND message_id=?',key).fetchone()
        if tombstone and tombstone[0] and payload['kind']=='business_message':
            # Late metadata may complete statistics, never revive the message body.
            business_tools.repo.record_message(connection,account,recipient,key[2],new)
        return
    db.execute('UPDATE account_state SET last_event=? WHERE account_id=?', (event_at, account))
    if payload['kind']=='edited_business_message' and old:
        business_tools.repo.archive.record(recipient,account,key,str(uid),'edit',old)
    if payload['kind'] == 'business_message':
        business_tools.repo.record_message(connection, account, recipient, key[2], new)
    else:
        # A first-seen edit is a known message, with an unknown original body.
        business_tools.repo.record_message(connection, account, recipient, key[2], old or new)
        changed = business_tools.service.record_edit(recipient, account, key, old, new)
        if changed and old and not message_cipher.records_equal(old, new) and not (only_others_enabled(recipient) and new.get('sender_id') == account):
            enqueue(recipient, dict(event='edit', old=old, new=new, account_id=account))
    save_message(key, new)
    tracker = getattr(product, 'growth', None)
    if tracker is not None:
        tracker.business(recipient,uid,payload['kind'],now=payload['received_at']//1000)


async def dispatch_incoming(uid, payload):
    if payload['kind'] == 'control':
        raw = payload['raw']
        tracker = getattr(product,'growth',None)
        if tracker is not None:
            message = raw.get('message') or (raw.get('callback_query') or {}).get('message') or {}
            sender = (raw.get('callback_query') or {}).get('from') or message.get('from') or {}
            actor = sender.get('id')
            text = message.get('text') or ''
            action = text.split()[0].split('@')[0] if text.split() else ''
            subscription_start=action=='/start' and text.split(maxsplit=1)[1:]==['subscription']
            if actor in routes and message.get('chat',{}).get('type')=='private' and message['chat']['id']==actor and (action!='/start' or subscription_start):
                data = (raw.get('callback_query') or {}).get('data') or ''
                kind = ('checkout_open' if data=='bill:pay' else 'subscription_view' if data=='bill:menu' or action=='/subscription' or subscription_start
                        else 'payment_attempt' if data.startswith(('bill:buy:','bill:stars:')) else 'callback' if data else 'command')
                tracker.ui(routes[actor],'telegram:'+str(uid),kind)
        if (raw.get('message') or {}).get('successful_payment'):
            # Do not let the SDK swallow a receipt-processing exception: the
            # durable worker must retry it before advancing its checkpoint.
            await stars_payments.successful(types.Message.de_json(raw['message']))
        elif (raw.get('message') or {}).get('refunded_payment'):
            stars_payments.refunded(types.Message.de_json(raw['message']))
        elif raw.get('subscription'):
            stars_payments.subscription_changed(types.BotSubscriptionUpdated.de_json(raw['subscription']), uid)
        elif 'business_connection' in raw:
            await store_connection(types.BusinessConnection.de_json(raw['business_connection']),str(uid))
        else:
            await bot.process_new_updates([types.Update.de_json(raw)])
        inbox.done(uid)
        return
    recipient = await recipient_for(payload['connection_id'])
    # No await inside this transaction: repositories, outbox and checkpoint commit together.
    with db.event_transaction():
        if recipient is not None:
            apply_business(uid, payload, recipient)
        inbox.done(uid)


async def durable_polling():
    async def get_updates(**kwargs):
        # Subscribe to payment state changes without altering the reliable queue protocol.
        kwargs['allowed_updates'] = list(dict.fromkeys([*kwargs.get('allowed_updates', []), 'subscription', 'inline_query']))
        return await asyncio_helper.get_updates(TOKEN, **kwargs)
    processor = asyncio.create_task(inbox.work(dispatch_incoming, normalize_update), name='incoming-worker')
    poll_task = asyncio.create_task(
        inbox.poll(get_updates, normalize_update, priority=stars_payments.prioritize), name='incoming-poll'
    )
    try:
        while not poll_task.done():
            done, _ = await asyncio.wait({poll_task, processor}, return_when=asyncio.FIRST_COMPLETED)
            if processor in done and not poll_task.done():
                # Polling must never keep advancing the checkpoint with no live consumer.
                if not processor.cancelled():
                    exc = processor.exception()
                    if exc is not None:
                        poll_task.cancel()
                        await asyncio.gather(poll_task, return_exceptions=True)
                        raise exc
                processor = asyncio.create_task(inbox.work(dispatch_incoming, normalize_update), name='incoming-worker')
        await poll_task
    finally:
        for task in (processor, poll_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(processor, poll_task, return_exceptions=True)



def describe(record):
    if record["type"] == "text":
        return record.get("text") or "(пустой текст)"
    from business_tools.service import media_name
    result = {'voice':'Голосовое сообщение','video_note':'Видеосообщение'}.get(record['type'],media_name(record['type']))
    if record.get("details"):
        result += "\n" + record["details"]
    if record.get("caption"):
        result += "\nПодпись: " + record["caption"]
    return result


def sent_time(record):
    stamp = record.get("sent_at")
    if stamp is None:
        return "неизвестно"
    moscow = timezone(timedelta(hours=3))
    return datetime.fromtimestamp(stamp, moscow).strftime("%d.%m.%Y %H:%M МСК")


def valid_username(record):
    username = record.get("username") or ""
    return username if re.fullmatch(r"[A-Za-z0-9_]{1,32}", username) else None


def emoji_html(emoji_id, alt):
    return f'<tg-emoji emoji-id="{emoji_id}">{escape(alt)}</tg-emoji>'


async def send_text(recipient_id, value):
    # 1800 символов оставляют запас для эмодзи, считающихся двумя UTF-16 единицами.
    for pos in range(0, len(value), 1800):
        await limited_send(bot.send_message, recipient_id, value[pos:pos + 1800])


async def send_rich_text(
    recipient_id, event, title, account_id, record, body, after=None,
    start_part=0, mark_part=None, reply_markup=None,
):
    from notification_content import body_fragment, legacy_notification, render_notification, render_rich_notification

    after_text = after or ''
    chosen = saved_emoji(recipient_id, event)
    note = ''
    if record.get('_first_delete'):
        from product_copy import FIRST_DELETE_NOTE
        note = FIRST_DELETE_NOTE

    before_limit, before_chunk = (700, 1600) if event == 'edit' else (1500, 1800)
    after_limit = 700

    def tail_count(value, offset, chunk):
        return (max(0, len(value) - offset) + chunk - 1) // chunk

    text_parts = 1 + tail_count(body, before_limit, before_chunk)
    if event == 'edit':
        text_parts += tail_count(after_text, after_limit, before_chunk)

    if start_part == 0 and text_parts > 1 and callable(getattr(bot, 'send_rich_message', None)):
        from telebot import asyncio_helper as telegram_api, types as telegram_types
        from ui_messages import with_icon_keyboard

        try:
            rich_html = render_rich_notification(event, record, body, after_text, note, chosen)
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError, OverflowError):
            rich_html = None
        if rich_html:
            message = telegram_types.InputRichMessage(html=rich_html)

            async def send(recipient, message, **options):
                # The SDK helper returns the accepted result as JSON. Parsing
                # new response block types after delivery can fail on older SDKs.
                return await telegram_api.send_rich_message(bot.token, recipient, message, **options)

            async def paced_rich_send(*args, **options):
                return await limited_send(send, *args, **options)

            try:
                await with_icon_keyboard(paced_rich_send, recipient_id, message, reply_markup=reply_markup)
            except ApiTelegramException as exc:
                method_missing = exc.error_code == 404 and 'not found' in str(exc.description).lower()
                if exc.error_code != 400 and not method_missing:
                    raise
            else:
                # Use the same progress counter as the regular delivery, so
                # retries of a subsequent attachment skip the whole text.
                if mark_part:
                    mark_part(text_parts)
                return

    try:
        rich, plain = render_notification(event, record, body, after, record.get('_new_record'))
    except Exception:
        rich, plain = legacy_notification(event,record,body,after)
    if chosen:
        import re as emoji_pattern
        rich=emoji_pattern.sub(r'^<tg-emoji\b[^>]*>.*?</tg-emoji>',
            lambda _:emoji_html(chosen['emoji_id'],chosen['alt']),rich,count=1)
    if note:
        rich += '\n\n' + note
        plain += '\n\n' + note
    if start_part == 0:
        import time as render_time
        renderer = globals().get('public_ui')
        degraded = renderer and recipient_id in renderer.plain_icon_chats and render_time.monotonic() < renderer.icon_retry_at.get(recipient_id, 0)
        try:
            await limited_send(bot.send_message, recipient_id, plain if degraded else rich, parse_mode=None if degraded else "HTML", reply_markup=reply_markup)
        except ApiTelegramException as exc:
            if exc.error_code != 400:
                raise
            if renderer:
                renderer.plain_icon_chats.add(recipient_id)
                renderer.icon_retry_at[recipient_id] = render_time.monotonic() + 3600
            await limited_send(bot.send_message, recipient_id, plain, reply_markup=reply_markup)
        if mark_part:
            mark_part(1)
    continuations = []
    def append_tail(source, value, offset, size, label=''):
        for pos in range(offset, len(value), size):
            continuations.append((label + value[pos:pos+size], escape(label) + body_fragment(source,value,pos,pos+size)))
    if event == "edit":
        append_tail(record, body, before_limit, before_chunk, 'Продолжение «Было»:\n')
        append_tail(record.get('_new_record') or {}, after_text, after_limit, before_chunk, 'Продолжение «Стало»:\n')
    else:
        append_tail(record, body, before_limit, before_chunk)
    for index, (plain_part, rich_part) in enumerate(continuations, start=1):
        if index < start_part:
            continue
        try:
            await limited_send(bot.send_message, recipient_id, rich_part, parse_mode='HTML')
        except ApiTelegramException as exc:
            if exc.error_code != 400:raise
            await limited_send(bot.send_message, recipient_id, plain_part)
        if mark_part:
            mark_part(index + 1)



async def send_media(recipient_id, record):
    file_id = record.get("file_id")
    if not file_id:
        return
    methods = {
        "photo": bot.send_photo,
        "voice": bot.send_voice,
        "video": bot.send_video,
        "video_note": bot.send_video_note,
        "animation": bot.send_animation,
        "sticker": bot.send_sticker,
        "document": bot.send_document,
        "audio": bot.send_audio,
    }
    method = methods.get(record["type"])
    if method:
        from notification_actions import media_caption
        caption = media_caption(record)
        if record['type'] in ('video_note', 'sticker'):
            await limited_send(bot.send_message, recipient_id, caption)
            await limited_send(method, recipient_id, file_id)
        else:
            await limited_send(method, recipient_id, file_id, caption=caption)


async def send_notification(
    recipient_id, payload, media_sent=False, mark_media_sent=None,
    text_parts_sent=0, mark_text_part=None,
):
    def active():
        context=globals().get('current_delivery')
        current=context.get() if context is not None else None
        return not current or (db.execute('SELECT 1 FROM outbox WHERE id=?',(current[0],)).fetchone() is not None and notification_target(current[1])==recipient_id)
    if payload.get('digest'):
        from notification_digest import deliver_digest, restore_digest
        def persist_plan(sealed):
            current = current_delivery.get()
            if current:
                row = db.execute('SELECT data FROM outbox WHERE id=?',(current[0],)).fetchone()
                if row:
                    saved = json.loads(row[0]);saved['digest_plan'] = sealed
                    db.execute('UPDATE outbox SET data=? WHERE id=?',(json.dumps(saved,ensure_ascii=False),current[0]))
                    db.commit()
        def restore(plan,completed):
            current=current_delivery.get()
            if current:restore_digest(db,current[0],payload,plan,completed)
        return await deliver_digest(recipient_id, payload, message_cipher, bot, limited_send,
                                    text_parts_sent, mark_text_part, send_media, db,
                                    allowed=lambda item: notification_target(item) == recipient_id, send_one=send_notification,
                                    persist_plan=persist_plan,restore=restore if current_delivery.get() else None,active=active)
    from notification_content import open_metadata
    payload = message_cipher.open_payload(payload)
    for field in ('old', 'new'):
        if payload.get(field):
            payload[field] = open_metadata(payload[field], message_cipher, include_keyboard=True)
    if payload.get('unseen_count'):
        # Legacy rows from builds with "didn't have time to see" notices are
        # drained silently; the passive counter was already updated on intake.
        return
    if payload["event"] in ("profile_change", "text_notification"):
        if text_parts_sent == 0:
            from telebot import types as notification_types
            markup = notification_types.InlineKeyboardMarkup.de_json(payload['keyboard']) if payload.get('keyboard') else None
            await limited_send(bot.send_message, recipient_id, payload["text"], parse_mode=payload.get("parse_mode"), **({'reply_markup':markup} if markup else {}))
            if mark_text_part:
                mark_text_part(1)
        return
    old = dict(payload["old"])
    old['deleted_at'] = payload.get('deleted_at')
    if payload.get('new'):
        old['edit_at'] = payload['new'].get('edit_at')
        old['_new_record'] = payload['new']
    account_id = payload["account_id"]
    from notification_actions import notification_keyboard, record_delivery
    markup = notification_keyboard(db, recipient_id) if text_parts_sent == 0 else None
    if payload["event"] == "delete":
        from notification_actions import first_delete, record_delete_delivery
        old['_first_delete'] = first_delete(db, recipient_id)
        await send_rich_text(
            recipient_id, "delete", "Удалено сообщение", account_id, old, describe(old),
            start_part=text_parts_sent, mark_part=mark_text_part,
            reply_markup=markup,
        )
        if not active():return
        record_delete_delivery(db, recipient_id, payload.get('deleted_at'))
        if not media_sent:
            try:
                await send_media(recipient_id, old)
            except ApiTelegramException as exc:
                if exc.error_code != 400:
                    raise
                await limited_send(bot.send_message, recipient_id, "Файл уже недоступен в Telegram")
            if mark_media_sent:
                mark_media_sent()
        return
    new = payload["new"]
    await send_rich_text(recipient_id, "edit", "Изменено сообщение", account_id, old,
                         describe(old), describe(new), start_part=text_parts_sent,
                         mark_part=mark_text_part, reply_markup=markup)
    if not active():return
    record_delivery(db, recipient_id, new.get('edit_at'))
    if not media_sent:
        if old.get("file_unique_id") and old.get("file_unique_id") != new.get("file_unique_id"):
            try:
                await send_media(recipient_id, old)
            except ApiTelegramException as exc:
                if exc.error_code != 400:
                    raise
                await limited_send(bot.send_message, recipient_id, "Файл уже недоступен в Telegram")
        if mark_media_sent:
            mark_media_sent()


async def limited_send(method, recipient, *args, **kwargs):
    if method == getattr(bot, 'send_message', None):
        from telebot.types import LinkPreviewOptions
        if kwargs.get('link_preview_options') is None and not kwargs.get('disable_web_page_preview'):
            kwargs['link_preview_options'] = LinkPreviewOptions(is_disabled=True)
    if getattr(method,'_nyan_paced',False) is True:
        return await method(recipient,*args,**kwargs)
    await delivery_budget.take(recipient)
    current = current_delivery.get()
    if current and (not db.execute('SELECT 1 FROM outbox WHERE id=?',(current[0],)).fetchone() or notification_target(current[1]) != recipient):
        raise DeliveryCancelled()
    return await method(recipient, *args, **kwargs)


class DeliveryCancelled(Exception):
    pass


async def deliver_row(row):
    from notification_digest import DigestRestored
    token=current_delivery.set(None)
    try:
        payload = json.loads(row['data'])
        current_delivery.set((row['id'],payload))
        if row['deferred']:
            db.execute('UPDATE outbox SET deferred=0 WHERE id=?',(row['id'],));db.commit()
        if notification_target(payload) != row['recipient_id']:
            db.execute('DELETE FROM outbox WHERE id=?', (row['id'],)); db.commit()
            return
        def mark_media_sent():
            db.execute('UPDATE outbox SET media_sent=1 WHERE id=?', (row['id'],)); db.commit()
        def mark_text_part(count):
            db.execute('UPDATE outbox SET text_parts_sent=? WHERE id=?', (count,row['id'])); db.commit()
        await send_notification(row['recipient_id'], payload, media_sent=bool(row['media_sent']),
                                mark_media_sent=mark_media_sent, text_parts_sent=row['text_parts_sent'],
                                mark_text_part=mark_text_part)
    except DigestRestored:
        return  # Original rows are back in the outbox, with their own checkpoints.
    except DeliveryCancelled:
        db.execute('DELETE FROM outbox WHERE id=?',(row['id'],)); db.commit()
    except Exception as exc:
        attempts = row['attempts']+1
        code = getattr(exc, 'error_code', None)
        delay = min(3600, 15*2**min(attempts-1,8))
        if code == 429:
            delay = max(delay, int((exc.result_json or {}).get('parameters',{}).get('retry_after',1)))
            delivery_budget.postpone(row['recipient_id'], delay)
        failed = code in (400,401,403,404) or attempts >= 20
        db.execute('UPDATE outbox SET attempts=?,retry_at=?,failed=?,last_error=? WHERE id=?',
                   (attempts,int(time.time())+delay,int(failed),f'{type(exc).__name__}:{code or 0}',row['id']))
        db.commit()
        log.warning('Доставка %s отложена (%s)', row['id'], type(exc).__name__)
    else:
        tracker = getattr(product, 'growth', None)
        if tracker is not None and payload.get('event') in ('edit', 'delete'):
            tracker.delivered(row['recipient_id'], 'delivered:' + str(row['id']))
        db.execute('DELETE FROM outbox WHERE id=?',(row['id'],)); db.commit()
    finally:
        current_delivery.reset(token)


async def outbox_worker():
    active = {}
    health_at = 0
    try:
        while True:
            for recipient, task in list(active.items()):
                if task.done():
                    task.result(); del active[recipient]
            now = time.time()
            if now >= health_at:
                from notification_health import report_drops
                await report_drops(db, bot, routes)
                health_at = now + 60
            rows = db.execute("""SELECT o.* FROM outbox o
                WHERE o.failed=0 AND o.retry_at<=? AND NOT EXISTS(
                    SELECT 1 FROM delivery_cooldowns c WHERE c.recipient_id IN (o.recipient_id,0) AND c.until_at>?)
                AND o.id=(SELECT MIN(x.id) FROM outbox x WHERE x.recipient_id=o.recipient_id AND x.failed=0 AND (x.deferred=0 OR x.retry_at<=?))
                ORDER BY o.id LIMIT 32""",(now,now,now)).fetchall()
            for row in rows:
                if row['recipient_id'] not in active and len(active)<8:
                    active[row['recipient_id']] = asyncio.create_task(deliver_row(row))
            await asyncio.sleep(.05 if rows else .2)
    finally:
        for task in active.values(): task.cancel()
        await asyncio.gather(*active.values(), return_exceptions=True)


async def supervise_outbox():
    while True:
        try:
            await outbox_worker()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.error("Очередь уведомлений остановилась; перезапущу через 15 секунд")
            await asyncio.sleep(15)


async def maintain_storage():
    while True:
        try:
            now = int(time.time())
            from storage_maintenance import delete_batches
            side_cutoff=(datetime.now(timezone(timedelta(hours=3)))-timedelta(days=stats_detail_retention_days)).strftime('%Y-%m-%d')
            policies = [
                ('messages','created_at<?',(now-retention_days*86400,)),
                ('message_versions','deleted=0 AND changed_at<?',(now-retention_days*86400,)),
                ('message_versions','deleted=1 AND changed_at<?',(now-stats_detail_retention_days*86400,)),
                ('archive_versions','observed_at<?',(now-archive_retention_days*86400,)),
                ('archive_messages','created_at<? AND NOT EXISTS(SELECT 1 FROM archive_versions v WHERE v.entry_id=archive_messages.id)',(now-archive_retention_days*86400,)),
                ('outbox','created_at<?',(now-7*86400,)),
                ('delivery_cooldowns','until_at<?',(now-86400,)),
                ('notification_storm','at<? AND buffered=0',(now-180,)),
                ('unseen_deletions','last_at<? AND (pending_id IS NULL OR NOT EXISTS(SELECT 1 FROM outbox WHERE id=pending_id))',(now-86400,)),
                ('business_stats_events','detected_at<?',(now-stats_detail_retention_days*86400,)),
                ('business_stats_seen','observed_at<?',(now-stats_detail_retention_days*86400,)),
                ('business_stats_imported','imported_at<?',(now-stats_detail_retention_days*86400,)),
                ('observation_intervals','end_at IS NOT NULL AND end_at<?',(now-stats_detail_retention_days*86400,)),
                ('business_stats_side_words','day<?',(side_cutoff,)),
                ('profile_changes','created_at<?',(now-90*86400,)),
                ('business_stats_ui','updated_at<?',(now-7*86400,)),
                ('business_self_deletions','created_at<?',(now-86400,)),
                ('business_avatar_cache','expires_at<? OR (image IS NULL AND expires_at<?)',(now-7*86400,now)),
                ('data_confirmations','expires_at<?',(now,)),
                ('referral_ui_requests','expires_at<?',(now-86400,)),
                ('referral_day_grants','granted_at<?',(now-90*86400,)),
                ('web_sessions','expires_at<?',(now,)),
                ('web_login_challenges','expires_at<?',(now-3600,)),
                ('email_otp_codes','expires_at<?',(now-3600,)),
                ('subscription_notices',"kind IN ('d1','quiet7','soon3','expired') AND attempted_at<?",(now-365*86400,)),
            ]
            removed = 0
            for table,where,args in policies:
                if db.execute('SELECT 1 FROM sqlite_master WHERE name=?',(table,)).fetchone():
                    removed += await delete_batches(db,table,where,args)
            if removed:
                # Triggers were replaced by explicit per-owner revision bumps; a retention
                # delete must invalidate cached statistics for every affected owner.
                cache_revision.bump(db, 0, commit=False)
            from profile_monitor.retention import retire_photos
            with db:
                retire_photos(db,now-90*86400)
            from profile_monitor.retention import cleanup_files
            cleanup_files(db,os.getenv('PROFILE_DATA_DIR','profile_data'))
            inbox.prune()
            tracker = getattr(product,'growth',None)
            if tracker is not None:
                if callable(getattr(tracker,'prune_async',None)):
                    await tracker.prune_async()
                else:
                    tracker.prune()
            # Pending inbox is never aged out: health reports the oldest event for operator action.
            db.execute("INSERT OR REPLACE INTO business_stats_progress VALUES('maintenance_at',?)",(int(time.time()),))
            db.commit()
        except Exception as exc:
            log.error('Очистка хранилища отложена (%s)',
                      getattr(exc, 'sqlite_errorname', type(exc).__name__))
            db.rollback()
        await asyncio.sleep(60)


async def main():
    async def flush_growth_api():
        while True:
            await asyncio.sleep(15)
            try:
                tracker = getattr(globals().get('product'), 'growth', None)
                if tracker is not None:
                    tracker.flush_api()
            except Exception as exc:
                log.error('Сброс API-телеметрии отложен (%s)',
                          getattr(exc, 'sqlite_errorname', type(exc).__name__))
                db.rollback()

    from notification_capabilities import probe
    await probe(bot, db, my_chat_id)
    from offsite_backup import backup_loop
    offsite = asyncio.create_task(backup_loop(bot, db_path, message_cipher, os.getenv('BACKUP_CHAT_ID')))
    worker = asyncio.create_task(supervise_outbox())
    recovery = asyncio.create_task(business_tools.recover_history())
    maintenance = asyncio.create_task(maintain_storage())
    growth_flush = asyncio.create_task(flush_growth_api())
    payment_worker = asyncio.create_task(billing.reconcile())
    subscription_worker = asyncio.create_task(subscription_notices.run())
    admin_worker = asyncio.create_task(admin_console.run())
    web_runner = None
    payment_bot_app = None
    payment_bot_task = None
    try:
        await profile_monitor.start()
        if os.getenv('WEBAPP_URL'):
            from business_tools.webapp import start_server, validate_url
            validate_url(os.environ['WEBAPP_URL'])
            web_runner = await start_server(TOKEN, business_tools.repo, business_tools.service,
                                            routes, os.getenv('WEBAPP_HOST', '127.0.0.1'),
                                            int(os.getenv('WEBAPP_PORT', '8080')),
                                            os.getenv('WEBAPP_SSL_CERT'), os.getenv('WEBAPP_SSL_KEY'),
                                            profile_module=profile_monitor, product=product, inbox=inbox,
                                            memberships=memberships, billing=billing, growth_admin=growth_admin,
                                            web_auth=web_auth)
            log.info('Mini App запущен на порту %s', os.getenv('WEBAPP_PORT', '8080'))
        if os.getenv('PAYMENT_BOT_TOKEN') and os.getenv('PAYMENT_BOT_EMBEDDED') == '1':
            from payment_bot import PaymentBotApp
            payment_bot_app = PaymentBotApp(
                os.environ['PAYMENT_BOT_TOKEN'], db, routes, memberships, billing,
                access=access, product=product, admin_ids=admin_ids,
                test_user_id=int(os.getenv('SUBSCRIPTION_TEST_USER_ID') or '0'),
                stars_enabled=os.getenv('STARS_PAYMENTS_ENABLED') != '0',
                main_bot_username=os.getenv('BOT_USERNAME') or '',
            )
            payment_bot_task = asyncio.create_task(payment_bot_app.poll(), name='payment-bot')
        # The name is managed in BotFather. Reapplying it on each restart can
        # hit Telegram's long setMyName flood limit and must not stop polling.
        try:
            from bot_design import command_menu
            await bot.set_my_commands(command_menu())
            await bot.set_my_commands(command_menu(),scope=types.BotCommandScopeAllPrivateChats())
            await bot.set_my_commands(command_menu(),scope=types.BotCommandScopeAllPrivateChats(),language_code='ru')
        except Exception as exc:
            log.warning('Меню команд не обновлено (%s); продолжаю запуск', type(exc).__name__)
        log.info("Бот запущен")
        await durable_polling()
    finally:
        if payment_bot_task is not None:
            payment_bot_task.cancel()
        worker.cancel()
        recovery.cancel()
        maintenance.cancel()
        growth_flush.cancel()
        offsite.cancel()
        payment_worker.cancel()
        subscription_worker.cancel()
        admin_worker.cancel()
        tasks_to_await = [worker, recovery, maintenance, growth_flush, offsite, payment_worker, subscription_worker, admin_worker]
        if payment_bot_task is not None:
            tasks_to_await.append(payment_bot_task)
        await asyncio.gather(*tasks_to_await, return_exceptions=True)
        if payment_bot_app is not None:
            await payment_bot_app.close()
        await subscription_ui.close()
        await admin_console.close()
        try:
            if web_runner:
                await web_runner.cleanup()
        finally:
            try:
                tracker = getattr(globals().get('product'), 'growth', None)
                if tracker is not None:
                    try:
                        tracker.flush_api()
                    except Exception:
                        log.error('Финальный сброс API-телеметрии не удался')
                closer = getattr(billing, 'close', None)
                if callable(closer):
                    await closer()
                growth_admin.close()
                await profile_monitor.close()
            finally:
                try:
                    await bot.close_session()
                finally:
                    db.close()


if __name__ == "__main__":
    from shutdown_signals import run_with_signals
    from startup_config import InstanceLock
    instance_lock = InstanceLock(db_path.with_name(db_path.name + ".lock")).acquire()
    try:
        asyncio.run(run_with_signals(main))
    finally:
        instance_lock.release()
