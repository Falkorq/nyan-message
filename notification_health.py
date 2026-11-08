"""Small, honest delivery diagnostics with a persistent daily rate limit."""
import time


def silence_note(db, owner):
    row = db.execute('SELECT paused,edits FROM notification_preferences WHERE owner_id=?',(owner,)).fetchone()
    if row and row['paused']:
        return 'Уведомления на паузе — поэтому тихо. Включить?'
    if row and not row['edits']:
        return 'Уведомления о правках выключены — поэтому тихо. Включить?'
    return ''


async def report_drops(db, bot, routes):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='notification_drops'").fetchone():
        return
    columns={r[1] for r in db.execute('PRAGMA table_info(notification_drops)')}
    if 'notified_at' not in columns:
        db.execute('ALTER TABLE notification_drops ADD COLUMN notified_at INTEGER NOT NULL DEFAULT 0')
        db.execute('ALTER TABLE notification_drops ADD COLUMN reported_count INTEGER NOT NULL DEFAULT 0')
    now=int(time.time())
    for row in db.execute('SELECT * FROM notification_drops WHERE count>reported_count AND notified_at<=?', (now-86400,)).fetchall():
        if row['recipient_id'] not in routes.values():continue
        prefs=db.execute('SELECT paused FROM notification_preferences WHERE owner_id=?',(row['recipient_id'],)).fetchone()
        if prefs and prefs['paused']:continue
        count=row['count']-row['reported_count']
        # Reserve before network: an ambiguous failure must not create daily spam.
        db.execute('UPDATE notification_drops SET notified_at=?,reported_count=count WHERE recipient_id=?',(now,row['recipient_id']))
        db.commit()
        try:
            from product_copy import counted
            verb=' не поместилось' if count%10==1 and count%100!=11 else ' не поместились'
            await bot.send_message(row['recipient_id'],counted(count,'уведомление','уведомления','уведомлений')+verb+' в очередь. События сохранены.')
        except Exception:
            pass
