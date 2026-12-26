import { keepPreviousData, useInfiniteQuery } from '@tanstack/react-query';
import { apiFetch } from './client';

export type ArchiveMode = 'all' | 'edited' | 'deleted';

export type ArchiveChat = {
  account_id: number;
  chat_id: number;
  name?: string;
  display_name?: string;
  username?: string | null;
  messages: number;
  revisions?: number;
  deleted?: number;
  edited?: number;
  last_at?: number;
};

export type ArchiveRecord = {
  name?: string;
  sender_id?: number | string;
  chat_id?: number | string;
  text?: string;
  caption?: string;
  type?: string;
  details?: string;
  sent_at?: number;
  [key: string]: unknown;
};

export type ArchiveMatch = {
  in_history?: boolean;
  kind?: string;
  observed_at?: number;
  text?: string;
};

export type ArchiveItem = {
  id: number;
  account_id: number;
  chat_id: number;
  message_id: number;
  state?: string;
  kind?: string;
  record?: ArchiveRecord | null;
  body_state?: string;
  body_is_current?: boolean;
  versions?: number;
  edits?: number;
  deleted_at?: number | null;
  sent_at?: number | null;
  observed_at?: number;
  last_event_at?: number;
  history_available?: boolean;
  history_entry?: number | null;
  match?: ArchiveMatch | null;
};

export type ArchiveHistoryVersion = {
  id: number;
  kind?: string;
  observed_at?: number;
  record?: ArchiveRecord | null;
};

type ArchiveChatsResponse = { chats: ArchiveChat[]; has_more: boolean; cursor: string | null };
type ArchiveItemsResponse = { items: ArchiveItem[]; has_more: boolean; cursor: string | null };
type ArchiveHistoryResponse = { items: ArchiveHistoryVersion[]; has_more: boolean; cursor: number | null };

export function archiveChatsParams(params: { account: string; chat_q: string; mode: ArchiveMode; cursor?: string | null }) {
  const query = new URLSearchParams({ feed: 'logical', account: params.account || 'all' });
  if (params.chat_q.trim()) query.set('chat_q', params.chat_q.trim());
  if (params.mode !== 'all') query.set('mode', params.mode);
  if (params.cursor) query.set('cursor', params.cursor);
  return query.toString();
}

export function archiveEntriesParams(params: {
  account: string;
  chat: string;
  q: string;
  mode: ArchiveMode;
  cursor?: string | null;
}) {
  const query = new URLSearchParams({ feed: 'logical', account: params.account || 'all', chat: params.chat });
  if (params.q.trim()) query.set('q', params.q.trim());
  if (params.mode !== 'all') query.set('mode', params.mode);
  if (params.cursor) query.set('cursor', params.cursor);
  return query.toString();
}

export function useArchiveChatsQuery(params: { account: string; chat_q: string; mode: ArchiveMode }) {
  return useInfiniteQuery<ArchiveChatsResponse>({
    queryKey: ['archive', 'chats', params.account, params.chat_q.trim(), params.mode],
    queryFn: ({ pageParam, signal }) =>
      apiFetch<ArchiveChatsResponse>('/api/archive?' + archiveChatsParams({ ...params, cursor: pageParam as string | null }), { signal }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => (last.has_more ? last.cursor : undefined),
    staleTime: 15_000,
    placeholderData: keepPreviousData,
  });
}

export function useArchiveEntriesQuery(params: { account: string; chat: string; q: string; mode: ArchiveMode }) {
  return useInfiniteQuery<ArchiveItemsResponse>({
    queryKey: ['archive', 'entries', params.account, params.chat, params.q.trim(), params.mode],
    queryFn: ({ pageParam, signal }) =>
      apiFetch<ArchiveItemsResponse>('/api/archive?' + archiveEntriesParams({ ...params, cursor: pageParam as string | null }), { signal }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => (last.has_more ? last.cursor : undefined),
    staleTime: 15_000,
    placeholderData: keepPreviousData,
  });
}

export function useArchiveHistoryQuery(entry: number | null) {
  return useInfiniteQuery<ArchiveHistoryResponse>({
    queryKey: ['archive', 'history', entry],
    queryFn: ({ pageParam, signal }) =>
      apiFetch<ArchiveHistoryResponse>(
        `/api/archive/${entry}/history${pageParam ? `?cursor=${pageParam}` : ''}`,
        { signal },
      ),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more && last.cursor ? last.cursor : undefined),
    enabled: Boolean(entry),
    staleTime: 30_000,
  });
}

export function archiveUnavailableCopy(state?: string): string {
  if (state === 'unreadable') return 'Не удалось прочитать сохранённый текст.';
  if (state === 'not_saved') return 'Текст не сохранился.';
  return 'Текст недоступен.';
}

export function archiveRecordName(record?: ArchiveRecord | null, fallback = 'Собеседник'): string {
  const value = String(record?.name || '').trim();
  return value && !/^\d+$/.test(value) && !/^(Пользователь|User)$/i.test(value) ? value : fallback;
}

export function archiveIsOwn(item: ArchiveItem): boolean {
  const sender = item.record?.sender_id;
  if (sender !== null && sender !== undefined && Number.isFinite(Number(sender))) {
    return Number(sender) === Number(item.account_id);
  }
  return Number(item.record?.chat_id) === Number(item.account_id);
}

export const ARCHIVE_MEDIA_LABELS: Record<string, string> = {
  photo: 'Фото',
  voice: 'Голосовое',
  video: 'Видео',
  video_note: 'Кружочек',
  document: 'Документ',
  audio: 'Аудио',
  sticker: 'Стикер',
  animation: 'Анимация',
  contact: 'Контакт',
  location: 'Геолокация',
};

export function archiveEventLabel(kind?: string): string {
  return ({ message: 'Получено', edit: 'Изменено', delete: 'Удалено' } as Record<string, string>)[kind || ''] || 'Версия';
}

export function archiveRecordText(record?: ArchiveRecord | null): string {
  if (!record) return '';
  if (typeof record.text === 'string' && record.text) return record.text;
  if (typeof record.caption === 'string' && record.caption) return record.caption;
  return '';
}
