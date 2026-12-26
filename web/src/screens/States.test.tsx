import { useState } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { EmptyState, ErrorState, Skeleton } from '../components/States';
import { Paywall } from '../components/Paywall';
import { Sheet } from '../components/Sheet';
import { ProOnboarding } from '../components/ProOnboarding';
import { AuthProvider } from '../api/auth';
import { RequireAuth } from '../router';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function SheetHarness() {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>Открыть окно</button>
      <Sheet open={open} onClose={() => setOpen(false)} title="Окно">
        <button type="button">Внутри</button>
      </Sheet>
    </div>
  );
}

describe('Sheet', () => {
  it('focuses the dialog, traps Escape, locks body scroll and restores focus', () => {
    render(<SheetHarness />);
    const opener = screen.getByRole('button', { name: 'Открыть окно' });
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole('dialog', { name: 'Окно' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(document.body.style.overflow).toBe('hidden');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(opener);
    expect(document.body.style.overflow).toBe('');
  });

  it('closes on close button and backdrop click', () => {
    render(<SheetHarness />);
    fireEvent.click(screen.getByRole('button', { name: 'Открыть окно' }));
    fireEvent.click(screen.getByRole('button', { name: 'Закрыть' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Открыть окно' }));
    const overlay = document.querySelector('[class*="overlay"]')!;
    fireEvent.mouseDown(overlay);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('Paywall', () => {
  it('uses web checkout and shows price when web checkout enabled', () => {
    render(<Paywall pricing={{ price_rub: '149', price_stars: 199, web_checkout_enabled: true, payment_bot_username: 'pay_bot' }} />);
    expect(screen.getByRole('heading', { name: 'Эта функция доступна в Pro' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
    expect(screen.getByRole('link', { name: 'Мой тариф' })).toHaveAttribute('href', '/settings/subscription');
    expect(screen.getByText(/149 ₽ \/ 30 дней/)).toBeInTheDocument();
    expect(screen.getByText(/199 Stars/)).toBeInTheDocument();
  });

  it('uses payment bot when web checkout is disabled', () => {
    render(<Paywall pricing={{ web_checkout_enabled: false, payment_bot_username: 'pay_bot' }} />);
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', 'https://t.me/pay_bot?start=pay');
  });

  it('falls back to /pay without pricing', () => {
    render(<Paywall />);
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
    expect(screen.getByRole('link', { name: 'Мой тариф' })).toHaveAttribute('href', '/settings/subscription');
    expect(screen.queryByText(/₽/)).not.toBeInTheDocument();
  });
});

describe('state primitives', () => {
  it('ErrorState invokes retry callback', () => {
    const onRetry = vi.fn();
    render(<ErrorState title="Ошибка" message="Не получилось" onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Не получилось');
    fireEvent.click(screen.getByRole('button', { name: 'Повторить' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('EmptyState renders title, note, action and Skeleton is decorative', () => {
    render(
      <div>
        <EmptyState title="Пусто" note="Пока ничего нет" action={<button type="button">Добавить</button>} />
        <Skeleton width={120} height={12} />
      </div>,
    );
    expect(screen.getByText('Пусто')).toBeInTheDocument();
    expect(screen.getByText('Пока ничего нет')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Добавить' })).toBeInTheDocument();
  });
});

const authMe = {
  authenticated: true, actor: 7, owner: 7, method: 'telegram_widget', csrf_token: 'csrf-1',
  email: null, telegram_login_enabled: true, email_login_enabled: true, bot_username: 'nyan_bot',
};

function renderOnboarding(options: { show?: boolean; needed?: boolean; localSeen?: boolean } = {}) {
  if (options.localSeen) localStorage.setItem('nyan-pro-onboarding:7', '1');
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/auth/me') return Promise.resolve(jsonResponse(authMe));
    if (url.pathname === '/api/pro-onboarding' && init?.method === 'POST') {
      return Promise.resolve(jsonResponse({ show: options.show ?? true }));
    }
    return Promise.resolve(jsonResponse({}));
  });
  vi.stubGlobal('fetch', fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['overview', 'chats', 'seed'], {
    pages: [{
      pro_onboarding_needed: options.needed ?? true,
      membership: { plan: 'pro', pro_until: 0, complimentary: false },
    }],
    pageParams: [0],
  });
  render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={['/chats']}>
          <Routes>
            <Route path="/chats" element={<div>chats-page</div>} />
            <Route path="/archive" element={<div>archive-page</div>} />
            <Route path="/cards" element={<div>cards-page</div>} />
            <Route path="/analytics" element={<div>analytics-page</div>} />
          </Routes>
          <ProOnboarding />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { fetchMock };
}

describe('Pro onboarding', () => {
  it('shows once when needed, claims on server, marks local storage and closes', async () => {
    const { fetchMock } = renderOnboarding();
    const dialog = await screen.findByRole('dialog', { name: 'Pro включён' });
    expect(dialog).toHaveTextContent('Архив, подробная статистика, карточки и импорт теперь доступны');
    expect(localStorage.getItem('nyan-pro-onboarding:7')).toBe('1');
    expect(fetchMock.mock.calls.some(([input, init]) => String(input) === '/api/pro-onboarding' && init?.method === 'POST')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Понятно' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('chats-page'));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('navigates from onboarding action button', async () => {
    renderOnboarding();
    await screen.findByRole('dialog', { name: 'Pro включён' });
    fireEvent.click(screen.getByRole('button', { name: 'Найти удалённые' }));
    expect(screen.getByText('archive-page')).toBeInTheDocument();
  });

  it('does not show again when local storage already marks it seen', async () => {
    const { fetchMock } = renderOnboarding({ localSeen: true, show: true });
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input]) => String(input) === '/api/pro-onboarding')).toBe(true);
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('does nothing when pro_onboarding_needed is false and never fetches overview itself', async () => {
    const { fetchMock } = renderOnboarding({ needed: false });
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input]) => String(input) === '/api/auth/me')).toBe(true);
    });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock.mock.calls.some(([input]) => String(input).startsWith('/api/overview'))).toBe(false);
    expect(fetchMock.mock.calls.some(([input]) => String(input) === '/api/pro-onboarding')).toBe(false);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('RequireAuth 401 integration', () => {
  it('redirects to login when apiFetch dispatches nyan:unauthorized', async () => {
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost');
      if (url.pathname === '/api/auth/me') return Promise.resolve(jsonResponse(authMe));
      return Promise.resolve(jsonResponse({ error: 'Войди', code: 'auth_expired' }, 401));
    }));
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/chats']}>
            <Routes>
              <Route path="/chats" element={<RequireAuth><div>chats-protected</div></RequireAuth>} />
              <Route path="/login" element={<div>login-page</div>} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText('chats-protected')).toBeInTheDocument());
    act(() => {
      window.dispatchEvent(new CustomEvent('nyan:unauthorized'));
    });
    await waitFor(() => expect(screen.getByText('login-page')).toBeInTheDocument());
  });
});
