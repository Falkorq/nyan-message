"""One-time channel bonuses and persistent, non-repeating subscription notices."""
import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
from telebot import types
from billing_icons import payment_button
from profile_monitor.style import TEXT_EMOJI_IDS

log=logging.getLogger(__name__)


def statistics_keyboard():
    kb=types.InlineKeyboardMarkup()
    url=os.getenv('WEBAPP_URL','').strip().rstrip('/')
    try:
        parsed=urlsplit(url)
        if parsed.scheme!='https' or not parsed.netloc or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
            url=None
    except ValueError:
        url=None
    if url:
        kb.row(types.InlineKeyboardButton('Открыть статистику',web_app=types.WebAppInfo(url),
            icon_custom_emoji_id=TEXT_EMOJI_IDS['chat_stats'][0]))
    else:
        kb.row(types.InlineKeyboardButton('Открыть статистику',callback_data='ny:stats',
            icon_custom_emoji_id=TEXT_EMOJI_IDS['chat_stats'][0]))
    kb.row(payment_button('Моя подписка','bill:menu'))
    return kb


class SubscriptionLifecycle:
    def __init__(self, bot, billing):
        self.bot,self.billing,self.db=bot,billing,billing.db
        self.channel=(os.getenv('PRO_BONUS_CHANNEL','@nyanPJ')).strip()
        if self.channel and not re.fullmatch(r'@[A-Za-z0-9_]{5,32}',self.channel):
            raise ValueError('PRO_BONUS_CHANNEL must be a public @channel username')
        self.retry_after=0
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS subscription_notices(
            notice_key TEXT PRIMARY KEY,owner_id INTEGER NOT NULL,kind TEXT NOT NULL,
            state TEXT NOT NULL,attempted_at INTEGER NOT NULL,retry_at INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE IF NOT EXISTS subscription_notice_meta(id INTEGER PRIMARY KEY);
        ''')
        # Introducing notices must not send receipts for old purchases.
        if not self.db.execute('SELECT 1 FROM subscription_notice_meta WHERE id=1').fetchone():
            self.db.execute("INSERT OR IGNORE INTO subscription_notices(notice_key,owner_id,kind,state,attempted_at) "
                "SELECT 'paid:'||id,owner_id,'paid','historical',0 FROM purchase_orders WHERE credited_at IS NOT NULL")
            self.db.execute('INSERT INTO subscription_notice_meta VALUES(1)')
        self.db.commit()
        self.retry_after=self.db.execute("SELECT COALESCE(MAX(retry_at),0) FROM subscription_notices WHERE state='retry'").fetchone()[0]
        self.checks={}

    def bonus_available(self, owner):
        return bool(self.channel and not self.db.execute('SELECT 1 FROM membership_bonuses WHERE owner_id=?',(owner,)).fetchone())

    async def claim(self, actor):
        owner=self.billing.routes.get(actor)
        if owner is None or actor!=owner or not self.channel:
            raise ValueError('Бонус недоступен для этого аккаунта.')
        if not self.bonus_available(owner):
            return 'Бонус уже получен. Повторная подписка на канал не выдаёт его заново.'
        now=time.monotonic()
        if now-self.checks.get(actor,-100)<10:
            return 'Подождите 10 секунд перед повторной проверкой.'
        self.checks[actor]=now
        if len(self.checks)>2048:
            self.checks={a:t for a,t in self.checks.items() if now-t<60}
        try:
            # getChatMember is reliable for other users when the bot is an admin.
            me=await self.bot.get_me()
            admin=await self.bot.get_chat_member(self.channel,me.id)
            if admin.status not in ('administrator','creator'):
                return 'Проверка бонуса пока недоступна. Попробуйте позже.'
            member=await self.bot.get_chat_member(self.channel,actor)
        except Exception:
            return 'Не удалось проверить подписку на канал. Попробуйте позже.'
        if member.status not in ('member','administrator','creator') and not (member.status=='restricted' and getattr(member,'is_member',False)):
            return 'Подпишитесь на канал и нажмите «Проверить подписку».'
        # Re-check ownership after network awaits. DB uniqueness prevents two grants.
        if self.billing.routes.get(actor)!=owner:
            raise ValueError('Доступ к аккаунту изменился.')
        added=self.billing.memberships.grant_channel_bonus(owner,self.channel)
        return 'Готово: добавлены 7 дней Pro. Оплаченные дни сохранены.' if added else 'Бонус уже получен.'

    async def send_once(self, key, owner, kind, text, keyboard, valid):
        now=int(time.time())
        if now<self.retry_after or not valid():return
        row=self.db.execute('SELECT state,retry_at FROM subscription_notices WHERE notice_key=?',(key,)).fetchone()
        if row and (row['state']!='retry' or row['retry_at']>now):return
        # Reserve BEFORE the network call. Ambiguous network failures are not
        # blindly retried: Telegram has no message idempotency key.
        changed=self.db.execute("INSERT INTO subscription_notices VALUES(?,?,?,'attempted',?,0) ON CONFLICT(notice_key) DO UPDATE SET state='attempted',attempted_at=excluded.attempted_at "
            "WHERE subscription_notices.state='retry' AND subscription_notices.retry_at<=excluded.attempted_at",(key,owner,kind,now)).rowcount
        self.db.commit()
        if not changed:return
        if not valid():return
        try:
            await self.bot.send_message(owner,text,reply_markup=keyboard)
        except Exception as exc:
            if getattr(exc,'error_code',None)==429:
                delay=max(1,int((getattr(exc,'result_json',{}) or {}).get('parameters',{}).get('retry_after',60)))
                self.retry_after=now+delay
                self.db.execute("UPDATE subscription_notices SET state='retry',retry_at=? WHERE notice_key=?",(now+delay,key))
                self.db.commit()
            log.warning('Subscription notice delivery deferred kind=%s code=%s',kind,getattr(exc,'error_code',0))
        else:
            self.db.execute("UPDATE subscription_notices SET state='sent' WHERE notice_key=?",(key,))
            self.db.commit()

    async def tick(self):
        now=int(time.time())
        owners=set(self.billing.routes.values())
        for order in self.db.execute("SELECT * FROM purchase_orders p WHERE credited_at IS NOT NULL AND provider<>'stars' AND NOT EXISTS("
                "SELECT 1 FROM subscription_notices n WHERE n.notice_key='paid:'||p.id AND (n.state<>'retry' OR n.retry_at>?)) ORDER BY credited_at LIMIT 20",(now,)).fetchall():
            owner=order['owner_id']
            if owner not in owners:continue
            await self.send_once('paid:'+order['id'],owner,'paid','Оплата подтверждена. Pro продлён на 30 дней.\nЗаказ: '+order['id'],
                                 statistics_keyboard(),lambda:owner in self.billing.routes.values())
            if self.retry_after>now:return
        # Only one soon + one expired notice per expiry timestamp, across restarts.
        rows=self.db.execute('SELECT owner_id FROM memberships WHERE complimentary=0 AND pro_until>? AND pro_until<=? '
            'UNION SELECT owner_id FROM membership_bonuses WHERE pro_until>? AND pro_until<=?',
            (now-86400,now+86400,now-86400,now+86400)).fetchall()
        for row in rows:
            owner=row['owner_id']
            if owner not in owners:continue
            status=self.billing.memberships.status(owner)
            until=status['pro_until']
            if status['complimentary'] or status.get('test_mode') or not until:continue
            if 0<until-now<=86400:
                kind='soon';stamp=datetime.fromtimestamp(until,timezone(timedelta(hours=3))).strftime('%d.%m в %H:%M МСК')
                text='Pro заканчивается '+stamp+'. Продлить его можно в разделе «Моя подписка». Автоматического списания не будет.'
            elif now-86400<until<=now:
                kind='expired';text='Срок Pro закончился. Бесплатные уведомления и базовая статистика продолжают работать. Продление — в разделе «Моя подписка».'
            else:continue
            def valid():
                current=self.billing.memberships.status(owner)
                return (owner in self.billing.routes.values() and not current['complimentary'] and not current.get('test_mode')
                        and current['pro_until']==until and (current['plan']=='pro' if kind=='soon' else current['plan']=='free'))
            await self.send_once(kind+':'+str(owner)+':'+str(until),owner,kind,text,statistics_keyboard(),valid)
            if self.retry_after>now:return

    async def run(self):
        while True:
            try:await self.tick()
            except Exception:log.warning('Subscription lifecycle check deferred')
            await asyncio.sleep(60)
