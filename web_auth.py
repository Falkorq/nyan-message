"""Browser authentication for Nyan message: Telegram Login, Bot one-tap login, and Email OTP."""
import asyncio
from collections import defaultdict, deque
from email.message import EmailMessage
import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import time

from aiohttp import web
from business_tools.web_keys import ACTOR_KEY, OWNER_KEY
from site_urls import web_url

log = logging.getLogger(__name__)


def safe_next(raw):
    raw = str(raw or '')
    if raw.startswith('/') and not raw.startswith('//') and '\\' not in raw:
        return raw
    return '/chats'

SESSION_COOKIE = 'nyan_session'
SESSION_TTL = 30 * 86400
CHALLENGE_TTL = 600
OTP_TTL = 600
MAX_OTP_ATTEMPTS = 5
EMAIL_RE = re.compile(r'^[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$')


class AuthError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def normalize_email(raw):
    value = str(raw or '').strip().lower()
    if not value or len(value) > 254 or not EMAIL_RE.fullmatch(value):
        raise AuthError('invalid_email', 'Укажи корректный адрес электронной почты.', 400)
    return value


def verify_telegram_widget(payload, bot_token, now=None):
    """Verify Telegram Login Widget data per https://core.telegram.org/widgets/login."""
    if not isinstance(payload, dict) or not bot_token:
        raise AuthError('invalid_telegram_auth', 'Не удалось проверить вход через Telegram.', 401)
    received_hash = str(payload.get('hash') or '').strip()
    if not received_hash:
        raise AuthError('invalid_telegram_auth', 'Отсутствует подпись Telegram.', 401)
    try:
        auth_date = int(payload['auth_date'])
        actor_id = int(payload['id'])
    except (KeyError, TypeError, ValueError):
        raise AuthError('invalid_telegram_auth', 'Некорректные данные Telegram.', 401) from None
    if actor_id <= 0:
        raise AuthError('invalid_telegram_auth', 'Некорректный ID пользователя Telegram.', 401)
    current = int(time.time()) if now is None else int(now)
    age = current - auth_date
    if not -30 <= age <= 900:
        raise AuthError('auth_expired', 'Данные входа Telegram устарели. Повтори вход.', 401)
    allowed_fields = ('auth_date', 'first_name', 'id', 'last_name', 'photo_url', 'username')
    lines = []
    for key in sorted(allowed_fields):
        if key in payload and payload[key] is not None and str(payload[key]) != '':
            lines.append(f'{key}={payload[key]}')
    check_string = '\n'.join(lines)
    secret_key = hashlib.sha256(bot_token.encode('utf-8')).digest()
    expected = hmac.new(secret_key, check_string.encode('utf-8'), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        raise AuthError('invalid_telegram_auth', 'Подпись Telegram не прошла проверку.', 401)
    return actor_id


def smtp_configured():
    return bool(os.getenv('SMTP_HOST', '').strip() and (os.getenv('SMTP_FROM', '').strip() or os.getenv('SMTP_USER', '').strip()))


def send_smtp_email(to_email, subject, body):
    host = os.getenv('SMTP_HOST', '').strip()
    port = int(os.getenv('SMTP_PORT', '587') or '587')
    user = os.getenv('SMTP_USER', '').strip()
    password = os.getenv('SMTP_PASSWORD', '')
    sender = os.getenv('SMTP_FROM', '').strip() or user
    use_tls = os.getenv('SMTP_USE_TLS', '1') == '1'
    if not host or not sender:
        raise AuthError('smtp_not_configured', 'Отправка писем пока не настроена на сервере. Войди через Telegram.', 503)
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = sender
    msg['To'] = to_email
    msg.set_content(body)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=10) as client:
                if user:
                    client.login(user, password)
                client.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as client:
                client.ehlo()
                if use_tls:
                    client.starttls()
                    client.ehlo()
                if user:
                    client.login(user, password)
                client.send_message(msg)
    except Exception:
        log.warning('SMTP delivery failed host=%s port=%s', host, port)
        raise AuthError('email_delivery_failed', 'Не удалось отправить письмо с кодом. Попробуй позже или войди через Telegram.', 503) from None


class WebAuth:
    """Persistent browser sessions, Telegram login challenges and verified email bindings."""

    def __init__(self, db, routes, bot_token, join_callback=None, email_sender=None, secret=None):
        self.db = db
        self.routes = routes
        self.bot_token = bot_token
        self.join_callback = join_callback
        self.email_sender = email_sender
        raw_secret = (secret or os.getenv('WEB_AUTH_SECRET') or bot_token or 'nyan-web-auth').encode('utf-8')
        self._hmac_key = hashlib.sha256(b'nyan-web-auth:' + raw_secret).digest()
        self._rate = defaultdict(deque)
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS web_sessions(
            token_hash TEXT PRIMARY KEY,
            csrf_token TEXT NOT NULL,
            actor_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            auth_method TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            user_agent TEXT NOT NULL DEFAULT ''
          );
          CREATE INDEX IF NOT EXISTS web_sessions_owner ON web_sessions(owner_id, expires_at);
          CREATE INDEX IF NOT EXISTS web_sessions_expires ON web_sessions(expires_at);
          CREATE TABLE IF NOT EXISTS web_login_challenges(
            token TEXT PRIMARY KEY,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            actor_id INTEGER,
            owner_id INTEGER,
            approved_at INTEGER,
            denied_at INTEGER,
            consumed_at INTEGER
          );
          CREATE INDEX IF NOT EXISTS web_challenges_expires ON web_login_challenges(expires_at);
          CREATE TABLE IF NOT EXISTS user_emails(
            owner_id INTEGER PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            verified_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
          );
          CREATE TABLE IF NOT EXISTS email_otp_codes(
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            owner_id INTEGER,
            purpose TEXT NOT NULL CHECK(purpose IN ('bind','login')),
            code_hash TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            consumed_at INTEGER
          );
          CREATE INDEX IF NOT EXISTS email_otp_lookup ON email_otp_codes(email, purpose, created_at DESC);
          CREATE INDEX IF NOT EXISTS email_otp_expires ON email_otp_codes(expires_at);
        ''')
        self.db.commit()

    def _hit_rate(self, key, limit, window):
        now = time.monotonic()
        bucket = self._rate[key]
        while bucket and bucket[0] < now - window:
            bucket.popleft()
        if len(bucket) >= limit:
            raise AuthError('rate_limit', 'Слишком много попыток. Подожди немного и повтори.', 429)
        bucket.append(now)
        if len(self._rate) > 4096:
            for k in list(self._rate):
                if not self._rate[k] or self._rate[k][-1] < now - 3600:
                    del self._rate[k]

    def _hash_token(self, token):
        return hashlib.sha256(str(token).encode('utf-8')).hexdigest()

    def _hash_otp(self, otp_id, email, code):
        return hmac.new(self._hmac_key, f'{otp_id}:{email}:{code}'.encode('utf-8'), hashlib.sha256).hexdigest()

    def ensure_actor(self, actor_id):
        if actor_id not in self.routes and self.join_callback is not None:
            self.join_callback(actor_id)
        if actor_id not in self.routes:
            raise AuthError('invitation_required', 'Нет доступа к аккаунту. Сначала открой бот и отправь /start.', 403)
        return self.routes[actor_id]

    def create_session(self, actor_id, auth_method, user_agent='', now=None):
        owner_id = self.ensure_actor(actor_id)
        now = int(time.time()) if now is None else int(now)
        raw_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_hex(24)
        token_hash = self._hash_token(raw_token)
        with self.db:
            self.db.execute(
                'INSERT INTO web_sessions(token_hash,csrf_token,actor_id,owner_id,auth_method,created_at,last_seen_at,expires_at,user_agent) '
                'VALUES(?,?,?,?,?,?,?,?,?)',
                (token_hash, csrf_token, actor_id, owner_id, auth_method, now, now, now + SESSION_TTL, str(user_agent or '')[:200]),
            )
        return dict(token=raw_token, csrf_token=csrf_token, actor_id=actor_id, owner_id=owner_id,
                    auth_method=auth_method, expires_at=now + SESSION_TTL)

    def resolve_session(self, raw_token, now=None):
        if not raw_token:
            return None
        now = int(time.time()) if now is None else int(now)
        row = self.db.execute(
            'SELECT * FROM web_sessions WHERE token_hash=? AND expires_at>?',
            (self._hash_token(raw_token), now),
        ).fetchone()
        if row is None:
            return None
        actor_id = row['actor_id']
        if self.routes.get(actor_id) != row['owner_id']:
            # Access revoked or route changed: invalidate session immediately.
            self.db.execute('DELETE FROM web_sessions WHERE token_hash=?', (row['token_hash'],))
            self.db.commit()
            return None
        if now - row['last_seen_at'] >= 300:
            self.db.execute('UPDATE web_sessions SET last_seen_at=? WHERE token_hash=?', (now, row['token_hash']))
            self.db.commit()
        return dict(row)

    def revoke_session(self, raw_token):
        if not raw_token:
            return
        self.db.execute('DELETE FROM web_sessions WHERE token_hash=?', (self._hash_token(raw_token),))
        self.db.commit()

    def revoke_all(self, owner_id):
        self.db.execute('DELETE FROM web_sessions WHERE owner_id=?', (owner_id,))
        self.db.commit()

    # -- Bot one-tap login challenges -------------------------------------

    def start_bot_challenge(self, ip_key='local', now=None):
        self._hit_rate('tg_start:' + str(ip_key), 20, 300)
        now = int(time.time()) if now is None else int(now)
        token = secrets.token_hex(12)  # 24 chars -> fits comfortably in 64-byte callback_data
        with self.db:
            self.db.execute(
                'INSERT INTO web_login_challenges(token,created_at,expires_at) VALUES(?,?,?)',
                (token, now, now + CHALLENGE_TTL),
            )
        return dict(token=token, expires_at=now + CHALLENGE_TTL)

    def describe_challenge(self, token, now=None):
        if not token or not re.fullmatch(r'[a-f0-9]{24}', token):
            return None
        now = int(time.time()) if now is None else int(now)
        row = self.db.execute(
            'SELECT * FROM web_login_challenges WHERE token=? AND expires_at>? AND consumed_at IS NULL AND denied_at IS NULL',
            (token, now),
        ).fetchone()
        return dict(row) if row else None

    def approve_challenge(self, token, actor_id, now=None):
        row = self.describe_challenge(token, now=now)
        if row is None:
            return False
        owner_id = self.ensure_actor(actor_id)
        now = int(time.time()) if now is None else int(now)
        with self.db:
            changed = self.db.execute(
                'UPDATE web_login_challenges SET actor_id=?, owner_id=?, approved_at=? '
                'WHERE token=? AND expires_at>? AND approved_at IS NULL AND denied_at IS NULL AND consumed_at IS NULL',
                (actor_id, owner_id, now, token, now),
            ).rowcount
        return bool(changed)

    def deny_challenge(self, token, now=None):
        if not token or not re.fullmatch(r'[a-f0-9]{24}', token):
            return False
        now = int(time.time()) if now is None else int(now)
        with self.db:
            changed = self.db.execute(
                'UPDATE web_login_challenges SET denied_at=? WHERE token=? AND consumed_at IS NULL',
                (now, token),
            ).rowcount
        return bool(changed)

    def poll_challenge(self, token, user_agent='', now=None):
        if not token or not re.fullmatch(r'[a-f0-9]{24}', token):
            raise AuthError('invalid_challenge', 'Ссылка для входа недействительна.', 400)
        now = int(time.time()) if now is None else int(now)
        row = self.db.execute('SELECT * FROM web_login_challenges WHERE token=?', (token,)).fetchone()
        if row is None or row['expires_at'] <= now:
            return {'status': 'expired'}
        if row['denied_at'] is not None:
            return {'status': 'denied'}
        if row['consumed_at'] is not None:
            return {'status': 'consumed'}
        if row['approved_at'] is None or row['actor_id'] is None:
            return {'status': 'pending', 'expires_at': row['expires_at']}
        with self.db:
            changed = self.db.execute(
                'UPDATE web_login_challenges SET consumed_at=? WHERE token=? AND consumed_at IS NULL AND approved_at IS NOT NULL',
                (now, token),
            ).rowcount
        if not changed:
            return {'status': 'consumed'}
        session = self.create_session(row['actor_id'], 'telegram_bot', user_agent=user_agent, now=now)
        return {'status': 'authenticated', 'session': session}

    # -- Email binding and passwordless OTP login -------------------------

    def get_email(self, owner_id):
        row = self.db.execute('SELECT email, verified_at, updated_at FROM user_emails WHERE owner_id=?', (owner_id,)).fetchone()
        return dict(row) if row else None

    def unbind_email(self, owner_id):
        with self.db:
            self.db.execute('DELETE FROM user_emails WHERE owner_id=?', (owner_id,))
            self.db.execute("DELETE FROM email_otp_codes WHERE owner_id=? AND purpose='bind'", (owner_id,))

    async def _deliver_otp(self, email, code, purpose):
        subject = 'Код для привязки почты · Nyan message' if purpose == 'bind' else 'Код для входа в Nyan message'
        action = 'привязки электронной почты к твоему аккаунту' if purpose == 'bind' else 'входа в веб-кабинет Nyan message'
        body = (
            f'Твой одноразовый код для {action}: {code}\n\n'
            'Код действует 10 минут. Никому его не сообщай.\n'
            'Если ты не запрашивал этот код, просто проигнорируй письмо.'
        )
        if self.email_sender is not None:
            result = self.email_sender(email, subject, body, code)
            if asyncio.iscoroutine(result):
                await result
            return
        await asyncio.to_thread(send_smtp_email, email, subject, body)

    def _issue_otp(self, email, owner_id, purpose, now=None):
        now = int(time.time()) if now is None else int(now)
        otp_id = secrets.token_hex(16)
        code = f'{secrets.randbelow(1000000):06d}'
        code_hash = self._hash_otp(otp_id, email, code)
        with self.db:
            self.db.execute(
                'UPDATE email_otp_codes SET consumed_at=? WHERE email=? AND purpose=? AND consumed_at IS NULL',
                (now, email, purpose),
            )
            self.db.execute(
                'INSERT INTO email_otp_codes(id,email,owner_id,purpose,code_hash,attempts,created_at,expires_at) '
                'VALUES(?,?,?,?,?,0,?,?)',
                (otp_id, email, owner_id, purpose, code_hash, now, now + OTP_TTL),
            )
        return code

    def _verify_otp(self, email, code, purpose, owner_id=None, now=None):
        email = normalize_email(email)
        clean_code = re.sub(r'\s+', '', str(code or ''))
        if not re.fullmatch(r'\d{6}', clean_code):
            raise AuthError('invalid_code', 'Введи 6-значный код из письма.', 400)
        now = int(time.time()) if now is None else int(now)
        if owner_id is not None:
            row = self.db.execute(
                'SELECT * FROM email_otp_codes WHERE email=? AND owner_id=? AND purpose=? '
                'AND consumed_at IS NULL AND expires_at>? ORDER BY created_at DESC LIMIT 1',
                (email, owner_id, purpose, now),
            ).fetchone()
        else:
            row = self.db.execute(
                'SELECT * FROM email_otp_codes WHERE email=? AND purpose=? '
                'AND consumed_at IS NULL AND expires_at>? ORDER BY created_at DESC LIMIT 1',
                (email, purpose, now),
            ).fetchone()
        if row is None:
            raise AuthError('code_expired', 'Код не найден или истёк. Запроси новый код.', 400)
        if row['attempts'] >= MAX_OTP_ATTEMPTS:
            raise AuthError('too_many_attempts', 'Превышено число попыток. Запроси новый код.', 429)
        expected = self._hash_otp(row['id'], email, clean_code)
        if not hmac.compare_digest(expected, row['code_hash']):
            self.db.execute('UPDATE email_otp_codes SET attempts=attempts+1 WHERE id=?', (row['id'],))
            self.db.commit()
            raise AuthError('invalid_code', 'Неверный код. Проверь письмо и попробуй ещё раз.', 400)
        with self.db:
            changed = self.db.execute(
                'UPDATE email_otp_codes SET consumed_at=? WHERE id=? AND consumed_at IS NULL',
                (now, row['id']),
            ).rowcount
        if not changed:
            raise AuthError('code_expired', 'Код уже использован. Запроси новый код.', 400)
        return dict(row)

    async def bind_email_start(self, owner_id, raw_email):
        email = normalize_email(raw_email)
        self._hit_rate(f'bind:{owner_id}', 5, 3600)
        self._hit_rate(f'email:{email}', 5, 3600)
        taken = self.db.execute('SELECT owner_id FROM user_emails WHERE email=?', (email,)).fetchone()
        if taken is not None and taken['owner_id'] != owner_id:
            raise AuthError('email_taken', 'Эта почта уже привязана к другому аккаунту.', 409)
        code = self._issue_otp(email, owner_id, 'bind')
        await self._deliver_otp(email, code, 'bind')
        return {'ok': True, 'email': email, 'expires_in': OTP_TTL}

    def bind_email_verify(self, owner_id, raw_email, code, now=None):
        email = normalize_email(raw_email)
        now = int(time.time()) if now is None else int(now)
        self._verify_otp(email, code, 'bind', owner_id=owner_id, now=now)
        taken = self.db.execute('SELECT owner_id FROM user_emails WHERE email=?', (email,)).fetchone()
        if taken is not None and taken['owner_id'] != owner_id:
            raise AuthError('email_taken', 'Эта почта уже привязана к другому аккаунту.', 409)
        with self.db:
            self.db.execute(
                'INSERT INTO user_emails(owner_id,email,verified_at,updated_at) VALUES(?,?,?,?) '
                'ON CONFLICT(owner_id) DO UPDATE SET email=excluded.email,verified_at=excluded.verified_at,updated_at=excluded.updated_at',
                (owner_id, email, now, now),
            )
        return {'ok': True, 'email': email, 'verified_at': now}

    def _active_actor_for_owner(self, owner_id):
        if self.routes.get(owner_id) == owner_id:
            return owner_id
        for actor_id, mapped in self.routes.items():
            if mapped == owner_id:
                return actor_id
        return None

    async def login_email_start(self, raw_email, ip_key='local'):
        email = normalize_email(raw_email)
        self._hit_rate('login_ip:' + str(ip_key), 15, 900)
        self._hit_rate('login_email:' + email, 5, 3600)
        bound = self.db.execute('SELECT owner_id FROM user_emails WHERE email=?', (email,)).fetchone()
        # Neutral response prevents account enumeration; only deliver when active.
        if bound is not None and self._active_actor_for_owner(bound['owner_id']) is not None:
            code = self._issue_otp(email, bound['owner_id'], 'login')
            await self._deliver_otp(email, code, 'login')
        elif not smtp_configured() and self.email_sender is None:
            raise AuthError('smtp_not_configured', 'Вход по почте временно недоступен: SMTP не настроен на сервере.', 503)
        return {
            'ok': True,
            'message': 'Если почта привязана к аккаунту, мы отправили 6-значный код подтверждения.',
            'expires_in': OTP_TTL,
        }

    def login_email_verify(self, raw_email, code, user_agent='', now=None):
        email = normalize_email(raw_email)
        now = int(time.time()) if now is None else int(now)
        self._verify_otp(email, code, 'login', now=now)
        bound = self.db.execute('SELECT owner_id FROM user_emails WHERE email=?', (email,)).fetchone()
        if bound is None:
            raise AuthError('invitation_required', 'Эта почта не привязана ни к одному аккаунту.', 403)
        actor_id = self._active_actor_for_owner(bound['owner_id'])
        if actor_id is None:
            raise AuthError('invitation_required', 'Доступ к аккаунту закрыт.', 403)
        return self.create_session(actor_id, 'email_otp', user_agent=user_agent, now=now)


def set_session_cookie(response, request, token):
    secure = (request.secure or request.headers.get('X-Forwarded-Proto', '').lower() == 'https'
              or os.getenv('WEBAPP_URL', '').startswith('https://') or os.getenv('WEB_URL', '').startswith('https://'))
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_TTL,
        httponly=True,
        secure=bool(secure),
        samesite='Lax',
        path='/',
    )


def clear_session_cookie(response):
    response.del_cookie(SESSION_COOKIE, path='/')


def register_web_auth(app, web_auth, memberships=None):
    """Register browser login, session status, and email binding routes."""

    def client_ip(request):
        forwarded = request.headers.get('X-Forwarded-For', '').split(',')[0].strip()
        return forwarded or request.remote or 'local'

    def _bot_username():
        return os.getenv('BOT_USERNAME', '').strip().lstrip('@')

    def _payment_bot_username():
        return os.getenv('PAYMENT_BOT_USERNAME', '').strip().lstrip('@')

    async def auth_me(request):
        session = web_auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        actor_id = request.get(ACTOR_KEY) if ACTOR_KEY in request else (session['actor_id'] if session else None)
        owner_id = request.get(OWNER_KEY) if OWNER_KEY in request else (session['owner_id'] if session else None)
        smtp_ready = smtp_configured() or web_auth.email_sender is not None
        if actor_id is None or owner_id is None:
            return web.json_response({
                'authenticated': False,
                'bot_username': _bot_username(),
                'payment_bot_username': _payment_bot_username(),
                'telegram_login_enabled': os.getenv('TELEGRAM_LOGIN_ENABLED', '1') == '1' and bool(_bot_username()),
                'smtp_configured': smtp_ready,
                'email_login_enabled': smtp_ready,
            })
        email_info = web_auth.get_email(owner_id)
        plan = memberships.status(owner_id) if memberships is not None else {'plan': 'pro', 'pro_until': 0, 'complimentary': False}
        method = session['auth_method'] if session else 'miniapp'
        return web.json_response({
            'authenticated': True,
            'actor_id': actor_id,
            'actor': actor_id,
            'owner_id': owner_id,
            'owner': owner_id,
            'auth_method': method,
            'method': method,
            'csrf_token': session['csrf_token'] if session else '',
            'email': email_info['email'] if email_info else None,
            'email_verified_at': email_info['verified_at'] if email_info else None,
            'membership': plan,
            'bot_username': _bot_username(),
            'payment_bot_username': _payment_bot_username(),
            'telegram_login_enabled': os.getenv('TELEGRAM_LOGIN_ENABLED', '1') == '1' and bool(_bot_username()),
            'smtp_configured': smtp_ready,
            'email_login_enabled': smtp_ready,
        })

    async def telegram_widget(request):
        try:
            body = await request.json()
            actor_id = verify_telegram_widget(body, web_auth.bot_token)
            session = web_auth.create_session(actor_id, 'telegram_widget', user_agent=request.headers.get('User-Agent', ''))
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        except Exception:
            return web.json_response({'error': 'Некорректный запрос авторизации.', 'code': 'invalid_request'}, status=400)
        response = web.json_response({
            'ok': True,
            'actor_id': session['actor_id'],
            'owner_id': session['owner_id'],
            'csrf_token': session['csrf_token'],
        })
        set_session_cookie(response, request, session['token'])
        return response

    async def telegram_widget_callback(request):
        # Redirect flow for the Telegram Login Widget (data-auth-url). Unlike data-onauth,
        # it needs no eval(), so the page CSP can stay without 'unsafe-eval'.
        data = {key: value for key, value in request.query.items()}
        next_path = safe_next(data.pop('next', '/chats'))
        try:
            actor_id = verify_telegram_widget(data, web_auth.bot_token)
            session = web_auth.create_session(actor_id, 'telegram_widget', user_agent=request.headers.get('User-Agent', ''))
        except Exception:
            return web.Response(status=303, headers={'Location': '/login?login_error=1'})
        response = web.Response(status=303, headers={'Location': next_path})
        set_session_cookie(response, request, session['token'])
        return response

    async def telegram_bot_start(request):
        try:
            challenge = web_auth.start_bot_challenge(client_ip(request))
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        bot_name = _bot_username()
        bot_url = f'https://t.me/{bot_name}?start=weblogin_{challenge["token"]}' if bot_name else ''
        return web.json_response({
            'token': challenge['token'],
            'expires_at': challenge['expires_at'],
            'bot_url': bot_url,
            'bot_username': bot_name,
        })

    async def telegram_bot_poll(request):
        token = request.query.get('token', '').strip()
        try:
            result = web_auth.poll_challenge(token, user_agent=request.headers.get('User-Agent', ''))
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        if result['status'] == 'authenticated':
            session = result['session']
            response = web.json_response({
                'status': 'authenticated',
                'actor_id': session['actor_id'],
                'owner_id': session['owner_id'],
                'csrf_token': session['csrf_token'],
            })
            set_session_cookie(response, request, session['token'])
            return response
        return web.json_response(result)

    async def email_login_start(request):
        try:
            body = await request.json()
            result = await web_auth.login_email_start(body.get('email'), ip_key=client_ip(request))
            return web.json_response(result)
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        except Exception:
            return web.json_response({'error': 'Укажи корректный адрес почты.', 'code': 'invalid_request'}, status=400)

    async def email_login_verify(request):
        try:
            body = await request.json()
            session = web_auth.login_email_verify(
                body.get('email'), body.get('code'),
                user_agent=request.headers.get('User-Agent', ''),
            )
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        except Exception:
            return web.json_response({'error': 'Некорректные данные входа.', 'code': 'invalid_request'}, status=400)
        response = web.json_response({
            'ok': True,
            'actor_id': session['actor_id'],
            'owner_id': session['owner_id'],
            'csrf_token': session['csrf_token'],
        })
        set_session_cookie(response, request, session['token'])
        return response

    async def email_bind_start(request):
        try:
            body = await request.json()
            result = await web_auth.bind_email_start(request[OWNER_KEY], body.get('email'))
            return web.json_response(result)
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        except Exception:
            return web.json_response({'error': 'Укажи корректный адрес почты.', 'code': 'invalid_request'}, status=400)

    async def email_bind_verify(request):
        try:
            body = await request.json()
            result = web_auth.bind_email_verify(request[OWNER_KEY], body.get('email'), body.get('code'))
            return web.json_response(result)
        except AuthError as exc:
            return web.json_response({'error': exc.message, 'code': exc.code}, status=exc.status)
        except Exception:
            return web.json_response({'error': 'Некорректные данные подтверждения.', 'code': 'invalid_request'}, status=400)

    async def email_unbind(request):
        web_auth.unbind_email(request[OWNER_KEY])
        return web.json_response({'ok': True})

    async def logout(request):
        web_auth.revoke_session(request.cookies.get(SESSION_COOKIE))
        response = web.json_response({'ok': True})
        clear_session_cookie(response)
        return response

    async def logout_all(request):
        web_auth.revoke_all(request[OWNER_KEY])
        response = web.json_response({'ok': True})
        clear_session_cookie(response)
        return response

    app.router.add_get('/api/auth/me', auth_me)
    app.router.add_post('/api/auth/telegram/widget', telegram_widget)
    app.router.add_get('/api/auth/telegram/widget/callback', telegram_widget_callback)
    app.router.add_post('/api/auth/telegram/start', telegram_bot_start)
    app.router.add_get('/api/auth/telegram/poll', telegram_bot_poll)
    app.router.add_post('/api/auth/email/login/start', email_login_start)
    app.router.add_post('/api/auth/email/login/verify', email_login_verify)
    app.router.add_post('/api/auth/email/bind/start', email_bind_start)
    app.router.add_post('/api/auth/email/bind/verify', email_bind_verify)
    app.router.add_delete('/api/auth/email', email_unbind)
    app.router.add_post('/api/auth/logout', logout)
    app.router.add_post('/api/auth/logout_all', logout_all)
