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

    async def test_edit_link_and_plain_fallback_disable_previews(self):
        body = 'Чек'
        url = 'https://t.me/example/123'
        record = dict(type='text', text=body,
                      entities=[dict(type='text_link', offset=0, length=3, url=url)])
        error = ApiTelegramException('sendMessage', None, {'error_code':400, 'description':'Bad Request'})
        self.h.bot.send_message.side_effect = [error, None, None]
        await self.ctx['send_rich_text'](1, 'edit', '', 100, record, body, 'новый' * 150)
        calls = self.h.bot.send_message.await_args_list
        self.assertEqual(len(calls), 3)
        self.assertIn(f'<a href="{url}">Чек</a>', calls[0].args[1])
        self.assertTrue(all(call.kwargs['link_preview_options'].is_disabled for call in calls))

    async def test_rich_edit_preserves_full_text_and_all_progress(self):
        self.h.bot.send_rich_message = AsyncMock()
        self.h.bot.token = 'test-token'
        marks = []
        before = '😀\n' + '<before>' * 600
        after = '😀' + '&after' * 800
        url = 'https://t.me/example/123'
        record = dict(type='text', text=before, entities=[dict(type='text_link', offset=0, length=2, url=url)])
        with patch('telebot.asyncio_helper.send_rich_message', new_callable=AsyncMock) as send:
            await self.ctx['send_rich_text'](1, 'edit', '', 100, record, before, after, mark_part=marks.append)
            self.assertEqual(marks, [7])
            html = send.await_args.args[2].to_dict()['html']
            self.assertIn('<details><summary>Было</summary>', html)
            self.assertIn(f'<a href="{url}">😀</a><br>', html)
            self.assertEqual(html.count('&lt;before&gt;'), 600)
            self.assertEqual(html.count('&amp;after'), 800)
            self.assertNotIn('<before>', html)
            self.assertNotIn('<img', html)
            await self.ctx['send_rich_text'](1, 'edit', '', 100, record, before, after, start_part=marks[0])
            send.assert_awaited_once()
        self.h.bot.send_message.assert_not_awaited()

    async def test_rich_rejection_falls_back_but_uncertain_delivery_does_not(self):
        self.h.bot.send_rich_message = AsyncMock()
        self.h.bot.token = 'test-token'
        body = 'https://example.test/ ' + 'x'*1550
        for error in (
            ApiTelegramException('sendRichMessage', None, {'error_code':429, 'description':'Too Many Requests'}),
            TimeoutError(),
        ):
            with patch('telebot.asyncio_helper.send_rich_message', side_effect=error):
                with self.assertRaises(type(error)):
                    await self.render(body=body)
            self.h.bot.send_message.assert_not_awaited()
        for code in (400, 404):
            with patch('telebot.asyncio_helper.send_rich_message',
                       side_effect=ApiTelegramException('sendRichMessage', None,
                            {'error_code':code, 'description':'Not Found' if code == 404 else 'Bad Request'})):
                await self.render(body=body)
        calls = self.h.bot.send_message.await_args_list
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(call.kwargs['link_preview_options'].is_disabled for call in calls))

    async def test_same_text_edit_compares_keyboard_and_link_through_outbox(self):
        body = 'Чек на 3.45 USDT'
        h = self.h
        compile_functions(self.ctx, {'send_notification', 'describe', 'deliver_row'})
        stamp = int(time.time())
        self.ctx['delivery_budget'].take = AsyncMock()

        def update(uid, label, button_url, text_url, edit=True):
            raw = h.message(uid, body, stamp if edit else None, date=stamp)
            msg = raw['edited_business_message' if edit else 'business_message']
            msg['reply_markup'] = {'inline_keyboard': [[{'text': label, 'url': button_url}]]}
            msg['entities'] = [{'type': 'text_link', 'offset': 0, 'length': 3, 'url': text_url}]
            return raw

        button_a = 'https://t.me/ExampleBot?start=private-button-A'
        button_b = 'https://t.me/ExampleBot?start=private-button-B'
        link_a = 'https://example.test/one'
        link_b = 'https://example.test/two'
        await h.feed(update(1, 'Получить', button_a, link_a, edit=False))
        await h.feed(update(2, '✅ Получено', button_a, link_a))
        await h.feed(update(3, '✅ Получено', button_b, link_a))
        await h.feed(update(4, '✅ Получено', button_b, link_b))
        await h.feed(update(5, '✅ Получено', button_b, link_b))

        rows = list(h.db.execute('SELECT * FROM outbox ORDER BY id'))
        self.assertEqual(len(rows), 3)
        self.assertNotIn('private-button-', '\n'.join(h.db.iterdump()))
        for row in rows:
            await self.ctx['deliver_row'](row)
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 0)
        sends = self.h.bot.send_message.await_args_list
        self.assertEqual(len(sends), 3)
        for send, expected in zip(sends, ('«Получить» → «✅ Получено»',
                                          'Изменилась ссылка в кнопке.',
                                          'Изменилась ссылка в тексте сообщения.')):
            text = send.args[1]
            self.assertIn(expected, text)
            self.assertNotIn('Было:', text)
            self.assertEqual(text.count('на 3.45 USDT'), 1)
            self.assertNotIn('private-button-', text)
            self.assertTrue(send.kwargs['link_preview_options'].is_disabled)
        self.assertIn(f'href="{link_b}"', sends[-1].args[1])

    async def test_legacy_snapshot_without_keyboard_is_not_called_an_addition(self):
        from notification_content import capture_inline_keyboard, open_metadata, render_notification
        keyboard_id, snapshot = capture_inline_keyboard(
            {'inline_keyboard': [[{'text': 'Получено', 'callback_data': 'private-action'}]]}, self.h.cipher)
        new = {'type': 'text', '_inline_keyboard_fingerprint': keyboard_id, '_inline_keyboard': snapshot}
        rich, plain = render_notification('edit', {'type': 'text'}, 'Чек', 'Чек', new)
        self.assertIn('Детали правки недоступны', plain)
        self.assertNotIn('появились кнопки', rich)
        self.assertNotIn('private-action', repr(snapshot))
        self.assertEqual(open_metadata(new, self.h.cipher), {'type': 'text'})

    def test_long_unchanged_rich_text_is_shown_once(self):
        from notification_content import capture_inline_keyboard, render_rich_notification

        def record(label):
            fingerprint, snapshot = capture_inline_keyboard(
                {'inline_keyboard': [[{'text': label, 'callback_data': 'private-action'}]]}, self.h.cipher)
            return {'type': 'text', '_inline_keyboard_fingerprint': fingerprint, '_inline_keyboard': snapshot}

        body = 'Чек ' + 'x'*900
        old = dict(record('<Получить>'), _new_record=record('✅ Получено'))
        html = render_rich_notification('edit', old, body, body)
        self.assertIn('«&lt;Получить&gt;» → «✅ Получено»', html)
        self.assertEqual(html.count(body), 1)
        self.assertNotIn('private-action', html)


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
