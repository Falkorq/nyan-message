import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { ChatRow } from '../../api/types';
import type { Period } from '../../api/overview';
import { Icon } from '../../components/Icon';
import { MobileMore } from '../../components/MobileMore';
import { MobilePeriodPill } from '../../components/MobilePeriodPill';
import { plural } from '../../lib/format';
import { isPinned } from '../../lib/pins';
import { ChatRowView } from './ChatRow';
import styles from './ChatListColumn.module.css';

export type ChatListColumnProps = {
  rows: ChatRow[];
  total: number;
  q: string;
  onQ: (value: string) => void;
  favorites: boolean;
  onFavorites: (value: boolean) => void;
  sort: string;
  onSort: (value: string) => void;
  pins: string[];
  loading?: boolean;
  error?: string;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  periodControl?: ReactNode;
  period?: Period;
  onPeriod?: (value: Period) => void;
  selectedChatId?: number;
};

export function ChatListColumn({
  rows,
  total,
  q,
  onQ,
  favorites,
  onFavorites,
  sort,
  onSort,
  pins,
  loading,
  error,
  hasMore,
  loadingMore,
  onLoadMore,
  periodControl,
  period,
  onPeriod,
  selectedChatId,
}: ChatListColumnProps) {
  const [text, setText] = useState(q);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setText(q);
  }, [q]);

  useEffect(() => {
    if (text === q) return;
    const timer = setTimeout(() => onQ(text), 250);
    return () => clearTimeout(timer);
  }, [text, q, onQ]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target?.isContentEditable) return;
      event.preventDefault();
      inputRef.current?.focus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <aside className={styles.pane} aria-label="Список чатов">
      <div className={styles.header}>
        <div className={styles.titleRow}>
          <h2>Чаты</h2>
          <span className={`${styles.count} tnum`}>{total}</span>
          <MobileMore />
        </div>
        {periodControl ? <div className={styles.mobilePeriod}>{periodControl}</div> : null}
        <label className={styles.search}>
          <Icon name="search" size={22} />
          <input
            ref={inputRef}
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Найти собеседника"
            aria-label="Найти собеседника"
            maxLength={100}
            autoComplete="off"
          />
          <kbd className={styles.kbd}>/</kbd>
        </label>
        <Link to="/archive" className={styles.mobileArchive}>
          <Icon name="archive" size={19} />
          <span>Архив переписки</span>
        </Link>
        <div className={styles.filters}>
          <div className={styles.chips} role="group" aria-label="Фильтр чатов">
            <button type="button" aria-pressed={!favorites} className={!favorites ? `${styles.chip} ${styles.chipActive}` : styles.chip} onClick={() => onFavorites(false)}>
              Все
            </button>
            <button type="button" aria-pressed={favorites} className={favorites ? `${styles.chip} ${styles.chipActive}` : styles.chip} onClick={() => onFavorites(true)}>
              <Icon name="pin" size={15} />
              Закреплённые
            </button>
          </div>
          <span className={`${styles.mobileCount} tnum`}>{total} {plural(total, 'чат', 'чата', 'чатов')}</span>
          <label className={styles.sortPill}>
            <Icon name="filter" size={16} />
            <select
              className={styles.sort}
              aria-label="Сортировка"
              value={sort}
              onChange={(event) => onSort(event.target.value)}
            >
              <option value="recent">Недавние</option>
              <option value="messages">По сообщениям</option>
              <option value="peer_messages">Сообщения собеседника</option>
              <option value="voice">Голосовые</option>
              <option value="deleted">Удаления</option>
            </select>
            <Icon name="chevron-down" size={16} />
          </label>
        </div>
        {period && onPeriod ? (
          <div className={styles.mobilePeriodPill}>
            <MobilePeriodPill value={period} onChange={onPeriod} ariaLabel="Период списка" />
          </div>
        ) : null}
      </div>

      <div className={styles.list}>
        {loading && !rows.length ? (
          <div className={styles.skeletons} aria-label="Загружаем чаты" role="status">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className={styles.skeletonRow}>
                <span className={styles.skeletonAvatar} />
                <span className={styles.skeletonLines}>
                  <span />
                  <span />
                </span>
              </div>
            ))}
          </div>
        ) : null}
        {error && !rows.length ? (
          <p className={styles.message} role="alert">{error}</p>
        ) : null}
        {!loading && !error && !rows.length ? (
          <p className={styles.message}>{q || favorites ? 'Ничего не найдено' : 'Пока нет чатов'}</p>
        ) : null}
        {rows.map((chat) => (
          <ChatRowView
            key={`${chat.account_id}:${chat.chat_id}`}
            chat={chat}
            pinned={isPinned(chat, pins)}
            selected={selectedChatId === chat.chat_id}
          />
        ))}
        {hasMore ? (
          <button type="button" className={styles.more} onClick={onLoadMore} disabled={loadingMore}>
            {loadingMore ? 'Загружаем…' : 'Показать ещё'}
          </button>
        ) : null}
      </div>
    </aside>
  );
}
