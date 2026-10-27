"""Redact Telegram credentials in messages, exception chains and stack traces."""
import logging
import re
import traceback

_TOKEN = re.compile(r'(?:bot)?\d{5,}(?::|%3a)[A-Za-z0-9_-]{10,}', re.IGNORECASE)
_URL = re.compile(r'(api\.telegram\.org/(?:file/)?bot)[^/\s\x27\x22?]+', re.IGNORECASE)


def redact(value):
    return _TOKEN.sub('[BOT_TOKEN]', _URL.sub(r'\1[REDACTED]', str(value)))


def install():
    previous = logging.getLogRecordFactory()
    if getattr(previous, '_telegram_redaction', False):
        return

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        record.msg, record.args = redact(record.getMessage()), ()
        if record.exc_info:
            record.exc_text = redact(''.join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return record

    factory._telegram_redaction = True
    logging.setLogRecordFactory(factory)
