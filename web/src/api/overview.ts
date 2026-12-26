import { keepPreviousData, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { apiFetch } from './client';
import type { OverviewResponse } from './types';

export type Period = 'today' | '7' | '30' | 'all' | 'month';

export const PERIODS: { value: Period; label: string }[] = [
  { value: 'today', label: 'Сегодня' },
  { value: '7', label: '7 дней' },
  { value: '30', label: '30 дней' },
  { value: 'all', label: 'Всё время' },
  { value: 'month', label: 'Прошлый месяц' },
];

export function isPeriod(value: string | null): value is Period {
  return Boolean(value && PERIODS.some((period) => period.value === value));
}

export function periodLabel(period: Period): string {
  return PERIODS.find((entry) => entry.value === period)?.label || period;
}

export type OverviewParams = {
  period: Period;
  account: string;
  q: string;
  sort: string;
  favorites: boolean;
  pins: string[];
  offset: number;
  ranking?: boolean;
};

export const DEFAULT_OVERVIEW_PARAMS: OverviewParams = {
  period: '30',
  account: '',
  q: '',
  sort: 'recent',
  favorites: false,
  pins: [],
  offset: 0,
  ranking: false,
};

export function buildOverviewQuery(params: OverviewParams): URLSearchParams {
  const query = new URLSearchParams({
    ranking: params.ranking ? '1' : '0',
    period: params.period,
    account: params.account,
    q: params.ranking ? '' : params.q,
    sort: params.sort || 'recent',
    pins: params.ranking ? '' : params.pins.slice(0, 200).join(','),
    favorites: !params.ranking && params.favorites ? '1' : '0',
  });
  if (params.offset) query.set('offset', String(params.offset));
  return query;
}

export function overviewUrl(params: OverviewParams): string {
  return '/api/overview?' + buildOverviewQuery(params).toString();
}

export function overviewQueryKey(params: OverviewParams): string {
  return buildOverviewQuery({ ...params, offset: 0 }).toString();
}

export function useOverviewQuery(params: OverviewParams, options?: { enabled?: boolean }) {
  return useQuery<OverviewResponse>({
    queryKey: ['overview', params.ranking ? 'ranking' : 'chats', overviewQueryKey(params), params.offset],
    queryFn: ({ signal }) => apiFetch<OverviewResponse>(overviewUrl(params), { signal }),
    staleTime: 20_000,
    placeholderData: keepPreviousData,
    enabled: options?.enabled ?? true,
  });
}

export function findCachedOverview(client: QueryClient): OverviewResponse | null {
  let found: OverviewResponse | null = null;
  for (const query of client.getQueryCache().getAll()) {
    const key = query.queryKey;
    if (!Array.isArray(key) || key[0] !== 'overview') continue;
    const raw = query.state.data as unknown;
    let data: OverviewResponse | null = null;
    if (raw && typeof raw === 'object' && Array.isArray((raw as { pages?: unknown }).pages)) {
      data = ((raw as { pages: OverviewResponse[] }).pages[0]) || null;
    } else if (raw && typeof raw === 'object') {
      data = raw as OverviewResponse;
    }
    if (data && (data.accounts || data.membership || data.pro_onboarding_needed !== undefined)) found = data;
  }
  return found;
}

/**
 * Screens that only need the account list / chat names (cards, import) reuse
 * whatever overview is already cached in the SPA session instead of issuing
 * another /api/overview request and spending the stats rate limit.
 */
export function useSharedOverview(params: OverviewParams, options?: { enabled?: boolean }) {
  const client = useQueryClient();
  const cached = findCachedOverview(client);
  const query = useOverviewQuery(params, { enabled: !cached && (options?.enabled ?? true) });
  return {
    data: cached ?? query.data,
    isLoading: !cached && query.isLoading,
    isError: !cached && query.isError,
    error: cached ? null : query.error,
    refetch: query.refetch,
  };
}
