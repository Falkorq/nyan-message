import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../api/auth';
import { apiFetch } from '../api/client';
import type { OverviewResponse } from '../api/types';
import { Sheet } from './Sheet';
import styles from './ProOnboarding.module.css';

const ONBOARDING_QUERY = ['overview', 'onboarding'];

export function ProOnboarding() {
  const { me } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const claimed = useRef<string | null>(null);
  const actor = me?.actor;

  const query = useQuery<OverviewResponse>({
    queryKey: ONBOARDING_QUERY,
    queryFn: ({ signal }) =>
      apiFetch<OverviewResponse>('/api/overview?ranking=0&period=30&account=&q=&sort=recent&pins=&favorites=0', { signal }),
    enabled: Boolean(me?.authenticated && actor),
    staleTime: 20_000,
    retry: false,
  });

  useEffect(() => {
    const data = query.data;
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
          // ignore storage errors
        }
        queryClient.setQueryData<OverviewResponse>(ONBOARDING_QUERY, (previous) =>
          previous ? { ...previous, pro_onboarding_needed: false } : previous,
        );
        if (!seen && result?.show) setOpen(true);
      })
      .catch(() => {
        claimed.current = null;
      });
  }, [actor, query.data, queryClient]);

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
