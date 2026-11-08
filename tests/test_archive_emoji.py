import gzip
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from aiohttp.test_utils import TestClient,TestServer
from business_tools.emoji_media import decode_emoji,MAX_EMOJI_BYTES
from business_tools.webapp import create_app
from business_tools.service import BusinessToolsService
from memberships import Memberships
from release_support import Harness
from test_webapp import signed,TOKEN
from emoji_fixture import animation


class EmojiDecodeTests(unittest.TestCase):
    def test_tgs_preserves_vector_animation_and_rejects_external_files(self):
        model=animation();data=gzip.compress(json.dumps(model).encode())
        decoded,mime=decode_emoji(data,animated=True)
        self.assertEqual(json.loads(decoded),model);self.assertEqual(mime,'application/json')
        model['assets']=[dict(id='image',p='https://outside.example/image.png')]
        with self.assertRaises(ValueError):decode_emoji(gzip.compress(json.dumps(model).encode()),animated=True)

    def test_decompression_is_bounded_and_invalid_video_is_rejected(self):
        with self.assertRaises(ValueError):decode_emoji(gzip.compress(b'x'*(MAX_EMOJI_BYTES+1)),animated=True)
        with self.assertRaises(ValueError):decode_emoji(b'not video',video=True)


class ArchiveEmojiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.h.bot.get_custom_emoji_stickers=AsyncMock(return_value=[SimpleNamespace(file_id='original',is_animated=True,
            is_video=False,needs_repainting=True,thumbnail=SimpleNamespace(file_id='thumbnail'))])
        self.data=gzip.compress(json.dumps(animation()).encode())
        self.h.bot.get_file=AsyncMock(return_value=SimpleNamespace(file_path='original.tgs',file_size=len(self.data)))
        self.h.bot.download_file=AsyncMock(return_value=self.data)
        self.members=Memberships(self.h.db);self.members.complimentary(1,True)
        self.client=TestClient(TestServer(create_app(TOKEN,self.h.repo,BusinessToolsService(self.h.bot,self.h.repo,None,{}),
            self.h.routes,product=self.h.product,memberships=self.members)))
        await self.client.start_server();self.addAsyncCleanup(self.client.close)
        self.headers={'Authorization':'tma '+signed(100)}

    async def test_original_animation_is_authenticated_and_cached_without_token_urls(self):
        response=await self.client.get('/api/archive/emoji/123',headers=self.headers)
        self.assertEqual(response.status,200);self.assertEqual(await response.json(),animation())
        self.assertEqual(response.headers['X-Emoji-Repaint'],'1');self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.h.bot.get_file.assert_awaited_once_with('original')
        await self.client.get('/api/archive/emoji/123',headers=self.headers)
        self.h.bot.download_file.assert_awaited_once()
        response=await self.client.get('/api/archive/emoji/123')
        self.assertEqual(response.status,401)
        response=await self.client.get('/api/archive/emoji/123',headers={'Authorization':'tma '+signed(300)})
        self.assertEqual(response.status,403)

    async def test_video_uses_original_and_can_fall_back_to_thumbnail(self):
        sticker=self.h.bot.get_custom_emoji_stickers.return_value[0];sticker.is_animated=False;sticker.is_video=True
        self.h.bot.download_file.return_value=b'\x1aE\xdf\xa3synthetic'
        response=await self.client.get('/api/archive/emoji/456',headers=self.headers)
        self.assertEqual(response.content_type,'video/webm');self.h.bot.get_file.assert_awaited_with('original')
        self.h.bot.download_file.return_value=b'RIFFxxxxWEBPsynthetic'
        response=await self.client.get('/api/archive/emoji/456?poster=1',headers=self.headers)
        self.assertEqual(response.content_type,'image/webp');self.h.bot.get_file.assert_awaited_with('thumbnail')

    async def test_unavailable_file_uses_negative_cache_and_player_is_local(self):
        self.h.bot.download_file.side_effect=RuntimeError('unavailable')
        for _ in range(2):
            response=await self.client.get('/api/archive/emoji/789',headers=self.headers)
            self.assertEqual(response.status,404)
        self.h.bot.download_file.assert_awaited_once()
        response=await self.client.get('/lottie_light.min.js?v=test')
        self.assertEqual(response.status,200);self.assertIn('media-src',response.headers['Content-Security-Policy'])
