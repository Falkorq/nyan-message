"""Operator-facing labels and time formatting for the admin proposal."""
import time
from datetime import datetime, timedelta, timezone
from html import escape

MOSCOW = timezone(timedelta(hours=3))

AUDIENCES = {
    'all': 'Все пользователи',
    'pro': 'Только Pro',
    'free': 'Только Free',
    'active7': 'Активные за 7 дней',
    'inactive30': 'Без действий 30 дней',
    'buyers': 'Платившие',
}

ACTION_LABELS = {
    'pro_grant': 'Выдан Pro',
    'pro_extend': 'Продлён Pro',
    'pro_shorten': 'Уменьшен срок Pro',
    'pro_set_until': 'Назначена дата Pro',
    'pro_revoke': 'Отозван Pro',
    'pro_restore': 'Возвращён расчётный срок',
    'outbox_retry': 'Повтор неудачных уведомлений',
    'inbox_retry': 'Повтор входящего события',
    'broadcast_start': 'Запущена рассылка',
    'broadcast_pause': 'Рассылка приостановлена',
    'broadcast_resume': 'Рассылка продолжена',
    'broadcast_cancel': 'Рассылка отменена',
    'broadcast_retry': 'Повтор получателей рассылки',
    'broadcast_delete': 'Удалён черновик рассылки',
    'broadcast_test': 'Тестовая отправка рассылки',
}


def fmt(ts):
    if not ts:
        return '—'
    return datetime.fromtimestamp(int(ts), MOSCOW).strftime('%d.%m.%Y %H:%M МСК')


def fmt_date(ts):
    if not ts:
        return '—'
    return datetime.fromtimestamp(int(ts), MOSCOW).strftime('%d.%m.%Y')


def duration(seconds):
    seconds = int(seconds)
    if seconds <= 0:
        return '0 дн.'
    days, rest = divmod(seconds, 86400)
    hours = rest // 3600
    if days:
        return (f'{days} дн.' if not hours else f'{days} дн. {hours} ч')
    minutes = max(1, rest // 60)
    return f'{minutes} мин'


def audience_label(key):
    return AUDIENCES.get(key, key)


def status_label(status, now=None):
    now = int(time.time()) if now is None else int(now)
    if status.get('test_mode'):
        return ('Pro' if status.get('plan') == 'pro' else 'Free') + ' · тестовый режим'
    if status.get('manual_mode') == 'exact':
        if status.get('pro_until', 0) > now:
            return 'Pro до ' + fmt(status['pro_until']) + ' · ручная дата'
        return 'Free · Pro отозван вручную'
    if status.get('complimentary'):
        return 'Pro · по приглашению, без срока'
    if status.get('plan') == 'pro':
        return 'Pro до ' + fmt(status.get('pro_until'))
    return 'Free'


def source_lines(status):
    lines = []
    if status.get('paid_until'):
        lines.append('Оплачено до: ' + fmt(status['paid_until']))
    if status.get('bonus_until'):
        lines.append('Пробник: ' + fmt(status['bonus_until']))
    if status.get('referral_until'):
        lines.append('Реферальные дни: ' + fmt(status['referral_until']))
    if status.get('manual_mode') == 'exact':
        lines.append('Ручная дата: ' + (fmt(status['manual_until']) if status.get('manual_until') else 'Pro отозван'))
    elif status.get('manual_mode') == 'floor':
        lines.append('Ручной запас: ' + fmt(status.get('manual_until')))
    if status.get('gift'):
        lines.append('Пожизненный Pro по приглашению: да')
    if status.get('test_mode'):
        lines.append('Тестовый режим скрывает обычный расчёт.')
    return lines or ['Источники срока не найдены.']


def short_id(value, size=10):
    value = str(value or '')
    return escape(value if len(value) <= size else value[:size] + '…')


def money(amount, currency):
    return escape(str(amount)) + ' ' + escape(str(currency))
