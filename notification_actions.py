"""One-time next actions after a delivered edit/delete notification."""
import os
import time
from telebot import types
from mini_app_links import mini_app_url


def notification_keyboard(db, owner):
    if db.execute('SELECT 1 FROM notification_ui_state WHERE owner_id=?', (owner,)).fetchone():
        return None
    kb = types.InlineKeyboardMarkup()
    url = os.getenv('WEBAPP_URL', '').strip()
    if url:
        kb.row(types.InlineKeyboardButton('Открыть статистику', web_app=types.WebAppInfo(mini_app_url(url))))
    else:
        kb.row(types.InlineKeyboardButton('Открыть статистику', callback_data='ny:stats'))
    return kb


def record_delivery(db, owner, event_at=None):
    if 'first_event_at' not in {r[1] for r in db.execute('PRAGMA table_info(notification_ui_state)')}:
        db.execute('ALTER TABLE notification_ui_state ADD COLUMN first_event_at INTEGER')
    db.execute('INSERT OR IGNORE INTO notification_ui_state(owner_id,first_delivered_at,first_event_at) VALUES(?,?,?)', (owner, int(time.time()),event_at))
    db.commit()


def first_delete(db, owner):
    # Additive migration also works for existing installations and test fixtures.
    columns = {r[1] for r in db.execute('PRAGMA table_info(notification_ui_state)')}
    if 'first_delete_at' not in columns:
        db.execute('ALTER TABLE notification_ui_state ADD COLUMN first_delete_at INTEGER')
    return not db.execute('SELECT 1 FROM notification_ui_state WHERE owner_id=? AND first_delete_at IS NOT NULL', (owner,)).fetchone()


def record_delete_delivery(db, owner, event_at=None):
    record_delivery(db, owner, event_at)
    db.execute('UPDATE notification_ui_state SET first_delete_at=COALESCE(first_delete_at,?) WHERE owner_id=?', (int(time.time()), owner))
    db.commit()


def media_caption(record):
    label = {'photo':'Фото', 'voice':'Голосовое', 'video':'Видео',
             'video_note':'Кружок', 'document':'Файл', 'audio':'Аудио',
             'sticker':'Стикер', 'animation':'Анимация'}.get(record.get('type'), 'Файл')
    duration = (record.get('metadata') or {}).get('duration')
    if duration and record.get('type') == 'voice':
        label += f' {int(duration)//60}:{int(duration)%60:02}'
    if record.get('_digest_position'):
        label += ' ' + str(record['_digest_position'])
    if record.get('caption'):
        label += ' · подпись: ' + record['caption'][:350]
    return label


def connection_notice(enabled):
    kb = types.InlineKeyboardMarkup()
    if enabled:
        kb.row(types.InlineKeyboardButton('Проверить сообщения', callback_data='ny:check'))
        url=os.getenv('WEBAPP_URL','').strip()
        kb.row(types.InlineKeyboardButton('Открыть статистику', **({'web_app':types.WebAppInfo(mini_app_url(url))} if url else {'callback_data':'ny:stats'})))
        return '<b>Аккаунт подключён</b>\nСообщения из выбранных чатов будут появляться в статистике. Проверим, что всё работает?', kb
    kb.row(types.InlineKeyboardButton('Подключить аккаунт', callback_data='ny:connect'))
    return 'Аккаунт отключён. Новые сообщения не сохраняются — подключи его снова.', kb
