import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { apiFetch } from './client';

export type AvatarState = 'ready' | 'pending' | 'none' | 'forbidden' | 'retry';

export type AvatarEntry = { state: AvatarState; etag: string | null };

export type AvatarItem = {
  key: string;
  account: number;
  chatId: number;
  accounts?: number[];
};

const DELAYS = [600, 1200, 2000, 3000];
const VALID: AvatarState[] = ['ready', 'pending', 'none', 'forbidden', 'retry'];

type AvatarContextValue = {
  statuses: Record<string, AvatarEntry>;
  register: (item: AvatarItem) => void;
  unregister: (key: string) => void;
};

const AvatarContext = createContext<AvatarContextValue | null>(null);

function itemSignature(item: AvatarItem) {
  return `${item.key}|${item.account}|${item.chatId}|${(item.accounts || []).join('.')}`;
}

function usePollingStatuses(items: AvatarItem[]): Record<string, AvatarEntry> {
  const [statuses, setStatuses] = useState<Record<string, AvatarEntry>>({});
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const signature = items.map(itemSignature).sort().join('~');

  useEffect(() => {
    const current = itemsRef.current;
    if (!current.length) return;
    const controller = new AbortController();
    const timers = new Set<ReturnType<typeof setTimeout>>();
    let cancelled = false;
    const started = Date.now();

    type Group = { account: number; accounts: number[]; items: AvatarItem[] };
    const groups = new Map<string, Group>();
    for (const item of current) {
      const accounts = item.accounts || [];
      const groupKey = `${item.account}|${accounts.join(',')}`;
      let group = groups.get(groupKey);
      if (!group) {
        group = { account: item.account, accounts, items: [] };
        groups.set(groupKey, group);
      }
      group.items.push(item);
    }

    const run = async (group: Group, round: number) => {
      if (cancelled) return;
      const query: Record<string, string | number> = {
        account: group.account,
        chats: group.items.map((item) => item.chatId).join(','),
      };
      if (group.accounts.length) query.accounts = group.accounts.join(',');
      try {
        const data = await apiFetch<{ items: Record<string, { state?: string; etag?: string | null }> }>(
          '/api/avatars/status',
          { query, signal: controller.signal },
        );
        if (cancelled) return;
        const updates: Record<string, AvatarEntry> = {};
        for (const item of group.items) {
          const raw = data.items?.[String(item.chatId)];
          if (!raw) {
            updates[item.key] = { state: 'none', etag: null };
            continue;
          }
          const state = VALID.includes(raw.state as AvatarState) ? (raw.state as AvatarState) : 'retry';
          updates[item.key] = { state, etag: typeof raw.etag === 'string' ? raw.etag : null };
        }
        setStatuses((previous) => ({ ...previous, ...updates }));
        const stillPending = Object.values(updates).some((entry) => entry.state === 'pending');
        if (stillPending && Date.now() - started < 30000) {
          const delay = DELAYS[Math.min(round, DELAYS.length - 1)];
          const timer = setTimeout(() => {
            timers.delete(timer);
            void run(group, round + 1);
          }, delay);
          timers.add(timer);
        }
      } catch {
        if (cancelled) return;
        setStatuses((previous) => {
          const next = { ...previous };
          for (const item of group.items) {
            if (next[item.key]?.state !== 'ready') next[item.key] = { state: 'retry', etag: null };
          }
          return next;
        });
      }
    };

    for (const group of groups.values()) void run(group, 0);
    return () => {
      cancelled = true;
      controller.abort();
      timers.forEach((timer) => clearTimeout(timer));
    };
  }, [signature]);

  return statuses;
}

export function AvatarStatusProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Map<string, AvatarItem>>(() => new Map());

  const register = useCallback((item: AvatarItem) => {
    setItems((previous) => {
      const existing = previous.get(item.key);
      if (existing && itemSignature(existing) === itemSignature(item)) return previous;
      const next = new Map(previous);
      next.set(item.key, item);
      return next;
    });
  }, []);

  const unregister = useCallback((key: string) => {
    setItems((previous) => {
      if (!previous.has(key)) return previous;
      const next = new Map(previous);
      next.delete(key);
      return next;
    });
  }, []);

  const list = useMemo(() => Array.from(items.values()), [items]);
  const statuses = usePollingStatuses(list);
  const value = useMemo(() => ({ statuses, register, unregister }), [statuses, register, unregister]);
  return <AvatarContext.Provider value={value}>{children}</AvatarContext.Provider>;
}

export function useAvatarStatus(item: AvatarItem | null): AvatarEntry | null {
  const ctx = useContext(AvatarContext);
  const register = ctx?.register;
  const unregister = ctx?.unregister;
  const key = item?.key || '';
  const account = item?.account ?? 0;
  const chatId = item?.chatId ?? 0;
  const accountsKey = (item?.accounts || []).join(',');

  useEffect(() => {
    if (!register || !unregister || !item) return;
    register(item);
    return () => unregister(item.key);
  }, [register, unregister, key, account, chatId, accountsKey]);

  if (!item || !ctx) return null;
  return ctx.statuses[item.key] ?? { state: 'pending', etag: null };
}
