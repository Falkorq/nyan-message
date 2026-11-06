"""One-time next actions after a delivered edit/delete notification."""
import os
import time
from telebot import types


def notification_keyboard(db, owner):
    if db.execute('SELECT 1 FROM notification_ui_state WHERE owner_id=?', (owner,)).fetchone():
        return None
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton('Настроить уведомления', callback_data='ny:notifications'))
    url = os.getenv('WEBAPP_URL', '').strip()
    if url:
        kb.row(types.InlineKeyboardButton('Открыть статистику', web_app=types.WebAppInfo(url)))
    else:
        kb.row(types.InlineKeyboardButton('Открыть статистику', callback_data='ny:stats'))
    return kb


def record_delivery(db, owner):
    db.execute('INSERT OR IGNORE INTO notification_ui_state VALUES(?,?)', (owner, int(time.time())))
    db.commit()
