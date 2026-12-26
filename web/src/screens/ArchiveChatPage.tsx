import { useEffect, useState, type RefObject } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import {
  archiveEventLabel,
  archiveIsOwn,
  archiveRecordName,
  archiveRecordText,
  archiveUnavailableCopy,
  ARCHIVE_MEDIA_LABELS,
  useArchiveEntriesQuery,
  useArchiveHistoryQuery,
  type ArchiveHistoryVersion,
  type ArchiveItem,
  type ArchiveMode,
  type ArchiveRecord,
} from '../api/archive';
import { Icon } from '../components/Icon';
import { MobileMore } from '../components/MobileMore';
import { useSegmentIndicator } from '../components/SegmentedIndicator';
import { Paywall } from '../components/Paywall';
import { mskDateTime } from '../lib/format';
import styles from './Archive.module.css';

const MODES: { value: ArchiveMode; label: string }[] = [
  { value: 'all', label: 'Все' },
  { value: 'deleted', label: 'Удалённые' },
  { value: 'edited', label: 'Изменённые' },
];

function isMode(value: string | null): value is ArchiveMode {
  return value === 'all' || value === 'edited' || value === 'deleted';
}

function mediaLabel(record?: ArchiveRecord | null): string {
  const type = String(record?.type || '');
  if (!type || type === 'text') return '';
  return ARCHIVE_MEDIA_LABELS[type] || 'Вложение';
}

function EntryBody({ record, bodyState }: { record?: ArchiveRecord | null; bodyState?: string }) {
  if (!record) return <p className={`${styles.entryBody} ${styles.unavailable}`}>{archiveUnavailableCopy(bodyState)}</p>;
  const text = archiveRecordText(record);
  const media = mediaLabel(record);
  const details = record.details ? String(record.details) : '';
  if (!text && !media && !details) return <p className={`${styles.entryBody} ${styles.unavailable}`}>Текст пуст.</p>;
  return (
    <>
      {text ? <p className={styles.entryBody}>{text}</p> : null}
      {media ? <span className={styles.attachment}>{media}</span> : null}
      {details ? <p className={styles.entryBody}>{details}</p> : null}
    </>
  );
}

function stateBadge(item: ArchiveItem): { label: string; cls: string } | null {
  if (item.state === 'deleted' || item.kind === 'delete') return { label: 'Удалено', cls: `${styles.badge} ${styles.badgeDeleted}` };
  if (item.state === 'edited' || item.kind === 'edit' || (item.edits || 0) > 0) return { label: 'Изменено', cls: `${styles.badge} ${styles.badgeEdited}` };
  if (item.state === 'archived') return { label: 'Архив', cls: styles.badge };
  return null;
}

function VersionBody({ version }: { version: ArchiveHistoryVersion }) {
  if (!version.record) return <p className={`${styles.entryBody} ${styles.unavailable}`}>{archiveUnavailableCopy('not_saved')}</p>;
  return <EntryBody record={version.record} bodyState="ready" />;
}

function HistoryBlock({ entry }: { entry: number }) {
  const query = useArchiveHistoryQuery(entry);
  const versions = query.data?.pages.flatMap((page) => page.items) || [];
  if (query.isLoading) {
    return <div className={styles.history} role="status">Загружаем историю версий…</div>;
  }
  if (query.isError) {
    return <div className={styles.history} role="alert">Не удалось загрузить историю версий.</div>;
  }
  return (
    <div className={styles.history} aria-label="История версий">
      {versions.map((version) => (
        <div key={version.id} className={styles.version} data-version-id={version.id}>
          <span className={styles.versionMeta}>
            {archiveEventLabel(version.kind)} · {mskDateTime(Number(version.observed_at || 0))}
          </span>
          <VersionBody version={version} />
        </div>
      ))}
      {query.hasNextPage ? (
        <button type="button" className={styles.historyToggle} onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>
          {query.isFetchingNextPage ? 'Загружаем…' : 'Показать ещё версии'}
        </button>
      ) : null}
    </div>
  );
}

function ArchiveEntry({ item }: { item: ArchiveItem }) {
  const [expanded, setExpanded] = useState(false);
  const own = archiveIsOwn(item);
  const author = own ? 'Ты' : archiveRecordName(item.record);
  const badge = stateBadge(item);
  const time = Number(item.sent_at ?? item.record?.sent_at ?? item.observed_at ?? 0);
  return (
    <article className={styles.entry} data-entry-id={item.id} data-state={item.state}>
      <div className={styles.entryMeta}>
        <span className={styles.author}>{author}</span>
        <time dateTime={new Date(time * 1000).toISOString()}>{mskDateTime(time)}</time>
        {badge ? <span className={badge.cls}>{badge.label}</span> : null}
        {!item.body_is_current && item.state !== 'deleted' && item.state !== 'edited' && item.state !== 'archived' ? (
          <span className={styles.badge}>Архивная копия</span>
        ) : null}
      </div>
      <EntryBody record={item.record} bodyState={item.body_state} />
      {item.match?.in_history ? (
        <p className={styles.match}>
          Совпадение с версией от {mskDateTime(Number(item.match.observed_at || 0))}: {item.match.text || 'без текста'}
        </p>
      ) : null}
      {item.history_available && item.history_entry ? (
        <>
          <button
            type="button"
            className={styles.historyToggle}
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
          >
            <Icon name={expanded ? 'chevron-down' : 'chevron-right'} size={14} />
            История версий
          </button>
          {expanded ? <HistoryBlock entry={item.history_entry} /> : null}
        </>
      ) : null}
    </article>
  );
}

export function ArchiveChatPage() {
  const { chatId = '' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const account = searchParams.get('account') || 'all';
  const modeRaw = searchParams.get('mode');
  const mode: ArchiveMode = isMode(modeRaw) ? modeRaw : 'all';
  const urlQ = searchParams.get('q') || '';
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
          if (text.trim()) next.set('q', text.trim());
          else next.delete('q');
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

  const query = useArchiveEntriesQuery({ account, chat: chatId, q: urlQ, mode });
  const error = query.error as ApiError | null;
  const modeIndicator = useSegmentIndicator(Math.max(0, MODES.findIndex((item) => item.value === mode)));

  if (error && (error.status === 403 || error.code === 'pro_required')) {
    return <Paywall />;
  }

  const items = query.data?.pages.flatMap((page) => page.items) || [];
  const loading = query.isLoading || (query.isFetching && !query.data);

  return (
    <div className={styles.page}>
      <Link to="/archive" className={styles.back}>
        <Icon name="arrow-left" size={18} />
        <span>Архив</span>
      </Link>
      <header className={styles.head}>
        <div className={styles.headRow}>
          <h1>Архив переписки</h1>
          <MobileMore />
        </div>
      </header>

      <div className={styles.toolbar}>
        <label className={styles.search}>
          <Icon name="search" size={17} />
          <input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Поиск по сообщениям"
            aria-label="Поиск в архиве"
            maxLength={200}
          />
        </label>
        <div
          className={styles.modes}
          role="group"
          aria-label="Фильтр записей"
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
        {loading ? <p className={styles.loading} role="status">Загружаем сообщения…</p> : null}
        {!loading && !error && !items.length ? (
          <p className={styles.empty}>{urlQ ? 'Ничего не найдено' : 'Нет записей'}</p>
        ) : null}
        {items.map((item) => (
          <ArchiveEntry key={item.id} item={item} />
        ))}
      </div>

      {query.hasNextPage ? (
        <button type="button" className={styles.more} onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>
          {query.isFetchingNextPage ? 'Загружаем…' : 'Показать ещё'}
        </button>
      ) : null}
    </div>
  );
}
