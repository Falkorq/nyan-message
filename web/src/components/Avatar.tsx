import { useEffect, useMemo, useRef, useState } from 'react';
import { useAvatarStatus, type AvatarState } from '../api/avatars';
import styles from './Avatar.module.css';

export { AvatarStatusProvider } from '../api/avatars';

export type AvatarChat = {
  chat_id: number;
  account_id?: number;
  avatar_account_id?: number;
  account_ids?: number[];
};

const LABELS: Record<AvatarState | 'idle', string> = {
  idle: 'Фото загружается',
  pending: 'Фото загружается',
  ready: 'Фото загружено',
  none: 'Нет доступной фотографии',
  forbidden: 'Фото недоступно по правам Telegram',
  retry: 'Фото временно недоступно',
};

function initialOf(name: string): string {
  const cleaned = (name || '').replace(/^@/, '').trim();
  return Array.from(cleaned)[0]?.toUpperCase() || '?';
}

export function Avatar({
  chat,
  name,
  size = 40,
  className,
}: {
  chat: AvatarChat;
  name: string;
  size?: number;
  className?: string;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === 'undefined') {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: '400px' },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const account = chat.avatar_account_id ?? chat.account_id ?? 0;
  const accounts = (chat.account_ids || []).filter((id) => id !== account);
  const accountsKey = accounts.join(',');
  const item = useMemo(
    () =>
      visible && account > 0
        ? { key: `${account}:${chat.chat_id}`, account, chatId: chat.chat_id, accounts: accounts.length ? accounts : undefined }
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [visible, account, chat.chat_id, accountsKey],
  );
  const status = useAvatarStatus(item);
  const state: AvatarState | 'idle' = status?.state ?? 'idle';
  const label = LABELS[state];

  let src = '';
  if (state === 'ready' && status) {
    const params = new URLSearchParams({ account: String(account) });
    if (accountsKey) params.set('accounts', accountsKey);
    if (status.etag) params.set('v', status.etag);
    src = `/api/avatars/${chat.chat_id}?${params.toString()}`;
  }

  return (
    <span
      ref={ref}
      className={`${styles.avatar}${className ? ' ' + className : ''}`}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.38) }}
      data-state={state}
      role="img"
      aria-label={label}
      title={label}
    >
      {state === 'ready' && src ? (
        <img src={src} alt="" width={size} height={size} loading="lazy" decoding="async" />
      ) : (
        <span aria-hidden="true">{initialOf(name)}</span>
      )}
    </span>
  );
}
