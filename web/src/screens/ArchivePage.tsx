import { useEffect, useState, type RefObject } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import {
  useArchiveChatsQuery,
  type ArchiveChat,
  type ArchiveMode,
} from '../api/archive';
import { Avatar } from '../components/Avatar';
import { Icon } from '../components/Icon';
import { MobileMore } from '../components/MobileMore';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { Paywall } from '../components/Paywall';
import { fmt, mskDateTime, plural } from '../lib/format';
import styles from './Archive.module.css';

const MODES: { value: ArchiveMode; label: string }[] = [
  { value: 'all', label: 'Все' },
  { value: 'deleted', label: 'Удалённые' },
  { value: 'edited', label: 'Изменённые' },
];

function isMode(value: string | null): value is ArchiveMode {
  return value === 'all' || value === 'edited' || value === 'deleted';
}

function chatName(chat: ArchiveChat): string {
  const name = String(chat.name || chat.display_name || '').trim();
  if (name && !/^\d+$/.test(name)) return name;
  const username = String(chat.username || '').trim().replace(/^@/, '');
  return username ? `@${username}` : 'Чат без названия';
}

export function ArchivePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const account = searchParams.get('account') || 'all';
  const modeRaw = searchParams.get('mode');
  const mode: ArchiveMode = isMode(modeRaw) ? modeRaw : 'all';
  const urlQ = searchParams.get('chat_q') || '';
  const [text, setText] = useState(urlQ);

  useEffect(() => {
    setText(urlQ);
  }, [urlQ]);

  useEffect(() => {
    if (text === urlQ) return;
    const timer = setTimeout(() => {
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          if (text.trim()) next.set('chat_q', text.trim());
          else next.delete('chat_q');
          return next;
        },
        { replace: true },
      );
    }, 250);
    return () => clearTimeout(timer);
  }, [text, urlQ, setSearchParams]);

  const setMode = (value: ArchiveMode) => {
    setSearchParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value === 'all') next.delete('mode');
        else next.set('mode', value);
        return next;
      },
      { replace: true },
    );
  };

  const query = useArchiveChatsQuery({ account, chat_q: urlQ, mode });
  const error = query.error as ApiError | null;
  const modeIndicator = useSegmentIndicator(Math.max(0, MODES.findIndex((item) => item.value === mode)));

  if (error && (error.status === 403 || error.code === 'pro_required')) {
    return <Paywall />;
  }

  const chats = query.data?.pages.flatMap((page) => page.chats) || [];
  const loading = query.isLoading || (query.isFetching && !query.data);

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div className={styles.headRow}>
          <h1>Архив переписки</h1>
          <MobileMore />
        </div>
        <p className={styles.mobileSubtitle}>Сохранённые сообщения</p>
      </header>

      <div className={styles.mobileNavRow}>
        <Link to="/chats" className={styles.mobileBack}><Icon name="arrow-left" size={18} /><span>К чатам</span></Link>
        <span>Все твои аккаунты</span>
      </div>

      <div className={styles.toolbar}>
        <label className={styles.search}>
          <Icon name="search" size={17} />
          <input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Поиск чата"
            aria-label="Поиск чатов в архиве"
            maxLength={200}
          />
        </label>
        <div
          className={styles.modes}
          role="group"
          aria-label="Фильтр архива"
          ref={modeIndicator.ref as RefObject<HTMLDivElement>}
        >
          <span className={`segment-indicator ${styles.modeIndicator}`} style={modeIndicator.style} aria-hidden="true" />
          {MODES.map((item) => (
            <button
              key={item.value}
              type="button"
              data-segment
              aria-pressed={mode === item.value}
              className={mode === item.value ? `${styles.mode} ${styles.modeActive}` : styles.mode}
              onClick={() => setMode(item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {error ? <p className={styles.error} role="alert">{error.message || 'Не удалось загрузить архив.'}</p> : null}

      <div className={styles.panel}>
        {loading ? <p className={styles.loading} role="status">Загружаем архив…</p> : null}
        {!loading && !error && !chats.length ? (
          <p className={styles.empty}>{urlQ ? 'Ничего не найдено' : 'Архив пуст'}</p>
        ) : null}
        {chats.map((chat) => {
          const name = chatName(chat);
          const params = new URLSearchParams({ account: String(chat.account_id) });
          if (mode !== 'all') params.set('mode', mode);
          return (
            <Link
              key={`${chat.account_id}:${chat.chat_id}`}
              to={`/archive/${chat.chat_id}?${params.toString()}`}
              className={styles.chatRow}
              data-chat-id={chat.chat_id}
            >
              <Avatar chat={{ chat_id: chat.chat_id, account_id: chat.account_id }} name={name} size={40} />
              <span className={styles.chatCopy}>
                <span className={styles.chatName}>{name}</span>
                <span className={styles.chatMeta}>
                  {chat.last_at ? `Последнее · ${mskDateTime(chat.last_at)}` : '—'}
                </span>
              </span>
              <span className={styles.chatCount}>
                <strong className="tnum">{fmt(chat.messages)}</strong>
                <small>{plural(chat.messages, 'сообщение', 'сообщения', 'сообщений')}</small>
              </span>
            </Link>
          );
        })}
      </div>

      {query.hasNextPage ? (
        <button type="button" className={styles.more} onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>
          {query.isFetchingNextPage ? 'Загружаем…' : 'Показать ещё'}
        </button>
      ) : null}
    </div>
  );
}
