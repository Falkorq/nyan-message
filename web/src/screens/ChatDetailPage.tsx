import { useMemo, useState, type ReactNode, type RefObject } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { isPeriod, periodLabel, type Period } from '../api/overview';
import {
  DETAIL_TABS,
  isDetailSide,
  isDetailTab,
  useChatDetailQuery,
  type ChatDetail,
  type DetailSide,
  type DetailTab,
  type HistogramSummary,
} from '../api/detail';
import { Avatar } from '../components/Avatar';
import { Icon } from '../components/Icon';
import { ActivityChart } from '../components/ActivityChart';
import { PeriodControl } from '../components/PeriodControl';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { MobilePeriodPill } from '../components/MobilePeriodPill';
import { buildChatCsv, csvFileSummary, downloadCsv } from '../lib/csv';
import { Paywall } from '../components/Paywall';
import { useIsMobile } from '../components/LegacyMobile';
import { MobileChatDetail } from './MobileChatDetail';
import { isPinned, readPins, togglePin } from '../lib/pins';
import { date, duration, fmt, mskDateTime, pct } from '../lib/format';
import styles from './ChatDetailPage.module.css';

const SIDE_OPTIONS: { value: DetailSide; label: string }[] = [
  { value: 'both', label: 'Оба автора' },
  { value: 'o', label: 'Ты' },
  { value: 'p', label: 'Собеседник' },
];

const WEEKDAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

function Panel({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className={styles.panel}>
      <header className={styles.panelHead}>
        <h3>{title}</h3>
        {note ? <span>{note}</span> : null}
      </header>
      {children}
    </section>
  );
}

function Rows({ rows }: { rows: [string, string][] }) {
  return (
    <dl className={styles.rows}>
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className="tnum">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function histogramValue(hist: HistogramSummary | undefined, key: 'median' | 'mean' | 'count'): string {
  const value = hist?.[key];
  if (value === null || value === undefined) return '—';
  if (key === 'count') return fmt(Number(value));
  return key === 'median' ? duration(Number(value)) : duration(Number(value));
}

function RepliesPanel({ detail }: { detail: ChatDetail }) {
  const sides: { key: 'o' | 'p'; label: string }[] = [
    { key: 'o', label: 'Ты' },
    { key: 'p', label: 'Собеседник' },
  ];
  return (
    <Panel title="Время ответа">
      <div className={styles.replyGrid}>
        {sides.map(({ key, label }) => {
          const r = detail.replies?.[key];
          return (
            <div key={key} className={styles.replyCard}>
              <span className={styles.replyLabel}>{label}</span>
              <strong className={`${styles.replyTime} tnum`}>{histogramValue(r?.normal, 'median')}</strong>
              <Rows
                rows={[
                  ['Среднее время', histogramValue(r?.normal, 'mean')],
                  ['Ответов до 4 часов', histogramValue(r?.normal, 'count')],
                  ['Длинных пауз', histogramValue(r?.long, 'count')],
                  ['Медиана длинной паузы', histogramValue(r?.long, 'median')],
                  ['Начатых разговоров', fmt(r?.starts ?? 0)],
                ]}
              />
            </div>
          );
        })}
      </div>
    </Panel>
  );
}

function Bars({ values, labels, title }: { values: number[]; labels: string[]; title: string }) {
  const max = Math.max(1, ...values.map((value) => Number(value) || 0));
  return (
    <div className={styles.bars} role="img" aria-label={title}>
      {values.map((value, index) => (
        <div key={labels[index]} className={styles.barCol} title={`${labels[index]}: ${fmt(value)}`}>
          <span className={styles.barTrack}>
            <span className={styles.barFill} style={{ height: `${Math.round((100 * (Number(value) || 0)) / max)}%` }} />
          </span>
          <span className={styles.barLabel}>{labels[index]}</span>
        </div>
      ))}
    </div>
  );
}

function OverviewTab({ detail }: { detail: ChatDetail }) {
  const own = Number(detail.own ?? 0);
  const peer = Number(detail.peer ?? 0);
  const total = own + peer;
  const records = detail.records || {};
  const lengths = detail.lengths || {};
  const media = detail.media || [];
  const series = detail.series || [];
  const coverage = detail.coverage || {};
  return (
    <>
      <section className={styles.hero} aria-label="Итоги чата">
        <div className={styles.heroMain}>
          <span className={styles.heroLabel}>Сообщений</span>
          <strong className={`${styles.heroValue} tnum`}>{fmt(total)}</strong>
          <span className={styles.heroSub}>Дней: {fmt(detail.active_days ?? 0)}</span>
        </div>
        <div className={styles.heroSides}>
          <div className={styles.sideStat}>
            <span>Ты</span>
            <strong className="tnum">{fmt(own)}</strong>
            <small>{pct(own, total)}</small>
          </div>
          <div className={styles.sideStat}>
            <span>Собеседник</span>
            <strong className="tnum">{fmt(peer)}</strong>
            <small>{pct(peer, total)}</small>
          </div>
        </div>
        <div
          className={styles.splitTrack}
          role="img"
          aria-label={`Ты: ${pct(own, total)}, собеседник: ${pct(peer, total)}`}
        >
          <span className={styles.splitFill} style={{ width: `${total ? (100 * own) / total : 0}%` }} />
        </div>
      </section>

      {coverage.undetailed ? (
        <p className={styles.infoNote}>Без деталей: {fmt(coverage.undetailed)}</p>
      ) : null}

      <ActivityChart days={series} title="Сообщения по дням" />

      <div className={styles.grid2}>
        <Panel title="Рекорды">
          <Rows
            rows={[
              ['Активный день', records.day ? `${date(records.day)}: ${fmt(records.day_messages ?? 0)}` : 'Нет данных'],
              ['Серия дней', fmt(records.streak ?? 0)],
              ['Средняя длина — ты', `${fmt(lengths.o?.mean ?? 0)} символов`],
              ['Средняя длина — собеседник', `${fmt(lengths.p?.mean ?? 0)} символов`],
            ]}
          />
        </Panel>

        <Panel title="Медиа">
          {media.length ? (
            <Rows
              rows={media.slice(0, 8).map((item) => [item.name || item.kind || 'Медиа', `${fmt(item.own ?? 0)} / ${fmt(item.peer ?? 0)}`])}
            />
          ) : (
            <p className={styles.emptyPanel}>Нет вложений</p>
          )}
        </Panel>
      </div>

      {detail.last ? (
        <p className={styles.lastRow}>
          <span>Последнее сообщение</span>
          <strong className="tnum">{detail.last.side === 'o' ? 'Ты' : 'Собеседник'} · {mskDateTime(Number(detail.last.sent_at ?? 0))}</strong>
        </p>
      ) : null}

      {detail.words?.length ? (
        <Panel title="Частые слова">
          <ul className={styles.wordCloud}>
            {detail.words.slice(0, 24).map((word) => (
              <li key={String(word.word)}>
                <span>{String(word.word)}</span>
                <b className="tnum">{fmt(word.count ?? 0)}</b>
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}

      {series.length ? (
        <details className={styles.details}>
          <summary>По дням</summary>
          <div className={styles.tableWrap}>
            <table>
              <thead>
                <tr><th>День</th><th>Ты</th><th>Собеседник</th><th>Всего</th></tr>
              </thead>
              <tbody>
                {[...series].reverse().map((row) => {
                  const ownValue = typeof row.own === 'number' ? row.own : null;
                  const peerValue = typeof row.peer === 'number' ? row.peer : null;
                  return (
                    <tr key={String(row.day ?? row.date)}>
                      <td>{date((row.day ?? row.date) as number | string | undefined)}</td>
                      <td className="tnum">{ownValue === null ? '—' : fmt(ownValue)}</td>
                      <td className="tnum">{peerValue === null ? '—' : fmt(peerValue)}</td>
                      <td className="tnum">{ownValue === null && peerValue === null ? '—' : fmt((ownValue ?? 0) + (peerValue ?? 0))}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
    </>
  );
}

function ActivityTab({ detail, period }: { detail: ChatDetail; period: Period }) {
  const weekdays = Array.isArray(detail.weekdays) ? detail.weekdays.map(Number) : [0, 0, 0, 0, 0, 0, 0];
  const hours = Array.isArray(detail.hours) ? detail.hours.map(Number) : Array(24).fill(0);
  const comparison = detail.comparison || {};
  const events = detail.events || {};
  const own = Number(detail.own ?? 0);
  const peer = Number(detail.peer ?? 0);
  return (
    <>
      <RepliesPanel detail={detail} />
      <div className={styles.grid2}>
        <Panel title="По дням недели">
          <Bars values={weekdays} labels={WEEKDAYS} title="Активность по дням недели" />
        </Panel>
        <Panel title="По часам (МСК)">
          <Bars values={hours} labels={Array.from({ length: 24 }, (_, i) => (i % 3 === 0 ? String(i) : ''))} title="Активность по часам" />
        </Panel>
      </div>

      <Panel title="Сравнение с прошлым периодом">
        {comparison.available ? (
          <Rows
            rows={[
              ['Раньше', fmt(comparison.previous ?? 0)],
              ['Сейчас', fmt(comparison.current ?? 0)],
              ['Изменение', comparison.percent === null || comparison.percent === undefined ? '—' : `${(comparison.percent ?? 0) > 0 ? '+' : ''}${comparison.percent}%`],
            ]}
          />
        ) : (
          <p className={styles.emptyPanel}>Нет данных</p>
        )}
      </Panel>

      {detail.imported_messages ? (
        <p className={styles.infoNote}>Импортировано: {fmt(detail.imported_messages)}</p>
      ) : null}

      <div className={styles.grid2}>
        {(['o', 'p'] as const).map((key) => {
          const label = key === 'o' ? 'Твои сообщения' : 'Сообщения собеседника';
          const e = events[key] || {};
          const count = key === 'o' ? own : peer;
          return (
            <Panel key={key} title={label}>
              <Rows
                rows={[
                  ['Удалено', `${fmt(e.deleted ?? 0)} · ${pct(Number(e.deleted ?? 0), count)}`],
                  ['Сообщений с правками', fmt(e.edited ?? 0)],
                  ['Всего правок', fmt(e.edits ?? 0)],
                ]}
              />
            </Panel>
          );
        })}
      </div>
    </>
  );
}

function DesktopChatDetail() {
  const { chatId = '' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const account = searchParams.get('account') || 'all';
  const periodRaw = searchParams.get('period');
  const period: Period = isPeriod(periodRaw) ? periodRaw : '30';
  const sideRaw = searchParams.get('side');
  const side: DetailSide = isDetailSide(sideRaw) ? sideRaw : 'both';
  const tabRaw = searchParams.get('section');
  const tab: DetailTab = isDetailTab(tabRaw) ? tabRaw : 'overview';
  const page = Math.max(0, Number(searchParams.get('page') || 0) || 0);
  const [pins, setPins] = useState<string[]>(() => readPins());
  const [notice, setNotice] = useState('');

  const query = useChatDetailQuery({ chatId, account, period, side, tab, page });
  const detail = query.data;
  const tabIndicator = useSegmentIndicator(Math.max(0, DETAIL_TABS.findIndex((item) => item.value === tab)));
  const sideIndicator = useSegmentIndicator(Math.max(0, SIDE_OPTIONS.findIndex((item) => item.value === side)));

  const update = (patch: Record<string, string | null>) => {
    setSearchParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        for (const [key, value] of Object.entries(patch)) {
          if (value === null || value === '') next.delete(key);
          else next.set(key, value);
        }
        if (!('page' in patch)) next.delete('page');
        return next;
      },
      { replace: true },
    );
  };

  const pinChat = useMemo(
    () => ({
      account_id: account === 'all' ? 0 : Number(account),
      chat_id: Number(chatId),
      account_ids: detail?.account_ids,
      avatar_account_id: detail?.avatar_account_id,
    }),
    [account, chatId, detail?.account_ids, detail?.avatar_account_id],
  );
  const pinned = detail ? isPinned(pinChat, pins) : false;

  const error = query.error as ApiError | null;
  if (query.isError && !detail) {
    if (error?.status === 404 || error?.code === 'chat_unavailable') {
      return (
        <div className={styles.stateWrap}>
          <h1>Чат не найден</h1>
          <p>Возможно, он был удалён или недоступен для выбранного аккаунта.</p>
          <Link to="/chats" className={styles.primaryLink}>Вернуться к чатам</Link>
        </div>
      );
    }
    if (error?.status === 403 || error?.code === 'pro_required') {
      return <Paywall note="Подробная статистика по чатам открывается после оформления подписки." />;
    }
    return (
      <div className={styles.stateWrap}>
        <h1>Не удалось открыть чат</h1>
        <p>{error?.message || 'Сервис временно недоступен.'}</p>
        <button type="button" className={styles.primaryLink} onClick={() => void query.refetch()}>Повторить</button>
      </div>
    );
  }

  const handleDownloadCsv = () => {
    if (!detail) return;
    downloadCsv(csvFileSummary(detail), buildChatCsv(detail, periodLabel(period)));
    setNotice('CSV скачан');
  };

  return (
    <div className={styles.page}>
      <div className={styles.topRow}>
        <Link to="/chats" className={styles.back}>
          <Icon name="arrow-left" size={18} />
          <span>К чатам</span>
        </Link>
        <div className={styles.actions}>
          <button
            type="button"
            className={pinned ? `${styles.action} ${styles.actionActive}` : styles.action}
            aria-pressed={pinned}
            onClick={() => setPins(togglePin(pinChat))}
            disabled={!detail}
          >
            <Icon name="pin" size={16} />
            <span>{pinned ? 'Закреплён' : 'Закрепить'}</span>
          </button>
          <Link to={`/cards?chat=${chatId}&account=${account}`} className={styles.action}>
            <Icon name="cards" size={16} />
            <span>Карточка</span>
          </Link>
          <Link to={`/archive/${chatId}?account=${account}`} className={styles.action}>
            <Icon name="archive" size={16} />
            <span>Архив</span>
          </Link>
          <button type="button" className={styles.action} onClick={handleDownloadCsv} disabled={!detail}>
            <Icon name="download" size={16} />
            <span>Скачать CSV</span>
          </button>
        </div>
      </div>

      <header className={styles.identity}>
        <Avatar
          chat={{
            chat_id: Number(chatId),
            account_id: detail?.avatar_account_id ?? detail?.account_ids?.[0] ?? (account === 'all' ? 0 : Number(account)),
            avatar_account_id: detail?.avatar_account_id,
            account_ids: detail?.account_ids,
          }}
          name={detail?.name || 'Чат'}
          size={56}
        />
        <div className={styles.identityText}>
          <h1>{detail?.name || 'Чат'}</h1>
          <p>
            {detail?.username ? `@${detail.username}` : ''}
            {detail?.username && detail?.account_name ? ' · ' : ''}
            {detail?.account_name || ''}
          </p>
        </div>
      </header>

      <div className={styles.toolbar}>
        <div
          className={styles.tabs}
          role="tablist"
          aria-label="Разделы статистики чата"
          ref={tabIndicator.ref as RefObject<HTMLDivElement>}
        >
          <span className={`segment-indicator ${styles.tabIndicator}`} style={tabIndicator.style} aria-hidden="true" />
          {DETAIL_TABS.map((item) => (
            <button
              key={item.value}
              type="button"
              role="tab"
              data-segment
              aria-selected={tab === item.value}
              className={tab === item.value ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => update({ section: item.value === 'overview' ? null : item.value })}
            >
              {item.label}
            </button>
          ))}
        </div>
        <div className={styles.controls}>
          <span className={styles.controlLabel}>Период</span>
          <div className={styles.periodWrap}>
            <PeriodControl value={period} onChange={(value) => update({ period: value === '30' ? null : value })} />
          </div>
          <div className={styles.mobilePeriod}>
            <MobilePeriodPill
              value={period}
              onChange={(value) => update({ period: value === '30' ? null : value })}
              ariaLabel="Период чата"
            />
          </div>
          <span className={styles.controlLabel}>Автор</span>
          <div
            className={styles.sideControl}
            role="group"
            aria-label="Автор сообщений"
            ref={sideIndicator.ref as RefObject<HTMLDivElement>}
          >
            <span className={`segment-indicator ${styles.sideIndicator}`} style={sideIndicator.style} aria-hidden="true" />
            {SIDE_OPTIONS.map((item) => (
              <button
                key={item.value}
                type="button"
                data-segment
                aria-pressed={side === item.value}
                className={side === item.value ? `${styles.sideOption} ${styles.sideActive}` : styles.sideOption}
                onClick={() => update({ side: item.value === 'both' ? null : item.value })}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {notice ? <p className={styles.notice} role="status" aria-live="polite">{notice}</p> : null}

      {query.isLoading && !detail ? (
        <div className={styles.loading} role="status" aria-label="Загружаем статистику чата">
          <span className={styles.skeletonHero} />
          <span className={styles.skeletonBlock} />
        </div>
      ) : detail ? (
        <div className={styles.body}>
          {query.isError ? (
            <p className={styles.inlineError} role="alert">Не удалось обновить данные. Показаны последние загруженные. <button type="button" onClick={() => void query.refetch()}>Повторить</button></p>
          ) : null}
          {tab === 'overview' ? <OverviewTab detail={detail} /> : <ActivityTab detail={detail} period={period} />}
        </div>
      ) : null}
    </div>
  );
}

export function ChatDetailPage() {
  const mobile = useIsMobile();
  return mobile ? <MobileChatDetail /> : <DesktopChatDetail />;
}
