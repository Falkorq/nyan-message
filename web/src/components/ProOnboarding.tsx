import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useAuth } from '../api/auth';
import { apiFetch } from '../api/client';
import type { OverviewResponse } from '../api/types';
import { Sheet } from './Sheet';
import styles from './ProOnboarding.module.css';

function overviewFromData(data: unknown): OverviewResponse | null {
  if (!data || typeof data !== 'object') return null;
  const pages = (data as { pages?: unknown }).pages;
  if (Array.isArray(pages)) return (pages[0] as OverviewResponse) || null;
  return data as OverviewResponse;
}

function findOverview(client: QueryClient): OverviewResponse | null {
  let found: OverviewResponse | null = null;
  for (const query of client.getQueryCache().getAll()) {
    const key = query.queryKey;
    if (!Array.isArray(key) || key[0] !== 'overview') continue;
    const data = overviewFromData(query.state.data);
    if (data && (data.pro_onboarding_needed !== undefined || data.membership)) found = data;
  }
  return found;
}

/**
 * One-time Pro activation dialog. It subscribes to overview queries already
 * loaded by the chats/analytics screens instead of issuing its own overview
 * request, so opening settings or archive never spends the stats rate limit.
 */
export function ProOnboarding() {
  const { me } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const claimed = useRef<string | null>(null);
  const actor = me?.actor;

  const inspect = useCallback(
    (data: OverviewResponse | null) => {
      if (!actor || !data?.pro_onboarding_needed || data.membership?.plan !== 'pro') return;
      if (claimed.current === String(actor)) return;
      claimed.current = String(actor);
      const key = 'nyan-pro-onboarding:' + actor;
      let seen = false;
      try {
        seen = Boolean(localStorage.getItem(key));
      } catch {
        seen = false;
      }
      apiFetch<{ show?: boolean }>('/api/pro-onboarding', { method: 'POST' })
        .then((result) => {
          try {
            localStorage.setItem(key, '1');
          } catch {
            // storage can be unavailable in private mode
          }
          if (!seen && result?.show) setOpen(true);
        })
        .catch(() => {
          claimed.current = null;
        });
    },
    [actor],
  );

  useEffect(() => {
    if (!me?.authenticated || !actor) return;
    inspect(findOverview(queryClient));
    const unsubscribe = queryClient.getQueryCache().subscribe((event) => {
      if (event.type !== 'updated') return;
      const key = event.query.queryKey;
      if (Array.isArray(key) && key[0] === 'overview') inspect(findOverview(queryClient));
    });
    return unsubscribe;
  }, [me?.authenticated, actor, queryClient, inspect]);

  const go = (path: string) => {
    setOpen(false);
    navigate(path);
  };

  return (
    <Sheet open={open} onClose={() => setOpen(false)} title="Pro включён">
      <p className={styles.copy}>Архив, подробная статистика, карточки и импорт теперь доступны. С чего начнём?</p>
      <div className={styles.actions}>
        <button type="button" className={styles.action} onClick={() => go('/archive?mode=deleted')}>
          Найти удалённые
        </button>
        <button type="button" className={styles.action} onClick={() => go('/cards')}>
          Собрать карточку
        </button>
        <button type="button" className={styles.action} onClick={() => go('/analytics')}>
          Обзор статистики
        </button>
      </div>
      <button type="button" className={styles.ok} onClick={() => setOpen(false)}>
        Понятно
      </button>
    </Sheet>
  );
}
