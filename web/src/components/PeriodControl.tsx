import type { RefObject } from 'react';
import { PERIODS, type Period } from '../api/overview';
import { useSegmentIndicator } from './SegmentedIndicator';
import styles from './PeriodControl.module.css';

export function PeriodControl({
  value,
  onChange,
  label = 'Период',
}: {
  value: Period;
  onChange: (period: Period) => void;
  label?: string;
}) {
  const activeIndex = Math.max(0, PERIODS.findIndex((period) => period.value === value));
  const indicator = useSegmentIndicator(activeIndex);
  return (
    <div
      className={styles.control}
      role="group"
      aria-label={label}
      ref={indicator.ref as RefObject<HTMLDivElement>}
    >
      <span className={`segment-indicator ${styles.indicator}`} style={indicator.style} aria-hidden="true" />
      {PERIODS.map((period) => (
        <button
          key={period.value}
          type="button"
          data-segment
          aria-pressed={value === period.value}
          className={value === period.value ? `${styles.option} ${styles.active}` : styles.option}
          onClick={() => onChange(period.value)}
        >
          {period.label}
        </button>
      ))}
    </div>
  );
}
