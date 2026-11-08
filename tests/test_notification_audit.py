import ast,asyncio,json,time,unittest
from html import escape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from telebot.asyncio_helper import ApiTelegramException
from notification_content import visible_length
from ui_text import telegram_length
from release_support import Harness


def compile_functions(context,names):
    tree=ast.parse(Path('app.py').read_text(encoding='utf-8'))
    nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'actual-app','exec'),context)


class NotificationAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.ctx=dict(self.h.ctx,escape=escape,saved_emoji=lambda *a:None,account_labels={100:'Личный'},
            emoji_html=lambda id,alt:f'<tg-emoji emoji-id="{id}">{escape(alt)}</tg-emoji>')
        compile_functions(self.ctx,{'send_rich_text'})

    async def render(self,record=None,body='Text'):
        await self.ctx['send_rich_text'](1,'delete','Удалено сообщение',100,record or dict(type='text'),body)

    async def test_account_is_never_shown_in_the_footer(self):
        h=self.h
        h.db.execute("INSERT INTO connections VALUES('second',101,1,0)")
        await self.render();self.assertNotIn('🔑',h.bot.send_message.await_args.args[1])
        h.db.execute("UPDATE connections SET enabled=1 WHERE connection_id='second'")
        await self.render()
        text=h.bot.send_message.await_args.args[1]
        self.assertNotIn('🔑',text);self.assertNotIn('Аккаунт',text);self.assertNotIn('Личный',text)

    async def test_hidden_legacy_custom_emoji_preference_still_works(self):
        self.ctx['saved_emoji']=lambda *a:dict(emoji_id='123',alt='💜')
        await self.render()
        self.assertIn('<tg-emoji emoji-id="123">💜</tg-emoji>',self.h.bot.send_message.await_args.args[1])

    async def test_worst_case_utf16_content_fits_and_tails_are_not_lost(self):
        body='😀'*5000
        record=dict(type='text',text=body,name='😀'*100,chat_name='😀'*160,reply='😀'*180,_first_delete=True)
        self.h.db.execute("INSERT INTO connections VALUES('second',101,1,1)")
        self.ctx['account_labels'][100]='😀'*1000
        await self.render(record,body)
        calls=self.h.bot.send_message.await_args_list
        self.assertGreater(len(calls),1)
        self.assertTrue(all(telegram_length(c.args[1],c.kwargs.get('parse_mode'))<=4096 for c in calls))
        self.assertEqual(sum(c.args[1].count('😀') for c in calls[1:]),3500)
        self.assertEqual(visible_length('<b>&amp;</b><tg-emoji emoji-id="1">😀</tg-emoji>'),2)

    async def test_formatter_exception_delivers_independent_escaped_fallback(self):
        with patch('notification_content.render_notification',side_effect=RuntimeError('formatter')):
            await self.render(body='<unsafe> & original')
        text=self.h.bot.send_message.await_args.args[1]
        self.assertIn('&lt;unsafe&gt; &amp; original',text)


class UnknownAndSchedulingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        compile_functions(self.h.ctx,{'send_notification'})

    async def test_unknown_deletions_are_counted_silently_without_any_push(self):
        h=self.h;raw=h.delete(1);raw['deleted_business_messages']['message_ids']=[1,2]
        await h.feed(raw)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],0)
        self.assertEqual(h.db.execute('SELECT count FROM notification_unseen_stats WHERE owner_id=1').fetchone()[0],2)
        await h.feed(h.delete(2,mid=3));await h.feed(h.delete(3,mid=4))
        # Subsequent unknown deletions add to the passive counter, not to a queue.
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],0)
        self.assertEqual(h.db.execute('SELECT count FROM notification_unseen_stats WHERE owner_id=1').fetchone()[0],4)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],0)

    async def test_unknown_deletions_after_erase_do_not_revive_undated_subjects(self):
        h=self.h;h.product.erase(1,h.inbox);h.product.collection(1,True)
        await h.feed(h.delete(1))
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],0)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM archive_versions').fetchone()[0],0)

    async def test_duplicate_of_known_deletion_does_not_become_unknown(self):
        h=self.h;await h.feed(h.message());await h.feed(h.delete(2));await h.feed(h.delete(3))
        rows=h.db.execute('SELECT data FROM outbox').fetchall()
        self.assertEqual(len(rows),1);self.assertNotIn('unseen_count',json.loads(rows[0][0]))

    async def test_no_burst_in_one_chat_delays_another_chat(self):
        h=self.h
        for i in range(6):h.ctx['enqueue'](1,dict(event='delete',account_id=100,old=dict(type='text',chat_id=200,text='body')))
        h.ctx['enqueue'](1,dict(event='delete',account_id=100,old=dict(type='text',chat_id=300,text='single')))
        h.db.commit()
        rows=h.db.execute('SELECT retry_at,deferred FROM outbox').fetchall()
        self.assertEqual(len(rows),7)
        self.assertTrue(all(r['retry_at']==0 and r['deferred']==0 for r in rows))
        sent=[]
        async def deliver(owner,payload,**kw):sent.append(payload['old']['chat_id'])
        h.ctx['send_notification']=deliver
        worker=asyncio.create_task(h.ctx['outbox_worker']())
        try:
            async with asyncio.timeout(1):
                while len(sent)<7:await asyncio.sleep(.02)
        finally:worker.cancel();await asyncio.gather(worker,return_exceptions=True)
        self.assertEqual(sent.count(200),6);self.assertEqual(sent.count(300),1)
