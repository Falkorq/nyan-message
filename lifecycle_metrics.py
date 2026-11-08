"""Read existing daily counters for human notices; never open message bodies."""
import json
from datetime import datetime, timezone, timedelta


def communication_summary(db, routes, owner):
    """All retained messages, including imports and history without daily rows.

    Use the same owner/peer totals as the app's all-time view. A notification
    must not depend on delivered edits/deletions or lose old imported history.
    """
    accounts=[account for account,destination in tuple(routes.items()) if destination==owner]
    empty=dict(messages=0,own=0,peer=0,chats=0)
    if not accounts or not db.execute("SELECT 1 FROM sqlite_master WHERE name='business_chat_stats'").fetchone():
        return empty
    row=db.execute('SELECT COALESCE(SUM(owner_messages),0) own,COALESCE(SUM(peer_messages),0) peer,'
        'COUNT(DISTINCT CASE WHEN owner_messages+peer_messages>0 THEN chat_id END) chats '
        'FROM business_chat_stats WHERE owner_id=? AND account_id IN ('+','.join('?' for _ in accounts)+')',
        (owner,*accounts)).fetchone()
    return dict(messages=row['own']+row['peer'],own=row['own'],peer=row['peer'],chats=row['chats'])


def summary(db, routes, owner, since, until=None):
    start = datetime.fromtimestamp(since, timezone(timedelta(hours=3))).strftime('%Y-%m-%d')
    end = datetime.fromtimestamp(until,timezone(timedelta(hours=3))).strftime('%Y-%m-%d') if until is not None else '9999-12-31'
    totals = dict(messages=0,deleted=0,edits=0,chat=None)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='business_stats_daily'").fetchone():
        return totals
    chats={}
    for account,destination in tuple(routes.items()):
        if destination!=owner:continue
        for row in db.execute('SELECT chat_id,metrics FROM business_stats_daily WHERE account_id=? AND day>=? AND day<?',(account,start,end)):
            metrics=json.loads(row['metrics'])
            count=sum(metrics.get(p+'_n',0) for p in ('o','p'))
            totals['messages']+=count
            totals['deleted']+=sum(metrics.get(p+'_deleted',0) for p in ('o','p'))
            totals['edits']+=sum(metrics.get(p+'_edits',0) for p in ('o','p'))
            key=(account,row['chat_id']);chats[key]=chats.get(key,0)+count
    if chats:
        account,chat=max(chats,key=chats.get)
        row=db.execute('SELECT display_name FROM business_chat_stats WHERE owner_id=? AND account_id=? AND chat_id=?',(owner,account,chat)).fetchone()
        totals['chat']=(row[0] if row else None) or 'чат без названия'
    return totals


def event_summary(db, routes, owner, since=0, until=2**62):
    scope=[a for a,o in tuple(routes.items()) if o==owner]
    result=dict(count=0,latest=None,chat=None)
    if not scope or not db.execute("SELECT 1 FROM sqlite_master WHERE name='business_stats_events'").fetchone():return result
    rows=db.execute('SELECT s.account_id,e.chat_id,COUNT(*) n,MAX(e.detected_at) last_at FROM business_stats_events e '
        'JOIN business_stats_seen s USING(connection_id,chat_id,message_id) WHERE s.account_id IN ('+','.join('?' for _ in scope)+') '
        'AND e.detected_at>=? AND e.detected_at<? GROUP BY s.account_id,e.chat_id',(*scope,since,until)).fetchall()
    if rows:
        result['count']=sum(r['n'] for r in rows);result['latest']=max(r['last_at'] for r in rows)
        busiest=max(rows,key=lambda r:r['n'])
        row=db.execute('SELECT display_name FROM business_chat_stats WHERE owner_id=? AND account_id=? AND chat_id=?',(owner,busiest['account_id'],busiest['chat_id'])).fetchone()
        result['chat']=row[0] if row and row[0] else 'чат без названия'
    return result
