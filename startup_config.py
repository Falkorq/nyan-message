"""Validate required configuration before opening storage or contacting Telegram."""
import os
import re
from pathlib import Path

from dotenv import dotenv_values


def preflight(path, environ=None):
    from runtime_version import require_python
    require_python()
    env = os.environ if environ is None else environ
    file_env = dotenv_values(Path(path), interpolate=False)
    required = ('BOT_TOKEN', 'MY_CHAT_ID', 'MY_ACCOUNT_IDS', 'BOT_USERNAME')
    missing = [key for key in required if not str(env.get(key) or '').strip()]
    # The cipher intentionally reads its key only from the file.
    if not file_env.get('MESSAGE_ENCRYPTION_KEY'):
        missing.append('MESSAGE_ENCRYPTION_KEY')
    if missing:
        raise SystemExit('Заполни обязательные переменные в .env: ' + ', '.join(missing))
    if env['BOT_TOKEN'] == '123456:replace_me':
        raise SystemExit('Замени пример BOT_TOKEN в .env')
    name = env['BOT_USERNAME'].strip().lstrip('@')
    if not re.fullmatch(r'[A-Za-z0-9_]{5,32}', name):
        raise SystemExit('BOT_USERNAME должен содержать username твоего бота без ссылки')
    return name
