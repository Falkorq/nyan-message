"""Change a bot screen's message type without retaining decorative media."""
import logging
import time
from copy import copy
from telebot import types
from telebot.asyncio_helper import ApiTelegramException
from bot_design import strip_button_icons
from ui_text import without_custom_emoji


async def with_icon_keyboard(send,*args,**kwargs):
    """Retry rejected button decoration without altering original message content."""
    markup=kwargs.get('reply_markup')
    if markup is None or not any(getattr(b,'icon_custom_emoji_id',None) for row in markup.keyboard for b in row):
        return await send(*args,**kwargs)
    try:return await send(*args,**kwargs)
    except ApiTelegramException as exc:
        if exc.error_code!=400 or not any(s in str(exc.description).lower() for s in ('custom_emoji','custom emoji','premium','button_icon','icon_custom')):raise
    kwargs=dict(kwargs,reply_markup=strip_button_icons(markup))
    for value in args:
        if hasattr(value,'seek'):value.seek(0)
    return await send(*args,**kwargs)


async def call_ui(bot,actor,method,*args,**kwargs):
    """UI-only retry: custom icon denial becomes readable text without stock icons."""
    until=getattr(bot,'_nyan_plain_ui_until',None)
    if not isinstance(until,dict):until={};bot._nyan_plain_ui_until=until
    def plain(values,options):
        values=list(values);options=dict(options)
        for i,value in enumerate(values):
            if isinstance(value,str) and '<tg-emoji' in value:values[i]=without_custom_emoji(value)
            elif isinstance(value,types.InputMediaPhoto):
                values[i]=copy(value);values[i].caption=without_custom_emoji(value.caption or '')
        for key in ('text','caption'):
            if isinstance(options.get(key),str):options[key]=without_custom_emoji(options[key])
        markup=options.get('reply_markup')
        if markup is not None:
            options['reply_markup']=strip_button_icons(markup)
        return values,options
    if until.get(actor,0)>time.monotonic():args,kwargs=plain(args,kwargs)
    try:return await method(*args,**kwargs)
    except ApiTelegramException as exc:
        if exc.error_code!=400 or not any(s in str(exc.description).lower() for s in ('custom_emoji','custom emoji','premium','button_icon','icon_custom')):raise
    until[actor]=time.monotonic()+3600
    args,kwargs=plain(args,kwargs)
    for value in args:
        media=value.media if isinstance(value,types.InputMediaPhoto) else value
        if hasattr(media,'seek'):media.seek(0)
    return await method(*args,**kwargs)


async def replace_screen(bot, actor, message_id, send):
    # Keep the previous screen if sending fails; never lose its working buttons.
    result=await send()
    delete=getattr(bot,'delete_message',None)
    if callable(delete):
        try:await delete(actor,message_id)
        except ApiTelegramException as exc:
            logging.getLogger(__name__).warning('Old UI screen cleanup failed code=%s',exc.error_code)
            clear=getattr(bot,'edit_message_reply_markup',None)
            if callable(clear):
                try:await clear(chat_id=actor,message_id=message_id,reply_markup=None)
                except ApiTelegramException:pass
    return result


def replaceable(exc):
    description=str(exc.description).lower()
    return exc.error_code==400 and any(term in description for term in (
        'there is no text','there is no media','message to edit not found',
        "message can't be edited",'message can not be edited','message_id_invalid'))


async def edit_text_screen(bot,actor,message_id,text,markup):
    try:return await call_ui(bot,actor,bot.edit_message_text,text,actor,message_id,parse_mode='HTML',reply_markup=markup)
    except ApiTelegramException as exc:
        if exc.error_code==400 and 'message is not modified' in str(exc.description).lower():return None
        if not replaceable(exc):raise
    return await replace_screen(bot,actor,message_id,
        lambda:call_ui(bot,actor,bot.send_message,actor,text,parse_mode='HTML',reply_markup=markup))


async def edit_photo_screen(bot,actor,message_id,media,markup):
    try:return await call_ui(bot,actor,bot.edit_message_media,media,actor,message_id,reply_markup=markup)
    except ApiTelegramException as exc:
        if exc.error_code==400 and 'message is not modified' in str(exc.description).lower():return None
        if not replaceable(exc):raise
    if hasattr(media.media,'seek'):media.media.seek(0)
    return await replace_screen(bot,actor,message_id,
        lambda:call_ui(bot,actor,bot.send_photo,actor,media.media,caption=media.caption,parse_mode=media.parse_mode,reply_markup=markup))
