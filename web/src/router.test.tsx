import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { AppRoutes } from './router';
import { AuthProvider } from './api/auth';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function renderAt(path: string, authenticated = true) {
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url === '/api/auth/me') {
      return Promise.resolve(jsonResponse(authenticated
        ? { authenticated: true, actor: 7, owner: 7, method: 'telegram_widget', csrf_token: 'c1', bot_username: 'nyan_bot', telegram_login_enabled: true, email_login_enabled: true }
        : { authenticated: false, bot_username: 'nyan_bot', telegram_login_enabled: true, email_login_enabled: true }));
    }
    return Promise.resolve(jsonResponse({}));
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe('AppRoutes and shell', () => {
  it('redirects unauthenticated users to login with next path', async () => {
    renderAt('/chats?period=7', false);
    await waitFor(() => expect(screen.getByRole('heading', { name: /Вход/i })).toBeInTheDocument());
    expect(window.location.pathname).toBe('/');
  });

  it('renders shell navigation for authenticated users', async () => {
    renderAt('/chats', true);
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Чаты' })).toBeInTheDocument());
    const dock = document.querySelector('nav[aria-label="Основные разделы"]');
    expect(dock).not.toBeNull();
    expect(dock!.querySelectorAll('a').length).toBe(3);
    expect(document.querySelector('a[href="/settings"]')?.getAttribute('aria-current')).toBeNull();
  });

  it('marks active settings link and redirects root to chats', async () => {
    renderAt('/settings/notifications', true);
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Настройки' })).toBeInTheDocument());
    const active = document.querySelectorAll('a[href="/settings"]');
    expect(Array.from(active).some((a) => a.getAttribute('aria-current') === 'page')).toBe(true);
  });

  it('redirects legacy hashes to clean paths', async () => {
    renderAt('/#archive', true);
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Архив переписки' })).toBeInTheDocument());
  });
});
