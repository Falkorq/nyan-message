"""Validate required configuration before opening storage or contacting Telegram."""
import os
import re
from pathlib import Path

from dotenv import dotenv_values


def tighten_permissions(*paths):
    """Best-effort 0600 on POSIX for sensitive files; no-op on Windows."""
    if os.name == 'nt':
        return
    for raw in paths:
        if not raw:
            continue
        try:
            p = Path(raw)
            if p.exists():
                os.chmod(p, 0o600)
        except OSError:
            pass


class InstanceLock:
    """Advisory single-instance file lock preventing duplicate polling processes."""
    def __init__(self, path):
        self.path = Path(path)
        self._fp = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fp = open(self.path, 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fp.seek(0)
            fp.truncate()
            fp.write(f'{os.getpid()}\n'.encode('ascii'))
            fp.flush()
            tighten_permissions(self.path)
        except OSError as exc:
            fp.close()
            raise SystemExit(
                f'Обнаружен уже запущенный экземпляр бота (lock: {self.path}). '
                'Останови прежний процесс перед повторным запуском.'
            ) from exc
        self._fp = fp
        return self

    def release(self):
        if self._fp is None:
            return
        fp, self._fp = self._fp, None
        try:
            if os.name == 'nt':
                import msvcrt
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            fp.close()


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
    payment_bot = str(env.get('PAYMENT_BOT_USERNAME') or '').strip().lstrip('@')
    if payment_bot and not re.fullmatch(r'[A-Za-z0-9_]{5,32}', payment_bot):
        raise SystemExit('PAYMENT_BOT_USERNAME должен содержать username платёжного бота без ссылки')
    if str(env.get('WEBAPP_URL') or '').strip() and str(env.get('ALLOW_PAYMENT_TESTNET') or '0') != '1':
        if str(env.get('CRYPTO_PAYMENTS_ENABLED') or '0') == '1':
            if str(env.get('CRYPTOPAY_TOKEN') or '').strip() and str(env.get('CRYPTOPAY_TESTNET') or '0') == '1':
                raise SystemExit('CRYPTOPAY_TESTNET=1 запрещён при заданном WEBAPP_URL (для отладки укажи ALLOW_PAYMENT_TESTNET=1)')
            if (str(env.get('XROCKET_TOKEN') or '').strip() and str(env.get('XROCKET_WEBHOOK_SECRET') or '').strip()
                    and str(env.get('XROCKET_TESTNET') or '0') == '1'):
                raise SystemExit('XROCKET_TESTNET=1 запрещён при заданном WEBAPP_URL (для отладки укажи ALLOW_PAYMENT_TESTNET=1)')
    return name
