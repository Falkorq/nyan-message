import type { Period } from '../api/overview';
import { Icon } from './Icon';

export const PERIOD_OPTIONS: { value: Period; label: string }[] = [
  { value: 'today', label: 'Сегодня' },
  { value: '7', label: '7 дней' },
  { value: '30', label: '30 дней' },
  { value: 'all', label: 'Всё время' },
  { value: 'month', label: 'Прошлый месяц' },
];

/**
 * Single M3 filter pill with a native select (same look as the Mini App's
 * "7 дней / 30 дней / ..." chip on phones).
 */
export function MobilePeriodPill({
  value,
  onChange,
  label = 'Период',
  ariaLabel = 'Период списка',
  tone = 'primary',
}: {
  value: Period;
  onChange: (value: Period) => void;
  label?: string;
  ariaLabel?: string;
  tone?: 'primary' | 'secondary';
}) {
  return (
    <label className="m3-period-pill" data-tone={tone} data-m3="period-pill">
      <Icon name="calendar" size={18} />
      <select aria-label={ariaLabel} value={value} onChange={(event) => onChange(event.target.value as Period)}>
        {PERIOD_OPTIONS.map((item) => (
          <option key={item.value} value={item.value}>{item.label}</option>
        ))}
      </select>
      <Icon name="chevron-down" size={16} />
    </label>
  );
}
