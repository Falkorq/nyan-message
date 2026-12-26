import { PERIODS, type Period } from '../api/overview';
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
  return (
    <div className={styles.control} role="group" aria-label={label}>
      {PERIODS.map((period) => (
        <button
          key={period.value}
          type="button"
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
