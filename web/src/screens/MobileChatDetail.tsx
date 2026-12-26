import { useMemo, useState, type RefObject } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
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
} from '../api/detail';
import { Avatar } from '../components/Avatar';
import { Icon } from '../components/Icon';
import { LegacyMobile } from '../components/LegacyMobile';
import { Paywall } from '../components/Paywall';
import { SelectMenu } from '../components/SelectMenu';
import { Sheet } from '../components/Sheet';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { PERIOD_OPTIONS } from '../components/MobilePeriodPill';
import { buildChatCsv, csvFileSummary, downloadCsv } from '../lib/csv';
import { date, duration, fmt, messages, mskDateTime, pct, plural } from '../lib/format';
import { isPinned, readPins, togglePin } from '../lib/pins';
import styles from './MobileChatDetail.module.css';

const SIDE_OPTIONS: { value: DetailSide; label: string }[] = [
  { value: 'both', label: 'Оба автора' },
  { value: 'o', label: 'Ты' },
  { value: 'p', label: 'Собеседник' },
];
const WEEKDAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

export function Coverage({ coverage, fallbackTotal = 0 }: { coverage?: Record<string, unknown>; fallbackTotal?: number }) {
  const c = (coverage || {}) as Record<string, number | boolean | undefined>;
  const total = Number(c.total ?? fallbackTotal);
  const detailed = Number(c.detailed ?? total);
  return (
    <details className="coverage-hint">
      <summary>Показаны сохранённые данные · что это?</summary>
      <div className="coverage-copy">
        <p>В итогах: {fmt(total)}. Подробно сохранено: {fmt(detailed)}.</p>
        <p>Графики и время ответа используют подробную историю. Пропуск данных отличается от нулевой активности.</p>
        {c.partial_period || c.undetailed ? <p>Часть данных сохранена только в итогах. Оценки средних не по всем датам точны.</p> : null}
        {c.recovering ? <p>Идёт восстановление. Данные догрузятся сами.</p> : null}
      </div>
    </details>
  );
}

export function LegacyChart({
  days,
  title,
  onTable,
}: {
  days: { day?: number | string; own?: number | null; peer?: number | null }[];
  title: string;
  onTable: () => void;
}) {
  const [index, setIndex] = useState(Math.max(0, days.length - 1));
  const hasData = days.length > 0 && days.some((d) => d.own != null || d.peer != null);
  if (!hasData) {
    return (
      <article className="panel activity-chart">
        <div className="panel-head"><div><h2>{title}</h2></div></div>
        <div className="empty"><h2>Нет данных</h2><p>Сохранённые итоги пока не содержат сообщений.</p></div>
      </article>
    );
  }
  const width = 340;
  const left = 34;
  const right = 16;
  const top = 14;
  const base = 190;
  const max = Math.max(1, ...days.flatMap((d) => [d.own || 0, d.peer || 0]));
  const x = (i: number) => left + (days.length === 1 ? (width - left - right) / 2 : (i * (width - left - right)) / (days.length - 1));
  const y = (n: number) => base - ((base - top) * n) / max;
  const points = (side: 'own' | 'peer') =>
    days
      .map((d, i) => (d[side] == null ? null : `${x(i)},${y(Number(d[side] || 0))}`))
      .filter(Boolean)
      .join(' ');
  const active = days[Math.min(index, days.length - 1)] || days[0];
  const activeOwn = active.own;
  const activePeer = active.peer;
  const activeTotal = activeOwn == null && activePeer == null ? null : Number(activeOwn || 0) + Number(activePeer || 0);
  return (
    <article className="panel activity-chart">
      <div className="panel-head"><div><h2>{title}</h2></div></div>
      <div className="legend">
        <span className="own"><i /><span>Ты</span></span>
        <span className="peer"><i /><span>Собеседник</span></span>
      </div>
      <svg className="chart-svg" viewBox={`0 0 ${width} 220`} role="img" aria-label="График сообщений по дням">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={width - right} y1={y(max * f)} y2={y(max * f)} className="chart-grid" />
            <text x={0} y={y(max * f) + 4} fill="var(--muted)" fontSize={12}>{fmt(Math.round(max * f))}</text>
          </g>
        ))}
        {(['own', 'peer'] as const).map((side) => {
          const p = points(side);
          if (!p) return null;
          const single = days.filter((d) => d[side] != null).length === 1;
          return single ? (
            <circle key={side} cx={x(days.findIndex((d) => d[side] != null))} cy={y(Number(days.find((d) => d[side] != null)?.[side] || 0))} r={4} fill={side === 'own' ? 'var(--chart-own)' : 'var(--chart-peer)'} />
          ) : (
            <polyline key={side} points={p} fill="none" stroke={side === 'own' ? 'var(--chart-own)' : 'var(--chart-peer)'} strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" />
          );
        })}
        <line x1={x(index)} x2={x(index)} y1={top} y2={base} stroke="var(--muted)" strokeWidth={1} strokeDasharray="4 4" opacity={0.5} />
        {activeOwn != null ? <circle cx={x(index)} cy={y(Number(activeOwn))} r={5} fill="var(--chart-own)" stroke="var(--bg)" strokeWidth={2} /> : null}
        {activePeer != null ? <circle cx={x(index)} cy={y(Number(activePeer))} r={5} fill="var(--chart-peer)" stroke="var(--bg)" strokeWidth={2} /> : null}
      </svg>
      <div className="chart-axis">
        <span>{date(days[0].day)}</span>
        <span>{date(days[Math.floor(days.length / 2)].day)}</span>
        <span>{date(days[days.length - 1].day)}</span>
      </div>
      <label className="chart-control">
        <span className="chart-detail">
          {date(active.day)} · {activeOwn == null && activePeer == null ? 'нет сохранённых данных' : `ты: ${fmt(activeOwn ?? 0)} · собеседник: ${fmt(activePeer ?? 0)} · всего: ${fmt(activeTotal ?? 0)}`}
        </span>
        <input
          type="range"
          min={0}
          max={Math.max(0, days.length - 1)}
          value={Math.min(index, days.length - 1)}
          aria-label="Выбрать день на графике"
          onChange={(event) => setIndex(Number(event.target.value))}
        />
      </label>
      <button className="data-table-action" type="button" onClick={onTable}>Таблица по дням</button>
    </article>
  );
}

export function Bars({ values, labels }: { values: number[]; labels: string[] }) {
  const max = Math.max(1, ...values);
  return (
    <div className="bars">
      {values.map((value, i) => (
        <div key={labels[i]} className="bar" title={`${labels[i]}: ${fmt(value)}`} aria-label={`${labels[i]}: ${fmt(value)}`}>
          <span className="bar-value">{fmt(value)}</span>
          <div className="bar-fill" style={{ height: `${Math.max(2, (106 * value) / max)}px` }} />
          <span className="bar-label">{labels[i]}</span>
        </div>
      ))}
    </div>
  );
}

export function StatRows({ rows }: { rows: [string, string][] }) {
  return (
    <div className="stat-rows">
      {rows.map(([label, value]) => (
        <div key={label} className="stat-row"><span>{label}</span><strong>{value}</strong></div>
      ))}
    </div>
  );
}

export function MobileChatDetail() {
  const { chatId = '' } = useParams();
  const navigate = useNavigate();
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
  const [actionsOpen, setActionsOpen] = useState(false);
  const [tableOpen, setTableOpen] = useState(false);
  const [repliesOpen, setRepliesOpen] = useState(false);
  const [wordsOpen, setWordsOpen] = useState(false);
  const [notice, setNotice] = useState('');

  const query = useChatDetailQuery({ chatId, account, period, side, tab, page });
  const detail = query.data;
  const tabIndicator = useSegmentIndicator(Math.max(0, DETAIL_TABS.findIndex((item) => item.value === tab)));
  const sideIndicator = useSegmentIndicator(Math.max(0, SIDE_OPTIONS.findIndex((item) => item.value === side)));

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

  const pinChat = useMemo(
    () => ({ account_id: account === 'all' ? 0 : Number(account), chat_id: Number(chatId) }),
    [account, chatId],
  );
  const pinned = isPinned(pinChat, pins);

  if (query.error && (query.error as ApiError).status === 403) {
    return <Paywall />;
  }
  if (query.isLoading && !detail) {
    return (
      <LegacyMobile page="chats" inChat>
        <div id="chat-context"><div className="contact-header"><button type="button" className="icon-button back" aria-label="К чатам" onClick={() => navigate('/chats')}><Icon name="arrow-left" size={24} /></button><div className="contact-identity"><h1>Чат</h1></div></div></div>
        <div id="content"><div className="panel"><p className="note">Загрузка…</p></div></div>
      </LegacyMobile>
    );
  }
  if (!detail) {
    return (
      <LegacyMobile page="chats" inChat>
        <div id="chat-context"><div className="contact-header"><button type="button" className="icon-button back" aria-label="К чатам" onClick={() => navigate('/chats')}><Icon name="arrow-left" size={24} /></button><div className="contact-identity"><h1>Чат не найден</h1></div></div></div>
        <div id="content"><div className="panel"><p className="note">Чат недоступен.</p></div></div>
      </LegacyMobile>
    );
  }

  const own = Number(detail.own ?? 0);
  const peer = Number(detail.peer ?? 0);
  const total = own + peer;
  const series = detail.series || [];
  const hours = Array.isArray(detail.hours) ? detail.hours.map(Number) : Array(24).fill(0);
  const weekdays = Array.isArray(detail.weekdays) ? detail.weekdays.map(Number) : [0, 0, 0, 0, 0, 0, 0];
  const hourGroups = [0, 1, 2, 3].map((i) => hours.slice(i * 6, i * 6 + 6).reduce((a, b) => a + b, 0));
  const peak = Math.max(...hours);
  const records = detail.records || {};
  const lengths = detail.lengths || {};
  const media = detail.media || [];
  const mediaValue = (m: { own?: number; peer?: number; total?: number }) => (side === 'o' ? Number(m.own ?? 0) : side === 'p' ? Number(m.peer ?? 0) : Number(m.total ?? 0));
  const selectedMedia = media.filter((m) => mediaValue(m) > 0).sort((a, b) => mediaValue(b) - mediaValue(a));
  const mediaTotal = selectedMedia.reduce((sum, m) => sum + mediaValue(m), 0);
  const durations = detail.durations || {};
  const words = detail.words || [];
  const wordTotal = Number(detail.word_total ?? words.reduce((sum, w) => sum + Number(w.count ?? 0), 0));
  const replies = detail.replies || {};
  const events = detail.events || {};
  const comparison = detail.comparison || {};

  const handleCsv = () => {
    downloadCsv(csvFileSummary(detail), buildChatCsv(detail, periodLabel(period)));
    setNotice('CSV скачан');
    setActionsOpen(false);
  };

  return (
    <LegacyMobile page="chats" inChat>
      <div id="chat-context">
        <div className="contact-header">
          <button type="button" className="icon-button back" aria-label="К чатам" onClick={() => navigate('/chats')}>
            <Icon name="arrow-left" size={24} />
          </button>
          <div className="contact-avatar">
            <Avatar
              chat={{
                chat_id: Number(chatId),
                account_id: detail.avatar_account_id ?? detail.account_ids?.[0] ?? (account === 'all' ? 0 : Number(account)),
                avatar_account_id: detail.avatar_account_id,
                account_ids: detail.account_ids,
              }}
              name={detail.name || 'Чат'}
              size={44}
            />
          </div>
          <div className="contact-identity"><h1>{detail.name || 'Чат'}</h1></div>
          <button type="button" className="icon-button contact-menu" aria-label="Действия с чатом" onClick={() => setActionsOpen(true)}>
            <Icon name="dots" size={24} />
          </button>
        </div>
      </div>

      <div id="content">
        <div className={styles.periodRow}>
          <SelectMenu
            className="period-control"
            ariaLabel="Период"
            value={period}
            options={PERIOD_OPTIONS}
            leadingIcon="calendar"
            onChange={(value) => update({ period: value === '30' ? null : value })}
          />
        </div>

        <div className="detail-navigation" role="tablist" aria-label="Разделы статистики чата" ref={tabIndicator.ref as RefObject<HTMLDivElement>}>
          <span className="segment-indicator" style={tabIndicator.style} aria-hidden="true" />
          {DETAIL_TABS.map((item) => (
            <button
              key={item.value}
              type="button"
              role="tab"
              data-segment
              aria-selected={tab === item.value}
              onClick={() => update({ section: item.value === 'overview' ? null : item.value })}
            >
              {item.label}
            </button>
          ))}
        </div>

        {tab === 'overview' ? (
          <>
            <article className="conversation-summary">
              <div className="conversation-head">
                <div className="conversation-total"><span>Сообщений</span><strong>{fmt(total)}</strong></div>
                <div className="conversation-days"><strong>{fmt(detail.active_days ?? 0)}</strong><span>дней общения</span></div>
              </div>
              <div className="conversation-sides">
                <div className="own"><span>Ты</span><strong>{fmt(own)}</strong><small>{pct(own, total)}</small></div>
                <div className="peer"><span>Собеседник</span><strong>{fmt(peer)}</strong><small>{pct(peer, total)}</small></div>
              </div>
              <div className="conversation-track" role="img" aria-label={`Ты: ${pct(own, total)}, собеседник: ${pct(peer, total)}`}>
                <span style={{ width: `${total ? (100 * own) / total : 0}%` }} />
              </div>
            </article>
            <Coverage coverage={detail.coverage} fallbackTotal={total} />
            <LegacyChart days={series} title="По дням" onTable={() => setTableOpen(true)} />
            <div className="last-message">
              <span>{detail.last ? `Последним написал ${detail.last.side === 'o' ? 'ты' : 'собеседник'}` : 'Нет данных о последнем сообщении'}</span>
              <strong>{detail.last ? mskDateTime(Number(detail.last.sent_at ?? 0)) : '—'}</strong>
            </div>
            <article className="panel">
              <div className="panel-head"><div><h2>Что запомнилось</h2></div></div>
              <StatRows rows={[
                ['Самый активный день', records.day ? `${date(records.day)}: ${fmt(records.day_messages ?? 0)}` : 'Нет данных'],
                ['Дней подряд', fmt(records.streak ?? 0)],
                ['Твоя средняя длина', `${fmt(lengths.o?.mean ?? 0)} символов`],
                ['Длина собеседника', `${fmt(lengths.p?.mean ?? 0)} символов`],
              ]} />
            </article>

            <div className="side-selector" role="group" aria-label="Автор сообщений" ref={sideIndicator.ref as RefObject<HTMLDivElement>}>
              <span className="segment-indicator" style={sideIndicator.style} aria-hidden="true" />
              {SIDE_OPTIONS.map((item) => (
                <button key={item.value} type="button" data-segment aria-pressed={side === item.value} onClick={() => update({ side: item.value === 'both' ? null : item.value })}>
                  {item.label}
                </button>
              ))}
            </div>

            <article className="panel media-panel">
              <div className="panel-head"><div><h2>Медиа по типам</h2><p>Количество и доля у выбранного автора</p></div></div>
              {selectedMedia.length ? (
                <div className="media-grid" role="list" aria-label="Типы медиа">
                  {selectedMedia.map((m) => {
                    const value = mediaValue(m);
                    const ratio = (100 * value) / Math.max(1, mediaTotal);
                    return (
                      <div key={m.kind || m.name} className="media-row" role="listitem">
                        <span className="media-label">{m.name || m.kind || 'Медиа'}</span>
                        <div className="media-amount"><strong>{fmt(value)}</strong><small>{pct(value, mediaTotal)}</small></div>
                        <div className="media-track" role="progressbar" aria-label={m.name || m.kind || 'Медиа'} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio * 10) / 10}>
                          <span style={{ width: `${ratio}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="empty"><h2>Нет медиа</h2><p>За этот период вложений не найдено.</p></div>
              )}
            </article>

            <article className="panel">
              <div className="panel-head"><div><h2>Голосовые и кружочки</h2><p>Известная длительность · подробная история</p></div></div>
              {(side === 'both' ? ['o', 'p'] : [side]).map((key) => {
                const d = durations[key] || {};
                const voice = d.voice || {};
                const note = d.video_note || {};
                return (
                  <div key={key}>
                    <h3>{key === 'o' ? 'Ты' : 'Собеседник'}</h3>
                    <StatRows rows={[
                      ['Голосовые', duration(Number(voice.seconds ?? 0))],
                      ['Кружочки', duration(Number(note.seconds ?? 0))],
                      ['Без длительности', fmt(Number(voice.missing ?? 0) + Number(note.missing ?? 0))],
                    ]} />
                  </div>
                );
              })}
            </article>

            <article className="panel">
              <div className="panel-head"><div><h2>Частые слова</h2><p>{fmt(wordTotal)} слов · {side === 'both' ? 'оба автора' : side === 'o' ? 'твои слова' : 'слова собеседника'}</p></div></div>
              {words.length ? (
                <>
                  <div className="word-chips">
                    {words.slice(0, 12).map((w) => (
                      <button key={String(w.word)} type="button" className="word-chip" onClick={() => setWordsOpen(true)}>
                        <span>{String(w.word)}</span><strong>{fmt(w.count ?? 0)}</strong>
                      </button>
                    ))}
                  </div>
                  <button type="button" onClick={() => setWordsOpen(true)}>Все слова · {fmt(wordTotal)}</button>
                </>
              ) : (
                <div className="empty"><h2>Нет слов</h2><p>За этот период нет сохранённой статистики слов.</p></div>
              )}
            </article>
          </>
        ) : (
          <>
            <article className="panel reply-panel reply-comparison">
              <div className="panel-head"><div><h2>Время ответа</h2><p>Обычно · без пауз дольше 4 часов</p></div></div>
              <div className="reply-values">
                <div><span className="reply-label">Ты</span><strong className="reply-time">{duration(replies.o?.normal?.median ?? null)}</strong></div>
                <div><span className="reply-label">Собеседник</span><strong className="reply-time">{duration(replies.p?.normal?.median ?? null)}</strong></div>
              </div>
              <button className="text-action" type="button" onClick={() => setRepliesOpen(true)}>
                Все показатели ответов <Icon name="chevron-right" size={18} />
              </button>
            </article>
            <Coverage coverage={detail.coverage} fallbackTotal={total} />
            <div className="grid">
              <article className="panel">
                <div className="panel-head"><div><h2>По дням недели</h2><p>Сообщения в каждый день недели · подробная история</p></div></div>
                <Bars values={weekdays} labels={WEEKDAYS} />
              </article>
              <article className="panel">
                <div className="panel-head"><div><h2>Время общения</h2><p>Сообщения по времени суток · МСК</p></div></div>
                <Bars values={hourGroups} labels={['00–06', '06–12', '12–18', '18–24']} />
                <p className="note">{peak ? `Самый активный час: ${String(hours.indexOf(peak)).padStart(2, '0')}:00 · ${messages(peak)}` : 'Пока нет данных по активности по часам.'}</p>
              </article>
            </div>
            <article className="panel">
              <div className="panel-head"><div><h2>По сравнению с прошлым периодом</h2><p>Равные интервалы до текущего времени</p></div></div>
              {comparison.available ? (
                <StatRows rows={[
                  ['Раньше', fmt(comparison.previous ?? 0)],
                  ['Сейчас', fmt(comparison.current ?? 0)],
                  ['Изменение', comparison.percent == null ? '—' : `${(comparison.percent ?? 0) > 0 ? '+' : ''}${comparison.percent}%`],
                ]} />
              ) : (
                <p className="note">{period === 'all' ? 'Выбери 7 или 30 дней для сравнения.' : 'Не хватает подробной истории за предыдущий период.'}</p>
              )}
            </article>
            <div className="grid equal">
              {(['o', 'p'] as const).map((key) => {
                const e = events[key] || {};
                const count = key === 'o' ? own : peer;
                return (
                  <article key={key} className="panel">
                    <div className="panel-head"><div><h2>{key === 'o' ? 'Твои сообщения' : 'Сообщения собеседника'}</h2><p>По дате отправки исходного сообщения</p></div></div>
                    <StatRows rows={[
                      ['Удалено', `${fmt(e.deleted ?? 0)} · ${pct(Number(e.deleted ?? 0), count)}`],
                      ['Сообщений с правками', fmt(e.edited ?? 0)],
                      ['Всего правок', fmt(e.edits ?? 0)],
                    ]} />
                  </article>
                );
              })}
            </div>
            <aside className="info-note">
              <div className="info-copy"><p>Telegram не сообщает, кто удалил сообщение. Удаление отображается по исходному автору сообщения.</p></div>
            </aside>
          </>
        )}
        {notice ? <p className="note" role="status">{notice}</p> : null}
      </div>

      <Sheet open={actionsOpen} onClose={() => setActionsOpen(false)} title="Действия с чатом">
        <div className={styles.sheetActions}>
          <button type="button" onClick={() => { setPins(togglePin(pinChat)); setActionsOpen(false); }}>
            <Icon name="pin" size={20} /><span>{pinned ? 'Открепить' : 'Закрепить'}</span>
          </button>
          <Link to={`/cards?chat=${chatId}&account=${account}`} onClick={() => setActionsOpen(false)}>
            <Icon name="cards" size={20} /><span>Карточка</span>
          </Link>
          <Link to={`/archive/${chatId}?account=${account}`} onClick={() => setActionsOpen(false)}>
            <Icon name="archive" size={20} /><span>Архив</span>
          </Link>
          <button type="button" onClick={handleCsv}>
            <Icon name="download" size={20} /><span>Скачать CSV</span>
          </button>
        </div>
      </Sheet>

      <Sheet open={tableOpen} onClose={() => setTableOpen(false)} title="По дням">
        <div className="table-wrap">
          <table>
            <thead><tr><th>День</th><th>Ты</th><th>Собеседник</th><th>Всего</th></tr></thead>
            <tbody>
              {[...series].reverse().map((row) => (
                <tr key={String(row.day)}>
                  <td>{date(row.day)}</td>
                  <td>{row.own == null ? '—' : fmt(row.own)}</td>
                  <td>{row.peer == null ? '—' : fmt(row.peer)}</td>
                  <td>{row.own == null && row.peer == null ? '—' : fmt(Number(row.own ?? 0) + Number(row.peer ?? 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Sheet>

      <Sheet open={repliesOpen} onClose={() => setRepliesOpen(false)} title="Показатели ответов">
        {(['o', 'p'] as const).map((key) => {
          const r = replies[key] || {};
          return (
            <section key={key} className="detail-group">
              <h3>{key === 'o' ? 'Ты' : 'Собеседник'}</h3>
              <StatRows rows={[
                ['Среднее время', duration(r.normal?.mean ?? null)],
                ['Ответов до 4 часов', fmt(r.normal?.count ?? 0)],
                ['Длинных пауз', fmt(r.long?.count ?? 0)],
                ['Медиана длинной паузы', duration(r.long?.median ?? null)],
                ['Начатых разговоров', fmt(r.starts ?? 0)],
              ]} />
            </section>
          );
        })}
        <p className="note">Считаем от последнего сообщения серии внутри каждого диалога. Обычное время — медиана ответов в пределах четырёх часов.</p>
      </Sheet>

      <Sheet open={wordsOpen} onClose={() => setWordsOpen(false)} title="Частые слова">
        <div className="word-list">
          {words.map((w, i) => (
            <div key={String(w.word)} className="word-item">
              <span className="word-rank">{i + 1}</span><span>{String(w.word)}</span><strong className="word-count">{fmt(w.count ?? 0)}</strong>
            </div>
          ))}
        </div>
        <p className="note">Показано {fmt(words.length)} из {fmt(wordTotal)}</p>
      </Sheet>
    </LegacyMobile>
  );
}
