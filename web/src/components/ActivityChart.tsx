import { useMemo, useState } from 'react';
import type { SeriesDay } from '../api/types';
import { date, fmt } from '../lib/format';
import styles from './ActivityChart.module.css';

type Point = { index: number; value: number };

const W = 720;
const H = 240;
const PAD = { left: 44, right: 14, top: 14, bottom: 30 };

function dayLabel(day: SeriesDay): string {
  const raw = day.day ?? day.date;
  if (typeof raw === 'number' || typeof raw === 'string') return date(raw);
  return '';
}

export function ActivityChart({ days, title = 'Активность по дням' }: { days: SeriesDay[]; title?: string }) {
  const [active, setActive] = useState<number | null>(null);
  const rows = useMemo(
    () =>
      (days || []).map((day) => ({
        label: dayLabel(day),
        own: typeof day.own === 'number' ? day.own : null,
        peer: typeof day.peer === 'number' ? day.peer : null,
      })),
    [days],
  );
  const max = useMemo(() => {
    const values = rows.flatMap((row) => [row.own || 0, row.peer || 0]);
    return Math.max(1, ...values);
  }, [rows]);
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const baseY = PAD.top + innerH;
  const stepX = rows.length > 1 ? innerW / (rows.length - 1) : 0;
  const x = (index: number) => PAD.left + (rows.length > 1 ? index * stepX : innerW / 2);
  const y = (value: number) => baseY - (Math.max(0, value) / max) * innerH;

  const segmentsFor = (side: 'own' | 'peer'): Point[][] => {
    const segments: Point[][] = [];
    let current: Point[] = [];
    rows.forEach((row, index) => {
      const value = row[side];
      if (value === null) {
        if (current.length) segments.push(current);
        current = [];
      } else {
        current.push({ index, value });
      }
    });
    if (current.length) segments.push(current);
    return segments;
  };

  const linePath = (points: Point[]) =>
    points.map((point, i) => `${i ? 'L' : 'M'}${x(point.index).toFixed(1)},${y(point.value).toFixed(1)}`).join(' ');
  const areaPath = (points: Point[]) => {
    if (!points.length) return '';
    return `${linePath(points)} L${x(points[points.length - 1].index).toFixed(1)},${baseY} L${x(points[0].index).toFixed(1)},${baseY} Z`;
  };

  const ownSegments = segmentsFor('own');
  const peerSegments = segmentsFor('peer');
  const hasData = rows.some((row) => row.own !== null || row.peer !== null);
  const activeRow = active !== null ? rows[active] : null;
  const totalOwn = rows.reduce((sum, row) => sum + (row.own || 0), 0);
  const totalPeer = rows.reduce((sum, row) => sum + (row.peer || 0), 0);

  const pickIndex = (clientX: number, target: SVGSVGElement) => {
    const rect = target.getBoundingClientRect();
    if (!rect.width || !rows.length) return;
    const ratio = (clientX - rect.left) / rect.width;
    const svgX = ratio * W;
    const index = stepX ? Math.round((svgX - PAD.left) / stepX) : 0;
    setActive(Math.max(0, Math.min(rows.length - 1, index)));
  };

  return (
    <section className={styles.card} aria-label={title}>
      <header className={styles.head}>
        <div>
          <h3>{title}</h3>
          <p className={styles.sub}>Сообщения от тебя и от собеседников</p>
        </div>
        <div className={styles.legend} aria-hidden="true">
          <span><i className={styles.dotOwn} />Ты</span>
          <span><i className={styles.dotPeer} />Собеседник</span>
        </div>
      </header>

      {!hasData ? (
        <div className={styles.empty}>Пока нет данных за этот период</div>
      ) : (
        <div className={styles.chartWrap}>
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className={styles.svg}
            role="img"
            aria-label={`${title}: ты — ${fmt(totalOwn)}, собеседники — ${fmt(totalPeer)}`}
            onPointerMove={(event) => pickIndex(event.clientX, event.currentTarget)}
            onPointerLeave={() => setActive(null)}
          >
            <defs>
              <linearGradient id="nyanOwnFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--chart-own)" stopOpacity="0.22" />
                <stop offset="100%" stopColor="var(--chart-own)" stopOpacity="0.02" />
              </linearGradient>
            </defs>
            {[0, 0.5, 1].map((f) => (
              <g key={f}>
                <line
                  x1={PAD.left}
                  x2={W - PAD.right}
                  y1={y(max * f)}
                  y2={y(max * f)}
                  stroke="var(--chart-grid)"
                  strokeWidth="1"
                />
                <text x={PAD.left - 8} y={y(max * f) + 4} textAnchor="end" fontSize="11" fill="var(--chart-label)">
                  {fmt(Math.round(max * f))}
                </text>
              </g>
            ))}
            {ownSegments.map((points, index) => (
              <path key={`area-${index}`} d={areaPath(points)} fill="url(#nyanOwnFill)" />
            ))}
            {ownSegments.map((points, index) =>
              points.length === 1 ? (
                <circle
                  key={`own-dot-${index}`}
                  cx={x(points[0].index)}
                  cy={y(points[0].value)}
                  r="4.5"
                  fill="var(--chart-own)"
                  stroke="var(--surface)"
                  strokeWidth="2"
                />
              ) : (
                <path
                  key={`own-${index}`}
                  d={linePath(points)}
                  fill="none"
                  stroke="var(--chart-own)"
                  strokeWidth="2.2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              ),
            )}
            {peerSegments.map((points, index) =>
              points.length === 1 ? (
                <circle
                  key={`peer-dot-${index}`}
                  cx={x(points[0].index)}
                  cy={y(points[0].value)}
                  r="4.5"
                  fill="var(--chart-peer)"
                  stroke="var(--surface)"
                  strokeWidth="2"
                />
              ) : (
                <path
                  key={`peer-${index}`}
                  d={linePath(points)}
                  fill="none"
                  stroke="var(--chart-peer)"
                  strokeWidth="2"
                  strokeDasharray="5 4"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              ),
            )}
            {active !== null && activeRow ? (
              <g>
                <line x1={x(active)} x2={x(active)} y1={PAD.top} y2={baseY} stroke="var(--muted)" strokeDasharray="3 3" opacity="0.6" />
                {activeRow.own !== null ? <circle cx={x(active)} cy={y(activeRow.own)} r="4.5" fill="var(--chart-own)" stroke="var(--surface)" strokeWidth="2" /> : null}
                {activeRow.peer !== null ? <circle cx={x(active)} cy={y(activeRow.peer)} r="4.5" fill="var(--chart-peer)" stroke="var(--surface)" strokeWidth="2" /> : null}
              </g>
            ) : null}
            {rows.length ? (
              <>
                <text x={PAD.left} y={H - 8} fontSize="11" fill="var(--chart-label)">{rows[0].label}</text>
                <text x={x(Math.floor((rows.length - 1) / 2))} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--chart-label)">
                  {rows[Math.floor((rows.length - 1) / 2)].label}
                </text>
                <text x={W - PAD.right} y={H - 8} textAnchor="end" fontSize="11" fill="var(--chart-label)">{rows[rows.length - 1].label}</text>
              </>
            ) : null}
          </svg>
          <div className={styles.readout} aria-live="polite">
            {activeRow ? (
              <>
                <strong>{activeRow.label}</strong>
                <span>ты: {activeRow.own === null ? '—' : fmt(activeRow.own)}</span>
                <span>собеседник: {activeRow.peer === null ? '—' : fmt(activeRow.peer)}</span>
              </>
            ) : (
              <span>Наведи на график, чтобы увидеть день</span>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
