import type { ChatRow } from '../api/types';

const KEY = 'nyan-pins';

export function readPins(): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '[]');
    if (!Array.isArray(raw)) return [];
    return raw.filter((value): value is string => typeof value === 'string' && /^\d+:-?\d+$/.test(value));
  } catch {
    return [];
  }
}

export function pinKey(chat: Pick<ChatRow, 'account_id' | 'chat_id' | 'avatar_account_id'>): string {
  return `${chat.avatar_account_id ?? chat.account_id}:${chat.chat_id}`;
}

export function contactPinKeys(chat: Pick<ChatRow, 'account_id' | 'chat_id' | 'account_ids'>): string[] {
  const accounts = chat.account_ids?.length ? chat.account_ids : [chat.account_id];
  return accounts.map((id) => `${id}:${chat.chat_id}`);
}

export function isPinned(chat: Pick<ChatRow, 'account_id' | 'chat_id' | 'account_ids' | 'avatar_account_id'>, pins = readPins()): boolean {
  const keys = new Set([pinKey(chat), ...contactPinKeys(chat)]);
  return pins.some((pin) => keys.has(pin));
}

export function togglePin(chat: Pick<ChatRow, 'account_id' | 'chat_id' | 'account_ids' | 'avatar_account_id'>): string[] {
  const current = readPins();
  const keys = [pinKey(chat), ...contactPinKeys(chat)];
  const next = keys.some((key) => current.includes(key))
    ? current.filter((key) => !keys.includes(key))
    : [...current, pinKey(chat)];
  try {
    localStorage.setItem(KEY, JSON.stringify(next)); // legacy storage key shared with the Mini App
  } catch {
    // storage may be unavailable
  }
  return next;
}
