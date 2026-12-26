import { useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { useSearchParams } from 'react-router-dom';
import { apiFetch, apiRaw } from '../api/client';
import { isPeriod, useSharedOverview, type Period } from '../api/overview';
import type { Account, ChatRow, Pricing } from '../api/types';
import { PeriodControl } from '../components/PeriodControl';
import { MobilePeriodPill } from '../components/MobilePeriodPill';
import { SelectMenu } from '../components/SelectMenu';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { Icon } from '../components/Icon';
import { Paywall } from '../components/Paywall';
import { plural } from '../lib/format';
import styles from './CardsPage.module.css';

type Template = 'summary' | 'top';
type CardStyle = 'dark' | 'light';
type Palette = 'lavender' | 'ocean' | 'mint' | 'rose' | 'amber' | 'graphite';
type Metric = 'messages' | 'peer_messages' | 'voice' | 'voice_seconds' | 'deleted' | 'own_deleted';

const PALETTES: { value: Palette; label: string }[] = [
  { value: 'lavender', label: 'Лаванда' },
  { value: 'ocean', label: 'Океан' },
  { value: 'mint', label: 'Мята' },
  { value: 'rose', label: 'Роза' },
  { value: 'amber', label: 'Янтарь' },
  { value: 'graphite', label: 'Графит' },
];

const METRICS: { value: Metric; label: string }[] = [
  { value: 'messages', label: 'Все сообщения' },
  { value: 'peer_messages', label: 'От собеседника' },
  { value: 'voice', label: 'Голосовые' },
  { value: 'voice_seconds', label: 'Длительность голосовых' },
  { value: 'deleted', label: 'Удаления у собеседника' },
  { value: 'own_deleted', label: 'Твои удаления' },
];

function errorMessage(value: unknown): string {
  if (value && typeof value === 'object' && 'message' in value) return String((value as { message: string }).message);
  return 'Не удалось выполнить запрос. Попробуй ещё раз.';
}

export function CardsPage({ retryMs = 2000 }: { retryMs?: number } = {}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const periodRaw = searchParams.get('period');
  const period: Period = isPeriod(periodRaw) ? periodRaw : '30';
  const account = searchParams.get('account') || 'all';
  const chatParam = searchParams.get('chat') || '';
  const [template, setTemplate] = useState<Template>('summary');
  const templateIndicator = useSegmentIndicator(template === 'summary' ? 0 : 1);
  const [style, setStyle] = useState<CardStyle>('dark');
  const [palette, setPalette] = useState<Palette>('lavender');
  const [title, setTitle] = useState('Мои переписки');
  const [metric, setMetric] = useState<Metric>('messages');
  const [hideNames, setHideNames] = useState(false);
  const [hideAvatars, setHideAvatars] = useState(false);
  const [chat, setChat] = useState(chatParam);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [proRequired, setProRequired] = useState(false);
  const [previewUrl, setPreviewUrl] = useState('');
  const [token, setToken] = useState('');
  const [fileName, setFileName] = useState('nyan-card.png');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const alive = useRef(true);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    setChat(chatParam);
  }, [chatParam]);

  useEffect(() => {
    setToken('');
    setPreviewUrl('');
    setSent(false);
    setStatus('');
  }, [template, style, palette, title, hideNames, hideAvatars, period, account, chat, metric]);

  const overviewParams = useMemo(
    () => ({
      period,
      account: account === 'all' ? '' : account,
      q: '',
      sort: 'recent',
      favorites: false,
      pins: [],
      offset: 0,
      ranking: false,
    }),
    [period, account],
  );
  const overview = useSharedOverview(overviewParams);
  const accounts = (overview.data?.accounts || []) as Account[];
  const chats = (overview.data?.chats || []) as ChatRow[];

  if (proRequired || overview.data?.membership?.plan === 'free') {
    return (
      <Paywall
        title="Карточки доступны в Pro"
        note="Итоги переписки в PNG с твоими цифрами и топом собеседников открываются по подписке."
        pricing={overview.data?.pricing as Partial<Pricing> | undefined}
      />
    );
  }

  const update = (key: string, value: string | null) => {
    setSearchParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value === null || value === '') next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };

  const sleep = (ms: number, signal: AbortSignal) =>
    new Promise<void>((resolve, reject) => {
      if (ms <= 0) {
        resolve();
        return;
      }
      const timer = setTimeout(resolve, ms);
      signal.addEventListener('abort', () => {
        clearTimeout(timer);
        reject(new DOMException('Aborted', 'AbortError'));
      }, { once: true });
    });

  const createCard = async () => {
    if (busy) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setError('');
    setStatus('Готовим карточку…');
    setSent(false);
    setToken('');
    const config = {
      template,
      title,
      style,
      palette,
      hide_names: hideNames,
      hide_avatars: hideAvatars,
    };
    const query = new URLSearchParams({
      period,
      account,
      metric: template === 'summary' ? 'messages' : metric,
      chat: chat || '',
    });
    try {
      let attempts = 0;
      while (true) {
        if (++attempts > 60) throw new Error('Создание заняло слишком много времени. Попробуй ещё раз.');
        const response = await apiRaw('/api/cards/preview?' + query.toString(), {
          method: 'POST',
          body: config,
          signal: controller.signal,
        });
        if (response.status === 429) {
          const retry = Number(response.headers.get('Retry-After') || 1);
          if (alive.current) setStatus('Обновляем карточку…');
          await sleep(Math.max(1, retry) * 1000, controller.signal);
          continue;
        }
        if (response.status === 202) {
          let progress: { state?: string; loaded?: number; total?: number } = {};
          try {
            progress = await response.json();
          } catch {
            progress = {};
          }
          if (progress.state !== 'loading_avatars') throw new Error('Не удалось подтвердить загрузку фотографий.');
          if (alive.current) setStatus(`Загружаем аватарки: ${progress.loaded ?? 0} из ${progress.total ?? 0}…`);
          await sleep(retryMs, controller.signal);
          continue;
        }
        if (!response.ok) {
          let data: { error?: string; code?: string } = {};
          try {
            data = await response.json();
          } catch {
            data = {};
          }
          if (data.code === 'pro_required') {
            if (alive.current) setProRequired(true);
            return;
          }
          throw new Error(data.error || `Не удалось создать карточку (HTTP ${response.status}).`);
        }
        const contentType = response.headers.get('content-type') || '';
        if (!contentType.startsWith('image/png')) throw new Error('Сервис вернул неверный формат изображения.');
        const blob = await response.blob();
        if (!alive.current) return;
        const nextToken = response.headers.get('X-Card-Token') || '';
        const missing = Number(response.headers.get('X-Card-Missing-Avatars') || 0);
        const failed = Number(response.headers.get('X-Card-Failed-Avatars') || 0);
        const url = URL.createObjectURL(blob);
        setPreviewUrl((previous) => {
          if (previous) URL.revokeObjectURL(previous);
          return url;
        });
        setToken(nextToken);
        setFileName(`nyan-${template}-${period}.png`);
        setStatus(
          failed
            ? `Без фото: ${failed}`
            : missing
              ? `Без фото: ${missing}`
              : 'Готово',
        );
        break;
      }
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      if (alive.current) {
        setError(errorMessage(err));
        setStatus('');
      }
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  const download = () => {
    if (!previewUrl) return;
    const link = document.createElement('a');
    link.href = previewUrl;
    link.download = fileName;
    document.body.append(link);
    link.click();
    link.remove();
  };

  const sendToBot = async () => {
    if (!token || sending) return;
    setSending(true);
    setError('');
    try {
      await apiFetch('/api/cards/send', { method: 'POST', body: { token } });
      if (alive.current) setSent(true);
      if (alive.current) setStatus('Отправлено');
    } catch (err) {
      if (alive.current) setError(errorMessage(err));
    } finally {
      if (alive.current) setSending(false);
    }
  };

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <h1>Карточки</h1>
      </header>

      <div className={styles.layout}>
        <section className={styles.controls} aria-label="Настройки карточки">
          <div className={styles.field}>
            <span className={styles.label}>Шаблон</span>
            <div
              className={styles.segmented}
              role="group"
              aria-label="Шаблон карточки"
              ref={templateIndicator.ref as RefObject<HTMLDivElement>}
            >
              <span className={`segment-indicator ${styles.segIndicator}`} style={templateIndicator.style} aria-hidden="true" />
              <button type="button" data-segment aria-pressed={template === 'summary'} className={template === 'summary' ? `${styles.seg} ${styles.segActive}` : styles.seg} onClick={() => setTemplate('summary')}>
                Итоги
              </button>
              <button type="button" data-segment aria-pressed={template === 'top'} className={template === 'top' ? `${styles.seg} ${styles.segActive}` : styles.seg} onClick={() => setTemplate('top')}>
                Топ собеседников
              </button>
            </div>
          </div>

          <label className={styles.field}>
            <span className={styles.label}>Заголовок</span>
            <input
              className={styles.input}
              type="text"
              value={title}
              maxLength={60}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Мои переписки"
            />
          </label>

          <div className={styles.row}>
            <div className={styles.field}>
              <span className={styles.label}>Стиль</span>
              <SelectMenu
                className={styles.select}
                ariaLabel="Стиль"
                value={style}
                options={[
                  { value: 'dark', label: 'Тёмный' },
                  { value: 'light', label: 'Светлый' },
                ]}
                onChange={(value) => setStyle(value as CardStyle)}
              />
            </div>
            <div className={styles.field}>
              <span className={styles.label}>Палитра</span>
              <SelectMenu
                className={styles.select}
                ariaLabel="Палитра"
                value={palette}
                options={PALETTES}
                onChange={(value) => setPalette(value as Palette)}
              />
            </div>
          </div>

          <div className={styles.field}>
            <span className={styles.label}>Период</span>
            <div className={styles.periodWrap}>
              <PeriodControl value={period} onChange={(value) => update('period', value === '30' ? null : value)} />
            </div>
            <div className={styles.mobilePeriod}>
              <MobilePeriodPill
                value={period}
                onChange={(value) => update('period', value === '30' ? null : value)}
                ariaLabel="Период карточки"
              />
            </div>
          </div>

          <div className={styles.row}>
            {accounts.length > 1 ? (
              <div className={styles.field}>
                <span className={styles.label}>Аккаунт</span>
                <SelectMenu
                  className={styles.select}
                  ariaLabel="Аккаунт"
                  value={account}
                  options={[
                    { value: 'all', label: 'Все аккаунты' },
                    ...accounts.map((item) => ({ value: String(item.id), label: item.name })),
                  ]}
                  onChange={(value) => {
                    setChat('');
                    update('account', value === 'all' ? null : value);
                  }}
                />
              </div>
            ) : null}
            <div className={styles.field}>
              <span className={styles.label}>Чат</span>
              <SelectMenu
                className={styles.select}
                ariaLabel="Чат для карточки"
                value={chat}
                options={[
                  { value: '', label: 'Все чаты' },
                  ...chats.map((item) => ({
                    value: String(item.chat_id),
                    label: String(item.display_name || item.username || item.chat_id),
                  })),
                ]}
                onChange={(value) => {
                  setChat(value);
                  update('chat', value || null);
                }}
              />
            </div>
          </div>

          {template === 'top' ? (
            <div className={styles.field}>
              <span className={styles.label}>Показатель</span>
              <SelectMenu
                className={styles.select}
                ariaLabel="Показатель"
                value={metric}
                options={METRICS}
                onChange={(value) => setMetric(value as Metric)}
              />
            </div>
          ) : null}

          <fieldset className={styles.privacy}>
            <legend>Приватность</legend>
            <label className={styles.check}>
              <input type="checkbox" checked={hideNames} onChange={(event) => setHideNames(event.target.checked)} />
              <span>Скрыть имена</span>
            </label>
            <label className={styles.check}>
              <input type="checkbox" checked={hideAvatars} onChange={(event) => setHideAvatars(event.target.checked)} />
              <span>Скрыть аватарки</span>
            </label>
          </fieldset>

          <button type="button" className={styles.primaryButton} onClick={() => void createCard()} disabled={busy}>
            {busy ? 'Создание…' : 'Создать карточку'}
          </button>
          {error ? <p className={styles.error} role="alert">{error}</p> : null}
        </section>

        <section className={styles.previewPane} aria-label="Предпросмотр карточки">
          <div className={styles.previewFrame}>
            {previewUrl ? (
              <img className={styles.previewImage} src={previewUrl} alt="Предпросмотр карточки" />
            ) : (
              <div className={styles.placeholder}>
                <Icon name="image" size={38} />
                <p>Нет карточки</p>
              </div>
            )}
          </div>
          {status ? <p className={styles.status} role="status" aria-live="polite">{status}</p> : null}
          {previewUrl ? (
            <div className={styles.actions}>
              <button type="button" className={styles.secondaryButton} onClick={download}>
                <Icon name="download" size={16} />
                <span>Скачать PNG</span>
              </button>
              <button type="button" className={styles.secondaryButton} onClick={() => void sendToBot()} disabled={!token || sending || sent}>
                <Icon name="send" size={16} />
                <span>{sent ? 'Отправлено' : sending ? 'Отправка…' : 'Отправить в бота'}</span>
              </button>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}
