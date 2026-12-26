import type { ChatDetail } from '../api/detail';
import { date, fmt } from './format';

export function csvCell(value: unknown): string {
  let content = String(value ?? '');
  if (typeof value === 'string' && /^[=+@\-\t\r]/.test(content)) content = "'" + content;
  return '"' + content.replaceAll('"', '""') + '"';
}

export function buildChatCsv(detail: ChatDetail, periodLabelText = ''): string {
  const own = Number(detail.own ?? 0);
  const peer = Number(detail.peer ?? 0);
  const lines: unknown[][] = [
    ['Nyan message', detail.name || String(detail.chat_id ?? '')],
    ['Период', periodLabelText],
    ['Аккаунт', detail.account_name || ''],
    ['Сообщений всего', own + peer],
    ['От тебя', own],
    ['От собеседника', peer],
    ['Активных дней', Number(detail.active_days ?? 0)],
    [],
    ['День', 'Ты', 'Собеседник', 'Всего'],
  ];
  for (const day of detail.series || []) {
    const ownValue = typeof day.own === 'number' ? day.own : null;
    const peerValue = typeof day.peer === 'number' ? day.peer : null;
    lines.push([
      date((day.day ?? day.date) as number | string | undefined),
      ownValue === null ? '' : ownValue,
      peerValue === null ? '' : peerValue,
      ownValue === null && peerValue === null ? '' : (ownValue ?? 0) + (peerValue ?? 0),
    ]);
  }
  return lines.map((line) => line.map(csvCell).join(',')).join('\r\n') + '\r\n';
}

export function downloadCsv(filename: string, text: string) {
  const blob = new Blob(['\ufeff' + text], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function csvFileSummary(detail: ChatDetail): string {
  return `${detail.name || 'chat'}-${fmt(Number(detail.own ?? 0) + Number(detail.peer ?? 0))}.csv`.replace(/[\\/:*?"<>|]+/g, '_');
}
