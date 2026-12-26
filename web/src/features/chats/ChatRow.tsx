import { Link } from 'react-router-dom';
import type { ChatRow as ChatRowType } from '../../api/types';
import { Avatar } from '../../components/Avatar';
import { Icon } from '../../components/Icon';
import { date, fmt, messages } from '../../lib/format';
import styles from './ChatRow.module.css';

export function chatHref(chat: Pick<ChatRowType, 'account_id' | 'chat_id'>): string {
  const account = chat.account_id === 0 ? 'all' : String(chat.account_id);
  return `/chats/${chat.chat_id}?account=${account}`;
}

export function ChatRowView({
  chat,
  pinned = false,
  selected = false,
}: {
  chat: ChatRowType;
  pinned?: boolean;
  selected?: boolean;
}) {
  const name = chat.display_name || (chat.username ? `@${chat.username}` : String(chat.chat_id));
  return (
    <Link
      to={chatHref(chat)}
      className={styles.row}
      aria-current={selected ? 'page' : undefined}
      data-pinned={pinned ? 'true' : undefined}
      data-chat-id={chat.chat_id}
    >
      <Avatar chat={chat} name={name} size={40} />
      <span className={styles.copy}>
        <span className={styles.nameRow}>
          <span className={styles.name}>{name}</span>
          {pinned ? (
            <span className={styles.pinMark} title="Закреплён">
              <Icon name="pin" size={13} />
            </span>
          ) : null}
        </span>
        <span className={styles.meta}>
          {chat.username ? `@${chat.username} · ` : ''}
          {chat.last_at ? `Общались ${date(chat.last_at)}` : 'Нет сообщений'}
        </span>
      </span>
      <span className={styles.value}>
        <strong className="tnum">{fmt(chat.total_messages)}</strong>
        <small>{messages(chat.total_messages)}</small>
      </span>
    </Link>
  );
}
