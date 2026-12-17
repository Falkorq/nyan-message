"""Telegram HTML for public menu copy; dynamic values always stay escaped."""
import re
from html import escape
from html.parser import HTMLParser

def icon(name):
    # Keep text-budget helpers importable without initializing the profile UI,
    # which in turn imports telegram_length from this module.
    from profile_monitor.style import icon as render_icon
    return render_icon(name)


TITLE_ICONS = {
    'Nyan message': 'bot', 'Добро пожаловать в Nyan': 'bot',
    'Подключить аккаунт': 'account', 'Состояние бота': 'account', 'Твой аккаунт': 'account',
    'Проверка подключения': 'account',
    'Настройки': 'settings',
    'Уведомления о сообщениях': 'notifications', 'Мои данные': 'saved',
    'Данные и приватность': 'info', 'Помощь': 'question',
    'Статистика чатов': 'chat_stats', 'Старые правила автоудаления': 'history',
    'Удалить мои данные?': 'warning', 'Данные удалены.': 'success',
    'Сохранение приостановлено.': 'disabled', 'Сохранение возобновлено.': 'success',
    'Уведомления о профилях': 'notifications', 'Как часто проверять профили': 'interval',
    'Сохранение фото профилей': 'photos', 'Вид уведомлений о профилях': 'format',
}

class ScreenHTML(str):
    """HTML produced by explicit, escaping UI builders."""


def screen(title, body='', icon_name=None):
    heading = (icon(icon_name) + ' ') if icon_name else ''
    formatted=escape(body).lstrip('\n')
    for label in ('Сообщений:','Правок:','Удалений:','Баланс:','Приглашено друзей:','Тариф:','Статус:'):
        formatted=re.sub(r'(?m)^'+re.escape(label),'<b>'+label+'</b>',formatted)
    for phrase in ('Сохранение на паузе.','Новые сообщения сохраняются.','Сохранение приостановлено.','Сохранение возобновлено.'):
        formatted=formatted.replace(phrase,'<b>'+phrase+'</b>')
    return ScreenHTML(heading + '<b>' + escape(title) + '</b>' +
                      ('\n\n' + formatted if body else ''))


def menu_html(text):
    title, separator, body = text.partition('\n')
    if not separator:
        return escape(text)
    title_icon=TITLE_ICONS.get(title)
    if title.startswith('Nyan message ·'):
        title_icon='bot'
    elif title.startswith('Статистика ·'):
        title_icon='chat_stats'
    return screen(title, body, title_icon)


def without_custom_emoji(value):
    """Drop decorative icons on eligibility errors, retaining readable HTML."""
    return re.sub(r'<tg-emoji\b[^>]*>.*?</tg-emoji>[ \t]*', '', value,flags=re.S)


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def telegram_length(value, parse_mode=None):
    """Conservative caption budget in UTF-16 units, excluding HTML entities/tags."""
    if parse_mode and parse_mode.upper() == 'HTML':
        parser = _VisibleText()
        parser.feed(value)
        parser.close()
        value = ''.join(parser.parts)
    return len(value.encode('utf-16-le')) // 2
