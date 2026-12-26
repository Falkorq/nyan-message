import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../api/auth';
import { apiFetch, ApiError } from '../api/client';
import { Icon } from '../components/Icon';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import styles from './LoginPage.module.css';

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
  const { me, loading: authLoading, loginMethods, refresh } = useAuth();
  const methods = authLoading ? null : loginMethods;
  const [tab, setTab] = useState<'telegram' | 'email'>('telegram');
  const tabIndicator = useSegmentIndicator(tab === 'telegram' ? 0 : 1);
  const [error, setError] = useState(params.get('login_error') ? 'Ошибка входа через Telegram' : '');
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
    if (!authLoading && me?.authenticated) navigate(next, { replace: true });
  }, [authLoading, me?.authenticated, navigate, next]);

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
          // Update the shared AuthProvider before navigating: RequireAuth reads
          // its state, and without this refresh it would bounce straight back
          // to /login, remount this page and loop on /api/auth/me (screen flicker).
          try {
            await refresh();
          } catch (err) {
            if (!alive.current) return;
            setError(errorText(err));
            setBusy(false);
            return;
          }
          if (!alive.current) return;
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
      setBotStatus('Подтверди вход в боте.');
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
      await refresh();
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
          <p className={styles.hero}>Nyan message</p>
          <p className={styles.kicker}>Статистика переписки</p>
        </div>
      </aside>

      <main className={styles.main}>
        <div className={styles.mobileBrand}>
          <img src="/nyan-icon.webp" alt="" width={34} height={34} />
          <span>Nyan message</span>
        </div>
        <div className={styles.card}>
          <h1>Вход</h1>

          {error ? (
            <p className={styles.alert} role="alert">{error}</p>
          ) : null}

          <div
            className={styles.tabs}
            role="tablist"
            aria-label="Способ входа"
            ref={tabIndicator.ref as RefObject<HTMLDivElement>}
          >
            <span className={`segment-indicator ${styles.tabIndicator}`} style={tabIndicator.style} aria-hidden="true" />
            <button
              type="button"
              role="tab"
              data-segment
              aria-selected={tab === 'telegram'}
              className={tab === 'telegram' ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => { setTab('telegram'); setError(''); }}
            >
              Telegram
            </button>
            <button
              type="button"
              role="tab"
              data-segment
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
                    Открыть бота <Icon name="external" size={14} />
                  </a>
                </div>
              ) : null}
            </div>
          ) : (
            <div role="tabpanel" aria-label="Вход по почте" className={styles.panel}>
              {!methods ? (
                <p className={styles.note} role="status">Загрузка…</p>
              ) : !emailAvailable ? (
                <p className={styles.note}>Вход по почте недоступен</p>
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
                    autoFocus
                    required
                  />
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

          <nav className={styles.footerNote} aria-label="Документы">
            <a href="https://nyaaa.moe/terms">Условия</a>
            <a href="https://nyaaa.moe/privacy">Конфиденциальность</a>
            <a href="https://nyaaa.moe">nyaaa.moe</a>
          </nav>
        </div>
      </main>
    </div>
  );
}
