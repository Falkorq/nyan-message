import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { apiFetch } from './client';
import type { Period } from './overview';
import type { SeriesDay } from './types';

export type DetailTab = 'overview' | 'activity';
export type DetailSide = 'both' | 'o' | 'p';

export const DETAIL_TABS: { value: DetailTab; label: string }[] = [
  { value: 'overview', label: 'Обзор и медиа' },
  { value: 'activity', label: 'Ритм и события' },
];

export const DETAIL_SECTION: Record<DetailTab, string> = { overview: 'words', activity: 'activity' };

export function isDetailTab(value: string | null): value is DetailTab {
  return value === 'overview' || value === 'activity';
}

export function isDetailSide(value: string | null): value is DetailSide {
  return value === 'both' || value === 'o' || value === 'p';
}

export type HistogramSummary = { median?: number | null; mean?: number | null; count?: number; [key: string]: unknown };

export type ChatDetail = {
  chat_id?: number;
  name?: string;
  own?: number;
  peer?: number;
  account_ids?: number[];
  avatar_account_id?: number;
  account_name?: string;
  username?: string | null;
  imported_messages?: number;
  active_days?: number;
  series?: SeriesDay[];
  hours?: number[];
  weekdays?: number[];
  lengths?: { o?: { mean?: number; max?: number }; p?: { mean?: number; max?: number } };
  replies?: {
    o?: { normal?: HistogramSummary; long?: HistogramSummary; starts?: number };
    p?: { normal?: HistogramSummary; long?: HistogramSummary; starts?: number };
  };
  events?: {
    o?: { deleted?: number; edited?: number; edits?: number };
    p?: { deleted?: number; edited?: number; edits?: number };
  };
  media?: { kind?: string; name?: string; own?: number; peer?: number; total?: number }[];
  durations?: Record<string, Record<string, { seconds?: number; missing?: number }>>;
  records?: { day?: string | null; day_messages?: number; streak?: number };
  last?: { side?: string; sent_at?: number } | null;
  comparison?: { available?: boolean; previous?: number; current?: number; percent?: number | null };
  coverage?: {
    since?: number;
    detailed?: number;
    total?: number;
    unknown?: number;
    undetailed?: number;
    undetailed_own?: number;
    undetailed_peer?: number;
    basis?: string;
    partial_period?: boolean;
    recovering?: boolean;
  };
  words?: { word?: string; count?: number }[];
  word_total?: number;
  [key: string]: unknown;
};

export type ChatDetailParams = {
  chatId: string;
  account: string;
  period: Period;
  side: DetailSide;
  tab: DetailTab;
  page: number;
};

export function detailUrl(params: ChatDetailParams): string {
  const query = new URLSearchParams({
    account: params.account === 'all' || params.account === '' ? 'all' : params.account,
    period: params.period,
    side: params.side,
    section: DETAIL_SECTION[params.tab],
    page: String(params.page || 0),
  });
  return `/api/chats/${encodeURIComponent(params.chatId)}?${query.toString()}`;
}

export function useChatDetailQuery(params: ChatDetailParams) {
  return useQuery<ChatDetail>({
    queryKey: ['chat-detail', params.chatId, params.account, params.period, params.side, params.tab, params.page],
    queryFn: ({ signal }) => apiFetch<ChatDetail>(detailUrl(params), { signal }),
    staleTime: 20_000,
    placeholderData: keepPreviousData,
    retry: (count, error) => {
      const status = (error as { status?: number })?.status;
      if (status && status >= 400 && status < 500) return false;
      return count < 1;
    },
  });
}
