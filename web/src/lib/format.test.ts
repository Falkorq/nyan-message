import { describe, expect, it } from 'vitest';
import { date, duration, fmt, messages, mskDateTime, mskDay, pct, plural } from './format';

const norm = (value: string) => value.replace(/\u00a0/g, ' ');

describe('format helpers', () => {
  it('formats numbers and Russian plurals', () => {
    expect(norm(fmt(12345))).toBe('12 345');
    expect(fmt(null)).toBe('0');
    expect(plural(1, 'сообщение', 'сообщения', 'сообщений')).toBe('сообщение');
    expect(messages(1)).toBe('1 сообщение');
    expect(messages(2)).toBe('2 сообщения');
    expect(messages(5)).toBe('5 сообщений');
    expect(messages(11)).toBe('11 сообщений');
    expect(messages(21)).toBe('21 сообщение');
    expect(pct(1, 4)).toBe('25%');
    expect(pct(0, 0)).toBe('0%');
  });

  it('formats durations', () => {
    expect(duration(45)).toBe('45 с');
    expect(duration(90)).toBe('2 мин');
    expect(norm(duration(5400))).toBe('1,5 ч');
    expect(norm(duration(172800))).toBe('2 дн');
    expect(duration(null)).toBe('нет данных');
  });

  it('formats Moscow dates', () => {
    expect(date(0)).toBe('нет данных');
    expect(date('2026-12-26')).toBe('26 дек.');
    const ts = 1766707200;
    expect(mskDay(ts)).toBe(date(ts));
    expect(mskDateTime(ts)).toBe(
      new Date(ts * 1000).toLocaleString('ru-RU', {
        timeZone: 'Europe/Moscow',
        day: 'numeric',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
      }),
    );
  });
});
