import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { apiFetch, setCsrfToken } from './client';
import type { AuthMe } from './types';

export type LoginMethods = {
  bot_username: string;
  telegram_login_enabled: boolean;
  email_login_enabled: boolean;
  smtp_configured: boolean;
};

type AuthContextValue = {
  me: AuthMe | null;
  loading: boolean;
  loginMethods: LoginMethods;
  refresh: () => Promise<AuthMe>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  setEmail: (email: string | null) => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

const EMPTY_ME: AuthMe = { authenticated: false };

function methodsFrom(me: AuthMe | null): LoginMethods {
  return {
    bot_username: me?.bot_username || '',
    telegram_login_enabled: Boolean(me?.telegram_login_enabled),
    email_login_enabled: Boolean(me?.email_login_enabled),
    smtp_configured: Boolean(me?.smtp_configured || me?.email_login_enabled),
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<AuthMe | null>(null);
  const [loading, setLoading] = useState(true);

  const applyMe = useCallback((next: AuthMe | null) => {
    if (next?.authenticated) setCsrfToken(next.csrf_token || '');
    else setCsrfToken('');
    setMe(next);
  }, []);

  const refresh = useCallback(async () => {
    const next = await apiFetch<AuthMe>('/api/auth/me');
    applyMe(next);
    return next;
  }, [applyMe]);

  useEffect(() => {
    let alive = true;
    apiFetch<AuthMe>('/api/auth/me')
      .then((next) => {
        if (alive) applyMe(next);
      })
      .catch(() => {
        if (alive) applyMe(EMPTY_ME);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [applyMe]);

  useEffect(() => {
    const onUnauthorized = () => {
      setCsrfToken('');
      setMe((current) => (current?.authenticated ? { ...EMPTY_ME, bot_username: current.bot_username, telegram_login_enabled: current.telegram_login_enabled, email_login_enabled: current.email_login_enabled, smtp_configured: current.smtp_configured } : current));
    };
    window.addEventListener('nyan:unauthorized', onUnauthorized);
    return () => window.removeEventListener('nyan:unauthorized', onUnauthorized);
  }, []);

  const logout = useCallback(async () => {
    await apiFetch('/api/auth/logout', { method: 'POST' });
    applyMe(EMPTY_ME);
  }, [applyMe]);

  const logoutAll = useCallback(async () => {
    await apiFetch('/api/auth/logout_all', { method: 'POST' });
    applyMe(EMPTY_ME);
  }, [applyMe]);

  const setEmail = useCallback((email: string | null) => {
    setMe((current) => (current ? { ...current, email, email_verified_at: email ? current.email_verified_at ?? null : null } : current));
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ me, loading, loginMethods: methodsFrom(me), refresh, logout, logoutAll, setEmail }),
    [me, loading, refresh, logout, logoutAll, setEmail],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}

export function currentPathWithSearch(location: Pick<Location, 'pathname' | 'search'> = window.location): string {
  return `${location.pathname}${location.search}`;
}

export function loginPath(next: string): string {
  const safe = next.startsWith('/') && !next.startsWith('//') && !next.includes('\\') ? next : '/chats';
  return `/login?next=${encodeURIComponent(safe)}`;
}
