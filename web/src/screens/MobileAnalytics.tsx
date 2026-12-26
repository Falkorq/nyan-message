import { useMemo, useState, type RefObject } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { isPeriod, periodLabel, useOverviewQuery, type Period } from '../api/overview';
import type { ChatRow, OverviewResponse } from '../api/types';
import { Avatar } from '../components/Avatar';
import { Icon } from '../components/Icon';
import { LegacyMobile } from '../components/LegacyMobile';
import { MobileMore } from '../components/MobileMore';
import { Paywall } from '../components/Paywall';
import { SelectMenu } from '../components/SelectMenu';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { PERIOD_OPTIONS } from '../components/MobilePeriodPill';
import { chatHref } from '../features/chats/ChatRow';
import { duration, fmt, messages, pct, plural } from '../lib/format';
import { Bars, Coverage, LegacyChart, StatRows } from './MobileChatDetail';
import styles from './MobileAnalytics.module.css';

type View = 'summary' | 'mine' | 'rankings';
const VIEWS: { value: View; label: string }[] = [
  { value: 'summary', label: 'Общая сводка' },
  { value: 'mine', label: 'Твои цифры' },
  { value: 'rankings', label: 'Рейтинги' },
];
const RANKS: { value: string; label: string }[] = [
  { value: 'total_messages', label: 'По сообщениям' },
  { value: 'peer_messages', label: 'От собеседника' },
  { value: 'voice', label: 'Голосовые' },
  { value: 'voice_seconds', label: 'Длительность' },
  { value: 'deleted', label: 'Удаления' },
  { value: 'own_deleted', label: 'Твои удаления' },
];
const WEEKDAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

function isView(value: string | null): value is View {
  return value === 'summary' || value === 'mine' || value === 'rankings';
}

function isRank(value: string | null): value is string {
  return Boolean(value && RANKS.some((item) => item.value === value));
}

function insightText(data: OverviewResponse, mine: boolean, period: Period): string {
  const lines: string[] = [];
  const c = (mine ? (data as Record<string, unknown>).mine_comparison : data.comparison) as
    | { available?: boolean; percent?: number | null }
    | undefined;
  if (c?.available && typeof c.percent === 'number' && Number.isFinite(c.percent)) {
    const label = period === '7' ? 'за прошлую неделю' : 'к прошлому периоду';
    if (c.percent === 0) {
      lines.push(mine ? `Ты писал столько же, сколько ${label}.` : `Ты писал столько же сообщений, сколько ${label}.`);
    } else {
      lines.push(`${mine ? 'Ты писал' : 'Ты писал сообщений'} на ${Math.abs(c.percent).toLocaleString('ru-RU')}% ${c.percent > 0 ? 'больше' : 'меньше'}, чем ${label}.`);
    }
  }
  const summary = data.summary;
  if (mine) {
    if (summary?.messages) lines.push(`Твои сообщения — ${pct(summary.own, summary.messages)} всего общения.`);
  } else {
    const hours = (Array.isArray((data as Record<string, unknown>).hours) ? ((data as Record<string, unknown>).hours as number[]) : []).map(Number);
    const total = hours.reduce((a, b) => a + b, 0);
    const night = hours.slice(0, 6).reduce((a, b) => a + b, 0);
    if (total && night / total >= 0.25) lines.push(`Почти треть общения: ${pct(night, total)} сообщений между 00:00 и 06:00.`);
    else if (total) {
      const peak = Math.max(...hours);
      lines.push(`Самый активный час — ${String(hours.indexOf(peak)).padStart(2, '0')}:00.`);
    }
  }
  return lines.slice(0, 2).join(' ');
}

function Kpis({ items }: { items: [string, string, string][] }) {
  return (
    <div className="kpis">
      {items.map(([value, label, note], index) => (
        <div key={label} className={index === 0 ? 'kpi featured' : 'kpi'}>
          <p className="kpi-label">{label}</p>
          <strong>{value}</strong>
          <small>{note || '\u00a0'}</small>
        </div>
      ))}
    </div>
  );
}

function RankBadge({ chat, metric }: { chat: ChatRow; metric: string }) {
  const rankings = (chat as unknown as { rankings?: Record<string, { position?: number; state?: string; change?: number }> }).rankings;
  const rank = rankings?.[metric];
  if (!rank?.position) return null;
  return (
    <span className="rank-badge">
      <span className="rank-position">#{rank.position}</span>
      {rank.state === 'up' ? <span className="rank-movement up">↑{rank.change}</span> : null}
      {rank.state === 'down' ? <span className="rank-movement down">↓{Math.abs(rank.change || 0)}</span> : null}
      {rank.state === 'new' ? <span className="rank-movement new">NEW</span> : null}
    </span>
  );
}

export function MobileAnalytics() {
  const [searchParams, setSearchParams] = useSearchParams();
  const periodRaw = searchParams.get('period');
  const period: Period = isPeriod(periodRaw) ? periodRaw : '30';
  const account = searchParams.get('account') || '';
  const viewRaw = searchParams.get('view');
  const view: View = isView(viewRaw) ? viewRaw : 'summary';
  const rankRaw = searchParams.get('rank');
  const rank = isRank(rankRaw) ? rankRaw : 'total_messages';
  const [visible, setVisible] = useState(10);
  const viewIndicator = useSegmentIndicator(Math.max(0, VIEWS.findIndex((item) => item.value === view)));

  const query = useOverviewQuery({ period, account, q: '', sort: 'recent', favorites: false, pins: [], offset: 0, ranking: true });
  const data = query.data;

  const update = (patch: Record<string, string | null>) => {
    setSearchParams((previous) => {
      const next = new URLSearchParams(previous);
      for (const [key, value] of Object.entries(patch)) {
        if (value === null || value === '') next.delete(key);
        else next.set(key, value);
      }
      return next;
    }, { replace: true });
  };

  const week = useMemo(() => {
    const out = Array(7).fill(0) as number[];
    for (const day of data?.days || []) {
      const raw = day.day ?? day.date;
      if (!raw) continue;
      const parsed = new Date(typeof raw === 'number' ? raw * 1000 : `${raw}T12:00:00+03:00`);
      if (Number.isNaN(parsed.getTime())) continue;
      const index = (parsed.getUTCDay() + 6) % 7;
      out[index] += Number(day.own || 0) + Number(day.peer || 0);
    }
    return out;
  }, [data?.days]);

  if (query.error && (query.error as ApiError).status === 403) return <Paywall />;

  const header = (
    <>
      <div className={styles.head}>
        <h1>Аналитика</h1>
      </div>
      <div className={styles.actions}>
        <SelectMenu
          className="period-control"
          ariaLabel="Период аналитики"
          value={period}
          options={PERIOD_OPTIONS}
          leadingIcon="calendar"
          onChange={(value) => update({ period: value === '30' ? null : value })}
        />
        <Link to="/cards" className={styles.cardAction}><Icon name="image" size={18} />Карточка</Link>
        <MobileMore />
      </div>
      <div className="hub-segments" role="group" aria-label="Раздел аналитики" ref={viewIndicator.ref as RefObject<HTMLDivElement>}>
        <span className="segment-indicator" style={viewIndicator.style} aria-hidden="true" />
        {VIEWS.map((item) => (
          <button
            key={item.value}
            type="button"
            data-segment
            aria-pressed={view === item.value}
            onClick={() => update({ view: item.value === 'summary' ? null : item.value })}
          >
            {item.label}
          </button>
        ))}
      </div>
    </>
  );

  if (!data) {
    return (
      <LegacyMobile page="analytics">
        {header}
        <div className="analytics-content">
          <div className="panel"><p className="note">{query.isError ? 'Не удалось загрузить аналитику. Попробуй ещё раз.' : 'Загрузка…'}</p></div>
        </div>
      </LegacyMobile>
    );
  }

  const summary = data.summary || { messages: 0, own: 0, peer: 0, chats: 0 };
  const media = ((data as Record<string, unknown>).media_summary || {}) as Record<string, number>;
  const mine = ((data as Record<string, unknown>).mine || {}) as Record<string, number>;
  const hours = (Array.isArray((data as Record<string, unknown>).hours) ? ((data as Record<string, unknown>).hours as number[]) : Array(24).fill(0)).map(Number);
  const hourGroups = [0, 1, 2, 3].map((i) => hours.slice(i * 6, i * 6 + 6).reduce((a, b) => a + b, 0));
  const peak = Math.max(...hours);
  const days = data.days || data.series || [];
  const chats = [...(data.chats || [])].sort((a, b) => Number((b as unknown as Record<string, number>)[rank] || 0) - Number((a as unknown as Record<string, number>)[rank] || 0));
  const rankComparison = ((data as Record<string, unknown>).rank_comparison || {}) as { available?: boolean; previous_start?: string; previous_end?: string; partial?: boolean };
  const rankNote = period === 'all'
    ? 'За всё время предыдущего периода для сравнения нет.'
    : !rankComparison.available
      ? `За прошлый период (${rankComparison.previous_start || '—'} — ${rankComparison.previous_end || '—'}) нет сохранённых сообщений.`
      : `Сравнение с прошлым периодом ${rankComparison.previous_start || ''} — ${rankComparison.previous_end || ''}. Позиции считаются по этому показателю.${rankComparison.partial ? ' Есть неполные данные.' : ''}`;

  return (
    <LegacyMobile page="analytics">
      {header}
      <div className="analytics-content" role="region" aria-label={VIEWS.find((item) => item.value === view)?.label}>
        {view === 'summary' ? (
          <>
            <article className="panel analytics-hero">
              <div className="panel-head"><div><h2>Твоё общение</h2></div></div>
              <strong className="hero-number">{fmt(summary.messages)}</strong>
              <p className="note">{plural(summary.messages, 'сообщение', 'сообщения', 'сообщений')} за выбранный период</p>
              <div className="split-track" role="img" aria-label={`От тебя ${pct(summary.own, summary.messages)}, от собеседников ${pct(summary.peer, summary.messages)}`}>
                <span style={{ width: `${summary.messages ? (100 * summary.own) / summary.messages : 0}%` }} />
              </div>
              <div className="hero-balance">
                <p className="balance-caption">Ты {pct(summary.own, summary.messages)} · Собеседники {pct(summary.peer, summary.messages)}</p>
                <Link to="/cards" className="hero-card-action">Создать карточку <Icon name="arrow-right" size={16} /></Link>
              </div>
              {insightText(data, false, period) ? <p className="stat-insight">{insightText(data, false, period)}</p> : null}
            </article>
            <LegacyChart days={days} title="Общение по дням" onTable={() => undefined} />
            <Kpis items={[
              [fmt(summary.chats), 'Активных чатов', ''],
              [fmt(media.voice || 0), 'Голосовых', duration(media.voice_seconds || 0)],
              [fmt((media.video_note || 0) + (media.video || 0)), 'Кружочков и видео', `${fmt(media.video_note || 0)} кружочков · ${fmt(media.video || 0)} видео`],
              [fmt((media.edits || 0) + (media.deleted || 0)), 'Правок и удалений', `${fmt(media.edits || 0)} ${plural(media.edits || 0, 'правка', 'правки', 'правок')} · ${fmt(media.deleted || 0)} ${plural(media.deleted || 0, 'удаление', 'удаления', 'удалений')}`],
            ]} />
            <Coverage coverage={data.coverage} fallbackTotal={summary.messages} />
            <article className="panel">
              <div className="panel-head"><div><h2>Время общения</h2><p>Сообщения по времени суток · МСК</p></div></div>
              <Bars values={hourGroups} labels={['00–06', '06–12', '12–18', '18–24']} />
              <p className="note">{peak ? `Самый активный час: ${String(hours.indexOf(peak)).padStart(2, '0')}:00 · ${messages(peak)}` : 'Пока нет данных по активности по часам.'}</p>
            </article>
            <article className="panel">
              <div className="panel-head"><div><h2>По дням недели</h2><p>Сообщения по дням недели · сохранённая история</p></div></div>
              <Bars values={week} labels={WEEKDAYS} />
            </article>
          </>
        ) : null}

        {view === 'mine' ? (
          <>
            {insightText(data, true, period) ? <p className="stat-insight">{insightText(data, true, period)}</p> : null}
            <Kpis items={[
              [fmt(summary.own), 'Твоих сообщений', ''],
              [fmt(mine.starts || 0), 'Начатых разговоров', 'После паузы больше 4 часов'],
              [fmt(mine.length_mean || 0), 'Средняя длина', 'Символов в сообщении'],
              [duration(mine.voice_seconds || 0), 'Голосом', `${fmt(mine.voice || 0)} ${plural(mine.voice || 0, 'голосовое', 'голосовых', 'голосовых')}`],
            ]} />
            <article className="panel">
              <div className="panel-head"><div><h2>Твои сообщения</h2></div></div>
              <StatRows rows={[
                ['Редактирований', fmt(mine.edits || 0)],
                ['Удалений', fmt(mine.deleted || 0)],
                ['Голосовых без длительности', fmt(mine.voice_missing || 0)],
              ]} />
            </article>
            <Coverage coverage={data.coverage} fallbackTotal={summary.messages} />
          </>
        ) : null}

        {view === 'rankings' ? (
          <>
            <div className={styles.rankBar}>
              <span className="metric-label">Показатель:</span>
              <SelectMenu
                className="choice-trigger compact-trigger"
                ariaLabel="Показатель рейтинга"
                value={rank}
                options={RANKS}
                onChange={(value) => { setVisible(10); update({ rank: value === 'total_messages' ? null : value }); }}
              />
            </div>
            <p className="note rank-comparison">{rankNote}</p>
            <div className="list ranking-list" id="ranking-list">
              {chats.slice(0, visible).map((chat, index) => {
                const name = chat.display_name || (chat.username ? `@${chat.username}` : String(chat.chat_id));
                const value = Number((chat as unknown as Record<string, number>)[rank] || 0);
                return (
                  <Link key={`${chat.account_id}:${chat.chat_id}`} to={chatHref(chat)} className={`chat-row ranked-row${index < 3 ? ` podium-${index + 1}` : ''}`}>
                    <span className="avatar tone-0">{Array.from(name)[0]?.toUpperCase() || '?'}</span>
                    <span className="chat-copy"><span className="chat-name">{name}</span></span>
                    <span className="chat-value">
                      <strong>{rank === 'voice_seconds' ? duration(value) : fmt(value)}</strong>
                      <small>{['total_messages', 'peer_messages'].includes(rank) ? plural(value, 'сообщение', 'сообщения', 'сообщений') : rank === 'voice' ? plural(value, 'голосовое', 'голосовых', 'голосовых') : rank === 'voice_seconds' ? 'длительность' : plural(value, 'удаление', 'удаления', 'удалений')}</small>
                    </span>
                    <RankBadge chat={chat} metric={rank} />
                  </Link>
                );
              })}
            </div>
            {chats.length > visible ? (
              <button type="button" className="list-more" onClick={() => setVisible((value) => value + 10)}>
                Ещё собеседники <Icon name="chevron-down" size={18} />
              </button>
            ) : null}
          </>
        ) : null}
      </div>
    </LegacyMobile>
  );
}
