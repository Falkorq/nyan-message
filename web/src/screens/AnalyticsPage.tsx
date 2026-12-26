import { useEffect, useMemo, useState, type RefObject } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useInfiniteQuery } from '@tanstack/react-query';
import { apiFetch } from '../api/client';
import { isPeriod, type Period } from '../api/overview';
import type { Account, ChatRow, OverviewResponse, Pricing } from '../api/types';
import { PeriodControl } from '../components/PeriodControl';
import { SelectMenu } from '../components/SelectMenu';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { MobileMore } from '../components/MobileMore';
import { useIsMobile } from '../components/LegacyMobile';
import { MobileAnalytics } from './MobileAnalytics';
import { MobilePeriodPill } from '../components/MobilePeriodPill';
import { Paywall } from '../components/Paywall';
import { ActivityChart } from '../components/ActivityChart';
import { KpiStrip, type KpiItem } from '../components/KpiStrip';
import { Icon } from '../components/Icon';
import { Avatar } from '../components/Avatar';
import { chatHref } from '../features/chats/ChatRow';
import { fmt, pct, duration } from '../lib/format';
import styles from './AnalyticsPage.module.css';

type View = 'summary' | 'mine' | 'rankings';
type Rank = 'total_messages' | 'peer_messages' | 'voice' | 'voice_seconds' | 'deleted' | 'own_deleted';

const VIEWS: { value: View; label: string }[] = [
  { value: 'summary', label: 'Общая сводка' },
  { value: 'mine', label: 'Твои цифры' },
  { value: 'rankings', label: 'Рейтинги' },
];

const RANKS: { value: Rank; label: string }[] = [
  { value: 'total_messages', label: 'Все сообщения' },
  { value: 'peer_messages', label: 'От собеседника' },
  { value: 'voice', label: 'Голосовые' },
  { value: 'voice_seconds', label: 'Длительность' },
  { value: 'deleted', label: 'Удаления' },
  { value: 'own_deleted', label: 'Твои удаления' },
];

function rankSort(rank: Rank): string {
  return rank === 'total_messages' ? 'messages' : rank;
}

function isView(value: string | null): value is View {
  return value === 'summary' || value === 'mine' || value === 'rankings';
}

function isRank(value: string | null): value is Rank {
  return Boolean(value && RANKS.some((rank) => rank.value === value));
}

function overviewParams(period: Period, account: string, rank: Rank, offset: number) {
  return new URLSearchParams({
    ranking: '1',
    period,
    account,
    q: '',
    sort: rankSort(rank),
    pins: '',
    favorites: '0',
    ...(offset ? { offset: String(offset) } : {}),
  }).toString();
}

function DesktopAnalytics() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const viewRaw = searchParams.get('view');
  const view: View = isView(viewRaw) ? viewRaw : 'summary';
  const viewIndicator = useSegmentIndicator(Math.max(0, VIEWS.findIndex((item) => item.value === view)));
  const periodRaw = searchParams.get('period');
  const period: Period = isPeriod(periodRaw) ? periodRaw : '30';
  const account = searchParams.get('account') || '';
  const rankRaw = searchParams.get('rank');
  const rank: Rank = isRank(rankRaw) ? rankRaw : 'total_messages';
  const [visible, setVisible] = useState(10);

  useEffect(() => {
    setVisible(10);
  }, [rank, period, account]);

  const update = (patch: Record<string, string | null>) => {
    setSearchParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        for (const [key, value] of Object.entries(patch)) {
          if (value === null || value === '') next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: true },
    );
  };

  const query = useInfiniteQuery({
    queryKey: ['overview', 'ranking', period, account, rank],
    queryFn: ({ pageParam, signal }) =>
      apiFetch<OverviewResponse>('/api/overview?' + overviewParams(period, account, rank, pageParam), { signal }),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.pagination?.has_more ? (last.pagination.offset ?? 0) + (last.pagination.limit ?? 50) : undefined,
    staleTime: 20_000,
  });

  const first = query.data?.pages[0];
  const chats = useMemo(() => {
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
    return all;
  }, [query.data]);

  const rankedChats = useMemo(() => {
    const value = (chat: ChatRow) => Number(chat[rank] ?? 0);
    return [...chats].sort((a, b) => value(b) - value(a));
  }, [chats, rank]);

  if (first?.membership?.plan === 'free') {
    return (
      <Paywall
        title="Аналитика доступна в Pro"
        pricing={first.pricing as Partial<Pricing> | undefined}
      />
    );
  }

  const error = query.error as { status?: number; code?: string; message?: string } | null;
  if (query.isError && !first) {
    const pro = error?.status === 403 || error?.code === 'pro_required';
    if (pro) {
      return (
        <Paywall title="Аналитика доступна в Pro" />
      );
    }
    return (
      <div className={styles.stateWrap}>
        <h1>Не удалось загрузить аналитику</h1>
        <p>{error?.message || 'Сервис временно недоступен.'}</p>
        <button type="button" className={styles.primaryLink} onClick={() => void query.refetch()}>Повторить</button>
      </div>
    );
  }

  const summary = first?.summary || { messages: 0, own: 0, peer: 0, chats: 0 };
  const media = (first?.media_summary || {}) as {
    voice?: number;
    voice_seconds?: number;
    video_note?: number;
    video?: number;
    edits?: number;
    deleted?: number;
  };
  const mine = (first?.mine || {}) as {
    messages?: number;
    voice?: number;
    length_mean?: number;
    voice_seconds?: number;
    voice_missing?: number;
    deleted?: number;
    edits?: number;
    starts?: number;
  };
  const accounts = (first?.accounts || []) as Account[];
  const shown = rankedChats.slice(0, visible);
  const needMoreFromServer = rankedChats.length < visible && Boolean(query.hasNextPage);
  const hasMore = rankedChats.length > visible || needMoreFromServer;

  const loadMore = () => {
    const next = visible + 10;
    setVisible(next);
    if (needMoreFromServer) void query.fetchNextPage();
  };

  const rankingItems: KpiItem[] = [
    { label: 'Активных чатов', value: fmt(summary.chats ?? 0), lead: true },
    { label: 'Голосовых', value: fmt(media.voice ?? 0), hint: media.voice_seconds ? duration(media.voice_seconds) : undefined },
    { label: 'Кружочков и видео', value: fmt((media.video_note ?? 0) + (media.video ?? 0)) },
    { label: 'Правок и удалений', value: fmt((media.edits ?? 0) + (media.deleted ?? 0)) },
  ];

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <h1>Аналитика</h1>
        <div className={styles.mobileActions}>
          <MobilePeriodPill
            value={period}
            onChange={(value) => update({ period: value === '30' ? null : value })}
            ariaLabel="Период аналитики"
          />
          <Link to="/cards" className={styles.mobileCardAction} aria-label="Карточка">
            <Icon name="image" size={18} />
            <span>Карточка</span>
          </Link>
          <MobileMore />
        </div>
        <div className={styles.headControls}>
          {accounts.length > 1 ? (
            <SelectMenu
              className={styles.select}
              ariaLabel="Аккаунт"
              value={account}
              options={[
                { value: '', label: 'Все аккаунты' },
                ...accounts.map((item) => ({ value: String(item.id), label: item.name })),
              ]}
              onChange={(value) => update({ account: value || null })}
            />
          ) : null}
          <SelectMenu
            className={styles.select}
            ariaLabel="Открыть чат"
            value=""
            placeholder="Открыть чат…"
            options={[
              { value: '', label: 'Открыть чат…' },
              ...chats.map((chat) => ({
                value: chatHref(chat),
                label: String(chat.display_name || chat.username || chat.chat_id),
              })),
            ]}
            onChange={(value) => {
              if (value) navigate(value);
            }}
          />
          <PeriodControl value={period} onChange={(value) => update({ period: value === '30' ? null : value })} />
        </div>
      </header>

      <div
        className={styles.viewTabs}
        role="tablist"
        aria-label="Раздел аналитики"
        ref={viewIndicator.ref as RefObject<HTMLDivElement>}
      >
        <span className={`segment-indicator ${styles.viewIndicator}`} style={viewIndicator.style} aria-hidden="true" />
        {VIEWS.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            data-segment
            aria-selected={view === item.value}
            className={view === item.value ? `${styles.viewTab} ${styles.viewTabActive}` : styles.viewTab}
            onClick={() => update({ view: item.value === 'summary' ? null : item.value })}
          >
            {item.label}
          </button>
        ))}
      </div>

      {query.isLoading && !first ? (
        <div className={styles.loading} role="status" aria-label="Загружаем аналитику"><span /></div>
      ) : first ? (
        <>
          {view === 'summary' ? (
            <div className={styles.stack}>
              <section className={styles.hero}>
                <span className={styles.heroLabel}>Твоё общение</span>
                <strong className={`${styles.heroValue} tnum`}>{fmt(summary.messages)}</strong>
                <span className={styles.mobileHeroLine}>сообщений за выбранный период</span>
                <div className={styles.splitTrack} role="img" aria-label={`От тебя ${pct(summary.own, summary.messages)}, от собеседников ${pct(summary.peer, summary.messages)}`}>
                  <span style={{ width: `${summary.messages ? (100 * summary.own) / summary.messages : 0}%` }} />
                </div>
                <p className={styles.balance}>
                  <span><i className={styles.dotOwn} />Ты {pct(summary.own, summary.messages)} · {fmt(summary.own)}</span>
                  <span><i className={styles.dotPeer} />Собеседники {pct(summary.peer, summary.messages)} · {fmt(summary.peer)}</span>
                  <Link to="/cards" className={styles.mobileHeroAction}>
                    Создать карточку
                    <Icon name="arrow-right" size={15} />
                  </Link>
                </p>
              </section>
              <ActivityChart days={first.days || []} title="Общение по дням" />
              <div className={styles.mobileHide}>
                <KpiStrip items={rankingItems} />
              </div>
            </div>
          ) : null}

          {view === 'mine' ? (
            <div className={styles.stack}>
              <KpiStrip
                items={[
                  { label: 'Твоих сообщений', value: fmt(mine.messages ?? summary.own ?? 0), lead: true },
                  { label: 'Начатых разговоров', value: fmt(mine.starts ?? 0) },
                  { label: 'Средняя длина', value: fmt(mine.length_mean ?? 0) },
                  { label: 'Голосом', value: duration(mine.voice_seconds ?? 0) },
                ]}
              />
              <section className={styles.panel}>
                <h2>Твои сообщения</h2>
                <dl className={styles.rows}>
                  <div><dt>Отредактировано</dt><dd className="tnum">{fmt(mine.edits ?? 0)}</dd></div>
                  <div><dt>Удалено</dt><dd className="tnum">{fmt(mine.deleted ?? 0)}</dd></div>
                  <div><dt>Голосовых без длительности</dt><dd className="tnum">{fmt(mine.voice_missing ?? 0)}</dd></div>
                </dl>
              </section>
            </div>
          ) : null}

          {view === 'rankings' ? (
            <div className={styles.stack}>
              <div className={styles.rankBar}>
                <label className={styles.inlineField}>
                  <span>Показатель</span>
                  <SelectMenu
                    className={styles.select}
                    ariaLabel="Показатель рейтинга"
                    value={rank}
                    options={RANKS}
                    onChange={(value) => update({ rank: value === 'total_messages' ? null : value })}
                  />
                </label>
              </div>
              <ol className={styles.rankingList} aria-label="Рейтинг собеседников">
                {shown.map((chat, index) => {
                  const name = chat.display_name || (chat.username ? `@${chat.username}` : String(chat.chat_id));
                  return (
                    <li key={`${chat.account_id}:${chat.chat_id}`}>
                      <Link to={chatHref(chat)} className={styles.rankRow} data-chat-id={chat.chat_id}>
                        <span className={`${styles.rankPosition} tnum`}>#{index + 1}</span>
                        <Avatar chat={chat} name={name} size={36} />
                        <span className={styles.rankName}>{name}</span>
                        <strong className="tnum">{fmt(chat[rank] ?? 0)}</strong>
                      </Link>
                    </li>
                  );
                })}
              </ol>
              {hasMore ? (
                <button type="button" className={styles.moreButton} onClick={loadMore} disabled={query.isFetchingNextPage}>
                  <Icon name="chevron-down" size={16} />
                  {query.isFetchingNextPage ? 'Загружаем…' : 'Ещё собеседники'}
                </button>
              ) : null}
              {!rankedChats.length ? <p className={styles.empty}>Нет данных</p> : null}
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

export function AnalyticsPage() {
  const mobile = useIsMobile();
  return mobile ? <MobileAnalytics /> : <DesktopAnalytics />;
}
