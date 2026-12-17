"""Private referral sharing, balance confirmations and owner withdrawal review."""
from bot_design import premium_button,menu_keyboard
from decimal import Decimal
import secrets
import time
from urllib.parse import urlencode
from telebot import types
from memberships import TERMS_VERSION
from public_pages import public_url, support_url
from referral_wallet import WalletError
from ui_text import screen


def rub(kopecks):
    return format(Decimal(kopecks)/100,'.2f').replace('.',',')+' ₽'


class ReferralUI:
    def __init__(self, bot, referrals, renderer):
        self.bot, self.referrals, self.renderer = bot, referrals, renderer
        self.wallet, self.db = referrals.wallet, referrals.db
        self.inline_cache = None

    async def send(self, actor, title, body, kb, banner=None):
        kb=menu_keyboard(kb)
        text = screen(title,body,'gift')
        if self.renderer is not None:
            return await self.renderer.send(actor,text,banner=banner,reply_markup=kb)
        return await self.bot.send_message(actor,text,parse_mode='HTML',reply_markup=kb)

    @staticmethod
    def button(text, action):
        return premium_button(text,callback_data=action)

    def back(self, action='ref:menu'):
        kb = types.InlineKeyboardMarkup()
        kb.row(self.button('К подписке' if action=='bill:menu' else 'К приглашениям',action))
        return kb

    def support(self, kb):
        if support_url():
            kb.row(premium_button('Написать в поддержку',url=support_url()))

    async def screen(self, actor):
        data = self.referrals.summary(actor)
        url = self.referrals.link(actor)
        kb = types.InlineKeyboardMarkup()
        now = time.monotonic()
        if self.inline_cache is None or now-self.inline_cache[0]>60:
            try:
                me = await self.bot.get_me()
                self.inline_cache = (now,getattr(me,'supports_inline_queries',False) is True)
            except Exception:
                self.inline_cache = (now,False)
        if self.inline_cache[1]:
            kb.row(premium_button('Поделиться',switch_inline_query='ref'))
        else:
            kb.row(premium_button('Поделиться',url='https://t.me/share/url?'+urlencode({'url':url,'text':'Nyan сохраняет правки и удаления сообщений. По приглашению — 3 дня Pro.'})))
        kb.row(premium_button('Скопировать ссылку',copy_text=types.CopyTextButton(text=url)))
        if data['balance_kopecks']>=self.wallet.price_kopecks:
            kb.row(self.button('Оплатить с баланса · '+rub(self.wallet.price_kopecks),'ref:pay'))
        if data['balance_kopecks']>=90000:
            kb.row(self.button('Заявка на вывод','ref:withdraw'))
        kb.row(self.button('История баланса','ref:history'))
        terms = public_url('terms#referrals')
        if terms:
            kb.row(premium_button('Правила приглашений',url=terms))
        self.support(kb)
        kb.row(self.button('К подписке','bill:menu'))
        kb.row(self.button('Как это работает','ref:how'))
        body = (f"\nОсталось {data['available_days']} дней Pro из 30.\n"
                f"Приглашено друзей: {data['invited']}.\n"
                'Баланс: '+rub(data['balance_kopecks'])+'\n\n'+url)
        return await self.send(actor,'Позови друга — по 3 дня Pro обоим',body,kb,banner='referrals')

    async def how(self, actor):
        data=self.referrals.summary(actor)
        text=('\nЗа нового друга — по 3 дня Pro обоим, до 30 дней за каждые 30 дней.\n'
              'С покупок друга тебе начисляется 40% после проверки платежа. Баланс можно потратить на Pro или запросить перевод от 900 ₽.\n'
              f"Платежей на проверке: {data['pending_purchases']}.")
        return await self.send(actor,'Как работают приглашения',text,self.back())

    async def history(self, actor):
        owner = self.wallet.owner(actor)
        rows = self.db.execute('SELECT * FROM referral_wallet_entries WHERE owner_id=? ORDER BY id DESC LIMIT 10',(owner,)).fetchall()
        labels = {'purchase_reward':'Награда / корректировка','pro_purchase':'Продление Pro','withdrawal_hold':'Резерв на вывод','withdrawal_release':'Возврат резерва'}
        lines = ['\nБаланс: '+rub(self.wallet.balance(owner))]
        for row in rows:
            lines.append(('+' if row['direction']=='credit' else '−')+rub(row['amount_kopecks'])+' · '+labels[row['reason']])
        for row in self.wallet.withdrawals_for(actor)[:3]:
            lines.append('Заявка '+row['id']+': '+self.state_label(row['state']))
        if not rows:
            lines.append('Начислений пока нет.')
        kb = self.back()
        self.support(kb)
        return await self.send(actor,'Баланс приглашений','\n'.join(lines),kb)

    async def confirm(self, actor, kind):
        owner = self.wallet.owner(actor)
        amount = self.wallet.price_kopecks if kind=='pro' else self.wallet.balance(owner)
        if kind=='withdraw' and amount<90000:
            raise WalletError('withdrawal_below_minimum')
        if kind=='pro' and amount>self.wallet.balance(owner):
            raise WalletError('insufficient_balance')
        nonce = secrets.token_hex(16)
        with self.wallet.atomic():
            self.db.execute('INSERT INTO referral_ui_requests VALUES(?,?,?,?,?,?,NULL)',(owner,nonce,kind,amount,TERMS_VERSION,int(time.time())+300))
        kb = self.back()
        if kind=='pro':
            kb.row(self.button('Списать '+rub(amount)+' и продлить Pro','ref:pay_confirm:'+nonce))
            return await self.send(actor,'Оплата с баланса','\nСпишу '+rub(amount)+' и добавлю 30 дней Pro. Оставшиеся дни сохранятся. Автосписания с баланса нет.',kb)
        kb.row(self.button('Создать заявку на '+rub(amount),'ref:withdraw_confirm:'+nonce))
        return await self.send(actor,'Заявка на вывод','\nЗарезервирую '+rub(amount)+' на время проверки заявки. После создания отправь номер заявки в поддержку.',kb)

    def execute(self, actor, nonce, kind):
        owner = self.wallet.owner(actor)
        with self.wallet.atomic():
            row = self.db.execute('SELECT * FROM referral_ui_requests WHERE owner_id=? AND nonce=? AND kind=?',(owner,nonce,kind)).fetchone()
            if row is None or (not row['result_id'] and row['expires_at']<time.time()):
                raise WalletError('expired_request')
            if kind=='pro':
                if not row['result_id'] and row['amount_kopecks']!=self.wallet.price_kopecks:
                    raise WalletError('price_changed')
                result = self.wallet.pay_for_pro(actor,nonce,row['terms_version'])
            else:
                result = self.wallet.request_withdrawal(actor,nonce,row['amount_kopecks'])
            self.db.execute('UPDATE referral_ui_requests SET result_id=? WHERE owner_id=? AND nonce=?',(result['id'],owner,nonce))
            return result

    @staticmethod
    def state_label(state):
        return {'requested':'на проверке','approved':'одобрена','paid':'выплачена','rejected':'отклонена'}[state]

    async def admin(self, actor, offset=0):
        self.referrals.growth.require_operator(actor)
        offset = max(0,min(offset,100000))
        rows = self.db.execute('SELECT * FROM referral_withdrawals ORDER BY created_at DESC,id DESC LIMIT 11 OFFSET ?',(offset,)).fetchall()
        kb = types.InlineKeyboardMarkup()
        for row in rows[:10]:
            kb.row(self.button((self.state_label(row['state'])+' · '+str(row['owner_id'])+' · '+rub(row['amount_kopecks']))[:60],'refadmin:show:'+row['id']))
        if offset:
            kb.row(self.button('Предыдущие','refadmin:list:'+str(max(0,offset-10))))
        if len(rows)>10:
            kb.row(self.button('Следующие','refadmin:list:'+str(offset+10)))
        kb.row(self.button('В панель владельца','ga:menu'))
        return await self.send(actor,'Заявки на вывод','\nПереводы выполняются вручную. Здесь только резерв, решения и журнал.'+('' if rows else '\nЗаявок пока нет.'),kb)

    async def admin_request(self, actor, request_id, confirm_action=None):
        self.referrals.growth.require_operator(actor)
        row = self.db.execute('SELECT * FROM referral_withdrawals WHERE id=?',(request_id,)).fetchone()
        if row is None:
            raise WalletError('withdrawal_unavailable')
        body = '\nПользователь: '+str(row['owner_id'])+'\nСумма: '+rub(row['amount_kopecks'])+'\nСтатус: '+self.state_label(row['state'])+'\nНомер: '+row['id']
        kb = self.back('refadmin:menu')
        if confirm_action:
            prompts = {'approved':'Одобрить заявку? Перевод нужно выполнить вручную.','paid':'Перевод уже выполнен вручную? Отметка не отправляет деньги.','rejected':'Отклонить заявку и вернуть резерв на баланс?'}
            if confirm_action not in prompts:
                raise WalletError('invalid_transition')
            body += '\n\n'+prompts[confirm_action]
            kb.row(self.button('Подтвердить','refadmin:apply:'+confirm_action+':'+request_id))
        else:
            actions = ('approved','rejected') if row['state']=='requested' else ('paid','rejected') if row['state']=='approved' else ()
            for action in actions:
                kb.row(self.button({'approved':'Одобрить','paid':'Отметить выплаченным','rejected':'Отклонить и вернуть резерв'}[action],'refadmin:review:'+action+':'+request_id))
            events = self.db.execute('SELECT actor_id,new_state FROM referral_withdrawal_events WHERE request_id=? ORDER BY id',(request_id,)).fetchall()
            body += '\n\n'+'\n'.join(str(e['actor_id'])+' · '+self.state_label(e['new_state']) for e in events)
        return await self.send(actor,'Заявка на вывод',body,kb)

    def register(self):
        decorate = self.renderer.edit_current if self.renderer is not None else lambda f:f

        @self.bot.callback_query_handler(func=lambda c:bool(c.data and c.data.startswith(('ref:','refadmin:'))))
        @decorate
        async def callback(call):
            actor = call.from_user.id
            if not call.message or call.message.chat.type!='private' or call.message.chat.id!=actor:
                return
            await self.bot.answer_callback_query(call.id)
            try:
                parts = call.data.split(':')
                if parts[0]=='refadmin':
                    self.referrals.growth.require_operator(actor)
                    if parts[1]=='menu': return await self.admin(actor)
                    if parts[1]=='list' and len(parts)==3: return await self.admin(actor,int(parts[2]))
                    if parts[1]=='show' and len(parts)==3: return await self.admin_request(actor,parts[2])
                    if parts[1]=='review' and len(parts)==4: return await self.admin_request(actor,parts[3],parts[2])
                    if parts[1]=='apply' and len(parts)==4:
                        self.wallet.review_withdrawal(actor,parts[3],parts[2],'Подтверждено в панели владельца')
                        return await self.admin_request(actor,parts[3])
                    raise WalletError('expired_request')
                if not self.referrals.available(actor):
                    raise WalletError('referral_unavailable')
                if call.data=='ref:menu': return await self.screen(actor)
                if call.data=='ref:how': return await self.how(actor)
                if call.data=='ref:history': return await self.history(actor)
                if call.data in ('ref:pay','ref:withdraw'): return await self.confirm(actor,'pro' if parts[1]=='pay' else 'withdraw')
                if len(parts)==3 and parts[1] in ('pay_confirm','withdraw_confirm'):
                    kind = 'pro' if parts[1]=='pay_confirm' else 'withdraw'
                    result = self.execute(actor,parts[2],kind)
                    if kind=='pro':
                        from product_copy import PRO_ACTIVATED
                        from subscription_lifecycle import statistics_keyboard
                        return await self.send(actor,'Pro включён','\n'+PRO_ACTIVATED.split('\n\n',1)[1],statistics_keyboard(False))
                    kb = self.back()
                    self.support(kb)
                    return await self.send(actor,'Pro продлён' if kind=='pro' else 'Заявка создана',
                        '\nДобавлены 30 дней Pro.' if kind=='pro' else '\nНомер: '+result['id']+'\nОтправь его в поддержку для перевода.',kb)
                raise WalletError('expired_request')
            except PermissionError:
                return await self.send(actor,'Нет доступа','\nЭтот раздел доступен владельцу.',self.back('bill:menu'))
            except (WalletError,ValueError) as error:
                messages = {'insufficient_balance':'На балансе не хватает средств.','withdrawal_below_minimum':'Вывод доступен от 900 ₽.',
                    'referral_unavailable':'Приглашения недоступны для этого аккаунта.','access_unavailable':'Доступ ограничен. Напиши в поддержку.',
                    'expired_request':'Подтверждение истекло. Открой раздел заново.','price_changed':'Цена изменилась. Открой подписку заново.',
                    'terms_unavailable':'Условия обновились. Открой подписку заново.'}
                kb = self.back('bill:menu')
                self.support(kb)
                return await self.send(actor,'Не получилось', '\n'+messages.get(str(error),'Данные изменились. Обнови экран и попробуй ещё раз.'),kb)

        @self.bot.inline_handler(func=lambda query:True)
        async def inline(query):
            if not self.referrals.available(query.from_user.id):
                return await self.bot.answer_inline_query(query.id,[],cache_time=0,is_personal=True)
            url = self.referrals.link(query.from_user.id)
            article = types.InlineQueryResultArticle('nyan-referral','Пригласить в Nyan message',
                types.InputTextMessageContent('Nyan сохраняет сообщения и показывает правки и удаления. По приглашению — 3 дня Pro.\n'+url),
                description='Твоя личная ссылка приглашения')
            await self.bot.answer_inline_query(query.id,[article],cache_time=0,is_personal=True)
