"""Verified Telegram custom emoji from the two operator-selected public packs.

Navigation: https://t.me/addemoji/TgAndroidIcons
Provider logos: https://t.me/addemoji/nya_app
Verified with getStickerSet and thumbnail inspection on 2026-10-24.
"""
from telebot import types
import re

ICONS = {
    'stars': '5958376256788502078',
    'pro': '5807465992363710697',
    'cryptobot': '5393246306816800237',
    'xrocket': '5395624069431338543',
    'back': '5877629862306385808',
    'info': '5879501875341955281',
    'settings': '5877260593903177342',
    'check': '5843799474362652262',
    'free': '5877413297170419326',
    'time': '5900104897885376843',
    'payment': '5927169041595634481',
    'rubles': '5967390100357648692',
    'bonus': '5875180111744995604',
}


def payment_text(text):
    """One icon in the heading, using the verified TgAndroidIcons pack."""
    title=re.match(r'<b>([^<]+)</b>',text)
    if not title:
        return text
    value=title[1]
    if value in ('Подписка','Больше о ваших переписках') or value.startswith('Pro'):
        key='pro'
    elif value=='Тест подписки':
        key='settings'
    elif value.startswith(('Оплата','Счёт','Создаём')):
        key='time'
    else:
        key='payment'
    fallback={'pro':'💎','time':'🕓','payment':'💳','settings':'⚙'}[key]
    return '<tg-emoji emoji-id="'+ICONS[key]+'">'+fallback+'</tg-emoji> '+text


def payment_button(text, action=None, *, url=None, provider=None):
    key = provider
    if action:
        if action.startswith('bill:buy:'):
            key = action.split(':')[2]
        elif action.startswith('bill:stars:'):
            key = 'stars'
        elif action.startswith('testsub:pro'):
            key = 'pro'
        elif action == 'bill:pay':
            key = 'pro'
        elif action in ('bill:rubles','bill:sbp','bill:platega'):
            key = 'rubles'
        elif action == 'bill:bonus':
            key = 'bonus'
        elif action == 'bill:bonus_check':
            key = 'check'
        elif action in ('bill:menu', 'ny:menu'):
            key = 'back'
        elif action == 'bill:features':
            key = 'info'
        elif action.startswith('bill:check:') or action == 'testsub:normal':
            key = 'check'
        elif action == 'testsub:menu':
            key = 'settings'
        elif action == 'testsub:free':
            key = 'free'
        elif action == 'testsub:expire':
            key = 'time'
    if key == 'platega':
        key = 'rubles'
    elif key == 'platega_crypto':
        key = 'payment'
    options = {'callback_data': action} if action is not None else {'url': url}
    if key in ICONS:
        options['icon_custom_emoji_id'] = ICONS[key]
    return types.InlineKeyboardButton(text, **options)
