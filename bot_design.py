"""Shared bot navigation and icons from the operator-selected TgAndroidIcons pack."""
import json
import re
from pathlib import Path
from telebot import types

PACK=json.loads((Path(__file__).resolve().parent/'assets/emoji/TgAndroidIcons.json').read_text(encoding='utf-8'))
PACK_IDS=frozenset(PACK['emoji'])
ICONS={
    'home':'5967822972931542886','back':'5877629862306385808','next':'5877468380125990242',
    'menu':'5967822972931542886','info':'5879501875341955281','help':'5873121512445187130',
    'settings':'5877260593903177342','check':'5843799474362652262','success':'5776375003280838798',
    'cancel':'5778527486270770928','delete':'5879896690210639947','pause':'5909123362839335003',
    'link':'5877465816030515018','share':'5877540355187937244','gift':'5875180111744995604',
    'pro':'5807465992363710697','stars':'5958376256788502078','payment':'5927169041595634481',
    'user':'5883964170268840032','list':'5942877472163892475','stats':'5931472654660800739',
    'notifications':'5909201569898827582','data':'5778423822940114949','time':'5900104897885376843',
    'history':'5839380464116175529','words':'5891169510483823323',
}
assert set(ICONS.values())<=PACK_IDS

# Decorative characters in bot chrome, never applied to original message content.
_EMOJI=re.compile('[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d\u20e3]')
_LEADING=re.compile(r'^[\s\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d\u25c0\u25b6\u23f0-\u23ff\u2190-\u21ff]+')


def clean_label(value):
    value=str(value)
    if value.strip() in ('◀','◀️','⬅','⬅️','←'):return 'Назад'
    if value.strip() in ('▶','▶️','➡','➡️','→'):return 'Далее'
    if value.startswith('◀ Текст'):return 'Предыдущая часть'
    if value.startswith('Текст ▶'):return 'Следующая часть'
    value=value.replace('⭐',' Stars').removesuffix(' ✓').removesuffix(' ▶').removesuffix(' ◀')
    return re.sub(r'\s+',' ',_EMOJI.sub('',_LEADING.sub('',value))).strip() or 'Открыть'


def button_icon(text,options):
    action=options.get('callback_data','') or ''
    label=str(text).lower()
    if str(text).strip().endswith('▶'):return ICONS['next']
    if str(text).strip().startswith('◀'):return ICONS['back']
    if action in ('ny:menu','pm:nav:main') or label in ('в меню','главное меню'):return ICONS['home']
    if label.startswith(('назад','к подписке','к приглашениям','к статистике','к разделу','к подключению')):return ICONS['back']
    if options.get('copy_text'):return ICONS['link']
    if any(k in options for k in ('switch_inline_query','switch_inline_query_current_chat')):return ICONS['share']
    if options.get('web_app'):return ICONS['stats']
    if options.get('pay'):return ICONS['stars']
    if action.startswith(('bill:','testsub:')):
        return ICONS['pro'] if action.endswith((':menu',':features',':pay')) else ICONS['payment']
    if action.startswith(('ref:','refadmin:')):
        return ICONS['history'] if ':history' in action else ICONS['gift']
    if any(x in action for x in (':erase',':confirm',':unrule',':askoff',':off:')):return ICONS['delete']
    if 'paused' in action or ':stop' in action:return ICONS['pause']
    if any(x in action for x in (':check',':test',':resume')):return ICONS['check']
    if any(x in action for x in ('notifications','notify')):return ICONS['notifications']
    if any(x in action for x in ('settings','interval',':set:')):return ICONS['settings']
    if any(x in action for x in ('profiles',':user:',':watch',':add')):return ICONS['user']
    if any(x in action for x in ('history',':hist:',':recent',':events')):return ICONS['history']
    if any(x in action for x in (':data',':privacy',':rules')):return ICONS['data']
    if any(x in action for x in ('stats','bt:')):return ICONS['stats']
    if options.get('url'):
        return ICONS['help'] if any(x in label for x in ('поддерж','помощ','вопрос')) else ICONS['link']
    return ICONS['help'] if any(x in label for x in ('помощ','как это','почему')) else ICONS['info']


def premium_button(text,*args,**options):
    preserve=options.pop('preserve_user_label',False)
    selected=not preserve and str(text).endswith(' ✓')
    label=str(text) if preserve else clean_label(text)
    enabled=options.pop('icons_enabled',True)
    if not enabled:
        options.pop('icon_custom_emoji_id',None)
        if selected and not label.endswith(' ✓'):
            label += ' ✓'
        return types.InlineKeyboardButton(label,*args,**options)
    existing=options.get('icon_custom_emoji_id')
    options['icon_custom_emoji_id']=(ICONS['success'] if selected else
        str(existing) if existing and str(existing) in PACK_IDS else button_icon(text,options))
    return types.InlineKeyboardButton(label,*args,**options)


def strip_button_icons(markup):
    """Return a copy of InlineKeyboardMarkup without custom emoji, preserving ✓ on selected buttons."""
    data = markup.to_dict()
    success_id = ICONS['success']
    for row in data.get('inline_keyboard', []):
        for item in row:
            removed = item.pop('icon_custom_emoji_id', None)
            if removed == success_id and isinstance(item.get('text'), str) and not item['text'].endswith(' ✓'):
                item['text'] += ' ✓'
    return types.InlineKeyboardMarkup.de_json(data)


def menu_keyboard(markup):
    if markup is None:markup=types.InlineKeyboardMarkup()
    if not any(getattr(b,'callback_data',None)=='ny:menu' for row in markup.keyboard for b in row):
        from copy import deepcopy
        markup=deepcopy(markup)
        markup.row(premium_button('В меню',callback_data='ny:menu'))
    return markup


def command_menu():
    return [types.BotCommand(name,label) for name,label in (
        ('menu','Главное меню'),('chatstats','Статистика переписок'),
        ('wrapped','Карточка с итогами'),('subscription','Подписка Pro'),
        ('check','Проверить сообщения'),('status','Состояние подключения'),
        ('help','Помощь и подключение'),('paysupport','Помощь с оплатой'))]
