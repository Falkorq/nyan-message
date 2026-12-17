import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from telebot import types
from release_support import Harness
from notification_content import entity_html, word_diff, capture_metadata, open_metadata, render_notification
from notification_digest import deliver_digest


class NotificationContentTests(unittest.TestCase):
    def test_utf16_nested_entities_and_clipping(self):
        text='😀 кот & друг'
        entities=[dict(type='bold',offset=3,length=10),dict(type='text_link',offset=9,length=4,url='https://example.test/?a=1&b=2'),dict(type='custom_emoji',offset=0,length=2,custom_emoji_id='123')]
        result=entity_html(text,entities)
        self.assertIn('<tg-emoji emoji-id="123">😀</tg-emoji>',result)
        self.assertIn('<b>кот &amp; <a href=',result)
        self.assertTrue(result.endswith('</a></b>'))
        self.assertEqual(entity_html(text,entities,start=2,end=5),'<b>кот</b>')
        self.assertEqual(entity_html('abc',[dict(type='bold',offset=0,length=2),dict(type='italic',offset=1,length=2)]),'abc')

    def test_untrusted_links_and_html_are_plain_text(self):
        value='<script>alert(1)</script>'
        result=entity_html(value,[dict(type='text_link',offset=0,length=len(value),url='javascript:alert(1)')])
        self.assertNotIn('<script>',result);self.assertNotIn('<a ',result)

    def test_diff_highlights_only_changes_and_rejects_unreadable(self):
        result=word_diff('Привет мой друг','Привет лучший друг')
        self.assertIn('Изменено 1 слово',result);self.assertIn('<b>лучший ',result);self.assertIn('<code>мой ',result)
        self.assertIsNone(word_diff('a'*701,'b'));self.assertIsNone(word_diff('кот','самолёт'))

    def test_layout_single_account_and_private_chat(self):
        rich,plain=render_notification('delete',dict(name='Аня',chat_name='Аня',chat_id=1,sender_id=1,sent_at=int(time.time()),deleted_at=int(time.time()),reply='контекст <&>'),'Текст')
        self.assertEqual(plain.count('Аня'),1);self.assertNotIn('Аккаунт:',plain)
        self.assertIn('В ответ на: контекст &lt;&amp;&gt;',rich)
        self.assertIn('сегодня в',plain);self.assertIn('сообщение от',plain)

    def test_before_after_decorations_in_diff_full_and_plain_variants(self):
        before='Привет мой друг';after='Привет лучший друг'
        diff=word_diff(before,after)
        self.assertIn('<tg-emoji emoji-id="5854776233950188167">🏷</tg-emoji> <b>Было:</b>',diff)
        self.assertIn('<tg-emoji emoji-id="5886763041541853781">🏷</tg-emoji> <b>Стало:</b>',diff)
        record=dict(name='Аня',chat_name='Чат',chat_id=2,sender_id=2,sent_at=int(time.time()),type='text')
        new=dict(type='text',text=after,sent_at=int(time.time()),edit_at=int(time.time()))
        rich,plain=render_notification('edit',record,before,after,new)
        self.assertIn('5854776233950188167',rich);self.assertIn('5886763041541853781',rich)
        self.assertIn('Было:',plain);self.assertNotIn('🏷',plain);self.assertIn('Стало:',plain)
        # Long/media edits bypass the diff but keep the same decorations.
        rich2,plain2=render_notification('edit',dict(record,text='x'*701),'x'*701,'y'*701,dict(new,text='y'*701))
        self.assertIn('5854776233950188167',rich2);self.assertIn('Было:',plain2);self.assertNotIn('🏷',plain2)


class NotificationPipelineUXTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)

    async def test_metadata_encrypted_and_archive_returns_original_entities(self):
        raw=self.h.message();raw['business_message']['entities']=[dict(type='text_link',offset=0,length=8,url='https://private.example/secret')]
        raw['business_message']['reply_to_message']=dict(message_id=99,date=int(time.time()),chat=raw['business_message']['chat'],text='private reply text')
        await self.h.feed(raw)
        await self.h.feed(self.h.delete(2))
        dump='\n'.join(self.h.db.iterdump())
        self.assertNotIn('https://private.example/secret',dump);self.assertNotIn('private reply text',dump)
        record=self.h.repo.archive.query(1)['items'][0]['record']
        self.assertEqual(record['entities'][0]['url'],'https://private.example/secret');self.assertEqual(record['reply'],'private reply text')

    async def test_formatting_only_edit_is_delivered_but_identical_edit_is_not(self):
        h=self.h;raw=h.message();await h.feed(raw)
        changed=h.message(2,raw['business_message']['text'],int(time.time()))
        changed['edited_business_message']['entities']=[dict(type='bold',offset=0,length=8)]
        await h.feed(changed)
        duplicate=h.message(3,raw['business_message']['text'],int(time.time()))
        duplicate['edited_business_message']['entities']=changed['edited_business_message']['entities']
        await h.feed(duplicate)
        self.assertEqual(h.db.execute("SELECT COUNT(*) FROM outbox WHERE data LIKE '%edit%'").fetchone()[0],1)

    async def test_every_event_is_enqueued_immediately(self):
        h=self.h;now=int(time.time())
        for i in range(1,7):
            h.ctx['enqueue'](1,dict(event='delete',account_id=100,deleted_at=now,old=dict(type='text',text=str(i),chat_id=200,chat_name='Чат')))
        rows=h.db.execute('SELECT * FROM outbox ORDER BY id').fetchall()
        self.assertEqual(len(rows),6)
        self.assertTrue(all(r['retry_at']==0 and r['deferred']==0 for r in rows))
        self.assertTrue(all('digest' not in json.loads(r['data']) for r in rows))

    async def test_unseen_deletions_are_silent_and_counted_without_inventing_statistics(self):
        await self.h.feed(self.h.delete(1));await self.h.feed(self.h.delete(2,mid=2))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],0)
        self.assertEqual(self.h.db.execute('SELECT count FROM notification_unseen_stats').fetchone()[0],2)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],0)

    async def test_many_events_are_not_collapsed_into_a_digest(self):
        h=self.h;payload=dict(event='delete',account_id=100,old=dict(type='text',text='sample',chat_id=200))
        for i in range(19):h.ctx['enqueue'](1,payload)
        rows=h.db.execute('SELECT * FROM outbox ORDER BY id').fetchall()
        self.assertEqual(len(rows),19)
        self.assertTrue(all(r['retry_at']==0 and r['deferred']==0 for r in rows))
        self.assertTrue(all('digest' not in json.loads(r['data']) for r in rows))

    async def test_legacy_digest_format_error_falls_back_to_original_encrypted_items(self):
        from unittest.mock import patch
        payload=dict(event='delete',account_id=100,old=dict(type='text',text='sample',chat_id=200))
        item=self.h.cipher.protect_payload(payload);sender=AsyncMock();single=AsyncMock();marks=[]
        with patch('notification_digest.prepare_digest',side_effect=RuntimeError('format failure')):
            await deliver_digest(1,dict(payload,digest=[item,item]),self.h.cipher,SimpleNamespace(send_message=sender),None,0,marks.append,None,self.h.db,send_one=single)
        self.assertEqual(single.await_count,2);self.assertEqual(marks,[1,2]);sender.assert_not_awaited()
