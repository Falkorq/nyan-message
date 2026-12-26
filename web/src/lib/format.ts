export function fmt(n: number | string | null | undefined): string {
  return Number(n ?? 0).toLocaleString('ru-RU');
}

export function plural(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(Number(n));
  const mod100 = abs % 100;
  const mod10 = abs % 10;
  if (mod100 >= 11 && mod100 <= 14) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

export function messages(n: number | string | null | undefined): string {
  const value = Number(n ?? 0);
  return `${fmt(value)} ${plural(value, 'сообщение', 'сообщения', 'сообщений')}`;
}

export function pct(n: number, total: number): string {
  return total ? `${Math.round((100 * n) / total)}%` : '0%';
}

export function date(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === 0 || value === '') return 'нет данных';
  const parsed = typeof value === 'number' ? new Date(value * 1000) : new Date(`${value}T12:00:00+03:00`);
  if (Number.isNaN(parsed.getTime())) return 'нет данных';
  return parsed.toLocaleDateString('ru-RU', { timeZone: 'Europe/Moscow', day: 'numeric', month: 'short' });
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return 'нет данных';
  if (seconds < 60) return `${Math.round(seconds)} с`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} мин`;
  if (seconds < 86400) {
    return `${(seconds / 3600).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} ч`;
  }
  return `${(seconds / 86400).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} дн`;
}

export function mskDay(ts: number): string {
  return date(ts);
}

export function mskDateTime(ts: number): string {
  return new Date(ts * 1000).toLocaleString('ru-RU', {
    timeZone: 'Europe/Moscow',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function mskLongDate(ts: number): string {
  return new Date(ts * 1000).toLocaleDateString('ru-RU', {
    timeZone: 'Europe/Moscow',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}
