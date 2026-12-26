import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useInfiniteQuery } from '@tanstack/react-query';
import { apiFetch, ApiError } from '../api/client';
import { isPeriod, overviewQueryKey, overviewUrl, type Period } from '../api/overview';
import { PeriodControl } from '../components/PeriodControl';
import { KpiStrip, type KpiItem } from '../components/KpiStrip';
import { ActivityChart } from '../components/ActivityChart';
import { Icon } from '../components/Icon';
import { Avatar } from '../components/Avatar';
import { ChatListColumn } from '../features/chats/ChatListColumn';
import { chatHref } from '../features/chats/ChatRow';
import { isPinned, readPins } from '../lib/pins';
import { fmt, plural } from '../lib/format';
import type { Account, ChatRow, OverviewResponse, Pricing, OverviewSummary } from '../api/types';
import styles from './ChatsPage.module.css';

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return 'Не удалось загрузить статистику. Попробуй ещё раз.';
}

export function ChatsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const periodRaw = searchParams.get('period');
  const period = isPeriod(periodRaw) ? periodRaw : '30';
  const account = searchParams.get('account') || '';
  const q = searchParams.get('q') || '';
  const sort = searchParams.get('sort') || 'recent';
  const favorites = searchParams.get('favorites') === '1';
  const [pins, setPins] = useState<string[]>(() => readPins());
  const periodTouched = useRef(false);

  const updateParams = useCallback(
    (patch: Record<string, string | null>) => {
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          for (const [key, value] of Object.entries(patch)) {
            if (value === null || value === '') next.delete(key);
            else next.set(key, value);
          }
          next.delete('offset');
          return next;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  const setPeriod = useCallback(
    (value: Period) => {
      periodTouched.current = true;
      updateParams({ period: value === '30' ? null : value });
    },
    [updateParams],
  );
  const setQ = useCallback((value: string) => updateParams({ q: value.trim() || null }), [updateParams]);
  const setSort = useCallback((value: string) => updateParams({ sort: value === 'recent' ? null : value }), [updateParams]);
  const setFavorites = useCallback((value: boolean) => updateParams({ favorites: value ? '1' : null }), [updateParams]);
  const setAccount = useCallback((value: string) => updateParams({ account: value || null }), [updateParams]);

  const baseParams = useMemo(
    () => ({ period, account, q, sort, favorites, pins, offset: 0, ranking: false }),
    [period, account, q, sort, favorites, pins],
  );

  const query = useInfiniteQuery({
    queryKey: ['overview', 'chats', overviewQueryKey(baseParams)],
    queryFn: ({ pageParam, signal }) => apiFetch<OverviewResponse>(overviewUrl({ ...baseParams, offset: pageParam }), { signal }),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.pagination?.has_more ? (last.pagination.offset ?? 0) + (last.pagination.limit ?? 50) : undefined,
    staleTime: 20_000,
  });

  const first = query.data?.pages[0];
  const rows = useMemo(() => {
    const seen = new Set<string>();
    const all: ChatRow[] = [];
    for (const page of query.data?.pages || []) {
      for (const chat of page.chats || []) {
        const key = `${chat.account_id}:${chat.chat_id}`;
        if (seen.has(key)) continue;
        seen.add(key);
        all.push(chat);
      }
    }
    return all.sort((a, b) => Number(isPinned(b, pins)) - Number(isPinned(a, pins)));
  }, [query.data, pins]);

  useEffect(() => {
    if (!first || periodTouched.current || searchParams.get('period')) return;
    const recommended = first.recommended_period;
    if (recommended && ['7', 'all', '30'].includes(recommended) && recommended !== period) {
      updateParams({ period: recommended === '30' ? null : recommended });
    }
  }, [first, period, searchParams, updateParams]);

  useEffect(() => {
    const onStorage = () => setPins(readPins());
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const free = first?.membership?.plan === 'free' && !query.isLoading;
  if (free && first) {
    const pricing = first.pricing as Pricing | undefined;
    const cta = pricing?.web_checkout_enabled
      ? '/pay'
      : pricing?.payment_bot_username
        ? `https://t.me/${pricing.payment_bot_username}?start=pay`
        : '/settings';
    return (
      <div className={styles.freeWrap}>
        <section className={styles.freeCard}>
          <span className={styles.proBadge}>Pro</span>
          <h1>Чаты</h1>
          <p className={styles.freeLead}>
            Подробная статистика по каждому собеседнику, графики активности и архив переписки доступны в подписке Pro.
          </p>
          <div className={styles.freeStats}>
            <div><span>Сообщений за 7 дней</span><strong className="tnum">{fmt((first.messages as number) ?? 0)}</strong></div>
            <div><span>Правок</span><strong className="tnum">{fmt((first.edits as number) ?? 0)}</strong></div>
            <div><span>Удалений</span><strong className="tnum">{fmt((first.deleted as number) ?? 0)}</strong></div>
          </div>
          <a className={styles.primaryLink} href={cta}>
            {pricing?.web_checkout_enabled ? 'Оформить Pro на сайте' : 'Оформить Pro'}
          </a>
          <p className={styles.freeNote}>Оплата на сайте или через платёжного бота в Telegram.</p>
        </section>
      </div>
    );
  }

  const summary = (first?.summary || { messages: first?.total ?? 0, own: 0, peer: 0, chats: rows.length }) as OverviewSummary;
  const media = (first?.media_summary || {}) as { voice?: number; edits?: number; deleted?: number };
  const kpiItems: KpiItem[] = [
    { label: 'Сообщения', value: fmt(summary.messages ?? 0), lead: true, hint: period === 'today' ? 'сегодня' : 'за период' },
    { label: 'От тебя', value: fmt(summary.own ?? 0) },
    { label: 'От собеседников', value: fmt(summary.peer ?? 0) },
    { label: 'Активные чаты', value: fmt(summary.chats ?? rows.length) },
  ];
  if (typeof media.voice === 'number') kpiItems.push({ label: 'Голосовые', value: fmt(media.voice) });
  if (typeof media.edits === 'number' || typeof media.deleted === 'number') {
    kpiItems.push({ label: 'Правки и удаления', value: fmt((media.edits || 0) + (media.deleted || 0)) });
  }
  const accounts = (first?.accounts || []) as Account[];
  const topChats = (first?.top_chats || []).slice(0, 5);
  const totalCount = first?.pagination?.total ?? rows.length;
  const error = query.isError ? errorMessage(query.error) : undefined;

  return (
    <div className={styles.layout}>
      <ChatListColumn
        rows={rows}
        total={totalCount}
        q={q}
        onQ={setQ}
        favorites={favorites}
        onFavorites={setFavorites}
        sort={sort}
        onSort={setSort}
        pins={pins}
        loading={query.isLoading}
        error={error}
        hasMore={Boolean(query.hasNextPage)}
        loadingMore={query.isFetchingNextPage}
        onLoadMore={() => void query.fetchNextPage()}
        periodControl={<PeriodControl value={period} onChange={setPeriod} />}
      />

      <section className={styles.content}>
        <header className={styles.pageHead}>
          <div className={styles.titleBlock}>
            <p className={styles.eyebrow}>Сводка</p>
            <h1>Сводка по чатам</h1>
            <p className={styles.subtitle}>
              {period === 'all' ? 'Всё время' : period === 'today' ? 'Сегодня' : period === 'month' ? 'Прошлый месяц' : `${period} дн.`}
              {first?.pagination ? ` · ${fmt(totalCount)} ${plural(totalCount, 'чат', 'чата', 'чатов')}` : ''}
            </p>
          </div>
          <div className={styles.headControls}>
            {accounts.length > 1 ? (
              <select
                className={styles.select}
                aria-label="Аккаунт"
                value={account}
                onChange={(event) => setAccount(event.target.value)}
              >
                <option value="">Все аккаунты</option>
                {accounts.map((item) => (
                  <option key={item.id} value={String(item.id)}>{item.name}</option>
                ))}
              </select>
            ) : null}
            <div className={styles.desktopPeriod}>
              <PeriodControl value={period} onChange={setPeriod} />
            </div>
            <button
              type="button"
              className={styles.refresh}
              aria-label="Обновить показатели"
              onClick={() => void query.refetch()}
            >
              <Icon name="refresh" size={17} />
              <span>Обновить</span>
            </button>
          </div>
        </header>

        {error && first ? <p className={styles.inlineError} role="alert">{error}</p> : null}

        {query.isLoading ? (
          <div className={styles.loading} role="status" aria-label="Загружаем сводку">
            <span className={styles.skeletonKpi} />
            <span className={styles.skeletonChart} />
          </div>
        ) : query.isError && !first ? (
          <div className={styles.errorCard} role="alert">
            <p>{error}</p>
            <button type="button" onClick={() => void query.refetch()}>Повторить</button>
          </div>
        ) : first ? (
          <>
            <KpiStrip items={kpiItems} />
            <div className={styles.grid}>
              <ActivityChart days={first.days || []} />
              <section className={styles.topCard} aria-label="Топ чатов">
                <header className={styles.cardHead}>
                  <h3>Топ чатов</h3>
                  <span>По числу сообщений</span>
                </header>
                {topChats.length ? (
                  <ol className={styles.topList}>
                    {topChats.map((chat, index) => {
                      const name = chat.display_name || (chat.username ? `@${chat.username}` : String(chat.chat_id));
                      return (
                        <li key={`${chat.account_id}:${chat.chat_id}`}>
                          <Link className={styles.topRow} to={chatHref(chat)}>
                            <span className={`${styles.rank} tnum`}>{index + 1}</span>
                            <Avatar chat={chat} name={name} size={32} />
                            <span className={styles.topName}>{name}</span>
                            <strong className="tnum">{fmt(chat.total_messages)}</strong>
                          </Link>
                        </li>
                      );
                    })}
                  </ol>
                ) : (
                  <p className={styles.emptyTop}>Пока нет данных за этот период</p>
                )}
              </section>
            </div>
          </>
        ) : null}
      </section>
    </div>
  );
}
