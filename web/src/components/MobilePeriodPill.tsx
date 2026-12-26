import type { Period } from '../api/overview';
import { SelectMenu } from './SelectMenu';

export const PERIOD_OPTIONS: { value: Period; label: string }[] = [
  { value: 'today', label: 'Сегодня' },
  { value: '7', label: '7 дней' },
  { value: '30', label: '30 дней' },
  { value: 'all', label: 'Всё время' },
  { value: 'month', label: 'Прошлый месяц' },
];

/**
 * Single M3 filter pill with a themed Material dropdown (same look as the Mini
 * App's "7 дней / 30 дней / ..." chip on phones).
 */
export function MobilePeriodPill({
  value,
  onChange,
  ariaLabel = 'Период списка',
}: {
  value: Period;
  onChange: (value: Period) => void;
  ariaLabel?: string;
}) {
  return (
    <SelectMenu
      className="m3-period-pill"
      ariaLabel={ariaLabel}
      value={value}
      options={PERIOD_OPTIONS}
      leadingIcon="calendar"
      onChange={(next) => onChange(next as Period)}
    />
  );
}
