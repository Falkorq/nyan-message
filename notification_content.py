"""Bounded notification rendering; original metadata stays encrypted at rest."""
import json
import hashlib
import hmac
import re
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
from html import escape
from urllib.parse import urlsplit


# Premium decorations for the "Before/After" headings.  The constants live
# here so the renderer never has to import app.py (which would be circular).
DECORATIONS = {
    'before': ('5854776233950188167', '🏷'),
    'after': ('5886763041541853781', '🏷'),
}


def _decorated(name):
    emoji_id, fallback = DECORATIONS[name]
    return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'


def _decorated_plain(name):
    return ''


def _event_decoration(event):
    emoji_id,alt=('5879896690210639947','🗑') if event=='delete' else ('5839380464116175529','✏️')
    return f'<tg-emoji emoji-id="{emoji_id}">{alt}</tg-emoji>'


def capture_inline_keyboard(markup, cipher):
    """Keep a comparison digest and display labels, without button actions."""
    rows = (markup or {}).get('inline_keyboard') or []
    if not rows:
        return '', None

    def fingerprint(domain, value):
        data = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
        return hmac.digest(cipher.compare_key, domain + data, 'sha256').hex()

    def url_target(button):
        for field in ('url', 'login_url', 'web_app'):
            value = button.get(field)
            if isinstance(value, dict):
                value = value.get('url')
            if value:
                return fingerprint(b'inline-button-url\0', value)
        return None

    snapshot = {
        'labels': [[button.get('text', '')[:80] for button in row] for row in rows],
        'urls': [[url_target(button) for button in row] for row in rows],
    }
    return fingerprint(b'inline-keyboard\0', rows), snapshot


def capture_metadata(msg, cipher, inline_keyboard=None):
    entities = getattr(msg, 'entities', None) or getattr(msg, 'caption_entities', None) or []
    reply = getattr(msg, 'reply_to_message', None)
    if not entities and not reply and inline_keyboard is None:
        return None
    data = {'entities': [e.to_dict() for e in entities]}
    if reply:
        data['reply'] = (getattr(reply, 'text', None) or getattr(reply, 'caption', None) or 'сообщение с файлом')[:180]
    if inline_keyboard is not None:
        data['_inline_keyboard'] = inline_keyboard
    return cipher.seal(json.dumps(data, ensure_ascii=False), 'notification-metadata')


def entity_fingerprint(msg):
    entities = getattr(msg, 'entities', None) or getattr(msg, 'caption_entities', None) or []
    if not entities:
        return None
    return hashlib.sha256(json.dumps([e.to_dict() for e in entities],sort_keys=True).encode()).hexdigest()


def open_metadata(record, cipher, *, include_keyboard=False):
    result = dict(record)
    saved = result.pop('_notification_metadata', None)
    if saved:
        try:
            result.update(json.loads(cipher.open(saved, 'notification-metadata')))
        except (ValueError, TypeError):
            pass  # Old bodies remain readable if optional metadata is unavailable.
    if not include_keyboard:
        result.pop('_inline_keyboard', None)
        result.pop('_inline_keyboard_fingerprint', None)
    return result


def entity_html(text, entities, start=0, end=None):
    """Render a Python slice using Telegram's UTF-16 offsets. Reject crossings."""
    end = len(text) if end is None else min(end, len(text))
    offsets = {0: 0}
    units = 0
    for index, char in enumerate(text):
        units += len(char.encode('utf-16-le')) // 2
        offsets[units] = index + 1
    spans = []
    tags = {'bold': 'b', 'italic': 'i', 'underline': 'u', 'strikethrough': 's',
            'spoiler': 'tg-spoiler', 'code': 'code', 'pre': 'pre', 'blockquote': 'blockquote'}
    try:
        for e in entities or []:
            a = offsets[e['offset']]; b = offsets[e['offset'] + e['length']]
            if b <= start or a >= end or b <= a:
                continue
            kind = e['type']
            if kind == 'custom_emoji' and str(e.get('custom_emoji_id', '')).isdigit():
                if a < start or b > end:
                    continue
                opening, closing = f'<tg-emoji emoji-id="{e["custom_emoji_id"]}">', '</tg-emoji>'
            elif kind == 'text_link':
                url = e.get('url', '')
                if urlsplit(url).scheme not in ('https', 'http', 'tg', 'mailto'):
                    continue
                opening, closing = f'<a href="{escape(url, quote=True)}">', '</a>'
            elif kind in tags:
                opening, closing = '<' + tags[kind] + '>', '</' + tags[kind] + '>'
            else:
                continue
            spans.append((max(start, a), min(end, b), opening, closing))
        spans.sort(key=lambda s: (s[0], -s[1]))
        stack = []
        for a, b, _, _ in spans:
            while stack and a >= stack[-1]:
                stack.pop()
            if stack and b > stack[-1]:
                return escape(text[start:end])
            stack.append(b)
        def render(a, b, children):
            out = []; pos = a; i = 0
            while i < len(children):
                x, y, op, cl = children[i]; j = i + 1
                while j < len(children) and children[j][0] < y:
                    j += 1
                out.extend((escape(text[pos:x]), op, render(x, y, children[i+1:j]), cl))
                pos = y; i = j
            return ''.join(out) + escape(text[pos:b])
        return render(start, end, spans)
    except (KeyError, TypeError, ValueError, RecursionError):
        return escape(text[start:end])


def word_diff(before, after):
    """Short word diffs only; long/media/entity messages use full before/after."""
    if len(before) > 700 or len(after) > 700 or not before.strip() or not after.strip():
        return None
    a, b = re.findall(r'\S+\s*', before), re.findall(r'\S+\s*', after)
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    if matcher.ratio() < .25 or before == after:
        return None
    old, new, changed = [], [], 0
    for kind, i, j, k, l in matcher.get_opcodes():
        if kind == 'equal':
            value = ''.join(a[i:j])
            if j-i > 10:
                value = ''.join(a[i:i+3]) + '… ' + ''.join(a[j-3:j])
            old.append(escape(value)); new.append(escape(value))
        else:
            changed += max(j-i, l-k)
            old.append('<code>' + escape(''.join(a[i:j])) + '</code>' if i<j else '')
            new.append('<b>' + escape(''.join(b[k:l])) + '</b>' if k<l else '')
    from product_copy import counted
    return ('Изменено ' + counted(changed,'слово','слова','слов') + '\n\n'
            + _decorated('before') + ' <b>Было:</b>\n' + ''.join(old)
            + '\n\n' + _decorated('after') + ' <b>Стало:</b>\n' + ''.join(new))


def body_fragment(record, value, start, end):
    original = record.get('text') if record.get('type') == 'text' else record.get('caption')
    if original and value.endswith(original):
        prefix = len(value)-len(original)
        return escape(value[start:min(end,prefix)]) + entity_html(original,record.get('entities'),start=max(0,start-prefix),end=max(0,end-prefix))
    return escape(value[start:end])


def event_time(record, now=None):
    zone = timezone(timedelta(hours=3))
    now = datetime.now(zone) if now is None else datetime.fromtimestamp(now, zone)
    stamp = record.get('deleted_at') or record.get('edit_at') or record.get('sent_at')
    if not stamp:
        return 'время неизвестно'
    moment = datetime.fromtimestamp(stamp, zone)
    day = 'сегодня' if moment.date() == now.date() else 'вчера' if (now.date()-moment.date()).days == 1 else moment.strftime('%d.%m')
    result = day + moment.strftime(' в %H:%M')
    if record.get('sent_at'):
        sent = datetime.fromtimestamp(record['sent_at'], zone)
        result += ' · сообщение от ' + sent.strftime('%H:%M' if sent.date()==moment.date() else '%d.%m %H:%M')
    return result


def notification_heading(event, record):
    name = str(record.get('name') or 'Собеседник')[:60]
    chat = str(record.get('chat_name') or 'чат')[:100]
    own_chat = record.get('chat_id') == record.get('sender_id')
    # Telegram identifies the message's author, not the person who deleted it.
    action = 'удалено' if event == 'delete' else 'отредактировано'
    heading = name + ': сообщение ' + action
    if not own_chat:
        heading += ' в «' + chat + '»'
    return heading


def notification_footer(record):
    username = record.get('username') or ''
    time_label = event_time(record)
    if re.fullmatch(r'[A-Za-z0-9_]{1,32}', username):
        return '@' + username + ' · ' + time_label
    return time_label


def edit_changes(old, new, *, same_text):
    changes = []
    old_keyboard = old.get('_inline_keyboard_fingerprint')
    new_keyboard = new.get('_inline_keyboard_fingerprint')
    if old_keyboard is not None and new_keyboard is not None and old_keyboard != new_keyboard:
        before = old.get('_inline_keyboard') or {}
        after = new.get('_inline_keyboard') or {}
        before_labels = before.get('labels', [])
        after_labels = after.get('labels', [])
        if not old_keyboard:
            changes.append('Под сообщением появились кнопки.')
        elif not new_keyboard:
            changes.append('Кнопки под сообщением убрали.')
        elif before_labels and before_labels == after_labels and before.get('urls') != after.get('urls'):
            changes.append('Изменилась ссылка в кнопке.')
        elif list(map(len, before_labels)) == list(map(len, after_labels)):
            renamed = [(a, b) for old_row, new_row in zip(before_labels, after_labels)
                       for a, b in zip(old_row, new_row) if a != b]
            if len(renamed) == 1:
                was, became = (' '.join(label.split()) for label in renamed[0])
                changes.append(f'Кнопка: «{was}» → «{became}».')
            else:
                changes.append('Изменились кнопки под сообщением.')
        else:
            changes.append('Изменились кнопки под сообщением.')

    if same_text:
        def link_targets(record):
            return {(entity.get('offset'), entity.get('length')): entity.get('url')
                    for entity in record.get('entities') or () if entity.get('type') == 'text_link'}

        if link_targets(old) != link_targets(new):
            changes.append('Изменилась ссылка в тексте сообщения.')
    old_file = old.get('file_unique_id')
    new_file = new.get('file_unique_id')
    if old_file != new_file and (old_file or new_file):
        changes.append('Изменилось вложение.')
    if same_text and not changes:
        changes.append('Текст не изменился. Детали правки недоступны.')
    return changes


def render_rich_notification(event, record, body, after, note='', event_emoji=None):
    """Render a full, text-only Rich Message with disclosure blocks."""
    new = record.get('_new_record') or {}
    if len(body) + len(after) + 1024 > 32768:
        return None
    # These are block elements in Rich HTML. Keep the existing renderer for
    # messages that have them rather than nesting them inside a paragraph.
    if any(entity.get('type') in ('pre', 'blockquote', 'expandable_blockquote')
           for entry in (record, new) for entity in (entry.get('entities') or ())):
        return None

    def paragraph(entry, value):
        fragment = body_fragment(entry, value, 0, len(value)).replace('\r\n', '\n').replace('\r', '\n')
        return '<p>' + (fragment.replace('\n', '<br>') or 'Без текста') + '</p>'

    decoration = _event_decoration(event)
    if event_emoji and str(event_emoji['emoji_id']).isdigit():
        decoration = f'<tg-emoji emoji-id="{event_emoji["emoji_id"]}">{escape(event_emoji["alt"])}</tg-emoji>'
    heading = '<p>' + decoration + ' <b>' + escape(notification_heading(event, record)) + '</b></p>'
    if event == 'edit':
        same_text = body == after
        content = ''.join('<p>' + escape(change) + '</p>'
                          for change in edit_changes(record, new, same_text=same_text))
        if same_text:
            content += '<details><summary>Текст сообщения</summary>' + paragraph(new, after) + '</details>'
        else:
            content += ('<details><summary>Было</summary>' + paragraph(record, body) + '</details>'
                        '<p><b>Стало</b></p>' + paragraph(new, after))
    else:
        content = '<details><summary>Удалённый текст</summary>' + paragraph(record, body) + '</details>'
    if reply := record.get('reply'):
        content += '<p>В ответ на: ' + escape(reply[:100]).replace('\n', '<br>') + '</p>'
    footer = '<footer>' + escape(notification_footer(record)) + '</footer>'
    return heading + content + footer + ('<p>' + escape(note) + '</p>' if note else '')


def render_notification(event, record, body, after=None, new=None):
    heading = notification_heading(event, record)
    def content(r, value, limit):
        # Captions follow the media label in describe().
        original = r.get('text') if r.get('type') == 'text' else r.get('caption')
        if original and value.endswith(original):
            prefix = value[:-len(original)]
            remaining = max(0, limit-len(prefix))
            return escape(prefix[:limit]) + entity_html(original, r.get('entities'), end=remaining)
        return escape(value[:limit])
    if event == 'edit':
        new = new or {}
        after = after or ''
        same_text = body == after
        changes = edit_changes(record, new, same_text=same_text)
        if same_text and len(body) <= 700:
            rich_body, plain_body = content(new, after, 700), after
        else:
            diff = (word_diff(body, after) if record.get('type') == 'text'
                    and not record.get('entities') and not new.get('entities') else None)
            rich_body = diff or (_decorated('before') + ' <b>Было:</b>\n' + content(record, body, 700)
                                 + '\n\n' + _decorated('after') + ' <b>Стало:</b>\n' + content(new, after, 700))
            plain_body = ('Было:\n' + body[:700] + '\n\nСтало:\n' + after[:700])
        if changes:
            summary = '\n'.join(changes)
            rich_body = escape(summary) + '\n\n' + rich_body
            plain_body = summary + '\n\n' + plain_body
    else:
        rich_body, plain_body = content(record, body, 1500), body[:1500]
    reply = record.get('reply')
    if reply:
        rich_body += '\n\nВ ответ на: ' + escape(reply[:100])
        plain_body += '\n\nВ ответ на: ' + reply[:100]
    footer = notification_footer(record)
    return _event_decoration(event)+' <b>'+escape(heading)+'</b>' + '\n\n' + rich_body + '\n\n' + escape(footer), heading + '\n\n' + plain_body + '\n\n' + footer


def legacy_notification(event, record, body, after=None):
    """Independent escape-only fallback if the richer formatter fails."""
    heading='Удалено сообщение' if event=='delete' else 'Правка сообщения'
    content=((_decorated_plain('before') + 'Было:\n' + body[:700]
              + '\n\n' + _decorated_plain('after') + 'Стало:\n' + (after or '')[:700])
             if event=='edit' else body[:1500])
    meta=str(record.get('name') or 'Собеседник')[:60]+' · '+str(record.get('chat_name') or 'чат')[:100]
    plain=heading+'\n\n'+content+'\n\n'+meta
    return _event_decoration(event)+' '+escape(plain),plain


def visible_length(value):
    """UI budget: tags cost nothing and a custom emoji occupies one symbol."""
    from html.parser import HTMLParser
    class Visible(HTMLParser):
        def __init__(self):super().__init__(convert_charrefs=True);self.size=0;self.emoji=0
        def handle_starttag(self,tag,attrs):
            if tag=='tg-emoji':
                if not self.emoji:self.size+=1
                self.emoji+=1
        def handle_endtag(self,tag):
            if tag=='tg-emoji':self.emoji=max(0,self.emoji-1)
        def handle_data(self,data):
            if not self.emoji:self.size+=len(data)
    parser=Visible();parser.feed(value);parser.close();return parser.size
