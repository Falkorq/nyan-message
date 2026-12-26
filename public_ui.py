"""Public invitation, connection, notification and data flows."""
from bot_design import premium_button,menu_keyboard,strip_button_icons
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone, timedelta
from contextvars import ContextVar
from functools import wraps
from copy import copy
from telebot import types
from telebot.asyncio_helper import ApiTelegramException
from profile_monitor.style import TEXT_EMOJI_IDS
from ui_banners import banner_for, banner_cache
from public_pages import PROJECT_CHANNEL_URL, public_url, support_contact, support_url
from ui_text import menu_html, telegram_length, without_custom_emoji, screen, ScreenHTML
from billing_icons import ICONS as PAYMENT_ICONS
from mini_app_links import mini_app_url
from ui_messages import replace_screen


class PublicUI:
    def __init__(self, bot, db, routes, labels, product, inbox, tools, profile, mt_access):
        self.bot, self.db, self.routes, self.labels = bot, db, routes, labels
        self.product, self.inbox, self.tools, self.profile = product, inbox, tools, profile
        self.mt_access = mt_access
        self.join = None
        self.subscription = None
        self.growth = None
        self.referrals = None
        self.web_auth = None
        self.button_icons_enabled = True
        self.text_icons_enabled = True
        self.plain_icon_chats = set()
        self.icon_retry_at = {}
        self.banners = banner_cache(bot)
        self.current_message = ContextVar('nyan_public_message', default=None)
        self.send_revisions = {}

    def edit_current(self, handler):
        @wraps(handler)
        async def wrapped(call):
            token = self.current_message.set(getattr(call, 'message', None))
            try:
                return await handler(call)
            finally:
                self.current_message.reset(token)
        return wrapped

    def button(self, text, **kwargs):
        # Verified against https://t.me/addemoji/TgAndroidIcons (2026-10-15).
        action = kwargs.get('callback_data', '').removeprefix('ny:')
        icons = {
            'connect': '5877465816030515018',
            'check': TEXT_EMOJI_IDS['success'][0],
            'test': TEXT_EMOJI_IDS['notifications'][0],
            'status': TEXT_EMOJI_IDS['account'][0],
            'notifications': TEXT_EMOJI_IDS['notifications'][0],
            'help': TEXT_EMOJI_IDS['question'][0],
            'data': '5778423822940114949',
            'profiles': TEXT_EMOJI_IDS['profiles'][0],
            'rules': TEXT_EMOJI_IDS['events'][0],
            'stop': TEXT_EMOJI_IDS['disabled'][0],
            'resume': TEXT_EMOJI_IDS['success'][0],
            'erase': '5879896690210639947',
            'confirm': '5879896690210639947',
            'unrule': '5879896690210639947',
            'paused': '5909123362839335003',
            'edits': TEXT_EMOJI_IDS['history'][0],
            'deletions': '5879896690210639947',
            'peers': TEXT_EMOJI_IDS['peer_messages'][0],
            'own': TEXT_EMOJI_IDS['account'][0],
            'menu': TEXT_EMOJI_IDS['back'][0],
            'privacy': '5778423822940114949',
            'stats': TEXT_EMOJI_IDS['chat_stats'][0],
            'toggle:paused': '5909123362839335003',
            'toggle:edits': TEXT_EMOJI_IDS['history'][0],
            'toggle:deletions': '5879896690210639947',
            'toggle:peers': TEXT_EMOJI_IDS['peer_messages'][0],
            'toggle:own': TEXT_EMOJI_IDS['account'][0],
        }
        icon_id = TEXT_EMOJI_IDS['chat_stats'][0] if kwargs.get('web_app') else icons.get(action, icons.get(action.split(':')[1] if action.startswith('set:') else action.split(':')[0]))
        if text == 'Назад':
            icon_id = TEXT_EMOJI_IDS['back'][0]
        elif kwargs.get('callback_data') == 'bill:menu':
            icon_id = PAYMENT_ICONS['pro']
        elif kwargs.get('copy_text'):
            icon_id = '5877465816030515018'
        elif kwargs.get('url') == 'tg://settings/edit_profile':
            icon_id = TEXT_EMOJI_IDS['settings'][0]
        elif kwargs.get('url') == PROJECT_CHANNEL_URL:
            icon_id = TEXT_EMOJI_IDS['notifications'][0]
        elif text == 'Ещё правила':
            icon_id = '5877468380125990242'
        elif text == 'Отмена':
            icon_id = TEXT_EMOJI_IDS['back'][0]
        if self.button_icons_enabled and icon_id:
            kwargs['icon_custom_emoji_id'] = icon_id
        return premium_button(text, icons_enabled=self.button_icons_enabled, **kwargs)

    async def send(self, actor, text, banner=None, **kwargs):
        self.send_revisions[actor] = self.send_revisions.get(actor, 0) + 1
        if len(self.send_revisions) > 4096:
            for old in list(self.send_revisions)[:1024]:
                self.send_revisions.pop(old, None)
        if banner!='menu':kwargs['reply_markup']=menu_keyboard(kwargs.get('reply_markup'))
        if isinstance(text, ScreenHTML) and 'parse_mode' not in kwargs:
            kwargs['parse_mode'] = 'HTML'
        elif '\n' in text and 'parse_mode' not in kwargs:
            text = menu_html(text)
            kwargs['parse_mode'] = 'HTML'
        caption_fits = telegram_length(text, kwargs.get('parse_mode')) <= 900
        image_path = banner_for(banner)
        current = self.current_message.get()
        editable = current is not None and getattr(current, 'message_id', None) is not None
        # Auth checks happen before rendering; never edit a message outside this user's chat.
        editable = editable and getattr(getattr(current, 'chat', None), 'id', None) == actor
        async def send_current(method,*args,**options):
            send=lambda:self._send_with_icons(method,*args,**options)
            if editable:
                result=await replace_screen(self.bot,actor,current.message_id,send)
                if result is not None and getattr(result,'message_id',None) is not None:
                    self.current_message.set(result)
                return result
            return await send()
        async def edit(method, *args, **options):
            try:
                return True, await self._send_with_icons(method, *args, chat_id=actor,
                    message_id=current.message_id, **options)
            except ApiTelegramException as exc:
                description = str(exc.description).lower()
                if exc.error_code == 400 and 'message is not modified' in description:
                    # Callback snapshots can be older than the current server-side photo.
                    # Do not overwrite a banner's cached file ID with that stale snapshot.
                    return True, None
                if exc.error_code == 400 and any(term in description for term in (
                        'message to edit not found', "message can't be edited", 'message can not be edited', 'message_id_invalid')):
                    return False, None
                raise
        if image_path and caption_fits:
            async def render(image):
                if editable and getattr(current, 'photo', None):
                    photos = current.photo
                    if isinstance(image, str) and image == photos[-1].file_id:
                        done, result = await edit(self.bot.edit_message_caption, text, **kwargs)
                    else:
                        options = dict(kwargs)
                        mode = options.pop('parse_mode', None)
                        media = types.InputMediaPhoto(image, caption=text, parse_mode=mode)
                        done, result = await edit(self.bot.edit_message_media, media, **options)
                    if done:
                        return result
                    if hasattr(image, 'seek'):
                        image.seek(0)
                return await send_current(self.bot.send_photo, actor, image, caption=text, **kwargs)
            return await self.banners.use(image_path, render)
        elif editable:
            if getattr(current,'photo',None):
                return await send_current(self.bot.send_message,actor,text,**kwargs)
            done, result = await edit(self.bot.edit_message_text, text, **kwargs)
            if done:
                return result
        return await send_current(self.bot.send_message, actor, text, **kwargs)

    async def _send_with_icons(self, method, *args, **kwargs):
        actor = kwargs.get('chat_id', args[0] if args and isinstance(args[0], (int, str)) else None)
        if actor in self.plain_icon_chats and time.monotonic() >= self.icon_retry_at.get(actor, float('inf')):
            self.plain_icon_chats.discard(actor)
        has_text_icons = any(isinstance(value, str) and '<tg-emoji ' in value
                             for value in (*args, kwargs.get('caption', ''), kwargs.get('text', '')))
        has_text_icons = has_text_icons or any(isinstance(value, types.InputMediaPhoto)
            and '<tg-emoji ' in (value.caption or '') for value in args)
        def plain_text():
            def clean(value):
                if isinstance(value, str):
                    return without_custom_emoji(value)
                if isinstance(value, types.InputMediaPhoto):
                    value = copy(value)
                    value.caption = without_custom_emoji(value.caption or '')
                return value
            options = dict(kwargs)
            for key in ('caption', 'text'):
                if key in options:
                    options[key] = clean(options[key])
            return tuple(clean(value) for value in args), options
        markup = kwargs.get('reply_markup')
        has_icons = markup is not None and any(getattr(b, 'icon_custom_emoji_id', None) for row in markup.keyboard for b in row)
        def plain_markup():
            # Copy the keyboard so a failed request never mutates a reused menu.
            return strip_button_icons(markup)
        if has_icons and (not self.button_icons_enabled or actor in self.plain_icon_chats):
            kwargs['reply_markup'] = plain_markup()
            has_icons = False
        if has_text_icons and (not self.text_icons_enabled or actor in self.plain_icon_chats):
            args, kwargs = plain_text()
            has_text_icons = False
        try:
            return await method(*args, **kwargs)
        except ApiTelegramException as exc:
            description = str(exc.description).lower()
            if not ((has_icons or has_text_icons) and exc.error_code == 400 and any(term in description for term in ('custom_emoji', 'custom emoji', 'premium', 'button_icon', 'icon_custom'))):
                raise
            if actor is not None:
                self.plain_icon_chats.add(actor)
                self.icon_retry_at[actor] = time.monotonic() + 3600
                if len(self.plain_icon_chats) > 4096:
                    now_m = time.monotonic()
                    expired = [cid for cid, until in self.icon_retry_at.items() if until <= now_m]
                    for cid in expired or list(self.plain_icon_chats)[:1024]:
                        self.plain_icon_chats.discard(cid)
                        self.icon_retry_at.pop(cid, None)
            logging.getLogger(__name__).warning('Custom emoji отключены для chat_id=%s после ошибки 400', actor)
            if has_icons:
                kwargs['reply_markup'] = plain_markup()
            args, kwargs = plain_text()
            for value in args:
                if hasattr(value, 'seek'):
                    value.seek(0)
                elif isinstance(value, types.InputMediaPhoto) and hasattr(value.media, 'seek'):
                    value.media.seek(0)
            return await method(*args, **kwargs)

    def keyboard(self, allowed=True, actor=None):
        kb = types.InlineKeyboardMarkup()
        if not allowed:
            self.support_button(kb)
            kb.row(self.button('Как это работает', callback_data='ny:help'))
            return kb
        states = self.actor_states(actor) if actor in self.routes else []
        if actor is not None and self.needs_connection_onboarding(actor, states):
            kb.row(self.button('Подключить аккаунт', callback_data='ny:connect'))
            kb.row(self.button('Как это работает', callback_data='ny:help'))
            return kb
        if actor is not None:
            if any(r['state']=='paused' for r in states):
                kb.row(self.button('Возобновить сохранение', callback_data='ny:data'))
            elif not states or any(r['state'] in ('not_connected','disconnected') for r in states):
                kb.row(self.button('Подключить аккаунт', callback_data='ny:connect'))
            elif any(r['state']=='waiting' for r in states):
                kb.row(self.button('Проверить сообщения', callback_data='ny:check'))
        if os.getenv('WEBAPP_URL'):
            kb.row(self.button('Статистика', web_app=types.WebAppInfo(mini_app_url(os.environ['WEBAPP_URL']))))
        else:
            kb.row(self.button('Статистика', callback_data='ny:stats'))
        kb.row(self.button('Уведомления', callback_data='ny:notifications'))
        if actor is not None and self.referrals is not None and self.referrals.available(actor) and self.db.execute('SELECT 1 FROM notification_ui_state WHERE owner_id=?',(self.routes.get(actor),)).fetchone():
            kb.row(self.button('Приглашай',callback_data='ref:menu'))
        if getattr(self.product, 'memberships', None) is not None and actor in self.routes:
            kb.row(self.button(self.plan_label(self.routes[actor]), callback_data='bill:menu'))
        kb.row(self.button('Мои данные', callback_data='ny:data'), self.button('Помощь', callback_data='ny:help'))
        if actor is not None and any(r['state']!='connected' for r in states):
            kb.row(self.button('Проверить аккаунт', callback_data='ny:status'))
        return kb

    def back(self, kb, target='menu', label='В меню'):
        kb.row(self.button(label, callback_data='ny:'+target))
        return kb

    def link(self, kb, title, page):
        url = public_url(page)
        if url:
            kb.row(self.button(title, url=url))
        return bool(url)

    def support_button(self, kb):
        url = support_url()
        if url:
            kb.row(self.button('Написать в поддержку', url=url))

    def plan_label(self, owner):
        memberships = getattr(self.product, 'memberships', None)
        if memberships is None:
            return 'Подписка'
        status = memberships.status(owner)
        if status['plan'] == 'pro':
            if status.get('complimentary'):
                return 'Подписка · Pro без срока'
            days = max(1, (status['pro_until'] - int(time.time()) + 86399) // 86400)
            return f'Подписка · Pro · осталось {days} дн.'
        claimed = self.db.execute('SELECT 1 FROM membership_bonuses WHERE owner_id=?', (owner,)).fetchone()
        return 'Подписка · есть пробник' if not claimed and os.getenv('PRO_BONUS_CHANNEL', '@nyanPJ').strip() else 'Подписка · Free'

    def account_name(self, account):
        return str(self.labels.get(account) or f'Аккаунт · {str(account)[-4:]}')

    def actor_states(self, actor):
        states=self.product.states(self.routes[actor])
        current=[row for row in states if row['account_id']==actor]
        return current or states

    def needs_connection_onboarding(self, actor, states):
        # Menu onboarding never gates direct commands or stored data.
        owner_states = self.product.states(self.routes[actor])
        if any(r['state']!='not_connected' or r.get('last_event') for r in owner_states):
            return False
        return not states or all(r['state']=='not_connected' and not r.get('last_event') for r in states)

    async def welcome(self, actor, invited=False, start=False, referral_days=0):
        allowed = actor in self.routes
        if not allowed:
            text = screen('Доступ ограничен',
                '\nНапиши в поддержку — поможем разобраться.\nТвой Telegram ID: ' + str(actor), 'warning')
            kb = self.keyboard(False, actor)
            return await self.send(actor, text, banner='invite', reply_markup=kb)
        states = self.actor_states(actor)
        onboarding = self.needs_connection_onboarding(actor, states)
        if onboarding:
            text = screen('Nyan message',
                'Покажу, с кем и как ты общаешься. Правки и удалённые сообщения пришлю сюда.\n'+
                (f'По приглашению добавлены {referral_days} дня Pro. Уведомления бесплатны.\n' if referral_days else 'Уведомления бесплатны.\n')+
                'Подключи аккаунт — помогу всё проверить.', 'bot')
            if start:
                kb = types.InlineKeyboardMarkup()
                kb.row(self.button('Подключить аккаунт', callback_data='ny:connect'))
            else:
                kb = self.keyboard(True, actor)
        else:
            if any(r['state']=='paused' for r in states):
                status = 'Сохранение на паузе. История на месте.'
            elif any(r['state']=='disconnected' for r in states):
                status = 'Подключение отключено. Подключи аккаунт заново.'
            elif any(r['state']=='waiting' for r in states):
                status = 'Аккаунт подключён, но сообщений пока нет. Проверь выбранные чаты.'
            elif any(r['state']=='connected' for r in states):
                status = 'Сообщения поступают — статистика обновляется. Правки и удаления приходят сюда.'
            else:
                status = 'Подключи аккаунт, чтобы получать правки и удаления.'
            queue = self.db.execute('SELECT COUNT(*),COALESCE(SUM(failed),0) FROM outbox WHERE recipient_id=?',
                                    (self.routes[actor],)).fetchone()
            pending, failed = queue[0]-queue[1], queue[1]
            if pending:
                status += f'\n{pending} уведомлений в очереди — отправлю, как только смогу.'
            if failed:
                status += f'\nНе дошло уведомлений: {failed}. Загляни в помощь.'
            from notification_health import silence_note
            note = silence_note(self.db, self.routes[actor])
            if note: status += '\n' + note
            text = screen('Nyan message', '\n' + ('Приглашение принято.\n' if invited else '') + status, 'bot')
            kb = self.keyboard(True, actor)
            if failed and not any(r['state']!='connected' for r in states):
                kb.row(self.button('Проверить аккаунт', callback_data='ny:status'))
        if self.growth is not None and self.growth.authorized(actor):
            kb.row(self.button('Панель владельца', callback_data='ga:menu'))
        if self.mt_access is not None and self.mt_access.actor(actor):
            kb.row(self.button('Наблюдение за профилями', callback_data='ny:profiles'))
        text=ScreenHTML(str(text)+'\n\n<b>Навигация</b>\nГлавное меню — /menu. Помощь — /help.')
        await self.send(actor, text, banner='menu', reply_markup=kb)

    @staticmethod
    def support():
        return f'Написать в поддержку: {support_contact()}'

    async def page(self, actor, action):
        if action == 'connect_guide':
            action = 'connect'
        memberships = getattr(self.product, 'memberships', None)
        if action == 'stats' and actor in self.routes and memberships is not None and not memberships.pro(self.routes[actor]):
            from basic_stats import basic_statistics
            data = basic_statistics(self.tools().repo, self.routes[actor])
            from product_copy import free_statistics, free_keyboard
            return await self.send(actor, free_statistics(data), reply_markup=free_keyboard())
        if action == 'menu':
            return await self.welcome(actor)
        allowed = actor in self.routes
        owner = self.routes.get(actor)
        if not allowed and action not in ('help', 'data', 'privacy'):
            return await self.welcome(actor)
        kb = types.InlineKeyboardMarkup()
        banner = action.split(':')[0]
        if action == 'profiles':
            if not self.mt_access.actor(actor):
                return await self.send(actor, 'Наблюдение за профилями доступно по отдельному приглашению.', reply_markup=self.back(kb))
            module = self.profile()
            if module.state != 'ready':
                return await self.send(actor, 'Наблюдение за профилями сейчас недоступно. Уведомления о сообщениях и статистика продолжают работать.', banner='private_profiles', reply_markup=self.back(kb))
            current = self.current_message.get()
            if current is not None and getattr(current, 'message_id', None) is not None and current.chat.id == actor:
                try:
                    return await module.ui.render_main(actor, current.message_id)
                except ApiTelegramException as exc:
                    if exc.error_code != 400 or not any(term in str(exc.description).lower() for term in (
                            'message to edit not found', "message can't be edited", 'message can not be edited', 'message_id_invalid')):
                        raise
            return await module.ui.send_main(actor)
        if action == 'connect':
            username = os.getenv('BOT_USERNAME', '').strip().lstrip('@')
            if not re.fullmatch(r'[A-Za-z0-9_]{5,32}', username):
                raise RuntimeError('BOT_USERNAME is required and must be valid')
            text = ('Подключить аккаунт\n\n'
                    '1. Открой «Изменить профиль Telegram» → «Автоматизация чатов» (или «Чат-боты»).\n'
                    f'2. Добавь @{username} и выбери нужные чаты.\n'
                    '3. Вернись сюда и нажми «Проверить сообщения».')
            kb.row(self.button('Скопировать @' + username, copy_text=types.CopyTextButton(text='@'+username)))
            kb.row(self.button('Изменить профиль Telegram', url='tg://settings/edit_profile'))
            kb.row(self.button('Проверить сообщения', callback_data='ny:check'))
            kb.row(self.button('Не нашёл раздел?', callback_data='ny:connect_missing'))
        elif action == 'connect_missing':
            banner = None
            text = ('Не нашёл раздел?\n\n'
                    '1. Обнови Telegram до последней версии.\n'
                    '2. Посмотри «Изменить профиль» → «Автоматизация чатов» или «Чат-боты».\n'
                    '3. Если раздела нет, попробуй официальный клиент на телефоне.\n\n'
                    'Доступность функции зависит от аккаунта и версии клиента. Если не получается — напиши нам.')
            self.support_button(kb)
            self.link(kb, 'Подробная инструкция', 'help#connect')
            kb.row(self.button('К подключению', callback_data='ny:connect'))
        elif action in ('check', 'check_own'):
            banner = None
            states = self.actor_states(actor)
            received = any(r['state']=='connected' for r in states)
            active = any(r['state'] in ('waiting','connected') for r in states)
            if not active:
                paused = any(r['state']=='paused' for r in states)
                text = ('Проверка сообщений\n\nСохранение на паузе. Возобнови его в «Моих данных».' if paused else
                        'Проверка сообщений\n\nСначала подключи Nyan и выбери чаты в настройках Telegram.')
                kb.row(self.button('Мои данные' if paused else 'Подключить аккаунт', callback_data='ny:data' if paused else 'ny:connect'))
            else:
                if received:
                    text = ('Проверка сообщений\nСообщения поступают.\n'
                            'Попроси собеседника отправить → изменить → удалить сообщение в выбранном чате.\n'
                            'Правка и удаление придут сюда.')
                else:
                    text = ('Проверка сообщений\nПодключение есть, но сообщений пока нет.\n'
                            '1. Открой настройки Nyan в Telegram и выбери хотя бы один чат.\n'
                            '2. Попроси собеседника отправить → изменить → удалить сообщение.\n'
                            '3. Нажми «Обновить проверку».')
                if action == 'check_own':
                    text = ('Проверка своего сообщения\nУведомления о твоих сообщениях включены.\n'
                            'Отправь → измени → удали сообщение в выбранном чате.\n'
                            'После теста можно выключить свои сообщения в настройках уведомлений.')
                prefs = self.db.execute('SELECT paused,edits,deletions,peers FROM notification_preferences WHERE owner_id=?', (owner,)).fetchone()
                if prefs and (prefs['paused'] or not prefs['edits'] or not prefs['deletions'] or not prefs['peers']):
                    text += '\nДля полного теста включи доставку, правки, удаления и сообщения собеседников.'
                kb.row(self.button('Обновить проверку', callback_data='ny:check'))
                kb.row(self.button('Проверить на своём сообщении', callback_data='ny:test:own'))
                kb.row(self.button('Настроить уведомления', callback_data='ny:notifications'))
            kb.row(self.button('Выбрать чаты в Telegram', url='tg://settings/edit_profile'))
            self.support_button(kb)
        elif action == 'status':
            states = self.product.states(owner)
            names = {'not_connected':'Не подключён. Добавь Nyan в Telegram.',
                     'disconnected':'Отключён. Подключи Nyan заново.',
                     'waiting':'Подключён, но сообщений нет. Проверь выбранные чаты.',
                     'connected':'Сообщения поступают.',
                     'paused':'Ты приостановил сохранение.'}
            lines = ['Твой аккаунт']
            from product_status import activity_status
            lines.append(activity_status(self.db,self.routes,owner))
            from notification_unseen import unseen_total
            unseen = unseen_total(self.db, owner)
            if unseen:
                lines.append(f'Удалено без сохранённого текста: {unseen}.')
            for row in states:
                lines.append(f"\n{self.account_name(row['account_id'])}\n{names[row['state']]}")
            if not states:
                lines.append('\nПока нет подключённых аккаунтов.')
            queue = self.db.execute('SELECT COUNT(*),SUM(failed) FROM outbox WHERE recipient_id=?', (owner,)).fetchone()
            failed = queue[1] or 0
            pending = queue[0] - failed
            if pending:
                lines.append(f'\n{pending} уведомлений в очереди — отправлю, как только смогу.')
            if failed:
                lines.append(f'\nНе дошло уведомлений: {failed}. Напиши в поддержку.')
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='notification_drops'").fetchone():
                dropped=self.db.execute('SELECT count FROM notification_drops WHERE recipient_id=?',(owner,)).fetchone()
                if dropped:lines.append(f'\n{dropped[0]} уведомлений не влезли в очередь. События сохранены.')
            from notification_health import silence_note
            note = silence_note(self.db, owner)
            if note:
                lines.append('\n' + note)
                kb.row(self.button('Настроить уведомления', callback_data='ny:notifications'))
            text = '\n'.join(lines)
            kb.row(self.button('Обновить состояние', callback_data='ny:status'))
            if any(r['state'] in ('not_connected','disconnected') for r in states) or not states:
                kb.row(self.button('Подключить аккаунт', callback_data='ny:connect'))
            if any(r['state']=='paused' for r in states):
                kb.row(self.button('Управлять сохранением', callback_data='ny:data'))
            if any(r['state'] in ('waiting','connected') for r in states):
                kb.row(self.button('Проверить сообщения', callback_data='ny:check'))
            self.support_button(kb)
        elif action == 'notifications':
            row = self.db.execute('SELECT * FROM notification_preferences WHERE owner_id=?', (owner,)).fetchone()
            settings = dict(row) if row else dict(paused=0, edits=1, deletions=1, peers=1)
            own = self.db.execute('SELECT only_others FROM settings WHERE recipient_id=?', (owner,)).fetchone()
            own_enabled = not (own[0] if own else True)
            lines=['Уведомления','', 'Уведомления · выкл' if settings['paused'] else 'Уведомления · вкл',
                'Пауза уведомлений не меняет настройку сохранения сообщений в «Моих данных».']
            kb.row(self.button('Включить уведомления' if settings['paused'] else 'Приостановить уведомления',
                callback_data=f"ny:set:paused:{0 if settings['paused'] else 1}"))
            for field, enabled, label in [('edits',settings['edits'],'Правки'), ('deletions',settings['deletions'],'Удаления'),
                                         ('own',own_enabled,'Мои сообщения'), ('peers',settings['peers'],'Сообщения собеседников')]:
                lines.append(label+' · '+('вкл' if enabled else 'выкл'))
                kb.row(self.button(('Выключить ' if enabled else 'Включить ')+label.lower(),callback_data=f'ny:set:{field}:{0 if enabled else 1}'))
            text='\n'.join(lines)
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='broadcast_optouts'").fetchone():
                opted_out=self.db.execute('SELECT 1 FROM broadcast_optouts WHERE owner_id=?',(owner,)).fetchone() is not None
                text+='\n\nНовости бота · '+('выкл' if opted_out else 'вкл')+'\nЭта настройка не меняет уведомления о переписке.'
                kb.row(self.button('Включить новости бота' if opted_out else 'Отключить новости бота',callback_data='ny:news:'+('on' if opted_out else 'off')))
            kb.row(self.button('Управлять сохранением', callback_data='ny:data'))
            self.link(kb, 'Как работают уведомления', 'help#notifications')
        elif action.startswith('rules'):
            rows = self.tools().repo.active_mutes(owner)
            if not rows:return await self.page(actor,'data')
            page = int(action.split(':')[1]) if ':' in action and action.split(':')[1].isdigit() else 0
            page = max(0, min(page, max(0, (len(rows)-1)//6)))
            text = ('Старые правила автоудаления\n\n'
                    'Эти правила больше не применяются — Nyan не удаляет по ним сообщения. '
                    'Здесь можно убрать сохранённые правила. На историю чатов это не повлияет.')
            for row in rows[page*6:page*6+6]:
                name = row['display_name'] or row['username'] or str(row['chat_id'])
                account = self.account_name(row['account_id'])
                kb.row(self.button(('Убрать правило · '+name+' · '+account)[:64], callback_data=f"ny:unrule:{row['account_id']}:{row['chat_id']}"))
            if not rows:
                text += '\n\nСохранённых правил нет.'
            if page:
                kb.row(self.button('Предыдущие правила', callback_data=f'ny:rules:{page-1}'))
            if (page+1)*6 < len(rows):
                kb.row(self.button('Следующие правила', callback_data=f'ny:rules:{page+1}'))
        elif action == 'data':
            states = self.product.states(owner) if allowed else []
            paused = sum(r['state']=='paused' for r in states)
            text = 'Мои данные\n\n'
            if allowed:
                text += ('Сохранение на паузе.' if states and paused == len(states) else
                         'Часть аккаунтов на паузе.' if paused else 'Новые сообщения сохраняются.')
                text += '\nПауза оставит историю на месте. Пропущенные сообщения потом не загрузятся.\n'
                text += 'Удаление сотрёт сообщения и статистику всех твоих аккаунтов в Nyan.'
                if paused < len(states):
                    kb.row(self.button('Приостановить сохранение', callback_data='ny:stop'))
                if paused or not states:
                    kb.row(self.button('Возобновить сохранение', callback_data='ny:resume'))
                kb.row(self.button('Удалить мои данные', callback_data='ny:erase'))
                if self.tools().repo.active_mutes(owner):
                    kb.row(self.button('Старые правила',callback_data='ny:rules'))
            else:
                text += 'Если нужен доступ к своим данным или удаление, напиши в поддержку.'
                self.support_button(kb)
            self.link(kb, 'О хранении данных', 'privacy')
        elif action == 'privacy':
            banner = 'data'
            text = ('Данные и приватность\n\n'
                    'Ты выбираешь, какие чаты сохранять и когда удалить данные.\n'
                    'Условия хранения и защита данных — по кнопке ниже.')
            if not self.link(kb, 'Открыть политику данных', 'privacy'):
                text = 'Данные и приватность\n\nNyan хранит сообщения выбранных чатов и статистику. Управление и удаление: /data.\n' + self.support()
            self.link(kb, 'Условия использования', 'terms')
            if allowed:
                kb.row(self.button('Мои данные', callback_data='ny:data'))
            self.support_button(kb)
        elif action == 'help':
            banner = 'help'
            text = ('Помощь\n\n'
                    'Nyan считает статистику сообщений из выбранных чатов. Правки и удалённые сообщения пришлю сюда.\n'
                    'Не приходят уведомления? Проверь сообщения и настройки уведомлений.')
            if allowed:
                kb.row(self.button('Как подключить бота', callback_data='ny:connect'))
                kb.row(self.button('Проверить сообщения', callback_data='ny:check'))
                kb.row(self.button('Настроить уведомления', callback_data='ny:notifications'))
            self.support_button(kb)
            self.link(kb, 'Ответы на вопросы', 'help')
            self.link(kb, 'Данные и условия', 'privacy')
            kb.row(self.button('Канал проекта', url=PROJECT_CHANNEL_URL))
        elif action == 'wrapped':
            banner = None
            raw_url = os.getenv('WEBAPP_URL', '').strip()
            if raw_url:
                text = 'Карточка с итогами\n\nТоп собеседников или общие итоги в картинке. Выбери период, проверь предпросмотр и отправь в бота.'
                kb.row(self.button('Создать карточку', web_app=types.WebAppInfo(mini_app_url(raw_url, 'cards'))))
            else:
                text = 'Карточки пока недоступны. Попробуй позже или напиши в поддержку.'
                self.support_button(kb)
        elif action == 'stats':
            banner = None
            text = 'Статистика чатов\n\nПосмотри, с кем и как ты общаешься, или собери карточку с итогами.'
            if os.getenv('WEBAPP_URL'):
                kb.row(self.button('Открыть статистику', web_app=types.WebAppInfo(mini_app_url(os.environ['WEBAPP_URL']))))
            else:
                text = 'Статистика чатов\n\nСтатистика пока недоступна. Уведомления продолжают работать.'
                self.support_button(kb)
        else:
            return await self.welcome(actor)
        self.back(kb)
        title, _, body = text.partition('\n')
        icons = {'connect':'account', 'connect_missing':'question', 'check':'account', 'check_own':'account',
                 'status':'account', 'notifications':'notifications', 'data':'saved', 'privacy':'info', 'help':'question', 'stats':'chat_stats', 'rules':'history'}
        await self.send(actor, screen(title, body, icons.get(action)), banner=banner, reply_markup=kb)

    def register(self):
        @self.bot.message_handler(commands=['start','menu','id','connect','check','status','chatstats','help','privacy','data','notifications'])
        async def command(msg):
            if msg.chat.type != 'private' or msg.chat.id != msg.from_user.id:
                return
            action = (msg.text or '').split()[0].split('@')[0][1:]
            tail = (msg.text or '').split(maxsplit=1)
            start_key = 'start:'+str(msg.from_user.id)+':'+str(msg.message_id)
            if action == 'start' and self.referrals is not None:
                self.referrals.prepare_start(msg.from_user.id,tail[1] if len(tail)>1 else '',start_key)
            if action == 'start' and self.join is not None and msg.from_user.id not in self.routes:
                self.join(msg.from_user.id)
            if action == 'start' and self.growth is not None:
                self.growth.start(msg.from_user.id,tail[1] if len(tail)>1 else '',
                    'start:'+str(msg.from_user.id)+':'+str(msg.message_id),
                    getattr(msg.from_user,'username',None) or '',getattr(msg.from_user,'first_name',None) or '')
            referral_days = self.referrals.activate_start(msg.from_user.id,start_key) if action=='start' and self.referrals is not None else 0
            if action == 'start' and len(tail)>1 and tail[1].startswith('weblogin_') and self.web_auth is not None:
                token = tail[1][len('weblogin_'):].strip()
                challenge = self.web_auth.describe_challenge(token)
                kb = types.InlineKeyboardMarkup()
                if challenge is None:
                    text = 'Вход в браузере\n\nСсылка для входа устарела или уже использована. Запроси новую на сайте.'
                else:
                    text = ('Подтвердить вход в браузере?\n\n'
                            'Если ты сейчас открывал вход на сайте Nyan message, нажми «Подтвердить вход». '
                            'Если не запрашивал вход — нажми «Отменить».')
                    kb.row(self.button('Подтвердить вход', callback_data='ny:weblogin:ok:' + token))
                    kb.row(self.button('Отменить', callback_data='ny:weblogin:no:' + token))
                self.back(kb)
                title, _, body = text.partition('\n')
                return await self.send(msg.from_user.id, screen(title, body, 'account'), reply_markup=kb)
            if action == 'start' and len(tail)>1 and tail[1] == 'subscription' and self.subscription:
                return await self.subscription(msg.from_user.id)
            if action == 'start' and len(tail)>1 and tail[1] in ('connect','check','status','notifications','data','help','privacy'):
                return await self.page(msg.from_user.id, tail[1])
            if action == 'id':
                return await self.send(msg.chat.id, f'<b>Твой Telegram ID:</b> <code>{int(msg.from_user.id)}</code>', parse_mode='HTML', reply_markup=self.keyboard(msg.from_user.id in self.routes, msg.from_user.id))
            if action in ('start','menu'):
                return await self.welcome(msg.from_user.id, start=action=='start', referral_days=referral_days)
            if action == 'chatstats' and len(tail) > 1:
                from telebot.asyncio_handler_backends import ContinueHandling
                return ContinueHandling()
            return await self.page(msg.from_user.id, {'chatstats':'stats'}.get(action,action))

        @self.bot.callback_query_handler(func=lambda call: bool(call.data and (call.data.startswith('ny:') or call.data in ('pm:nav:main','pm:nav:tools'))))
        @self.edit_current
        async def callback(call):
            actor = call.from_user.id
            if not call.message or call.message.chat.type != 'private' or call.message.chat.id != actor:
                return
            await self.bot.answer_callback_query(call.id)
            action = 'menu' if call.data.startswith('pm:') else call.data[3:]
            if action=='menu' and self.profile is not None:
                module=self.profile()
                private=getattr(module,'ui',None)
                if private is not None:private.pending_add.pop(actor,None)
            if actor not in self.routes:
                return await self.page(actor, action)
            owner = self.routes[actor]
            if action.startswith('weblogin:') and self.web_auth is not None:
                parts = action.split(':', 2)
                decision = parts[1] if len(parts) > 2 else ''
                token = parts[2] if len(parts) > 2 else ''
                kb = types.InlineKeyboardMarkup()
                self.back(kb)
                if decision == 'ok':
                    ok = self.web_auth.approve_challenge(token, actor)
                    text = ('Вход подтверждён\n\nМожешь вернуться в браузер — статистика откроется автоматически.'
                            if ok else 'Вход в браузере\n\nСсылка для входа уже устарела или использована. Запроси новую на сайте.')
                else:
                    self.web_auth.deny_challenge(token)
                    text = 'Вход отменён\n\nЗапрос входа в браузере отклонён.'
                title, _, body = text.partition('\n')
                return await self.send(actor, screen(title, body, 'account'), reply_markup=kb)
            if action in ('news:on','news:off'):
                if action=='news:off':
                    self.db.execute('INSERT OR IGNORE INTO broadcast_optouts(owner_id,reason,created_at) VALUES(?,?,?)',(owner,'user',int(time.time())))
                else:
                    self.db.execute('DELETE FROM broadcast_optouts WHERE owner_id=?',(owner,))
                self.db.commit()
                return await self.page(actor,'notifications')
            if action == 'test:own':
                # Explicit, repeatable opt-in for this owner; collection and
                # other notification filters keep their existing values.
                self.db.execute('INSERT INTO settings(recipient_id,only_others) VALUES(?,0) ON CONFLICT(recipient_id) DO UPDATE SET only_others=0',(owner,))
                self.db.commit()
                return await self.page(actor,'check_own')
            if action.startswith('unrule:'):
                try:
                    _, account, chat = action.split(':')
                    self.tools().repo.unmute(owner, int(account), int(chat))
                except (ValueError,LookupError):
                    return await self.send(actor, 'Правило не найдено или уже убрано. Открой настройки заново.')
                return await self.page(actor, 'rules')
            if action.startswith(('set:','toggle:')):
                parts = action.split(':')
                if action.startswith('set:'):
                    if len(parts)!=3 or parts[1] not in ('paused','edits','deletions','peers','own') or parts[2] not in ('0','1'):
                        return await self.page(actor, 'notifications')
                    field, value = parts[1], int(parts[2])
                else:
                    if len(parts)!=2 or parts[1] not in ('paused','edits','deletions','peers','own'):
                        return await self.page(actor, 'notifications')
                    field = parts[1]
                    if field == 'own':
                        old = self.db.execute('SELECT only_others FROM settings WHERE recipient_id=?',(owner,)).fetchone()
                        value = int(bool(old[0] if old else True))
                    else:
                        old = self.db.execute('SELECT '+field+' FROM notification_preferences WHERE owner_id=?',(owner,)).fetchone()
                        value = 1-int(old[0] if old else (0 if field=='paused' else 1))
                if field == 'own':
                    self.db.execute('INSERT INTO settings(recipient_id,only_others) VALUES(?,?) ON CONFLICT(recipient_id) DO UPDATE SET only_others=excluded.only_others', (owner,1-value))
                else:
                    self.db.execute('INSERT OR IGNORE INTO notification_preferences(owner_id) VALUES(?)',(owner,))
                    self.db.execute('UPDATE notification_preferences SET '+field+'=? WHERE owner_id=?',(value,owner))
                paused = self.db.execute('SELECT paused FROM notification_preferences WHERE owner_id=?',(owner,)).fetchone()
                if paused and paused[0]:
                    self.db.execute('DELETE FROM outbox WHERE recipient_id=?',(owner,))
                self.db.commit()
                return await self.page(actor, 'notifications')
            if action in ('stop','resume'):
                self.product.collection(owner, action == 'resume')
                kb = self.back(types.InlineKeyboardMarkup(), 'data', 'Вернуться к моим данным')
                text = ('Сохранение приостановлено.\n\nИстория осталась на месте. Новые сообщения не будут сохраняться, пока ты не возобновишь сохранение.'
                        if action=='stop' else 'Сохранение возобновлено.\n\nСохраняются новые сообщения. История за время паузы не загружается. Проверь, что Nyan подключён к нужным чатам.')
                return await self.send(actor, text, banner='data', reply_markup=kb)
            if action == 'erase':
                nonce = secrets.token_hex(8)
                self.db.execute('INSERT OR REPLACE INTO data_confirmations VALUES(?,?,?)',(owner,nonce,int(time.time())+300))
                self.db.commit()
                kb = types.InlineKeyboardMarkup()
                kb.row(self.button('Удалить данные безвозвратно', callback_data='ny:confirm:'+nonce, style='danger'))
                kb.row(self.button('Отмена, оставить данные', callback_data='ny:data'))
                return await self.send(actor, screen('Удалить мои данные?',
                    '\nУдалю сообщения, статистику, аватарки и историю профилей всех твоих аккаунтов в Nyan.\n'
                    'Сохранение остановится. Восстановить историю нельзя.\n'
                    'Уже отправленные уведомления останутся в Telegram.', 'warning'), banner='erase', reply_markup=kb)
            if action.startswith('confirm:'):
                row = self.db.execute('SELECT * FROM data_confirmations WHERE owner_id=?',(owner,)).fetchone()
                if not row or row['expires_at'] < time.time() or not secrets.compare_digest(row['nonce'],action[8:]):
                    return await self.send(actor, 'Время подтверждения истекло. Если ты всё ещё хочешь удалить данные, открой «Мои данные» заново.', reply_markup=self.back(types.InlineKeyboardMarkup(),'data','Открыть мои данные'))
                if hasattr(self.product, 'erase_async'):
                    await self.product.erase_async(owner, self.inbox)
                else:
                    self.product.erase(owner, self.inbox)
                self.db.execute('DELETE FROM data_confirmations WHERE owner_id=?',(owner,))
                self.db.commit()
                return await self.send(actor, 'Данные удалены. Сохранение новых сообщений остановлено.\n\nЕсли захочешь пользоваться Nyan снова, открой «Мои данные» и возобнови сохранение. Статистика начнётся заново.', banner='erase', reply_markup=self.back(types.InlineKeyboardMarkup(),'data','Открыть мои данные'))
            await self.page(actor, action)
