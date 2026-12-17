"""Useful return notices, guarded by current collection, privacy and a daily cap."""
from bot_design import premium_button
import time
from datetime import datetime, timedelta, timezone
from telebot import types
from lifecycle_metrics import summary
from product_copy import counted, PRO_FEATURES
from mini_app_links import mini_app_url

MOSCOW=timezone(timedelta(hours=3))
KINDS=('d5','d14','monthly')


def action_keyboard(label, callback):
    kb=types.InlineKeyboardMarkup();kb.row(premium_button(label,callback_data=callback));return kb


def card_keyboard(month=False, wrapped=False):
    from subscription_lifecycle import statistics_keyboard
    first=statistics_keyboard(False).keyboard[0][0]
    web_app=getattr(first,'web_app',None)
    label='Собрать итоги месяца' if month else 'Собрать мой Wrapped' if wrapped else 'Собрать карточку'
    if not web_app:return action_keyboard(label,'ny:wrapped')
    kb=types.InlineKeyboardMarkup()
    kb.row(premium_button(label,
        web_app=types.WebAppInfo(mini_app_url(web_app.url,'cards'+('/month' if month else '/all' if wrapped else '')))))
    return kb


class EngagementLifecycle:
    def __init__(self, notices):
        self.notices=notices;self.db=notices.db;self.billing=notices.billing

    def states(self, owner):
        accounts=[a for a,o in tuple(self.billing.routes.items()) if o==owner]
        if not accounts:return []
        return self.db.execute('SELECT * FROM account_state WHERE account_id IN ('+','.join('?' for _ in accounts)+') '
            'AND collecting=1 AND EXISTS(SELECT 1 FROM connections c WHERE c.account_id=account_state.account_id AND c.enabled=1)',accounts).fetchall()

    def eligible(self, owner, key=None):
        if owner not in self.billing.routes.values():return False
        user=self.db.execute('SELECT erased_at FROM growth_users WHERE user_id=?',(owner,)).fetchone()
        if not user or user['erased_at'] is not None or not self.states(owner):return False
        prefs=self.db.execute('SELECT paused FROM notification_preferences WHERE owner_id=?',(owner,)).fetchone()
        if prefs and prefs['paused']:return False
        if key:
            start=int(datetime.fromtimestamp(time.time(),MOSCOW).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
            if self.db.execute('SELECT 1 FROM subscription_notices WHERE owner_id=? AND notice_key<>? AND attempted_at>=? '
                'AND kind IN ('+','.join('?' for _ in KINDS)+')',(owner,key,start,*KINDS)).fetchone():return False
        return True

    async def tick(self):
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='growth_users'").fetchone():return
        now=int(time.time());today=datetime.fromtimestamp(now,MOSCOW)
        for owner in set(self.billing.routes.values()):
            if now<self.notices.retry_after:return
            if not self.eligible(owner):continue
            if today.day==1:
                end=today.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
                start=(end-timedelta(days=1)).replace(day=1)
                counts=summary(self.db,self.billing.routes,owner,int(start.timestamp()),int(end.timestamp()))
                if counts['messages']:
                    key=f'monthly:{owner}:{start:%Y-%m}'
                    await self.notices.send_once(key,owner,'monthly','За прошлый месяц в статистике — '+
                        counted(counts['messages'],'сообщение','сообщения','сообщений')+'. Собрать итоги месяца?',
                        card_keyboard(True),lambda:self.eligible(owner,key))
            user=self.db.execute('SELECT registered_at,legacy FROM growth_users WHERE user_id=?',(owner,)).fetchone()
            if user and not user['legacy'] and user['registered_at'] and 14*86400<=now-user['registered_at']<15*86400 and not self.billing.memberships.pro(owner):
                key=f'd14:{owner}:{user["registered_at"]}'
                await self.notices.send_once(key,owner,'d14','Что откроет Pro\n\n'+PRO_FEATURES+' Уведомления остаются бесплатными.',
                    action_keyboard('Подписка','bill:menu'),lambda:self.eligible(owner,key) and not self.billing.memberships.pro(owner))
