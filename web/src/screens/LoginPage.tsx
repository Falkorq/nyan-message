import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { apiFetch, ApiError } from '../api/client';
import { Icon } from '../components/Icon';
import styles from './LoginPage.module.css';

type LoginMethods = {
  bot_username?: string;
  telegram_login_enabled?: boolean;
  smtp_configured?: boolean;
  email_login_enabled?: boolean;
};

type MeResponse = LoginMethods & { authenticated: boolean };

export function sanitizeNext(raw: string | null): string {
  if (!raw) return '/chats';
  if (raw.startsWith('/') && !raw.startsWith('//') && !raw.includes('\\')) return raw;
  return '/chats';
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return 'Не удалось выполнить запрос. Попробуй ещё раз.';
}

export function LoginPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = sanitizeNext(params.get('next'));
  const [tab, setTab] = useState<'telegram' | 'email'>('telegram');
  const [methods, setMethods] = useState<LoginMethods | null>(null);
  const [error, setError] = useState(params.get('login_error') ? 'Не удалось войти через Telegram. Попробуй ещё раз или войди через бота.' : '');
  const [busy, setBusy] = useState(false);
  const [botChallenge, setBotChallenge] = useState<{ token: string; bot_url: string } | null>(null);
  const [botStatus, setBotStatus] = useState('');
  const [email, setEmail] = useState('');
  const [pendingEmail, setPendingEmail] = useState('');
  const [code, setCode] = useState('');
  const widgetSlot = useRef<HTMLDivElement>(null);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (pollTimer.current) clearTimeout(pollTimer.current);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    apiFetch<MeResponse>('/api/auth/me')
      .then((me) => {
        if (cancelled) return;
        if (me.authenticated) {
          navigate(next, { replace: true });
          return;
        }
        setMethods({
          bot_username: me.bot_username,
          telegram_login_enabled: Boolean(me.telegram_login_enabled),
          smtp_configured: Boolean(me.smtp_configured || me.email_login_enabled),
          email_login_enabled: Boolean(me.email_login_enabled),
        });
      })
      .catch((err) => {
        if (!cancelled) setError(errorText(err));
      });
    return () => {
      cancelled = true;
    };
  }, [navigate, next]);

  useEffect(() => {
    const slot = widgetSlot.current;
    if (!slot || !methods?.telegram_login_enabled || !methods.bot_username) return;
    const script = document.createElement('script');
    script.async = true;
    script.src = 'https://telegram.org/js/telegram-widget.js?22';
    script.setAttribute('data-telegram-login', methods.bot_username);
    script.setAttribute('data-size', 'large');
    script.setAttribute('data-radius', '12');
    script.setAttribute('data-request-access', 'write');
    script.setAttribute('data-auth-url', `${window.location.origin}/api/auth/telegram/widget/callback?next=${encodeURIComponent(next)}`);
    slot.replaceChildren(script);
    return () => slot.replaceChildren();
  }, [methods, next]);

  const schedulePoll = (token: string) => {
    const poll = async () => {
      try {
        const res = await apiFetch<{ status: string }>('/api/auth/telegram/poll', { query: { token } });
        if (!alive.current) return;
        if (res.status === 'authenticated') {
          navigate(next, { replace: true });
          return;
        }
        if (res.status === 'denied') {
          setBotStatus('Вход отменён в Telegram.');
          setBusy(false);
          return;
        }
        if (res.status === 'expired' || res.status === 'consumed') {
          setBotStatus('Ссылка устарела. Нажми кнопку выше для новой.');
          setBusy(false);
          return;
        }
        pollTimer.current = setTimeout(poll, 2000);
      } catch (err) {
        if (!alive.current) return;
        setError(errorText(err));
        setBusy(false);
      }
    };
    pollTimer.current = setTimeout(poll, 2000);
  };

  const startBotLogin = async () => {
    if (busy) return;
    if (pollTimer.current) clearTimeout(pollTimer.current);
    setError('');
    setBotStatus('');
    setBusy(true);
    try {
      const data = await apiFetch<{ token: string; bot_url?: string }>('/api/auth/telegram/start', { method: 'POST' });
      if (!data.bot_url) throw new Error('Имя бота не настроено на сервере (BOT_USERNAME).');
      setBotChallenge({ token: data.token, bot_url: data.bot_url });
      setBotStatus('Открой бота и нажми «Подтвердить вход» — эта страница обновится сама.');
      window.open(data.bot_url, '_blank', 'noopener');
      schedulePoll(data.token);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const startEmailLogin = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError('');
    setBusy(true);
    try {
      await apiFetch('/api/auth/email/login/start', { method: 'POST', body: { email: email.trim() } });
      setPendingEmail(email.trim());
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const verifyEmailLogin = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError('');
    setBusy(true);
    try {
      await apiFetch('/api/auth/email/login/verify', { method: 'POST', body: { email: pendingEmail, code: code.trim() } });
      navigate(next, { replace: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const widgetAvailable = Boolean(methods?.telegram_login_enabled && methods.bot_username);
  const emailAvailable = Boolean(methods?.email_login_enabled);

  return (
    <div className={styles.page}>
      <aside className={styles.aside} aria-hidden="true">
        <div className={styles.asideGlow} />
        <div className={styles.asideBrand}>
          <img src="/nyan-icon.webp" alt="" width={40} height={40} />
          <span>Nyan message</span>
        </div>
        <div className={styles.asideBody}>
          <p className={styles.kicker}>Статистика переписок</p>
          <p className={styles.hero}>
            Твои чаты.
            <br />
            В одной спокойной сводке.
          </p>
          <p className={styles.asideText}>
            Сообщения, ритм общения, правки и удаления — без лишнего шума и только для тебя.
          </p>
          <ul className={styles.asideList}>
            <li><span className={styles.listDot} />Сводка по каждому собеседнику и периоду</li>
            <li><span className={styles.listDot} />Архив переписки с историей правок</li>
            <li><span className={styles.listDot} />Карточки итогов в PNG</li>
          </ul>
        </div>
        <p className={styles.asideFoot}>Nyan message · статистика Telegram Business</p>
      </aside>

      <main className={styles.main}>
        <div className={styles.mobileBrand}>
          <img src="/nyan-icon.webp" alt="" width={34} height={34} />
          <span>Nyan message</span>
        </div>
        <div className={styles.card}>
          <h1>Вход</h1>
          <p className={styles.lead}>Войди, чтобы открыть статистику и архив переписки в браузере.</p>

          {error ? (
            <p className={styles.alert} role="alert">{error}</p>
          ) : null}

          <div className={styles.tabs} role="tablist" aria-label="Способ входа">
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'telegram'}
              className={tab === 'telegram' ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => { setTab('telegram'); setError(''); }}
            >
              Telegram
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'email'}
              className={tab === 'email' ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => { setTab('email'); setError(''); }}
            >
              Почта
            </button>
          </div>

          {tab === 'telegram' ? (
            <div role="tabpanel" aria-label="Вход через Telegram" className={styles.panel}>
              {widgetAvailable ? (
                <>
                  <div ref={widgetSlot} className={styles.widgetSlot} />
                  <div className={styles.divider}><span>или</span></div>
                </>
              ) : null}
              <button type="button" className={styles.primaryButton} onClick={startBotLogin} disabled={busy}>
                <Icon name="send" size={18} />
                <span>Войти через бота</span>
              </button>
              {botChallenge ? (
                <div className={styles.challenge} role="status">
                  <p>{botStatus}</p>
                  <a href={botChallenge.bot_url} target="_blank" rel="noopener noreferrer" className={styles.textLink}>
                    Открыть бота ещё раз <Icon name="external" size={14} />
                  </a>
                </div>
              ) : (
                <p className={styles.note}>
                  Бот пришлёт кнопку подтверждения. Войти можно через Telegram-виджет выше или одноразовую ссылку.
                </p>
              )}
            </div>
          ) : (
            <div role="tabpanel" aria-label="Вход по почте" className={styles.panel}>
              {!methods ? (
                <p className={styles.note}>Проверяем доступные способы входа…</p>
              ) : !emailAvailable ? (
                <p className={styles.note}>Вход по почте сейчас недоступен: отправка писем не настроена.</p>
              ) : !pendingEmail ? (
                <form className={styles.form} onSubmit={startEmailLogin}>
                  <label htmlFor="login-email">Почта</label>
                  <input
                    id="login-email"
                    type="email"
                    inputMode="email"
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    required
                  />
                  <button type="submit" className={styles.primaryButton} disabled={busy}>
                    Отправить код
                  </button>
                  <p className={styles.note}>Пришлём шестизначный код. Он действует 10 минут.</p>
                </form>
              ) : (
                <form className={styles.form} onSubmit={verifyEmailLogin}>
                  <p className={styles.sentNote}>Код отправлен на <strong>{pendingEmail}</strong></p>
                  <label htmlFor="login-code">Код из письма</label>
                  <input
                    id="login-code"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    maxLength={6}
                    placeholder="123456"
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    aria-describedby="login-code-hint"
                    autoFocus
                    required
                  />
                  <span id="login-code-hint" className={styles.note}>6 цифр из письма</span>
                  <button type="submit" className={styles.primaryButton} disabled={busy}>
                    Подтвердить
                  </button>
                  <button type="button" className={styles.textButton} onClick={() => { setPendingEmail(''); setCode(''); setError(''); }}>
                    Изменить почту
                  </button>
                </form>
              )}
            </div>
          )}

          <p className={styles.footerNote}>
            Продолжая, ты соглашаешься с <a href="https://nyaaa.moe/terms">условиями</a> и{' '}
            <a href="https://nyaaa.moe/privacy">политикой данных</a>. Вернуться на{' '}
            <a href="https://nyaaa.moe">главную</a>.
          </p>
        </div>
      </main>
    </div>
  );
}
