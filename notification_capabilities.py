"""A single quiet startup probe, visible in the owner's service report."""
import time
import asyncio


async def probe(bot, db, owner):
    db.execute('CREATE TABLE IF NOT EXISTS notification_capabilities(id INTEGER PRIMARY KEY,emoji_state TEXT NOT NULL,checked_at INTEGER NOT NULL)')
    state = 'unknown'
    try:
        message = await asyncio.wait_for(bot.send_message(owner, '<tg-emoji emoji-id="5879896690210639947">🗑</tg-emoji> Проверка оформления', parse_mode='HTML', disable_notification=True),8)
        state = 'available' if any(e.type=='custom_emoji' for e in (getattr(message,'entities',None) or [])) else 'unavailable'
        try:
            await bot.delete_message(owner,message.message_id)
        except Exception:
            pass
    except Exception as exc:
        state = 'unavailable' if getattr(exc,'error_code',None)==400 else 'unknown'
    db.execute('INSERT OR REPLACE INTO notification_capabilities VALUES(1,?,?)',(state,int(time.time())))
    db.commit()
