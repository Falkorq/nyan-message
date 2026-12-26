import { describe, expect, it } from 'vitest';
import { buildChatCsv, csvCell } from './csv';

describe('csv export', () => {
  it('quotes values and neutralizes spreadsheet formulas', () => {
    expect(csvCell('=1+1')).toBe('"\'=1+1"');
    expect(csvCell('@cmd')).toBe('"\'@cmd"');
    expect(csvCell(-2)).toBe('"-2"');
    expect(csvCell('a "b", c')).toBe('"a ""b"", c"');
    expect(csvCell(5)).toBe('"5"');
  });

  it('builds chat metrics and daily rows', () => {
    const csv = buildChatCsv(
      {
        name: '=Петя "друг"',
        own: 3,
        peer: 4,
        active_days: 2,
        account_name: 'Home',
        series: [
          { day: 1766707200, own: 1, peer: 2 },
          { day: 1766793600, own: null, peer: 2 },
        ],
      },
      '30 дней',
    );
    const lines = csv.trim().split('\r\n');
    expect(lines[0]).toBe('"Nyan message","\'=Петя ""друг"""');
    expect(lines[1]).toBe('"Период","30 дней"');
    expect(lines.some((line) => line === '"Сообщений всего","7"')).toBe(true);
    expect(lines.some((line) => line.startsWith('"День","Ты","Собеседник","Всего"'))).toBe(true);
    expect(csv).toContain('"26 дек.","1","2","3"');
    expect(csv).toContain('"27 дек.","","2","2"');
  });
});
