"""Local web search and chat reader for a decrypted Nyan database.

    python scripts/search_web.py --index messages.search.sqlite3 \
        --messages messages.decrypted.sqlite3 --open

The server listens on 127.0.0.1 by default and only reads the databases.
"""
import argparse
import html
import json
import os
import re
import sqlite3
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
DEFAULT_CHAT_LIMIT = 200
MAX_CHAT_LIMIT = 500
ALLOWED_SOURCES = {'all', 'live', 'archive'}
ALLOWED_CHAT_SORTS = {'recent', 'name', 'count'}
MEDIA_LABELS = {
    'sticker': 'стикер',
    'photo': 'фото',
    'voice': 'голосовое',
    'video': 'видео',
    'animation': 'гифка',
    'document': 'файл',
    'video_note': 'кружок',
    'audio': 'аудио',
    'rich_message': 'сообщение',
    'pinned_message': 'закреплённое',
    'story': 'история',
    'gift': 'подарок',
    'unique_gift': 'подарок',
    'message_auto_delete_timer_changed': 'таймер',
    'location': 'локация',
    'dice': 'кубик',
    'live_photo': 'live-фото',
    'poll': 'опрос',
    'contact': 'контакт',
}

FTS_SELECT = '''
SELECT m.source, m.chat_id, m.message_id, m.created_at, m.sender_id,
       m.name, m.chat_name,
       snippet(search_fts, 0, char(1), char(2), '…', 30) AS snip
FROM search_fts
JOIN search_messages m ON m.rowid = search_fts.rowid
WHERE search_fts MATCH ?{filter}
ORDER BY search_fts.rank
LIMIT ? OFFSET ?
'''

RECENT_SELECT = '''
SELECT m.source, m.chat_id, m.message_id, m.created_at, m.sender_id,
       m.name, m.chat_name,
       substr(m.body, 1, 600) AS snip
FROM search_messages m
WHERE 1 = 1{filter}
ORDER BY m.created_at DESC
LIMIT ? OFFSET ?
'''


def human_size(value):
    value = float(value)
    for unit in ('B', 'KiB', 'MiB', 'GiB'):
        if value < 1024 or unit == 'GiB':
            return f'{value:.1f} {unit}'
        value /= 1024


def fts_query(raw):
    tokens = [token.strip('_') for token in re.findall(r'[\w]+', raw, re.UNICODE)]
    tokens = [token for token in tokens if len(token) >= 2]
    return ' '.join(f'{token}*' for token in tokens)


def marked_html(text, truncate=False):
    raw = text or ''
    escaped = html.escape(raw)
    if truncate and len(raw) >= 600:
        escaped += '…'
    return escaped.replace('\x01', '<mark>').replace('\x02', '</mark>')


def format_date(timestamp):
    try:
        return datetime.fromtimestamp(int(timestamp)).strftime('%d.%m.%Y %H:%M')
    except (TypeError, ValueError, OSError):
        return ''


def connection(db_path):
    con = sqlite3.connect(f'{db_path.as_uri()}?mode=ro', uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def run_search(db_path, query, source, limit, offset):
    started = time.perf_counter()
    term = fts_query(query)
    if query and not term:
        raise ValueError('Запрос слишком короткий: нужно хотя бы два символа.')
    filter_sql = ''
    filter_params = []
    if source != 'all':
        filter_sql = ' AND m.source = ?'
        filter_params.append(source)

    con = connection(db_path)
    try:
        if term:
            total = con.execute(
                'SELECT COUNT(*) FROM search_fts '
                'JOIN search_messages m ON m.rowid = search_fts.rowid '
                f'WHERE search_fts MATCH ?{filter_sql}',
                (term, *filter_params)).fetchone()[0]
            rows = con.execute(
                FTS_SELECT.format(filter=filter_sql),
                (term, *filter_params, limit, offset)).fetchall()
        else:
            total = con.execute(
                f'SELECT COUNT(*) FROM search_messages m WHERE 1 = 1{filter_sql}',
                filter_params).fetchone()[0]
            rows = con.execute(
                RECENT_SELECT.format(filter=filter_sql),
                (*filter_params, limit, offset)).fetchall()
    finally:
        con.close()

    results = []
    for row in rows:
        results.append({
            'source': row['source'],
            'chat_id': row['chat_id'],
            'message_id': row['message_id'],
            'created_at': row['created_at'],
            'date': format_date(row['created_at']),
            'sender_id': row['sender_id'],
            'name': row['name'] or '',
            'chat_name': row['chat_name'] or row['name'] or '',
            'snippet_html': marked_html(row['snip'], truncate=not term),
        })
    return {
        'query': query,
        'source': source,
        'total': total,
        'offset': offset,
        'limit': limit,
        'elapsed_ms': int((time.perf_counter() - started) * 1000),
        'results': results,
    }


def index_stats(db_path):
    con = connection(db_path)
    try:
        counts = dict(con.execute(
            'SELECT source, COUNT(*) FROM search_messages GROUP BY source').fetchall())
        try:
            chats = con.execute('SELECT COUNT(*) FROM chats').fetchone()[0]
        except sqlite3.OperationalError:
            chats = None
    finally:
        con.close()
    total = sum(counts.values())
    return {
        'total': total,
        'live': counts.get('live', 0),
        'archive': counts.get('archive', 0),
        'chats': chats,
        'chat_support': chats is not None,
        'size_human': human_size(os.path.getsize(db_path)),
    }


def format_parts(timestamp):
    try:
        moment = datetime.fromtimestamp(int(timestamp))
    except (TypeError, ValueError, OSError):
        return {'date': '', 'time': '', 'date_key': ''}
    return {
        'date': moment.strftime('%d.%m.%Y'),
        'time': moment.strftime('%H:%M'),
        'date_key': moment.strftime('%Y-%m-%d'),
    }


def list_chats(db_path, sort, limit, offset):
    con = connection(db_path)
    try:
        rows = con.execute(
            'SELECT chat_id, name, message_count, first_at, last_at, last_body '
            'FROM chats').fetchall()
    except sqlite3.OperationalError:
        raise ValueError(
            'Индекс собран без таблицы чатов. Пересоберите индекс.') from None
    finally:
        con.close()

    chats = [dict(row) for row in rows]
    if sort == 'name':
        chats.sort(key=lambda item: (item['name'] or '').casefold())
    elif sort == 'count':
        chats.sort(key=lambda item: (
            -item['message_count'], (item['name'] or '').casefold()))
    else:
        chats.sort(key=lambda item: (
            -(item['last_at'] or 0), (item['name'] or '').casefold()))
    total = len(chats)
    page = chats[offset:offset + limit]
    for item in page:
        item['last_date'] = format_date(item['last_at'])
        item['last_body'] = (item['last_body'] or '')[:200]
    return {
        'total': total,
        'sort': sort,
        'offset': offset,
        'limit': limit,
        'chats': page,
    }


def message_view(record, chat_id, message_id, created_at):
    text = record.get('text')
    caption = record.get('caption')
    details = record.get('details')
    parts = []
    if isinstance(text, str) and text.strip():
        parts.append(text)
    if isinstance(caption, str) and caption.strip() and caption != text:
        parts.append(caption)
    if not parts and isinstance(details, str) and details.strip():
        parts.append(details)
    body = '\n'.join(parts)

    type_name = record.get('type')
    if not isinstance(type_name, str) or not type_name:
        type_name = 'text'
    media = '' if type_name in ('text', 'rich_message') else MEDIA_LABELS.get(type_name, '')
    sent_at = record.get('sent_at')
    if not isinstance(sent_at, int):
        sent_at = created_at or 0
    moment = format_parts(sent_at)
    sender = record.get('name')
    username = record.get('username')
    return {
        'message_id': message_id,
        'chat_id': chat_id,
        'sender': sender if isinstance(sender, str) else '',
        'username': username if isinstance(username, str) else '',
        'body': body,
        'type': type_name,
        'media': media,
        'edited': record.get('edit_at') is not None,
        'sent_at': sent_at,
        'date': moment['date'],
        'time': moment['time'],
        'date_key': moment['date_key'],
    }


def search_chat(index_path, messages_path, chat_id, query, limit, before, after):
    if messages_path is None:
        raise ValueError('Поиск по чату не включён: запустите сервер с --messages.')
    term = fts_query(query)
    if not term:
        raise ValueError('Запрос слишком короткий: нужно хотя бы два символа.')
    started = time.perf_counter()

    con = connection(index_path)
    try:
        total = con.execute(
            'SELECT COUNT(*) FROM search_fts '
            'JOIN search_messages m ON m.rowid = search_fts.rowid '
            'WHERE search_fts MATCH ? AND m.chat_id = ?',
            (term, chat_id)).fetchone()[0]
        rows = con.execute(
            'SELECT m.message_id, m.created_at, m.sender_id, m.name, m.chat_name, '
            "snippet(search_fts, 0, char(1), char(2), '…', 30) AS snip "
            'FROM search_fts '
            'JOIN search_messages m ON m.rowid = search_fts.rowid '
            'WHERE search_fts MATCH ? AND m.chat_id = ? '
            'ORDER BY search_fts.rank LIMIT ?',
            (term, chat_id, limit)).fetchall()
    finally:
        con.close()

    con = connection(messages_path)
    try:
        hits = []
        for row in rows:
            message_id = row['message_id']
            created_at = row['created_at']
            previous = con.execute(
                'SELECT message_id, created_at, data FROM messages '
                'WHERE chat_id = ? AND (created_at < ? OR '
                '  (created_at = ? AND message_id <= ?)) '
                'ORDER BY created_at DESC, message_id DESC LIMIT ?',
                (chat_id, created_at, created_at, message_id, before + 1)).fetchall()
            following = con.execute(
                'SELECT message_id, created_at, data FROM messages '
                'WHERE chat_id = ? AND (created_at > ? OR '
                '  (created_at = ? AND message_id > ?)) '
                'ORDER BY created_at ASC, message_id ASC LIMIT ?',
                (chat_id, created_at, created_at, message_id, after)).fetchall()

            context = []
            target = None
            for context_row in list(reversed(previous)) + list(following):
                try:
                    record = json.loads(context_row['data'])
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(record, dict):
                    continue
                item = message_view(
                    record, chat_id, context_row['message_id'],
                    context_row['created_at'])
                item['is_target'] = context_row['message_id'] == message_id
                if item['is_target']:
                    item['body_html'] = marked_html(row['snip'])
                    target = item
                context.append(item)

            if target is None:
                moment = format_parts(created_at)
                target = {
                    'message_id': message_id,
                    'chat_id': chat_id,
                    'sender': row['name'] or '',
                    'username': '',
                    'body': '',
                    'body_html': marked_html(row['snip']),
                    'type': 'text',
                    'media': '',
                    'edited': False,
                    'sent_at': created_at,
                    'date': moment['date'],
                    'time': moment['time'],
                    'date_key': moment['date_key'],
                    'is_target': True,
                }
                context.insert(0, target)

            hits.append({
                'message_id': message_id,
                'date': target['date'],
                'time': target['time'],
                'sender': target['sender'] or row['name'] or '',
                'chat_name': row['chat_name'] or '',
                'context': context,
            })
    finally:
        con.close()

    return {
        'chat_id': chat_id,
        'query': query,
        'total': total,
        'limit': limit,
        'before': before,
        'after': after,
        'elapsed_ms': int((time.perf_counter() - started) * 1000),
        'hits': hits,
    }


def count_older(con, chat_id, created_at, message_id):
    return con.execute(
        'SELECT COUNT(*) FROM messages WHERE chat_id = ? AND '
        '(created_at < ? OR (created_at = ? AND message_id < ?))',
        (chat_id, created_at, created_at, message_id)).fetchone()[0]


def count_newer(con, chat_id, created_at, message_id):
    return con.execute(
        'SELECT COUNT(*) FROM messages WHERE chat_id = ? AND '
        '(created_at > ? OR (created_at = ? AND message_id > ?))',
        (chat_id, created_at, created_at, message_id)).fetchone()[0]


def open_chat(index_path, messages_path, chat_id, limit, offset=0,
              around=None, before=50, after=50, anchor=None, direction=None):
    if messages_path is None:
        raise ValueError('Чтение чатов не включено: запустите сервер с --messages.')
    con = connection(index_path)
    try:
        chat_row = con.execute(
            'SELECT chat_id, name, message_count, first_at, last_at '
            'FROM chats WHERE chat_id = ?', (chat_id,)).fetchone()
    except sqlite3.OperationalError:
        chat_row = None
    finally:
        con.close()

    con = connection(messages_path)
    try:
        total = con.execute(
            'SELECT COUNT(*) FROM messages WHERE chat_id = ?', (chat_id,)).fetchone()[0]
        target_message_id = None
        mode = 'latest'
        if around is not None:
            target = con.execute(
                'SELECT message_id, created_at FROM messages '
                'WHERE chat_id = ? AND message_id = ? LIMIT 1',
                (chat_id, around)).fetchone()
            if target is None:
                raise ValueError('Сообщение не найдено в этом чате.')
            created_at = target['created_at']
            message_id = target['message_id']
            previous = con.execute(
                'SELECT message_id, created_at, data FROM messages '
                'WHERE chat_id = ? AND (created_at < ? OR '
                '  (created_at = ? AND message_id <= ?)) '
                'ORDER BY created_at DESC, message_id DESC LIMIT ?',
                (chat_id, created_at, created_at, message_id,
                 before + 1)).fetchall()
            following = con.execute(
                'SELECT message_id, created_at, data FROM messages '
                'WHERE chat_id = ? AND (created_at > ? OR '
                '  (created_at = ? AND message_id > ?)) '
                'ORDER BY created_at ASC, message_id ASC LIMIT ?',
                (chat_id, created_at, created_at, message_id,
                 after)).fetchall()
            rows = list(reversed(previous)) + list(following)
            mode = 'around'
            target_message_id = message_id
        elif anchor is not None:
            anchor_row = con.execute(
                'SELECT message_id, created_at FROM messages '
                'WHERE chat_id = ? AND message_id = ? LIMIT 1',
                (chat_id, anchor)).fetchone()
            if anchor_row is None:
                raise ValueError('Опорное сообщение не найдено в этом чате.')
            created_at = anchor_row['created_at']
            message_id = anchor_row['message_id']
            if direction == 'older':
                rows = con.execute(
                    'SELECT message_id, created_at, data FROM messages '
                    'WHERE chat_id = ? AND (created_at < ? OR '
                    '  (created_at = ? AND message_id < ?)) '
                    'ORDER BY created_at DESC, message_id DESC LIMIT ?',
                    (chat_id, created_at, created_at, message_id,
                     limit)).fetchall()
                rows = list(reversed(rows))
                mode = 'older'
            elif direction == 'newer':
                rows = con.execute(
                    'SELECT message_id, created_at, data FROM messages '
                    'WHERE chat_id = ? AND (created_at > ? OR '
                    '  (created_at = ? AND message_id > ?)) '
                    'ORDER BY created_at ASC, message_id ASC LIMIT ?',
                    (chat_id, created_at, created_at, message_id,
                     limit)).fetchall()
                mode = 'newer'
            else:
                raise ValueError('Некорректное направление контекста.')
        else:
            rows = con.execute(
                'SELECT message_id, created_at, data FROM messages '
                'WHERE chat_id = ? ORDER BY created_at DESC, message_id DESC '
                'LIMIT ? OFFSET ?', (chat_id, limit, offset)).fetchall()
            rows = list(reversed(rows))

        if rows:
            has_older = count_older(
                con, chat_id, rows[0]['created_at'], rows[0]['message_id']) > 0
            has_newer = count_newer(
                con, chat_id, rows[-1]['created_at'], rows[-1]['message_id']) > 0
        else:
            has_older = False
            has_newer = False
    finally:
        con.close()

    messages = []
    fallback_name = ''
    for row in rows:
        try:
            record = json.loads(row['data'])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(record, dict):
            continue
        if not fallback_name:
            candidate = record.get('chat_name') or record.get('name')
            if isinstance(candidate, str):
                fallback_name = candidate
        messages.append(message_view(
            record, chat_id, row['message_id'], row['created_at']))

    chat = dict(chat_row) if chat_row else {
        'chat_id': chat_id, 'name': '', 'message_count': total,
        'first_at': None, 'last_at': None,
    }
    if not chat.get('name') and fallback_name:
        chat['name'] = fallback_name
    return {
        'chat': chat,
        'total': total,
        'offset': offset,
        'limit': limit,
        'mode': mode,
        'target_message_id': target_message_id,
        'has_older': has_older,
        'has_newer': has_newer,
        'has_more': has_older,
        'messages': messages,
    }


class Handler(BaseHTTPRequestHandler):
    db_path = None
    messages_path = None
    html_path = None
    server_version = 'NyanSearch/1.0'

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self._send(status, body, 'application/json; charset=utf-8')

    def _html(self):
        try:
            body = self.html_path.read_text(encoding='utf-8').encode('utf-8')
        except OSError as exc:
            self._send(500, f'Не удалось прочитать страницу: {exc}'.encode('utf-8'),
                       'text/plain; charset=utf-8')
            return
        self._send(200, body, 'text/html; charset=utf-8')

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ('/', '/index.html'):
            self._html()
            return
        if parsed.path == '/api/search':
            self._search(parsed)
            return
        if parsed.path == '/api/stats':
            try:
                self._json(200, index_stats(self.db_path))
            except (sqlite3.Error, OSError):
                self._json(500, {'error': 'Не удалось прочитать индекс.'})
            return
        if parsed.path == '/api/chats':
            self._chats(parsed)
            return
        if parsed.path == '/api/chat':
            self._chat(parsed)
            return
        if parsed.path == '/api/chat_search':
            self._chat_search(parsed)
            return
        if parsed.path == '/favicon.ico':
            self._send(204, b'', 'image/x-icon')
            return
        self._send(404, 'Не найдено'.encode('utf-8'), 'text/plain; charset=utf-8')

    def _search(self, parsed):
        params = parse_qs(parsed.query, keep_blank_values=True)
        query = (params.get('q', [''])[0] or '').strip()
        source = params.get('source', ['all'])[0]
        if source not in ALLOWED_SOURCES:
            source = 'all'
        try:
            limit = int(params.get('limit', [DEFAULT_LIMIT])[0])
            offset = int(params.get('offset', [0])[0])
        except (TypeError, ValueError):
            self._json(400, {'error': 'Некорректная пагинация.'})
            return
        limit = max(1, min(limit, MAX_LIMIT))
        offset = max(0, offset)
        try:
            payload = run_search(self.db_path, query, source, limit, offset)
        except ValueError as exc:
            self._json(400, {'error': str(exc)})
            return
        except (sqlite3.Error, OSError):
            self._json(500, {'error': 'Индекс повреждён или недоступен.'})
            return
        self._json(200, payload)

    def _chats(self, parsed):
        params = parse_qs(parsed.query, keep_blank_values=True)
        sort = params.get('sort', ['recent'])[0]
        if sort not in ALLOWED_CHAT_SORTS:
            sort = 'recent'
        try:
            limit = int(params.get('limit', [1000])[0])
            offset = int(params.get('offset', [0])[0])
        except (TypeError, ValueError):
            self._json(400, {'error': 'Некорректная пагинация.'})
            return
        limit = max(1, min(limit, 2000))
        offset = max(0, offset)
        try:
            payload = list_chats(self.db_path, sort, limit, offset)
        except ValueError as exc:
            self._json(400, {'error': str(exc)})
            return
        except (sqlite3.Error, OSError):
            self._json(500, {'error': 'Не удалось прочитать список чатов.'})
            return
        self._json(200, payload)

    def _chat(self, parsed):
        params = parse_qs(parsed.query, keep_blank_values=True)
        try:
            chat_id = int(params.get('chat_id', [''])[0])
        except (TypeError, ValueError):
            self._json(400, {'error': 'Некорректный chat_id.'})
            return
        direction = (params.get('direction', [''])[0] or '').strip() or None
        around = None
        anchor = None
        try:
            limit = int(params.get('limit', [DEFAULT_CHAT_LIMIT])[0])
            offset = int(params.get('offset', [0])[0])
            before = int(params.get('before', [50])[0])
            after = int(params.get('after', [50])[0])
            if params.get('around', [''])[0]:
                around = int(params.get('around', [''])[0])
            if params.get('anchor', [''])[0]:
                anchor = int(params.get('anchor', [''])[0])
        except (TypeError, ValueError):
            self._json(400, {'error': 'Некорректные параметры чата.'})
            return
        if anchor is not None and direction not in ('older', 'newer'):
            self._json(400, {'error': 'Некорректное направление контекста.'})
            return
        limit = max(1, min(limit, MAX_CHAT_LIMIT))
        offset = max(0, offset)
        before = max(0, min(before, 200))
        after = max(0, min(after, 200))
        try:
            payload = open_chat(
                self.db_path, self.messages_path, chat_id, limit, offset,
                around=around, before=before, after=after,
                anchor=anchor, direction=direction)
        except ValueError as exc:
            self._json(400, {'error': str(exc)})
            return
        except (sqlite3.Error, OSError):
            self._json(500, {'error': 'Не удалось прочитать сообщения чата.'})
            return
        self._json(200, payload)

    def _chat_search(self, parsed):
        params = parse_qs(parsed.query, keep_blank_values=True)
        try:
            chat_id = int(params.get('chat_id', [''])[0])
        except (TypeError, ValueError):
            self._json(400, {'error': 'Некорректный chat_id.'})
            return
        query = (params.get('q', [''])[0] or '').strip()
        if not query:
            self._json(400, {'error': 'Введите слово для поиска.'})
            return
        try:
            limit = int(params.get('limit', [20])[0])
            before = int(params.get('before', [2])[0])
            after = int(params.get('after', [2])[0])
        except (TypeError, ValueError):
            self._json(400, {'error': 'Некорректные параметры поиска.'})
            return
        limit = max(1, min(limit, 50))
        before = max(0, min(before, 5))
        after = max(0, min(after, 5))
        try:
            payload = search_chat(
                self.db_path, self.messages_path, chat_id, query,
                limit, before, after)
        except ValueError as exc:
            self._json(400, {'error': str(exc)})
            return
        except (sqlite3.Error, OSError):
            self._json(500, {'error': 'Не удалось выполнить поиск по чату.'})
            return
        self._json(200, payload)

    def log_message(self, fmt, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', required=True, help='messages.search.sqlite3')
    parser.add_argument('--messages', help='messages.decrypted.sqlite3 для чтения чатов')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true', help='открыть страницу в браузере')
    args = parser.parse_args()

    db_path = Path(args.index).resolve()
    if not db_path.is_file():
        raise SystemExit(f'Индекс не найден: {db_path}')
    Handler.db_path = db_path
    if args.messages:
        messages_path = Path(args.messages).resolve()
        if not messages_path.is_file():
            raise SystemExit(f'База сообщений не найдена: {messages_path}')
        Handler.messages_path = messages_path
    Handler.html_path = Path(__file__).with_name('search_web.html')
    if not Handler.html_path.is_file():
        raise SystemExit(f'Не найден файл страницы: {Handler.html_path}')

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        raise SystemExit(f'Не удалось запустить сервер: {exc}') from None

    url = f'http://{args.host}:{args.port}/'
    print(f'Поиск: {url}')
    print('Чаты: ' + ('включены' if Handler.messages_path else 'выключены (нет --messages)'))
    print('Остановить: Ctrl+C')
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\nОстановлено.')
    finally:
        httpd.server_close()


if __name__ == '__main__':
    main()
