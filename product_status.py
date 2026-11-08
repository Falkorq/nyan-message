"""Human status from saved activity, without technical timestamps."""
import time
from datetime import datetime,timedelta,timezone
from product_copy import counted


def activity_status(db,routes,owner,now=None):
    now=int(time.time()) if now is None else now
    accounts=[a for a,o in tuple(routes.items()) if o==owner]
    if not accounts:return ''
    scope=','.join('?' for _ in accounts)
    active=db.execute('SELECT COUNT(DISTINCT chat_id) FROM business_chat_stats WHERE owner_id=? '
        'AND account_id IN ('+scope+') AND last_at>=?',(owner,*accounts,now-7*86400)).fetchone()[0]
    last=db.execute('SELECT MAX(last_event) FROM account_state WHERE owner_id=? AND account_id IN ('+scope+')',(owner,*accounts)).fetchone()[0]
    if not last:return 'Ждём первое сообщение из выбранных чатов.'
    zone=timezone(timedelta(hours=3));stamp=datetime.fromtimestamp(last,zone);today=datetime.fromtimestamp(now,zone)
    day='сегодня' if stamp.date()==today.date() else 'вчера' if (today.date()-stamp.date()).days==1 else stamp.strftime('%d.%m')
    lead=('Работают '+counted(active,'чат','чата','чатов') if active
          else 'За неделю активных чатов нет')
    return lead+' · последняя активность '+day+stamp.strftime(' в %H:%M')
