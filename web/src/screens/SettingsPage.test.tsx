import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { SettingsPage } from './SettingsPage';
import { ThemeProvider } from '../lib/theme';
import { AuthProvider } from '../api/auth';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

type Responder = (url: URL, init?: RequestInit) => Response | Promise<Response> | undefined;

function renderSettings(path: string, responder?: Responder, options: { email?: boolean } = {}) {
  const calls: { url: URL; init?: RequestInit }[] = [];
  let boundEmail: string | null = options.email ? 'linked@example.com' : null;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    calls.push({ url, init });
    if (url.pathname === '/api/auth/me') {
      return jsonResponse({
        authenticated: true, actor: 7, owner: 7, method: 'telegram_widget', csrf_token: 'csrf-1',
        email: boundEmail, email_login_enabled: true, smtp_configured: true, bot_username: 'nyan_bot',
      });
    }
    if (url.pathname === '/api/auth/email' && init?.method === 'DELETE') {
      boundEmail = null;
      return jsonResponse({ ok: true });
    }
    if (url.pathname === '/api/auth/email/bind/verify' && init?.method === 'POST') {
      boundEmail = JSON.parse(String(init.body)).email;
      return jsonResponse({ ok: true });
    }
    if (url.pathname === '/api/auth/logout' && init?.method === 'POST') return jsonResponse({ ok: true });
    if (url.pathname === '/api/auth/logout_all' && init?.method === 'POST') return jsonResponse({ ok: true });
    if (responder) {
      const result = await responder(url, init);
      if (result) return result;
    }
    return jsonResponse({});
  });
  vi.stubGlobal('fetch', fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/settings" element={<SettingsPage importPollMs={5} />} />
              <Route path="/settings/:panel" element={<SettingsPage importPollMs={5} />} />
              <Route path="/login" element={<div>login-target</div>} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  );
  return { fetchMock, calls };
}

function jsonBody(call?: { init?: RequestInit }) {
  return call?.init?.body ? JSON.parse(String(call.init.body)) : null;
}

describe('SettingsPage', () => {
  it('applies appearance preferences to the root element and persists them', async () => {
    renderSettings('/settings/appearance');
    expect(screen.getByRole('heading', { name: 'Настройки' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Тёмная' }));
    expect(document.documentElement.dataset.theme).toBe('dark');
    fireEvent.click(screen.getByRole('button', { name: 'Океан' }));
    expect(document.documentElement.dataset.accent).toBe('ocean');
    fireEvent.click(screen.getByRole('button', { name: 'Компактная' }));
    expect(document.documentElement.dataset.density).toBe('compact');
    fireEvent.click(screen.getByRole('switch'));
    expect(document.documentElement.dataset.avatars).toBe('off');
    expect(JSON.parse(localStorage.getItem('nyan-web-prefs') || '{}')).toMatchObject({
      theme: 'dark', accent: 'ocean', density: 'compact', avatars: false,
    });
  });

  it('loads notification switches and PATCHes only the changed key', async () => {
    let prefs = { paused: false, edits: true, deletions: true, peers: true, own: false };
    const { calls } = renderSettings('/settings/notifications', (url, init) => {
      if (url.pathname === '/api/preferences') {
        if (init?.method === 'PATCH') {
          prefs = { ...prefs, ...JSON.parse(String(init.body)) };
        }
        return jsonResponse(prefs);
      }
      return undefined;
    });
    await waitFor(() => expect(screen.getByRole('switch', { name: /Получать уведомления/ })).toBeChecked());
    expect(screen.getByRole('switch', { name: /Правки сообщений/ })).toBeChecked();
    expect(screen.getByRole('switch', { name: /Мои сообщения/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole('switch', { name: /Получать уведомления/ }));
    await waitFor(() => expect(screen.getByRole('switch', { name: /Получать уведомления/ })).not.toBeChecked());
    const patches = calls.filter((call) => call.url.pathname === '/api/preferences' && call.init?.method === 'PATCH');
    expect(patches.length).toBe(1);
    expect(jsonBody(patches[0])).toEqual({ paused: true });
    expect(screen.getByText(/Уведомления выключены; настройки сохранены/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('switch', { name: /Правки сообщений/ }));
    await waitFor(() => {
      const all = calls.filter((call) => call.url.pathname === '/api/preferences' && call.init?.method === 'PATCH');
      expect(all.length).toBe(2);
      expect(jsonBody(all[1])).toEqual({ edits: false });
    });
  });

  it('binds and unbinds email from the account panel', async () => {
    const { calls } = renderSettings('/settings/account', (url, init) => {
      if (url.pathname === '/api/auth/email/bind/start' && init?.method === 'POST') return jsonResponse({ ok: true });
      if (url.pathname === '/api/auth/email/bind/verify' && init?.method === 'POST') return jsonResponse({ ok: true });
      return undefined;
    });
    await waitFor(() => expect(screen.getByLabelText('Почта для входа')).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Почта для входа'), { target: { value: 'user@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Привязать почту' }));
    await waitFor(() => expect(screen.getByLabelText('Код из письма')).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Код из письма'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }));
    await waitFor(() => expect(screen.getByText(/Привязана почта: user@example.com/)).toBeInTheDocument());
    const startCall = calls.find((call) => call.url.pathname === '/api/auth/email/bind/start');
    expect(jsonBody(startCall)).toEqual({ email: 'user@example.com' });
    const verifyCall = calls.find((call) => call.url.pathname === '/api/auth/email/bind/verify');
    expect(jsonBody(verifyCall)).toEqual({ email: 'user@example.com', code: '123456' });
    fireEvent.click(screen.getByRole('button', { name: 'Отвязать почту' }));
    await waitFor(() => expect(screen.getByText(/Почта не привязана/)).toBeInTheDocument());
    expect(calls.some((call) => call.url.pathname === '/api/auth/email' && call.init?.method === 'DELETE')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Выйти' }));
    await waitFor(() => expect(screen.getByText('login-target')).toBeInTheDocument());
  });

  it('uploads an export, shows preview, imports and polls to completion', async () => {
    let uploaded = false;
    let currentJob: Record<string, unknown> | null = {};
    const { calls } = renderSettings('/settings/import', (url, init) => {
      if (url.pathname === '/api/overview') {
        return jsonResponse({
          accounts: [{ id: 1, name: 'Main' }],
          chats: [],
          membership: { plan: 'pro', pro_until: 0, complimentary: false },
        });
      }
      if (url.pathname === '/api/import' && (!init?.method || init.method === 'GET')) {
        if (!uploaded) return jsonResponse(currentJob || {});
        if (currentJob?.state === 'reading') {
          currentJob = {
            id: 'job1', state: 'preview',
            preview: { chat_id: 5, name: 'Петя', messages: 12, own: 7, peer: 5, first_at: 1766000000, last_at: 1766707200 },
          };
          return jsonResponse(currentJob);
        }
        if (currentJob?.state === 'importing') {
          currentJob = { id: 'job1', state: 'done', processed: 12, added: 11, skipped: 1 };
        }
        return jsonResponse(currentJob);
      }
      if (url.pathname === '/api/import/preview' && init?.method === 'POST') {
        uploaded = true;
        currentJob = { id: 'job1', state: 'reading', account: 1 };
        return jsonResponse(currentJob, 202);
      }
      if (url.pathname === '/api/import/job1/start' && init?.method === 'POST') {
        currentJob = { id: 'job1', state: 'importing', processed: 3, added: 3, skipped: 0 };
        return jsonResponse(currentJob);
      }
      return undefined;
    });
    await waitFor(() => expect(screen.getByLabelText('Файл экспорта Telegram')).toBeInTheDocument());
    await waitFor(() => expect(screen.getByLabelText('Аккаунт')).toHaveValue('1'));
    const file = new File(['{}'], 'chat.json', { type: 'application/json' });
    fireEvent.change(screen.getByLabelText('Файл экспорта Telegram'), { target: { files: [file] } });
    fireEvent.click(screen.getByRole('button', { name: 'Загрузить и проверить' }));
    await waitFor(() => expect(screen.getByText('Экспорт проверен')).toBeInTheDocument());
    expect(screen.getByText('Петя')).toBeInTheDocument();
    expect(screen.getByText('12')).toBeInTheDocument();
    const previewCall = calls.find((call) => call.url.pathname === '/api/import/preview');
    expect(previewCall?.url.searchParams.get('account')).toBe('1');
    fireEvent.click(screen.getByRole('button', { name: 'Начать импорт' }));
    await waitFor(() => expect(screen.getByText('Импорт завершён')).toBeInTheDocument());
    expect(screen.getByText(/Добавлено: 11 · Пропущено: 1/)).toBeInTheDocument();
  });

  it('shows paywall on import when plan is free', async () => {
    renderSettings('/settings/import', (url) => {
      if (url.pathname === '/api/overview') {
        return jsonResponse({
          accounts: [{ id: 1, name: 'Main' }], chats: [],
          membership: { plan: 'free', pro_until: 0, complimentary: false },
        });
      }
      return undefined;
    });
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Импорт доступен в Pro' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
  });

  it('shows subscription status from billing API', async () => {
    renderSettings('/settings/subscription', (url) => {
      if (url.pathname === '/api/billing/status') {
        return jsonResponse({
          membership: { plan: 'free', pro_until: 0, complimentary: false },
          price_rub: '149.00',
          providers: [{ id: 'platega', label: 'Картой', buyer_amount: '149.00', currency: 'RUB' }],
          recent_orders: [],
        });
      }
      return undefined;
    });
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Базовая версия' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
  });
});
