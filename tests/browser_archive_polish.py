"""Synthetic-only browser checks for the messenger-like logical archive reader.

The test starts tests/browser_fixture.py, which uses a temporary database and
mocked Telegram authentication. It never reads .env, the working database or
the live bot.
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from test_webapp import signed

CHROME = os.getenv('CHROME_PATH', r'C:\Program Files\Google\Chrome\Application\chrome.exe')


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_http(url, timeout=20):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status < 500:
                    return
        except Exception as error:
            last = error
            time.sleep(.15)
    raise RuntimeError(f'fixture did not start: {last}')


@contextmanager
def fixture():
    port = free_port()
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join(
        part for part in (str(ROOT), str(TESTS), env.get('PYTHONPATH', '')) if part)
    process = subprocess.Popen(
        [sys.executable, str(TESTS / 'browser_fixture.py'),
         '--port', str(port), '--archive'],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    try:
        wait_http(f'http://127.0.0.1:{port}/')
        yield f'http://127.0.0.1:{port}'
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


def telegram_script(theme):
    preferences = json.dumps(json.dumps({'theme': theme, 'avatars': False}))
    init_data = json.dumps(signed(100))
    return (
        f'localStorage.setItem("nyan-interface",{preferences});'
        'window.Telegram={WebApp:{initData:' + init_data + ','
        'ready(){},expand(){},BackButton:{onClick(){},show(){},hide(){}},'
        'isVersionAtLeast(){return false;}}};')


def open_page(browser, theme='dark', width=390, reduced_motion='reduce'):
    context = browser.new_context(
        viewport={'width': width, 'height': 900},
        reduced_motion=reduced_motion,
        accept_downloads=True)
    context.add_init_script(telegram_script(theme))
    page = context.new_page()
    page.set_default_timeout(10000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('https://telegram.org/**', lambda route: route.abort())
    return context, page, errors


def archive_requests(requests):
    return [parse_qs(urlsplit(url).query) for url in requests if '/api/archive?' in url]


def contrast(page, selector):
    return page.evaluate("""(selector) => {
      const parse = value => {
        const match = value.match(/[\\d.]+/g);
        return match ? match.slice(0, 3).map(Number) : null;
      };
      const luminance = rgb => {
        const channel = value => {
          value /= 255;
          return value <= .03928 ? value / 12.92 : Math.pow((value + .055) / 1.055, 2.4);
        };
        return .2126 * channel(rgb[0]) + .7152 * channel(rgb[1]) + .0722 * channel(rgb[2]);
      };
      const ratio = (first, second) => {
        const a = luminance(first), b = luminance(second);
        return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      };
      const element = document.querySelector(selector);
      if (!element) return null;
      let background = element;
      while (background && getComputedStyle(background).backgroundColor === 'rgba(0, 0, 0, 0)') {
        background = background.parentElement;
      }
      const foreground = parse(getComputedStyle(element).color);
      const backdrop = parse(getComputedStyle(background).backgroundColor);
      return foreground && backdrop ? ratio(foreground, backdrop) : null;
    }""", selector)


def synthetic_item(text, message_id, *, state='message', kind='message',
                   body_state='ready', record=None):
    now = int(time.time())
    if record is None and text is not None:
        record = {
            'name': 'Собеседник', 'sender_id': 999, 'chat_id': 1000,
            'chat_name': 'Синтетический чат', 'sent_at': now,
            'type': 'text', 'text': text, 'entities': [], 'details': None,
        }
    return {
        'id': 500 + message_id, 'account_id': 100, 'chat_id': 1000,
        'message_id': message_id, 'state': state, 'kind': kind,
        'record': record, 'body_is_current': state not in ('deleted', 'archived'),
        'body_source': 'messages' if record else None, 'body_state': body_state,
        'versions': 0, 'revisions': 0, 'edits': 0, 'deleted_at': None,
        'sent_at': now, 'observed_at': now, 'saved_at': now,
        'last_event_at': now, 'last_event_kind': kind,
        'history_available': False, 'history_entry': None,
        'body_version_id': None, 'match': None,
    }


def response(items, *, cursor=None, has_more=False):
    return {'items': items, 'cursor': cursor, 'has_more': has_more,
            'feed': 'logical', 'retention_days': 20}


def chat_response(chats, *, cursor=None, has_more=False):
    return {'chats': chats, 'cursor': cursor, 'has_more': has_more,
            'feed': 'logical', 'retention_days': 20}


def synthetic_chat(message_id, name, messages):
    return {
        'account_id': 100, 'chat_id': message_id, 'name': name,
        'username': None, 'messages': messages, 'revisions': messages + 90,
        'deleted': 0, 'edited': 0, 'last_at': int(time.time()),
    }


def assert_contrast(page):
    selectors = [
        '.archive-peer .archive-body .archive-text',
        '.archive-own .archive-body .archive-text',
        '.archive-peer .archive-author',
        '.archive-own .archive-author',
        '.archive-label-deleted',
        '.archive-filter[aria-pressed="true"]',
        '.archive-filter[aria-pressed="false"]',
    ]
    ratios = {selector: contrast(page, selector) for selector in selectors}
    assert all(ratio is not None and ratio >= 4.5 for ratio in ratios.values()), ratios


def check_real_feed(browser, base):
    context, page, errors = open_page(browser, 'dark', 390)
    requests = []
    page.on('request', lambda request: requests.append(request.url)
            if '/api/archive?' in request.url or '/history' in request.url else None)
    page.goto(base + '/#archive/100/1000')
    expect(page.locator('.archive-message')).to_have_count(2)
    queries = archive_requests(requests)
    assert queries and queries[0]['feed'] == ['logical']
    assert queries[0]['account'] == ['100'] and queries[0]['chat'] == ['1000']

    own = page.locator('.archive-message.archive-own')
    peer = page.locator('.archive-message.archive-peer')
    expect(own).to_have_count(1)
    expect(peer).to_have_count(1)
    expect(own).to_contain_text('Своя переписка')
    expect(peer).to_contain_text('Исправленный текст сообщения')
    expect(peer.locator('.archive-label').first).to_contain_text('Удалено')
    assert page.locator('.archive-date').count() >= 1
    assert 'Ты' in page.locator('.archive-author').all_text_contents()
    assert 'Аккаунт' not in page.locator('#content').inner_text()
    assert page.locator('textarea').count() == 0
    assert not any('Отправить' in text for text in page.locator('#content button').all_text_contents())
    assert_contrast(page)

    back = page.locator('.archive-back')
    icon_box = back.locator('.ui-icon').bounding_box()
    title_box = page.locator('#title').bounding_box()
    assert back.bounding_box()['height'] >= 44
    assert abs(icon_box['x'] - title_box['x']) <= 1.5, (icon_box, title_box)
    assert back.evaluate("element => getComputedStyle(element).paddingLeft") == '12px'
    assert back.evaluate("element => getComputedStyle(element).paddingRight") == '12px'
    list_width = page.locator('.archive-list').bounding_box()['width']
    bubble_width = page.locator('.archive-bubble').first.bounding_box()['width']
    assert bubble_width <= list_width * .87 + 1, (bubble_width, list_width)

    filters = page.locator('.archive-filters')
    assert filters.get_attribute('role') == 'group'
    assert filters.get_attribute('aria-label') == 'Фильтр архива'
    buttons = page.locator('.archive-filter')
    assert buttons.count() == 3
    assert all(buttons.nth(index).get_attribute('type') == 'button' for index in range(3))
    assert all(buttons.nth(index).get_attribute('aria-pressed') == 'true' for index in [0])

    page.get_by_role('button', name='Удалённые', exact=True).click()
    expect(page.locator('.archive-message')).to_have_count(1)
    expect(page.get_by_role('button', name='Удалённые', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert archive_requests(requests)[-1]['mode'] == ['deleted']
    page.get_by_role('button', name='Изменённые', exact=True).click()
    expect(page.locator('.archive-message')).to_have_count(1)
    assert archive_requests(requests)[-1]['mode'] == ['edited']
    page.get_by_role('button', name='Все', exact=True).click()
    expect(page.locator('.archive-message')).to_have_count(2)

    peer = page.locator('.archive-message.archive-peer')
    peer.locator('.archive-history summary').click()
    expect(peer.locator('.archive-version')).to_have_count(2)
    assert 'Синтетический пример 0' in peer.locator('.archive-version').all_text_contents()[1]
    assert any('/history' in url for url in requests)

    search = page.get_by_role('searchbox', name='Поиск в архиве')
    search.fill('Синтетический пример 0')
    expect(page.locator('.archive-message')).to_have_count(1)
    expect(page.locator('.archive-match-label')).to_contain_text('Совпадение в истории')
    expect(page.locator('.archive-match-text')).to_contain_text('Синтетический пример 0')
    expect(page.locator('.archive-body')).to_contain_text('Исправленный текст сообщения')
    search.fill('нет такого текста 12345')
    expect(page.locator('.archive-feedback')).to_contain_text('Совпадений нет')
    expect(page.locator('.archive-message')).to_have_count(0)
    search.fill('Своя переписка')
    expect(page.locator('.archive-message')).to_have_count(1)
    page.locator('.archive-search-clear').click()
    expect(page.locator('.archive-message')).to_have_count(2)

    page.locator('#page-actions').click()
    expect(page.get_by_role('button', name='Выгрузить JSONL · правки и удаления', exact=True)).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role('button', name='Выгрузить JSONL · правки и удаления', exact=True).click()
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / 'synthetic.jsonl'
        download.value.save_as(str(target))
        records = [json.loads(line) for line in target.read_text(encoding='utf-8').splitlines()]
    assert len(records) == 2, records
    assert all(row['account_id'] == 100 and row['chat_id'] == 1000 for row in records)

    page.get_by_role('button', name='К архиву', exact=True).click()
    page.wait_for_selector('.archive-chat-row')
    expect(page.locator('.archive-chat-row')).to_have_count(65)
    first = page.locator('.archive-chat-row').filter(
        has=page.locator('.chat-name', has_text=re.compile(r'^Синтетический чат 0$')))
    assert first.locator('.chat-value strong').inner_text() == '2'
    assert first.locator('.chat-value small').inner_text() == 'сообщения'
    assert '2 сообщения' in first.get_attribute('aria-label')
    assert 'событ' not in first.inner_text().lower()
    second = page.locator('.archive-chat-row').filter(
        has=page.locator('.chat-name', has_text=re.compile(r'^Синтетический чат 1$')))
    assert second.locator('.chat-value strong').inner_text() == '1'
    assert second.locator('.chat-value small').inner_text() == 'сообщение'
    assert 'Аккаунт 100' not in page.locator('#content').inner_text()

    before = first.bounding_box()
    page.mouse.move(before['x'] + before['width'] / 2, before['y'] + before['height'] / 2)
    page.mouse.down()
    page.wait_for_timeout(180)
    during = first.bounding_box()
    transform = first.evaluate("element => getComputedStyle(element).transform")
    page.mouse.move(2, 2)
    page.mouse.up()
    assert all(abs(before[key] - during[key]) < .5 for key in before), (before, during)
    assert transform in ('none', 'matrix(1, 0, 0, 1, 0, 0)'), transform

    context.close()
    assert not errors, errors


def check_light_geometry(browser, base):
    context, page, errors = open_page(browser, 'light', 320)
    page.goto(base + '/#archive/100/1000')
    expect(page.locator('.archive-message')).to_have_count(2)
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')

    boxes = [page.locator('.archive-filter').nth(index).bounding_box() for index in range(3)]
    assert max(box['y'] for box in boxes) - min(box['y'] for box in boxes) < 1
    assert boxes[0]['x'] < boxes[1]['x'] < boxes[2]['x']
    assert all(box['height'] >= 43 for box in boxes)
    assert all(page.locator('.archive-filter').nth(index).evaluate(
        'element => element.scrollWidth <= element.clientWidth + 1')
        for index in range(3))

    icon_box = page.locator('.archive-back .ui-icon').bounding_box()
    title_box = page.locator('#title').bounding_box()
    assert abs(icon_box['x'] - title_box['x']) <= 1.5, (icon_box, title_box)
    assert title_box['height'] <= 36, title_box
    assert_contrast(page)

    durations = page.locator('.archive-filter').first.evaluate(
        "element => getComputedStyle(element).transitionDuration")
    assert all(value.strip() == '0s' for value in durations.split(',')), durations

    page.get_by_role('button', name='К архиву', exact=True).click()
    page.wait_for_selector('.archive-chat-row')
    assert page.locator('.archive-chat-row').count() == 65
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
    context.close()
    assert not errors, errors


def check_edge_states(browser, base):
    context, page, errors = open_page(browser, 'dark', 390)
    held = []
    counts = {}

    def handler(route):
        query = parse_qs(urlsplit(route.request.url).query)
        name = query.get('q', [''])[0]
        if name == 'continuing-empty':
            counts[name] = counts.get(name, 0) + 1
            if counts[name] == 1:
                route.fulfill(json=response([], cursor='continue-1', has_more=True))
            else:
                route.fulfill(json=response([synthetic_item('CONTINUING OK', 9002)]))
        elif name == 'stale-one':
            held.append(route)
        elif name == 'stale-two':
            route.fulfill(json=response([synthetic_item('STALE TWO', 9003)]))
        elif name == 'unavailable':
            route.fulfill(json=response([
                synthetic_item(None, 9004, body_state='unreadable'),
                synthetic_item(None, 9005, body_state='not_saved'),
            ]))
        elif name == 'states':
            now = int(time.time())
            plain = synthetic_item('Обычное сообщение', 9010)
            edited = synthetic_item('Изменённое сообщение', 9011,
                                    state='edited', kind='edit')
            edited.update(edits=1, versions=1, last_event_at=now)
            deleted = synthetic_item('Удалённое сообщение', 9012,
                                     state='deleted', kind='delete')
            deleted.update(deleted_at=now, body_is_current=False)
            edited['sent_at']=edited['record']['sent_at']=now-100
            deleted['sent_at']=deleted['record']['sent_at']=now-10000
            route.fulfill(json=response([deleted, edited, plain]))
        elif name == 'rich':
            now = int(time.time())
            record = {
                'name': 'Собеседник', 'sender_id': 999, 'chat_id': 1000,
                'chat_name': 'Синтетический чат', 'sent_at': now,
                'type': 'photo', 'text': 'Жирный 😀 ссылка <img src=x onerror=window.archiveXss=1>',
                'entities': [
                    {'type': 'bold', 'offset': 0, 'length': 6},
                    {'type': 'custom_emoji', 'offset': 7, 'length': 2, 'custom_emoji_id': '111'},
                    {'type': 'text_link', 'offset': 10, 'length': 6,
                     'url': 'https://example.test/hello'},
                ],
                'details': 'Подпись к фото',
            }
            route.fulfill(json=response([synthetic_item(None, 9006, record=record)]))
        elif 'chat' not in query:
            counts['chats'] = counts.get('chats', 0) + 1
            if counts['chats'] == 1:
                route.fulfill(json=chat_response(
                    [synthetic_chat(1000, 'Первый чат', 3)],
                    cursor='chat-1', has_more=True))
            else:
                route.fulfill(json=chat_response(
                    [synthetic_chat(1001, 'Второй чат', 1)]))
        elif not name and query.get('cursor') == ['page-1']:
            route.fulfill(json=response([synthetic_item('Второе сообщение', 9008)]))
        else:
            route.fulfill(json=response(
                [synthetic_item('Обычное сообщение', 9001)],
                cursor='page-1', has_more=True))

    page.route('**/api/archive?*', handler)
    page.goto(base + '/#archive/100/1000')
    expect(page.locator('.archive-message')).to_contain_text('Обычное сообщение')
    expect(page.get_by_role('button', name='Показать ещё', exact=True)).to_be_visible()
    page.get_by_role('button', name='Показать ещё', exact=True).click()
    expect(page.locator('.archive-message')).to_have_count(2)
    expect(page.locator('.archive-message').filter(has_text='Второе сообщение')).to_have_count(1)

    search = page.get_by_role('searchbox', name='Поиск в архиве')
    search.fill('continuing-empty')
    expect(page.locator('#content')).to_contain_text('CONTINUING OK')
    expect(page.locator('.archive-feedback')).to_have_text('')
    assert counts.get('continuing-empty') == 2, counts

    search.fill('stale-one')
    page.wait_for_timeout(500)
    assert len(held) == 1, held
    search.fill('stale-two')
    expect(page.locator('#content')).to_contain_text('STALE TWO')
    held[0].fulfill(json=response([synthetic_item('STALE ONE', 9007)]))
    page.wait_for_timeout(400)
    expect(page.locator('#content')).not_to_contain_text('STALE ONE')
    expect(page.locator('#content')).to_contain_text('STALE TWO')

    search.fill('unavailable')
    expect(page.locator('.archive-unavailable')).to_have_count(2)
    unavailable = page.locator('.archive-unavailable').all_text_contents()
    assert 'Не удалось прочитать сохранённый текст.' in unavailable
    assert 'Текст не сохранился.' in unavailable

    search.fill('rich')
    expect(page.locator('.archive-body strong')).to_have_text('Жирный')
    expect(page.locator('.archive-body a')).to_have_attribute('href', 'https://example.test/hello')
    expect(page.locator('tg-emoji[emoji-id="111"]')).to_have_count(1)
    expect(page.locator('.archive-attachment')).to_have_text('Фото')
    expect(page.locator('.archive-detail')).to_have_text('Подпись к фото')
    assert page.evaluate('window.archiveXss') is None
    assert '<img src=x onerror=window.archiveXss=1>' in page.locator('.archive-body').inner_text()

    search.fill('states')
    expect(page.locator('.archive-message')).to_have_count(3)
    expect(page.locator('.archive-label-edited')).to_contain_text('Изменено')
    expect(page.locator('.archive-label-deleted')).to_contain_text('Удалено')
    assert page.get_by_text('Обычное сообщение', exact=True).count() == 1
    assert page.get_by_text('Изменённое сообщение', exact=True).count() == 1
    assert page.get_by_text('Удалённое сообщение', exact=True).count() == 1
    ordered=page.locator('.archive-message .archive-text').all_text_contents()
    assert ordered==['Обычное сообщение','Изменённое сообщение','Удалённое сообщение'],ordered

    page.goto(base + '/#archive')
    page.wait_for_selector('.archive-chat-row')
    expect(page.locator('.archive-chat-row')).to_have_count(1)
    first_chat = page.locator('.archive-chat-row').first
    assert first_chat.locator('.chat-value strong').inner_text() == '3'
    assert first_chat.locator('.chat-value small').inner_text() == 'сообщения'
    page.get_by_role('button', name='Показать ещё', exact=True).click()
    expect(page.locator('.archive-chat-row')).to_have_count(2)
    expect(page.locator('.archive-chat-row').last).to_contain_text('Второй чат')

    context.close()
    assert not errors, errors


def main():
    launch = {'headless': True}
    if Path(CHROME).exists():
        launch['executable_path'] = CHROME
    with fixture() as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(**launch)
        try:
            check_real_feed(browser, base)
            print('logical feed, controls, history, search, export, chat counts, hold geometry passed')
            check_light_geometry(browser, base)
            print('320px light geometry, filter row, optical back padding, contrast, reduced motion passed')
            check_edge_states(browser, base)
            print('empty continuation, stale response, unavailable bodies, rich text/media passed')
        finally:
            browser.close()
    print('Archive polish: synthetic-only checks passed')


if __name__ == '__main__':
    main()
