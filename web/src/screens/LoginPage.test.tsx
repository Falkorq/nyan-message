import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../api/auth';
import { RequireAuth } from '../router';
import { LoginPage } from './LoginPage';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function Target() {
  const location = useLocation();
  return <div>target:{location.pathname}{location.search}</div>;
}

function renderLogin(path = '/login') {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/chats" element={<Target />} />
          <Route path="/pay" element={<Target />} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

const anonymous = {
  authenticated: false,
  bot_username: 'nyan_bot',
  telegram_login_enabled: true,
  smtp_configured: true,
  email_login_enabled: true,
};

const authenticated = {
  ...anonymous,
  authenticated: true,
  actor: 7,
  owner: 7,
  csrf_token: 'csrf-7',
};

afterEach(() => {
  vi.useRealTimers();
});

describe('LoginPage', () => {
  it('injects the Telegram widget with a sanitized next target', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(anonymous)));
    const { container } = renderLogin('/login?next=%2F%2Fevil.com');
    await waitFor(() => expect(container.querySelector('script[data-telegram-login]')).not.toBeNull());
    const script = container.querySelector('script[data-telegram-login]')!;
    expect(script.getAttribute('data-telegram-login')).toBe('nyan_bot');
    expect(script.getAttribute('data-size')).toBe('large');
    expect(script.getAttribute('src')).toBe('https://telegram.org/js/telegram-widget.js?22');
    const authUrl = new URL(script.getAttribute('data-auth-url') || 'http://x');
    expect(authUrl.origin).toBe(window.location.origin);
    expect(authUrl.pathname).toBe('/api/auth/telegram/widget/callback');
    expect(authUrl.searchParams.get('next')).toBe('/chats');
  });

  it('keeps safe relative next target and redirects authenticated users', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ authenticated: true, actor: 7 }));
    vi.stubGlobal('fetch', fetchMock);
    renderLogin('/login?next=%2Fpay%3Fprovider%3Dplatega');
    await waitFor(() => expect(screen.getByText('target:/pay?provider=platega')).toBeInTheDocument());
  });

  it('starts bot login, polls, refreshes auth state and navigates on authenticated', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('open', vi.fn());
    let authed = false;
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/auth/me') return Promise.resolve(jsonResponse(authed ? authenticated : anonymous));
      if (url === '/api/auth/telegram/start' && init?.method === 'POST') {
        return Promise.resolve(jsonResponse({ token: 'tok1', bot_url: 'https://t.me/nyan_bot?start=login_tok1' }));
      }
      if (url === '/api/auth/telegram/poll?token=tok1') {
        authed = true;
        return Promise.resolve(jsonResponse({ status: 'authenticated' }));
      }
      return Promise.reject(new Error('unexpected ' + url));
    });
    vi.stubGlobal('fetch', fetchMock);
    renderLogin('/login?next=%2Fpay');
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByRole('heading', { name: /Вход/i })).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Войти через бота' }));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(window.open).toHaveBeenCalledWith('https://t.me/nyan_bot?start=login_tok1', '_blank', 'noopener');
    expect(screen.getByText('Подтверди вход в боте.')).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText('target:/pay')).toBeInTheDocument();
    const meCalls = fetchMock.mock.calls.filter(([url]) => String(url) === '/api/auth/me').length;
    expect(meCalls).toBe(2);
  });

  it('does not bounce back to login after bot login when the protected route checks auth', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('open', vi.fn());
    let authed = false;
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/auth/me') return Promise.resolve(jsonResponse(authed ? authenticated : anonymous));
      if (url === '/api/auth/telegram/start' && init?.method === 'POST') {
        return Promise.resolve(jsonResponse({ token: 'tok3', bot_url: 'https://t.me/nyan_bot?start=login_tok3' }));
      }
      if (url === '/api/auth/telegram/poll?token=tok3') {
        authed = true;
        return Promise.resolve(jsonResponse({ status: 'authenticated' }));
      }
      return Promise.reject(new Error('unexpected ' + url));
    });
    vi.stubGlobal('fetch', fetchMock);
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/login?next=%2Fchats']}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/chats" element={<RequireAuth><div>chats-protected</div></RequireAuth>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>,
    );
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Войти через бота' }));
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText('chats-protected')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /Вход/i })).not.toBeInTheDocument();
    const meCalls = fetchMock.mock.calls.filter(([url]) => String(url) === '/api/auth/me').length;
    expect(meCalls).toBe(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(screen.getByText('chats-protected')).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url) === '/api/auth/me').length).toBe(2);
  });

  it('supports email start and verify', async () => {
    let authed = false;
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/auth/me') return Promise.resolve(jsonResponse(authed ? authenticated : anonymous));
      if (url === '/api/auth/email/login/start') {
        expect(JSON.parse(String(init?.body))).toEqual({ email: 'user@example.com' });
        return Promise.resolve(jsonResponse({ ok: true }));
      }
      if (url === '/api/auth/email/login/verify') {
        expect(JSON.parse(String(init?.body))).toEqual({ email: 'user@example.com', code: '123456' });
        authed = true;
        return Promise.resolve(jsonResponse({ ok: true }));
      }
      return Promise.reject(new Error('unexpected ' + url));
    });
    vi.stubGlobal('fetch', fetchMock);
    renderLogin('/login?next=%2Fchats%3Fperiod%3D7');
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Почта' })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('tab', { name: 'Почта' }));
    fireEvent.change(screen.getByLabelText('Почта'), { target: { value: 'user@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отправить код' }));
    await waitFor(() => expect(screen.getByLabelText('Код из письма')).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Код из письма'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }));
    await waitFor(() => expect(screen.getByText('target:/chats?period=7')).toBeInTheDocument());
    expect(fetchMock.mock.calls.filter(([url]) => String(url) === '/api/auth/me').length).toBe(2);
  });

  it('shows login_error message', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(anonymous)));
    renderLogin('/login?login_error=1');
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Ошибка входа через Telegram'));
  });

  it('clears the poll timer on unmount', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('open', vi.fn());
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/auth/me') return Promise.resolve(jsonResponse(anonymous));
      if (url === '/api/auth/telegram/start' && init?.method === 'POST') {
        return Promise.resolve(jsonResponse({ token: 'tok2', bot_url: 'https://t.me/nyan_bot?start=x' }));
      }
      if (url.startsWith('/api/auth/telegram/poll')) return Promise.resolve(jsonResponse({ status: 'pending' }));
      return Promise.resolve(jsonResponse({}));
    });
    vi.stubGlobal('fetch', fetchMock);
    const { unmount } = renderLogin('/login');
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Войти через бота' }));
      await Promise.resolve();
      await Promise.resolve();
    });
    const callsBefore = fetchMock.mock.calls.length;
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetchMock.mock.calls.length).toBe(callsBefore);
  });
});
