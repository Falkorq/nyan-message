import hashlib
import hmac
import json
import sqlite3
import time
import unittest
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer
from business_tools.repository import BusinessToolsRepository
from business_tools.service import BusinessToolsService
from business_tools.webapp import create_app

TOKEN = 'test-token'
JPEG = b'\xff\xd8\xff\xe0avatar-bytes'


def signed(actor=100, stamp=None):
    fields = {'auth_date': str(int(time.time()) if stamp is None else stamp),
              'user': json.dumps({'id': actor}), 'query_id': 'test'}
    secret = hmac.new(b'WebAppData', TOKEN.encode(), hashlib.sha256).digest()
    fields['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k, v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class StubAvatars:
    def __init__(self):
        self.states = {}
        self.calls = []

    async def start(self):
        pass

    async def close(self):
        pass

    def state(self, account, chat):
        return self.states.get(chat, 'none')

    def request_any(self, owner, account, chat, username, alternates=()):
        self.calls.append((owner, account, chat, username, tuple(alternates)))
        state = self.states.get(chat, 'none')
        if state == 'ready':
            return 'ready', JPEG, 'image/jpeg', 'ready'
        return state, None, None, state


class AvatarStatusTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.routes = {100: 1, 300: 3}
        self.repo = BusinessToolsRepository(self.db, self.routes)
        self.repo.migrate()
        now = int(time.time())
        for chat in (200, 201, 202, 203, 204):
            self.repo.record_message('100', 100, 1, 1,
                dict(chat_id=chat, chat_name=f'Chat {chat}', chat_username='', sender_id=chat,
                     type='text', text='hello', sent_at=now, metadata={}))
        self.repo.record_message('300', 300, 3, 1,
            dict(chat_id=400, chat_name='Other', chat_username='', sender_id=400,
                 type='text', text='hello', sent_at=now, metadata={}))
        self.avatars = StubAvatars()
        self.avatars.states = {200: 'ready', 201: 'pending', 202: 'none', 203: 'forbidden', 204: 'busy'}
        service = BusinessToolsService(None, self.repo, None, {100: 'Home', 300: 'Other'})
        self.client = TestClient(TestServer(create_app(TOKEN, self.repo, service, self.routes, avatars=self.avatars)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.db.close()

    async def get(self, path, **kwargs):
        headers = dict(kwargs.pop('headers', {}))
        headers.setdefault('Authorization', 'tma ' + signed(100))
        return await self.client.get(path, headers=headers, **kwargs)

    async def test_status_batch_maps_states(self):
        response = await self.get('/api/avatars/status?account=100&chats=200,201,202,203,204,9999,400')
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        data = await response.json()
        items = data['items']
        etag = '"' + hashlib.sha256(JPEG).hexdigest() + '"'
        self.assertEqual(items['200'], {'state': 'ready', 'etag': etag})
        self.assertEqual(items['201'], {'state': 'pending', 'etag': None})
        self.assertEqual(items['202'], {'state': 'none', 'etag': None})
        self.assertEqual(items['203'], {'state': 'forbidden', 'etag': None})
        self.assertEqual(items['204'], {'state': 'retry', 'etag': None})
        self.assertNotIn('9999', items)
        self.assertNotIn('400', items)

    async def test_status_rejects_bad_requests(self):
        too_many = ','.join(str(10000 + i) for i in range(101))
        self.assertEqual((await self.get('/api/avatars/status?account=100&chats=' + too_many)).status, 400)
        self.assertEqual((await self.get('/api/avatars/status?account=100&chats=abc')).status, 400)
        forbidden = await self.get('/api/avatars/status?account=100&chats=200&accounts=300')
        self.assertIn(forbidden.status, (400, 403))

    async def test_status_rate_limit_group(self):
        # Leave room for the two earlier status calls in this test process by starting a fresh app owner bucket.
        for _ in range(120):
            response = await self.get('/api/avatars/status?account=100&chats=200')
            self.assertEqual(response.status, 200)
        limited = await self.get('/api/avatars/status?account=100&chats=200')
        self.assertEqual(limited.status, 429)
        self.assertEqual((await limited.json())['code'], 'rate_limit')

    async def test_image_versioned_cache(self):
        etag = '"' + hashlib.sha256(JPEG).hexdigest() + '"'
        plain = await self.get('/api/avatars/200?account=100')
        self.assertEqual(plain.status, 200)
        self.assertEqual(plain.headers.get('ETag'), etag)
        self.assertEqual(plain.headers.get('Cache-Control'), 'private, no-cache')
        versioned = await self.get('/api/avatars/200?account=100&v=' + etag.replace('"', '%22'))
        self.assertEqual(versioned.status, 200)
        self.assertEqual(versioned.headers.get('Cache-Control'), 'private, max-age=86400, immutable')
        wrong = await self.get('/api/avatars/200?account=100&v=wrong')
        self.assertEqual(wrong.headers.get('Cache-Control'), 'private, no-cache')
        cached = await self.get('/api/avatars/200?account=100&v=' + etag.replace('"', '%22'), headers={'If-None-Match': etag})
        self.assertEqual(cached.status, 304)
        self.assertEqual(cached.headers.get('Cache-Control'), 'private, max-age=86400, immutable')
        cached_plain = await self.get('/api/avatars/200?account=100', headers={'If-None-Match': etag})
        self.assertEqual(cached_plain.status, 304)
        self.assertEqual(cached_plain.headers.get('Cache-Control'), 'private, no-cache')

    async def test_status_route_not_shadowed(self):
        response = await self.get('/api/avatars/status?account=100&chats=200')
        self.assertEqual(response.status, 200)
        self.assertIn('200', (await response.json())['items'])


if __name__ == '__main__':
    unittest.main()
