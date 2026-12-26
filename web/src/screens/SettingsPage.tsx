import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { apiFetch, apiRaw, ApiError } from '../api/client';
import { useAuth } from '../api/auth';
import { useSharedOverview } from '../api/overview';
import { Icon, type IconName } from '../components/Icon';
import { useTheme, type AccentName, type DensityName, type ThemeName } from '../lib/theme';
import { date, fmt, mskDateTime } from '../lib/format';
import styles from './Settings.module.css';

type PanelKey = 'appearance' | 'notifications' | 'account' | 'subscription' | 'import';

const PANELS: { key: PanelKey; label: string; icon: IconName }[] = [
  { key: 'appearance', label: 'Оформление', icon: 'palette' },
  { key: 'notifications', label: 'Уведомления', icon: 'bell' },
  { key: 'account', label: 'Аккаунт и вход', icon: 'user' },
  { key: 'subscription', label: 'Подписка', icon: 'spark' },
  { key: 'import', label: 'Импорт', icon: 'import' },
];

function isPanel(value: string | undefined): value is PanelKey {
  return Boolean(value && PANELS.some((panel) => panel.key === value));
}

function messageOf(error: unknown, fallback = 'Не удалось выполнить запрос. Попробуй ещё раз.'): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function AppearancePanel() {
  const { prefs, setPref } = useTheme();
  const themes: { value: ThemeName; label: string }[] = [
    { value: 'auto', label: 'Системная' },
    { value: 'light', label: 'Светлая' },
    { value: 'dark', label: 'Тёмная' },
  ];
  const accents: { value: AccentName; label: string }[] = [
    { value: 'violet', label: 'Лаванда' },
    { value: 'ocean', label: 'Океан' },
    { value: 'graphite', label: 'Графит' },
  ];
  const densities: { value: DensityName; label: string }[] = [
    { value: 'comfortable', label: 'Комфортная' },
    { value: 'compact', label: 'Компактная' },
  ];
  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <h2>Тема</h2>
        <p className={styles.note}>Применяется ко всему рабочему пространству и запоминается в этом браузере.</p>
        <div className={styles.segmented} role="group" aria-label="Тема">
          {themes.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={prefs.theme === item.value}
              className={prefs.theme === item.value ? `${styles.seg} ${styles.segActive}` : styles.seg}
              onClick={() => setPref('theme', item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </section>

      <section className={styles.card}>
        <h2>Акцент</h2>
        <div className={styles.segmented} role="group" aria-label="Акцент">
          {accents.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={prefs.accent === item.value}
              className={prefs.accent === item.value ? `${styles.seg} ${styles.segActive}` : styles.seg}
              onClick={() => setPref('accent', item.value)}
            >
              <i className={`${styles.swatch} ${styles[`swatch_${item.value}`]}`} aria-hidden="true" />
              {item.label}
            </button>
          ))}
        </div>
      </section>

      <section className={styles.card}>
        <h2>Плотность</h2>
        <div className={styles.segmented} role="group" aria-label="Плотность">
          {densities.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={prefs.density === item.value}
              className={prefs.density === item.value ? `${styles.seg} ${styles.segActive}` : styles.seg}
              onClick={() => setPref('density', item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </section>

      <section className={styles.card}>
        <label className={styles.switchRow}>
          <span>
            <strong>Показывать аватарки</strong>
            <small>Фотографии собеседников подгружаются через Telegram. Если выключить, останутся инициалы.</small>
          </span>
          <input
            type="checkbox"
            role="switch"
            checked={prefs.avatars}
            onChange={(event) => setPref('avatars', event.target.checked)}
          />
        </label>
      </section>
    </div>
  );
}

type PreferencesResponse = { paused: boolean; edits: boolean; deletions: boolean; peers: boolean; own: boolean };

function NotificationsPanel() {
  const query = useQuery<PreferencesResponse>({
    queryKey: ['preferences'],
    queryFn: ({ signal }) => apiFetch<PreferencesResponse>('/api/preferences', { signal }),
    staleTime: 10_000,
  });
  const [prefs, setPrefs] = useState<PreferencesResponse | null>(query.data ?? null);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (query.data) setPrefs(query.data);
  }, [query.data]);

  const patch = async (patchBody: Partial<PreferencesResponse>, key: string) => {
    if (!prefs || saving) return;
    const previous = prefs;
    setPrefs({ ...prefs, ...patchBody });
    setSaving(key);
    setError('');
    try {
      const next = await apiFetch<PreferencesResponse>('/api/preferences', { method: 'PATCH', body: patchBody });
      setPrefs(next);
    } catch (err) {
      setPrefs(previous);
      setError(messageOf(err, 'Не удалось сохранить настройки уведомлений.'));
    } finally {
      setSaving(null);
    }
  };

  if (query.isLoading && !prefs) return <p className={styles.note} role="status">Загружаем настройки уведомлений…</p>;
  if (query.isError && !prefs) {
    return (
      <div className={styles.card} role="alert">
        <p>{messageOf(query.error, 'Не удалось загрузить настройки уведомлений.')}</p>
        <button type="button" className={styles.secondaryButton} onClick={() => void query.refetch()}>Повторить</button>
      </div>
    );
  }
  if (!prefs) return null;

  const rows: { key: keyof PreferencesResponse; label: string; help: string; checked: boolean; onToggle: () => void }[] = [
    {
      key: 'paused', label: 'Получать уведомления', help: 'Сбор статистики при этом продолжается.',
      checked: !prefs.paused, onToggle: () => void patch({ paused: !prefs.paused ? true : false }, 'enabled'),
    },
    {
      key: 'own', label: 'Мои сообщения', help: 'Собственные сообщения и их изменения.',
      checked: prefs.own, onToggle: () => void patch({ own: !prefs.own }, 'own'),
    },
    {
      key: 'peers', label: 'Сообщения собеседников', help: 'Новые сообщения от собеседников.',
      checked: prefs.peers, onToggle: () => void patch({ peers: !prefs.peers }, 'peers'),
    },
    {
      key: 'edits', label: 'Правки сообщений', help: 'Когда собеседник редактирует сообщение.',
      checked: prefs.edits, onToggle: () => void patch({ edits: !prefs.edits }, 'edits'),
    },
    {
      key: 'deletions', label: 'Удаления сообщений', help: 'Когда сообщение удалено.',
      checked: prefs.deletions, onToggle: () => void patch({ deletions: !prefs.deletions }, 'deletions'),
    },
  ];

  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <h2>Уведомления в Telegram</h2>
        <p className={styles.note}>Настройки общие с ботом: изменения сразу видны и там.</p>
        <div className={styles.switchList}>
          {rows.map((row) => (
            <label key={row.label} className={styles.switchRow}>
              <span>
                <strong>{row.label}</strong>
                <small>{row.help}</small>
              </span>
              <input
                type="checkbox"
                role="switch"
                checked={row.checked}
                disabled={saving !== null}
                onChange={row.onToggle}
              />
            </label>
          ))}
        </div>
        {saving ? <p className={styles.note} role="status">Сохраняем…</p> : null}
        {error ? <p className={styles.error} role="alert">{error}</p> : null}
        {prefs.paused ? <p className={styles.warn}>Уведомления выключены; настройки сохранены и продолжат действовать после включения.</p> : null}
      </section>
    </div>
  );
}

function AccountPanel() {
  const { me, loginMethods, refresh, logout, logoutAll, setEmail } = useAuth();
  const navigate = useNavigate();
  const [email, setEmailInput] = useState('');
  const [pendingEmail, setPendingEmail] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const signOut = async (all: boolean) => {
    setBusy(true);
    setError('');
    try {
      if (all) await logoutAll();
      else await logout();
      navigate('/login', { replace: true });
    } catch (err) {
      setError(messageOf(err, 'Не удалось выйти. Попробуй ещё раз.'));
      setBusy(false);
    }
  };

  const startBind = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await apiFetch('/api/auth/email/bind/start', { method: 'POST', body: { email: email.trim() } });
      setPendingEmail(email.trim());
      setNotice('Код отправлен на почту. Введи его ниже.');
    } catch (err) {
      setError(messageOf(err, 'Не удалось отправить код.'));
    } finally {
      setBusy(false);
    }
  };

  const verifyBind = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await apiFetch('/api/auth/email/bind/verify', { method: 'POST', body: { email: pendingEmail, code: code.trim() } });
      setEmail(pendingEmail);
      setPendingEmail('');
      setCode('');
      setEmailInput('');
      setNotice('Почта привязана. Теперь по ней можно входить в кабинет.');
      try {
        await refresh();
      } catch {
        // the optimistic email update above is enough for this screen
      }
    } catch (err) {
      setError(messageOf(err, 'Не удалось подтвердить почту.'));
    } finally {
      setBusy(false);
    }
  };

  const unbind = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await apiFetch('/api/auth/email', { method: 'DELETE' });
      setEmail(null);
      setNotice('Почта отвязана.');
      try {
        await refresh();
      } catch {
        // ignore refresh failure; state already reflects logout of email
      }
    } catch (err) {
      setError(messageOf(err, 'Не удалось отвязать почту.'));
    } finally {
      setBusy(false);
    }
  };

  const emailAvailable = loginMethods.email_login_enabled || loginMethods.smtp_configured;

  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <h2>Вход в кабинет</h2>
        <p className={styles.note}>
          {me?.email ? `Привязана почта: ${me.email}. По ней можно входить на сайте в браузере.` : emailAvailable ? 'Почта не привязана. Привяжи её, чтобы входить в кабинет по коду из письма.' : 'Привязка почты недоступна: отправка писем не настроена на сервере.'}
        </p>

        {me?.email ? (
          <button type="button" className={styles.secondaryButton} onClick={() => void unbind()} disabled={busy}>
            Отвязать почту
          </button>
        ) : emailAvailable ? (
          pendingEmail ? (
            <div className={styles.form}>
              <label htmlFor="bind-code">Код из письма</label>
              <input
                id="bind-code"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={code}
                onChange={(event) => setCode(event.target.value)}
                placeholder="123456"
              />
              <div className={styles.formActions}>
                <button type="button" className={styles.primaryButton} onClick={() => void verifyBind()} disabled={busy || code.trim().length < 6}>
                  Подтвердить
                </button>
                <button type="button" className={styles.textButton} onClick={() => { setPendingEmail(''); setCode(''); setNotice(''); }}>
                  Изменить почту
                </button>
              </div>
              <p className={styles.note}>Код отправлен на {pendingEmail}</p>
            </div>
          ) : (
            <div className={styles.form}>
              <label htmlFor="bind-email">Почта для входа</label>
              <input
                id="bind-email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(event) => setEmailInput(event.target.value)}
              />
              <button type="button" className={styles.primaryButton} onClick={() => void startBind()} disabled={busy || !email.trim()}>
                Привязать почту
              </button>
            </div>
          )
        ) : null}

        {notice ? <p className={styles.success} role="status">{notice}</p> : null}
        {error ? <p className={styles.error} role="alert">{error}</p> : null}
      </section>

      <section className={styles.card}>
        <h2>Сессии</h2>
        <p className={styles.note}>Выход завершит текущую сессию в этом браузере. «Выйти везде» — на всех устройствах.</p>
        <div className={styles.formActions}>
          <button type="button" className={styles.secondaryButton} onClick={() => void signOut(false)} disabled={busy}>
            <Icon name="logout" size={16} /> Выйти
          </button>
          <button type="button" className={styles.secondaryButton} onClick={() => void signOut(true)} disabled={busy}>
            Выйти на всех устройствах
          </button>
        </div>
      </section>
    </div>
  );
}

type BillingStatus = {
  membership: { plan: 'free' | 'pro'; pro_until: number; complimentary?: boolean };
  price_rub: string;
  price_stars?: number;
  providers?: { id: string; label: string; buyer_amount?: string; currency?: string }[];
  recent_orders?: { id: string; provider: string; amount: string; currency: string; status: string; created_at: number }[];
};

function SubscriptionPanel() {
  const query = useQuery<BillingStatus>({
    queryKey: ['billing-status'],
    queryFn: ({ signal }) => apiFetch<BillingStatus>('/api/billing/status', { signal }),
    staleTime: 10_000,
  });
  if (query.isLoading) return <p className={styles.note} role="status">Загружаем подписку…</p>;
  if (query.isError || !query.data) {
    return (
      <div className={styles.card} role="alert">
        <p>{messageOf(query.error, 'Не удалось загрузить статус подписки.')}</p>
        <button type="button" className={styles.secondaryButton} onClick={() => void query.refetch()}>Повторить</button>
      </div>
    );
  }
  const data = query.data;
  const { membership } = data;
  const pro = membership.plan === 'pro';
  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <span className={pro ? styles.planBadgePro : styles.planBadge}>Nyan {pro ? 'Pro' : 'Free'}</span>
        <h2>{pro ? 'Подписка Pro активна' : 'Базовая версия'}</h2>
        <p className={styles.note}>
          {pro
            ? membership.complimentary
              ? 'Pro активен по complimentary-доступу.'
              : membership.pro_until
                ? `Действует до ${date(membership.pro_until)}.`
                : 'Pro активен.'
            : 'Оформи Pro, чтобы открыть подробную статистику по чатам, архив и карточки.'}
        </p>
        <div className={styles.formActions}>
          <a href="/pay" className={styles.primaryButton}>{pro ? 'Продлить Pro' : 'Оформить Pro'}</a>
          <span className={styles.price}>{data.price_rub} ₽ / 30 дней</span>
        </div>
        {data.providers?.length ? (
          <p className={styles.note}>Способы оплаты: {data.providers.map((item) => `${item.label}${item.buyer_amount ? ` (${item.buyer_amount} ${item.currency || ''})` : ''}`).join(', ')}.</p>
        ) : null}
      </section>

      {data.recent_orders?.length ? (
        <section className={styles.card}>
          <h2>Последние заказы</h2>
          <dl className={styles.rows}>
            {data.recent_orders.slice(0, 5).map((order) => (
              <div key={order.id}>
                <dt>{mskDateTime(order.created_at)} · {order.provider}</dt>
                <dd>{order.amount} {order.currency} · {order.status}</dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
    </div>
  );
}

type ImportPreview = {
  chat_id?: number;
  name?: string;
  messages?: number;
  own?: number;
  peer?: number;
  first_at?: number | null;
  last_at?: number | null;
  media_voice?: number;
  media_photo?: number;
  media_video?: number;
};

type ImportJob = {
  id: string;
  state: 'reading' | 'preview' | 'importing' | 'done' | 'stopped' | 'error';
  account?: number;
  preview?: ImportPreview;
  processed?: number;
  added?: number;
  skipped?: number;
  error?: string;
};

function ImportPanel({ pollMs = 1000 }: { pollMs?: number }) {
  const overviewParams = useMemo(
    () => ({ period: '30' as const, account: '', q: '', sort: 'recent', favorites: false, pins: [], offset: 0, ranking: false }),
    [],
  );
  const overview = useSharedOverview(overviewParams);
  const accounts = overview.data?.accounts || [];
  const free = overview.data?.membership?.plan === 'free';
  const [accountId, setAccountId] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [job, setJob] = useState<ImportJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [proRequired, setProRequired] = useState(false);

  useEffect(() => {
    if (!accountId && accounts.length) setAccountId(String(accounts[0].id));
  }, [accounts, accountId]);

  useEffect(() => {
    let alive = true;
    apiFetch<ImportJob>('/api/import')
      .then((current) => {
        if (alive && current && current.id) setJob(current);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const activeState = job?.state;
  useEffect(() => {
    if (!activeState || !['reading', 'importing'].includes(activeState)) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const next = await apiFetch<ImportJob>('/api/import');
        if (!alive) return;
        if (next && next.id) setJob((previous) => (previous && previous.id === next.id ? next : previous));
        if (next && ['reading', 'importing'].includes(next.state)) timer = setTimeout(tick, pollMs);
      } catch {
        if (alive) timer = setTimeout(tick, pollMs);
      }
    };
    timer = setTimeout(tick, pollMs);
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [job?.id, activeState, pollMs]);

  const upload = async () => {
    if (!file || !accountId || busy) return;
    setBusy(true);
    setError('');
    setProRequired(false);
    try {
      const response = await apiRaw(`/api/import/preview?account=${encodeURIComponent(accountId)}`, {
        method: 'POST',
        form: file,
        headers: { 'Content-Type': 'application/octet-stream' },
      });
      const text = await response.text();
      let data: { error?: string; code?: string } & Partial<ImportJob> = {};
      try {
        data = text ? JSON.parse(text) : {};
      } catch {
        data = { error: text };
      }
      if (!response.ok) {
        if (data.code === 'pro_required') {
          setProRequired(true);
          return;
        }
        throw new Error(data.error || `Не удалось загрузить файл (HTTP ${response.status}).`);
      }
      setJob(data as ImportJob);
    } catch (err) {
      setError(messageOf(err, 'Не удалось загрузить файл экспорта.'));
    } finally {
      setBusy(false);
    }
  };

  const start = async () => {
    if (!job || busy) return;
    setBusy(true);
    setError('');
    try {
      const next = await apiFetch<ImportJob>(`/api/import/${encodeURIComponent(job.id)}/start`, { method: 'POST' });
      setJob(next && next.id ? next : { ...job, state: 'importing' });
    } catch (err) {
      setError(messageOf(err, 'Не удалось начать импорт.'));
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    if (!job || busy) return;
    setBusy(true);
    setError('');
    try {
      await apiFetch(`/api/import/${encodeURIComponent(job.id)}`, { method: 'DELETE' });
      setJob(null);
      setFile(null);
    } catch (err) {
      setError(messageOf(err, 'Не удалось отменить импорт.'));
    } finally {
      setBusy(false);
    }
  };

  if (proRequired || free) {
    return (
      <section className={styles.card}>
        <span className={styles.planBadgePro}>Pro</span>
        <h2>Импорт доступен в Pro</h2>
        <p className={styles.note}>Загрузить экспорт переписки из Telegram можно на подписке Pro.</p>
        <a href="/pay" className={styles.primaryButton}>Оформить Pro</a>
      </section>
    );
  }

  const preview = job?.preview;
  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <h2>Импорт переписки</h2>
        <p className={styles.note}>
          Загрузи JSON-экспорт отдельного личного чата из Telegram Desktop. Файл не покидает сервер Nyan и после проверки
          добавляет сообщения в статистику.
        </p>

        {!job ? (
          <div className={styles.form}>
            <label htmlFor="import-account">Аккаунт</label>
            <select id="import-account" value={accountId} onChange={(event) => setAccountId(event.target.value)} disabled={!accounts.length}>
              {!accounts.length ? <option value="">Загружаем аккаунты…</option> : null}
              {accounts.map((item) => (
                <option key={item.id} value={String(item.id)}>{item.name}</option>
              ))}
            </select>
            <label htmlFor="import-file">Файл экспорта Telegram</label>
            <input
              id="import-file"
              type="file"
              accept=".json,application/json"
              onChange={(event) => setFile(event.target.files?.[0] || null)}
            />
            <button type="button" className={styles.primaryButton} onClick={() => void upload()} disabled={busy || !file || !accountId}>
              {busy ? 'Загружаем…' : 'Загрузить и проверить'}
            </button>
          </div>
        ) : null}

        {job?.state === 'reading' ? (
          <div className={styles.progressBox} role="status">
            <strong>Читаем файл…</strong>
            <p>Проверяем структуру экспорта и отправителей.</p>
            <button type="button" className={styles.secondaryButton} onClick={() => void cancel()} disabled={busy}>Отменить</button>
          </div>
        ) : null}

        {job?.state === 'preview' && preview ? (
          <div className={styles.progressBox}>
            <strong>Экспорт проверен</strong>
            <dl className={styles.rows}>
              <div><dt>Чат</dt><dd>{preview.name || '—'}</dd></div>
              <div><dt>ID чата</dt><dd className="tnum">{preview.chat_id ?? '—'}</dd></div>
              <div><dt>Сообщений</dt><dd className="tnum">{fmt(preview.messages ?? 0)}</dd></div>
              <div><dt>От тебя / от собеседника</dt><dd className="tnum">{fmt(preview.own ?? 0)} / {fmt(preview.peer ?? 0)}</dd></div>
              <div><dt>Период</dt><dd>{preview.first_at ? date(preview.first_at) : '—'} — {preview.last_at ? date(preview.last_at) : '—'}</dd></div>
            </dl>
            <div className={styles.formActions}>
              <button type="button" className={styles.primaryButton} onClick={() => void start()} disabled={busy}>
                {busy ? 'Запускаем…' : 'Начать импорт'}
              </button>
              <button type="button" className={styles.secondaryButton} onClick={() => void cancel()} disabled={busy}>Отменить</button>
            </div>
          </div>
        ) : null}

        {job?.state === 'importing' ? (
          <div className={styles.progressBox} role="status">
            <strong>Импортируем сообщения…</strong>
            <p className="tnum">
              Обработано: {fmt(job.processed ?? 0)} · Добавлено: {fmt(job.added ?? 0)} · Пропущено: {fmt(job.skipped ?? 0)}
            </p>
            <button type="button" className={styles.secondaryButton} onClick={() => void cancel()} disabled={busy}>Отменить</button>
          </div>
        ) : null}

        {job?.state === 'done' ? (
          <div className={styles.successBox} role="status">
            <strong>Импорт завершён</strong>
            <p className="tnum">Добавлено: {fmt(job.added ?? 0)} · Пропущено: {fmt(job.skipped ?? 0)}</p>
            <button type="button" className={styles.secondaryButton} onClick={() => { setJob(null); setFile(null); setError(''); }}>
              Загрузить другой файл
            </button>
          </div>
        ) : null}

        {job && (job.state === 'error' || job.state === 'stopped') ? (
          <div className={styles.errorBox} role="alert">
            <strong>{job.state === 'stopped' ? 'Импорт остановлен' : 'Не удалось завершить импорт'}</strong>
            <p>{job.error || 'Попробуй загрузить файл заново.'}</p>
            <button type="button" className={styles.secondaryButton} onClick={() => { setJob(null); setFile(null); }}>
              Загрузить заново
            </button>
          </div>
        ) : null}

        {error ? <p className={styles.error} role="alert">{error}</p> : null}
      </section>
    </div>
  );
}

export function SettingsPage({ importPollMs = 1000 }: { importPollMs?: number } = {}) {
  const { panel: panelRaw } = useParams();
  const panel: PanelKey = isPanel(panelRaw) ? panelRaw : 'appearance';

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <p className={styles.eyebrow}>Профиль</p>
        <h1>Настройки</h1>
      </header>

      <div className={styles.layout}>
        <nav className={styles.nav} aria-label="Разделы настроек">
          {PANELS.map((item) => (
            <Link
              key={item.key}
              to={`/settings/${item.key}`}
              className={panel === item.key ? `${styles.navLink} ${styles.navLinkActive}` : styles.navLink}
              aria-current={panel === item.key ? 'page' : undefined}
            >
              <Icon name={item.icon} size={17} />
              <span>{item.label}</span>
            </Link>
          ))}
        </nav>

        <div className={styles.panel}>
          {panel === 'appearance' ? <AppearancePanel /> : null}
          {panel === 'notifications' ? <NotificationsPanel /> : null}
          {panel === 'account' ? <AccountPanel /> : null}
          {panel === 'subscription' ? <SubscriptionPanel /> : null}
          {panel === 'import' ? <ImportPanel pollMs={importPollMs} /> : null}
        </div>
      </div>
    </div>
  );
}
