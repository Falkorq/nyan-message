"""Shared user copy. See UX_VOICE.md before adding product terminology."""
from bot_design import premium_button
PRO_ACTIVATED = ('Pro включён\n\nАрхив сохранённых удалённых сообщений, статистика по каждому чату, карточки и импорт — всё доступно. Открой статистику и выбери, с чего начать.')
PRO_FEATURES = 'Архив удалённых сообщений, подробная статистика по каждому чату, карточки и импорт.'
FIRST_DELETE_NOTE = 'Кстати, это первое удаление, которое я увидел. Дальше буду присылать все.'


def trial_available(db, owner, actor):
    import os
    return actor==owner and bool(os.getenv('PRO_BONUS_CHANNEL','@nyanPJ').strip()) and not db.execute(
        'SELECT 1 FROM membership_bonuses WHERE owner_id=?',(owner,)).fetchone()


def pro_features_text(trial=False):
    text=('<b>Что откроет Pro</b>\n\n'+PRO_FEATURES+
          '\n\nУведомления бесплатны. В Free есть сообщения, правки и удаления за 7 дней.')
    if trial:text+='\nМожно начать с Пробника Pro на 7 дней.'
    return text


def counted(n, one, few, many):
    a,b=abs(n)%100,abs(n)%10
    word=many if 11<=a<=14 else one if b==1 else few if 2<=b<=4 else many
    return f'{n:,}'.replace(',',' ')+' '+word


def free_statistics(data):
    return (f'Статистика · Free · 7 дней\n\nСообщений: {data["messages"]}\nПравок: {data["edits"]}\nУдалений: {data["deleted"]}\n\n'
            'Это сообщения и события, которые бот успел сохранить. Подробная статистика, архив и карточки откроются в Pro.')


def free_keyboard():
    from telebot import types
    kb=types.InlineKeyboardMarkup()
    kb.row(premium_button('Что откроет Pro',callback_data='bill:features'))
    kb.row(premium_button('В меню',callback_data='ny:menu'))
    return kb
