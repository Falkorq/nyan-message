"""Recoverable errors in interactive handlers; receipt processing stays separate."""
from bot_design import premium_button
from functools import wraps
import logging
import re

from telebot import types
from telebot.async_telebot import AsyncTeleBot
from public_pages import support_contact
from ui_messages import call_ui

log = logging.getLogger(__name__)


async def notify_handler_error(bot, event, callback=False):
    actor = getattr(getattr(event, 'from_user', None), 'id', None)
    message = getattr(event, 'message', None) if callback else event
    chat = getattr(message, 'chat', None)
    # No error messages in business/group chats or on somebody else's message.
    if getattr(message, 'business_connection_id', None):
        return
    if chat is not None and (chat.type != 'private' or chat.id != actor):
        return
    text = 'Не получилось, попробуй ещё раз.'
    if callback:
        try:
            await bot.answer_callback_query(event.id, text=text)
        except Exception:
            log.warning('Не удалось закрыть callback после ошибки', exc_info=True)
    if actor is None:
        return
    contact = support_contact()
    url = ('https://t.me/' + contact[1:] if re.fullmatch(r'@[A-Za-z0-9_]{5,32}', contact)
           else contact if re.fullmatch(r'https://[^\s]+', contact) else None)
    markup = None
    if url:
        markup = types.InlineKeyboardMarkup()
        markup.add(premium_button('Поддержка', url=url))
    else:
        text += '\nПоддержка: ' + contact
    try:
        await call_ui(bot,actor,bot.send_message,actor,text,reply_markup=markup)
    except Exception:
        log.warning('Не удалось доставить сообщение об ошибке', exc_info=True)


class InteractiveBot(AsyncTeleBot):
    def _guard(self, handler, callback=False):
        original = handler['function']

        @wraps(original)
        async def guarded(event, *args, **kwargs):
            try:
                return await original(event, *args, **kwargs)
            except Exception:
                log.exception('Ошибка интерактивного обработчика %s', original.__qualname__)
                await notify_handler_error(self, event, callback)

        return dict(handler, function=guarded)

    def add_message_handler(self, handler_dict):
        # successful_payment must retain its durable retry path.
        if handler_dict.get('filters', {}).get('commands'):
            handler_dict = self._guard(handler_dict)
        super().add_message_handler(handler_dict)

    def add_callback_query_handler(self, handler_dict):
        super().add_callback_query_handler(self._guard(handler_dict, callback=True))
