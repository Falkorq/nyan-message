"""Legacy digest delivery for rows queued by older builds.

New events are delivered immediately and individually; this module is retained
so an existing encrypted digest row can still be restored safely on upgrade.
"""
import json
import math
from html import escape
from notification_content import open_metadata, entity_html, visible_length
from notification_actions import first_delete, record_delete_delivery, record_delivery
from product_copy import counted,FIRST_DELETE_NOTE


class DigestRestored(Exception):
    """The digest was atomically replaced by its original outbox messages."""


def prepare_digest(owner, payload, cipher, db, allowed):
    items=[(i,cipher.open_payload(p)) for i,p in enumerate(payload['digest']) if allowed(p)]
    if not items:return dict(parts=[],records=[],deleted=0,note_part=0,first_event=0)
    records=[];deleted=0
    for index,p in items:
        r=open_metadata(p.get('old') or {},cipher)
        r['_source_index']=index;r['_event']=p['event']
        if p.get('new'):r['_new_record']=open_metadata(p['new'],cipher)
        records.append(r);deleted+=p['event']=='delete'
    edited=len(items)-deleted
    chat=str(records[0].get('chat_name') or 'чат')[:100]
    labels=[]
    if deleted:labels.append(counted(deleted,'удаление','удаления','удалений'))
    if edited:labels.append(counted(edited,'правка','правки','правок'))
    stamps=[p.get('deleted_at') or (p.get('new') or {}).get('edit_at') or payload['digest_started'] for _,p in items]
    minutes=max(1,math.ceil((max(stamps)-payload['digest_started'])/60))
    lines=[escape(('🗑 ' if deleted else '✏️ ')+' · '.join(labels)+f' в «{chat}» за '+counted(minutes,'минуту','минуты','минут'))]
    for index,r in enumerate(records,1):
        text=r.get('text') or r.get('caption') or {'photo':'Фото','voice':'Голосовое'}.get(r.get('type'),'Вложение')
        line=f'{index}. '+escape(str(r.get('name') or 'Собеседник')[:60])+': '
        if r['_event']=='edit':
            new=r['_new_record'];after=new.get('text') or new.get('caption') or 'Вложение'
            line+=entity_html(text,r.get('entities'),end=90)+' → '+entity_html(after,new.get('entities'),end=90)
        else:line+=entity_html(text,r.get('entities'),end=150)
        lines.append(line)
    warm=bool(deleted and first_delete(db,owner))
    if warm:lines.append(FIRST_DELETE_NOTE)
    from ui_text import telegram_length
    parts=[];current=''
    for line in lines:
        candidate=current+'\n'+line
        if current and (visible_length(candidate)>3500 or telegram_length(candidate,'HTML')>3500):
            parts.append(current);current=''
        current+=('\n' if current else '')+line
    if current:parts.append(current)
    return dict(parts=parts,records=records,deleted=deleted,note_part=len(parts) if warm else 0,first_event=min(stamps))


def media_records(plan):
    return [r for r in plan['records'] if r.get('file_id') and (r['_event']=='delete' or
        (r.get('file_unique_id') and r.get('file_unique_id')!=(r.get('_new_record') or {}).get('file_unique_id')))]


def restore_digest(db,row_id,payload,plan=None,completed=0):
    """Recover original ciphertext and IDs; keep files already sent on a prior try."""
    row=db.execute('SELECT recipient_id,created_at FROM outbox WHERE id=?',(row_id,)).fetchone()
    if row is None:return
    sent=set()
    if plan:
        done=max(0,completed-len(plan['parts']))
        sent={r['_source_index'] for r in media_records(plan)[:done]}
    metadata=payload.get('digest_rows') or []
    with db:
        for index,item in enumerate(payload['digest']):
            data=json.dumps(item,ensure_ascii=False)
            saved=metadata[index] if index<len(metadata) else {}
            created=saved.get('created_at',row['created_at'])
            if index==0:
                db.execute('UPDATE outbox SET data=?,created_at=?,attempts=0,retry_at=0,deferred=0,failed=0,last_error=NULL,media_sent=?,text_parts_sent=0 WHERE id=?',
                    (data,created,int(index in sent),row_id))
            else:
                original=saved.get('id')
                if not isinstance(original,int) or original<1 or db.execute('SELECT 1 FROM outbox WHERE id=?',(original,)).fetchone():original=None
                db.execute('INSERT INTO outbox(id,recipient_id,data,created_at,media_sent) VALUES(?,?,?,?,?)',
                    (original,row['recipient_id'],data,created,int(index in sent)))


async def deliver_digest(owner,payload,cipher,bot,send,start,mark,send_media,db,allowed=lambda _:True,
                         send_one=None,persist_fallback=None,persist_plan=None,restore=None,active=lambda:True):
    plan=None;checkpoint=start
    async def ordinary():
        if restore:
            restore(plan,checkpoint)
            raise DigestRestored()
        if send_one is None:raise ValueError('ordinary delivery unavailable')
        if persist_fallback:persist_fallback()
        skip=start if payload.get('digest_fallback') else 0
        for index,item in enumerate(payload['digest']):
            if index<skip or not allowed(item):continue
            await send_one(owner,item)
            if mark:mark(index+1)
    try:
        if payload.get('digest_fallback'):return await ordinary()
        if payload.get('digest_plan'):
            plan=json.loads(cipher.open(payload['digest_plan'],'notification-digest-plan'))
        else:
            plan=prepare_digest(owner,payload,cipher,db,allowed)
            payload['digest_plan']=cipher.seal(json.dumps(plan,ensure_ascii=False),'notification-digest-plan')
            if persist_plan:persist_plan(payload['digest_plan'])
    except DigestRestored:raise
    except Exception:return await ordinary()
    checkpoint=0
    for part in plan['parts']:
        checkpoint+=1
        if checkpoint<=start:continue
        try:await send(bot.send_message,owner,part,parse_mode='HTML')
        except Exception as exc:
            if getattr(exc,'error_code',None) in (401,403,429) or isinstance(exc,(TimeoutError,ConnectionError)):raise
            # No uncheckpointed original body is discarded when rich formatting fails.
            checkpoint-=1
            return await ordinary()
        if mark:mark(checkpoint)
    if not active():return
    if plan['deleted']:
        record_delete_delivery(db,owner,plan['first_event'])
    elif plan['parts']:
        record_delivery(db,owner,plan['first_event'])
    media=media_records(plan)
    for index,r in enumerate(media,1):
        checkpoint+=1
        if checkpoint<=start:continue
        r=dict(r,_digest_position=f'{index}/{len(media)}')
        try:await send_media(owner,r)
        except Exception as exc:
            if getattr(exc,'error_code',None)!=400:
                if getattr(exc,'error_code',None) in (401,403,429) or isinstance(exc,(TimeoutError,ConnectionError)):raise
                checkpoint-=1
                return await ordinary()
            await send(bot.send_message,owner,'Файл уже недоступен в Telegram')
        if mark:mark(checkpoint)
