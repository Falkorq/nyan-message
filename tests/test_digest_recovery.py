import ast,json,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from telebot.asyncio_helper import ApiTelegramException
from notification_digest import deliver_digest,restore_digest
from notification_storm import flush_due
from notification_actions import first_delete,media_caption
from release_support import Harness


class DigestRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)

    async def test_legacy_digest_row_restores_full_original_rows_in_fifo(self):
        # Digests are no longer created.  This covers a row left in the outbox
        # by an older build: it must still degrade to safe individual rows.
        h=self.h;now=int(time.time());body='very private original body '*150
        items=[]
        for i in range(6):
            items.append(h.cipher.protect_payload(dict(event='delete',account_id=100,deleted_at=now,
                old=dict(type='text',text=body+str(i),chat_id=200))))
        payload=dict(items[0],digest=items,digest_started=now)
        h.db.execute('INSERT INTO outbox(recipient_id,data,created_at) VALUES(1,?,?)',
                     (json.dumps(payload,ensure_ascii=False),now));h.db.commit()
        row=h.db.execute('SELECT * FROM outbox').fetchone()
        h.bot.send_message.side_effect=ApiTelegramException('sendMessage',None,dict(error_code=400,description='parse error'))
        source=ast.parse(Path('app.py').read_text(encoding='utf-8'))
        function=next(n for n in source.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='send_notification')
        h.ctx.update(send_rich_text=AsyncMock(),send_media=AsyncMock(),describe=lambda r:r['text'])
        exec(compile(ast.Module(body=[function],type_ignores=[]),'actual-notification','exec'),h.ctx)
        await h.ctx['deliver_row'](row)
        rows=h.db.execute('SELECT * FROM outbox ORDER BY id').fetchall()
        self.assertEqual(len(rows),6);self.assertTrue(all(not r['failed'] for r in rows))
        self.assertNotIn(body,'\n'.join(h.db.iterdump()))
        self.assertTrue(all('digest' not in json.loads(r['data']) for r in rows))
        h.bot.send_message.side_effect=None
        for restored in rows:await h.ctx['deliver_row'](restored)
        self.assertEqual(h.ctx['send_rich_text'].await_count,6)
        self.assertTrue(all(call.args[5].startswith(body) for call in h.ctx['send_rich_text'].await_args_list))
        self.assertEqual(h.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],0)

    async def test_encrypted_plan_keeps_part_positions_after_media_retry(self):
        h=self.h;now=int(time.time());items=[]
        for i in range(15):
            record=dict(type='photo' if i<2 else 'text',chat_id=200,name='😀'*60,text='😀'*150,caption='x'*500)
            if i<2:record.update(file_id=f'file{i}',file_unique_id=f'unique{i}')
            items.append(h.cipher.protect_payload(dict(event='delete',account_id=100,deleted_at=now,old=record)))
        payload=dict(items[0],digest=items,digest_started=now)
        bot=SimpleNamespace(send_message=AsyncMock());marks=[];sealed=[]
        files=AsyncMock(side_effect=[None,TimeoutError('network')])
        with self.assertRaises(TimeoutError):
            await deliver_digest(1,payload,h.cipher,bot,lambda f,*a,**k:f(*a,**k),0,marks.append,files,h.db,persist_plan=sealed.append)
        self.assertEqual(len(sealed),1);self.assertNotIn('"file0"',json.dumps(sealed))
        plan=json.loads(h.cipher.open(sealed[0],'notification-digest-plan'))
        self.assertGreater(len(plan['parts']),1);self.assertFalse(first_delete(h.db,1))
        bot.send_message.reset_mock();files.reset_mock();files.side_effect=None
        # Reopen the JSON payload as a restarted outbox worker would do.
        reopened=json.loads(json.dumps(payload))
        await deliver_digest(1,reopened,h.cipher,bot,lambda f,*a,**k:f(*a,**k),marks[-1],marks.append,files,h.db)
        bot.send_message.assert_not_awaited();files.assert_awaited_once()
        self.assertEqual(files.await_args.args[1]['file_id'],'file1')
        self.assertIn('2/2',media_caption(files.await_args.args[1]))

    def test_restore_marks_only_previously_sent_files(self):
        h=self.h;now=int(time.time());items=[]
        for i in range(2):items.append(h.cipher.protect_payload(dict(event='delete',account_id=100,old=dict(type='photo',file_id=str(i)))))
        payload=dict(items[0],digest=items,digest_started=now,digest_rows=[dict(id=10,created_at=now),dict(id=11,created_at=now)])
        h.db.execute('INSERT INTO outbox(id,recipient_id,data,created_at,text_parts_sent) VALUES(10,1,?,?,2)',(json.dumps(payload),now))
        plan=dict(parts=['summary'],records=[dict(_event='delete',_source_index=i,file_id=str(i)) for i in range(2)])
        restore_digest(h.db,10,payload,plan,completed=2)
        rows=h.db.execute('SELECT id,media_sent,text_parts_sent FROM outbox ORDER BY id').fetchall()
        self.assertEqual([tuple(r) for r in rows],[(10,1,0),(11,0,0)])
