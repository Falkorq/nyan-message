import { useEffect, useState, type RefObject } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '../api/client';
import { DEFAULT_OVERVIEW_PARAMS, useSharedOverview } from '../api/overview';
import { Icon } from '../components/Icon';
import { LegacyMobile } from '../components/LegacyMobile';
import { SelectMenu } from '../components/SelectMenu';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { useTheme, type AccentName, type DensityName, type ThemeName } from '../lib/theme';
import styles from './MobileSettings.module.css';

type Panel = 'notifications' | 'data' | 'appearance';
const PANELS: { value: Panel; label: string }[] = [
  { value: 'notifications', label: 'Уведомления' },
  { value: 'data', label: 'Данные' },
  { value: 'appearance', label: 'Оформление' },
];
type PreferencesResponse = { paused: boolean; edits: boolean; deletions: boolean; peers: boolean; own: boolean };
const PALETTES: { value: AccentName; label: string; swatch: string }[] = [
  { value: 'violet', label: 'Сирень', swatch: 'lavender' },
  { value: 'ocean', label: 'Океан', swatch: 'ocean' },
  { value: 'mint', label: 'Мята', swatch: 'mint' },
  { value: 'rose', label: 'Роза', swatch: 'rose' },
  { value: 'amber', label: 'Янтарь', swatch: 'amber' },
  { value: 'graphite', label: 'Графит', swatch: 'graphite' },
];

function panelFromRoute(raw: string | undefined): Panel {
  if (raw === 'appearance') return 'appearance';
  if (raw === 'notifications' || !raw) return 'notifications';
  return 'data';
}

export function MobileSettings() {
  const { panel: panelRaw } = useParams();
  const routePanel = panelFromRoute(panelRaw);
  const [panel, setPanel] = useState<Panel>(routePanel);
  useEffect(() => setPanel(routePanel), [routePanel]);
  const panelIndicator = useSegmentIndicator(Math.max(0, PANELS.findIndex((item) => item.value === panel)));
  const { prefs, setPref, reset } = useTheme();
  const overview = useSharedOverview({ ...DEFAULT_OVERVIEW_PARAMS });
  const membership = overview.data?.membership;
  const pricing = overview.data?.pricing;
  const pro = membership?.plan === 'pro';

  const query = useQuery<PreferencesResponse>({
    queryKey: ['preferences'],
    queryFn: ({ signal }) => apiFetch<PreferencesResponse>('/api/preferences', { signal }),
    staleTime: 30_000,
  });
  const [prefsState, setPrefsState] = useState<PreferencesResponse | null>(query.data ?? null);
  const [saving, setSaving] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    if (query.data) setPrefsState(query.data);
  }, [query.data]);

  const patch = async (body: Partial<PreferencesResponse>, key: string) => {
    if (!prefsState || saving) return;
    const previous = prefsState;
    setPrefsState({ ...prefsState, ...body });
    setSaving(key);
    setError('');
    try {
      const next = await apiFetch<PreferencesResponse>('/api/preferences', { method: 'PATCH', body });
      setPrefsState(next);
    } catch (err) {
      setPrefsState(previous);
      setError(err instanceof Error ? err.message : 'Не удалось сохранить настройки.');
    } finally {
      setSaving('');
    }
  };

  const toggles: { key: keyof PreferencesResponse; label: string; checked: boolean; onToggle: () => void }[] = prefsState
    ? [
        { key: 'paused', label: 'Получать уведомления', checked: !prefsState.paused, onToggle: () => void patch({ paused: !prefsState.paused }, 'enabled') },
        { key: 'own', label: 'Мои сообщения', checked: prefsState.own, onToggle: () => void patch({ own: !prefsState.own }, 'own') },
        { key: 'peers', label: 'Сообщения собеседников', checked: prefsState.peers, onToggle: () => void patch({ peers: !prefsState.peers }, 'peers') },
        { key: 'edits', label: 'Правки сообщений', checked: prefsState.edits, onToggle: () => void patch({ edits: !prefsState.edits }, 'edits') },
        { key: 'deletions', label: 'Удаления сообщений', checked: prefsState.deletions, onToggle: () => void patch({ deletions: !prefsState.deletions }, 'deletions') },
      ]
    : [];

  return (
    <LegacyMobile page="settings">
      <div className="page-heading">
        <div className="page-title-row">
          <h1>Настройки</h1>
        </div>
      </div>

      <div className="membership-panel">
        <div>
          <strong>{pro ? 'Pro' : 'Free'}</strong>
          <p className="note">{pro ? 'Подробная статистика, архив и карточки.' : 'Подробная статистика, архив и карточки.'}</p>
        </div>
        <Link to="/settings/subscription" className="membership-action">{pro ? 'Подписка' : 'Подписка'}</Link>
      </div>

      <div className="hub-segments" role="group" aria-label="Раздел настроек" ref={panelIndicator.ref as RefObject<HTMLDivElement>}>
        <span className="segment-indicator" style={panelIndicator.style} aria-hidden="true" />
        {PANELS.map((item) => (
          <button key={item.value} type="button" data-segment aria-pressed={panel === item.value} onClick={() => setPanel(item.value)}>
            {item.label}
          </button>
        ))}
      </div>

      {panel === 'notifications' ? (
        <article className="panel">
          <h2>Уведомления</h2>
          {!prefsState ? (
            <p className="note">{query.isError ? 'Не удалось загрузить настройки уведомлений.' : 'Загрузка…'}</p>
          ) : (
            <div>
              {toggles.map((row) => (
                <label key={row.key} className="setting-toggle" htmlFor={`m-notify-${row.key}`}>
                  <span>{row.label}</span>
                  <input
                    id={`m-notify-${row.key}`}
                    type="checkbox"
                    role="switch"
                    checked={row.checked}
                    disabled={Boolean(saving)}
                    onChange={row.onToggle}
                  />
                </label>
              ))}
            </div>
          )}
          {error ? <p className="note" role="alert">{error}</p> : null}
          <p className="note">Будем сообщать о выбранных изменениях. Сохранение сообщений настраивается отдельно в разделе «Данные».</p>
        </article>
      ) : null}

      {panel === 'data' ? (
        <>
          <article className="panel">
            <h2>Данные и подключение</h2>
            <div className={styles.dataActions}>
              <Link to="/settings/import" className={styles.dataLink}><Icon name="import" size={20} /><span>Импорт переписки</span></Link>
              <Link to="/archive" className={styles.dataLink}><Icon name="archive" size={20} /><span>Архив переписки</span></Link>
              <Link to="/info" className={styles.dataLink}><Icon name="info" size={20} /><span>О данных</span></Link>
              <Link to="/settings/account" className={styles.dataLink}><Icon name="user" size={20} /><span>Аккаунт и вход</span></Link>
            </div>
          </article>
          <article className="panel">
            <h2>Подписка</h2>
            <p className="note">{pro ? 'Pro активен. Подробная статистика, архив и карточки доступны.' : 'Сейчас доступен бесплатный режим.'}</p>
            {pricing?.price_rub ? <p className="note">{pricing.price_rub} ₽ / 30 дней · {pricing.price_stars || 199} Stars</p> : null}
            <Link to="/settings/subscription" className={styles.dataLink}><Icon name="spark" size={20} /><span>Управление подпиской</span></Link>
          </article>
        </>
      ) : null}

      {panel === 'appearance' ? (
        <>
          <h2>Оформление</h2>
          <p className="note settings-intro">Оформление сохраняется в этом браузере.</p>
          <fieldset className="settings-group palette-group">
            <legend>Цветовая гамма</legend>
            <div className="palette-options">
              {PALETTES.map((item) => (
                <label key={item.value} className="palette-option">
                  <input
                    type="radio"
                    name="m-palette"
                    value={item.value}
                    checked={prefs.accent === item.value}
                    onChange={() => setPref('accent', item.value)}
                  />
                  <span className={`palette-swatch swatch-${item.swatch}`} aria-hidden="true" />
                  <span>{item.label}</span>
                </label>
              ))}
            </div>
            <p className="note">Цвета применяются к обеим темам.</p>
          </fieldset>
          <div className="settings-group">
            <div className="form-field">
              <span>Тема</span>
              <SelectMenu
                className={styles.select}
                ariaLabel="Тема"
                value={prefs.theme}
                options={[
                  { value: 'auto', label: 'Как в системе' },
                  { value: 'light', label: 'Светлая' },
                  { value: 'dark', label: 'Тёмная' },
                ]}
                onChange={(value) => setPref('theme', value as ThemeName)}
              />
            </div>
            <div className="form-field">
              <span>Плотность списков</span>
              <SelectMenu
                className={styles.select}
                ariaLabel="Плотность списков"
                value={prefs.density}
                options={[
                  { value: 'comfortable', label: 'Комфортная' },
                  { value: 'compact', label: 'Компактная' },
                ]}
                onChange={(value) => setPref('density', value as DensityName)}
              />
            </div>
          </div>
          <div className="settings-group">
            <label className="setting-toggle" htmlFor="m-setting-avatars">
              <span>Фото собеседников</span>
              <input
                id="m-setting-avatars"
                type="checkbox"
                role="switch"
                checked={prefs.avatars}
                onChange={(event) => setPref('avatars', event.target.checked)}
              />
            </label>
          </div>
          <button type="button" className="appearance-reset" onClick={reset}>Сбросить настройки внешнего вида</button>
        </>
      ) : null}
    </LegacyMobile>
  );
}
