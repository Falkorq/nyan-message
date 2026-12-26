import { act, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from './auth';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function Probe() {
  const { me, loading, loginMethods, logout } = useAuth();
  return (
    <div>
      <span data-testid="loading">{String(loading)}</span>
      <span data-testid="auth">{String(Boolean(me?.authenticated))}</span>
      <span data-testid="methods">{JSON.stringify(loginMethods)}</span>
      <button onClick={() => logout()}>logout</button>
    </div>
  );
}

describe('AuthProvider', () => {
  it('loads unauthenticated auth/me and exposes login methods', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
      authenticated: false, bot_username: 'nyan_bot', telegram_login_enabled: true, email_login_enabled: true,
    })));
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('auth')).toHaveTextContent('false');
    expect(screen.getByTestId('methods')).toHaveTextContent('"telegram_login_enabled":true');
  });

  it('sets csrf token for authenticated session and sends it on logout', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        authenticated: true, actor: 7, owner: 7, method: 'telegram_widget', csrf_token: 'csrf-1',
        email: null, telegram_login_enabled: true, email_login_enabled: true, bot_username: 'nyan_bot',
      }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
      .mockResolvedValueOnce(jsonResponse({ authenticated: false }));
    vi.stubGlobal('fetch', fetchMock);
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('true'));
    await act(async () => {
      screen.getByText('logout').click();
    });
    const logoutCall = fetchMock.mock.calls.find(([url]) => url === '/api/auth/logout');
    expect(logoutCall).toBeTruthy();
    expect(logoutCall?.[1].headers['X-CSRF-Token']).toBe('csrf-1');
  });

  it('clears the session on nyan:unauthorized event', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
      authenticated: true, actor: 7, owner: 7, method: 'telegram_widget', csrf_token: 'csrf-1',
      email: null, telegram_login_enabled: true, email_login_enabled: true, bot_username: 'nyan_bot',
    })));
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('true'));
    act(() => {
      window.dispatchEvent(new CustomEvent('nyan:unauthorized'));
    });
    expect(screen.getByTestId('auth')).toHaveTextContent('false');
  });
});
