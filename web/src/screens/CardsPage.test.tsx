import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { CardsPage } from './CardsPage';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const overview = {
  accounts: [{ id: 1, name: 'Main' }],
  chats: [
    { account_id: 1, chat_id: 201, display_name: 'Петя', username: 'petya', total_messages: 120, peer_messages: 80, voice: 4, voice_seconds: 300, deleted: 3, own_deleted: 1, account_ids: [1], avatar_account_id: 1 },
    { account_id: 1, chat_id: 202, display_name: 'Маша', username: 'masha', total_messages: 80, peer_messages: 50, voice: 2, voice_seconds: 100, deleted: 10, own_deleted: 5, account_ids: [1], avatar_account_id: 1 },
  ],
  pagination: { offset: 0, limit: 50, total: 2, has_more: false },
  membership: { plan: 'pro', pro_until: 0, complimentary: false },
};

function pngResponse(overrides: { status?: number; token?: string; missing?: string; failed?: string } = {}) {
  const status = overrides.status ?? 200;
  return new Response(new Blob(['png-bytes'], { type: 'image/png' }), {
    status,
    headers: {
      'Content-Type': 'image/png',
      'X-Card-Token': overrides.token ?? 'tok-1',
      'X-Card-Missing-Avatars': overrides.missing ?? '0',
      'X-Card-Failed-Avatars': overrides.failed ?? '0',
    },
  });
}

function renderCards(path = '/cards', options: {
  responder?: (url: URL, init?: RequestInit) => Response | Promise<Response>;
  retryMs?: number;
} = {}) {
  const previewCalls: URL[] = [];
  const previewBodies: unknown[] = [];
  const sendBodies: unknown[] = [];
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/overview') return Promise.resolve(jsonResponse(overview));
    if (url.pathname === '/api/avatars/status') return Promise.resolve(jsonResponse({ items: {} }));
    if (url.pathname === '/api/cards/preview') {
      previewCalls.push(url);
      previewBodies.push(init?.body ? JSON.parse(String(init.body)) : null);
      if (options.responder) return Promise.resolve(options.responder(url, init));
      return Promise.resolve(pngResponse());
    }
    if (url.pathname === '/api/cards/send') {
      sendBodies.push(init?.body ? JSON.parse(String(init.body)) : null);
      return Promise.resolve(jsonResponse({ sent: true }));
    }
    return Promise.resolve(jsonResponse({}));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:card'), revokeObjectURL: vi.fn() }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <CardsPage retryMs={options.retryMs ?? 0} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock, previewCalls, previewBodies, sendBodies };
}

describe('CardsPage', () => {
  it('creates a summary card with default settings and sends to bot', async () => {
    const responder = (() => {
      let calls = 0;
      return () => (++calls === 1
        ? jsonResponse({ state: 'loading_avatars', loaded: 1, total: 3 }, 202)
        : pngResponse({ token: 'tok-9', missing: '1' }));
    })();
    const { previewCalls, previewBodies, sendBodies } = renderCards('/cards', { responder });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Создать карточку' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Создать карточку' }));
    await waitFor(() => expect(screen.getByRole('img', { name: 'Предпросмотр карточки' })).toBeInTheDocument());
    expect(previewCalls.length).toBe(2);
    const url = previewCalls[0];
    expect(url.searchParams.get('period')).toBe('30');
    expect(url.searchParams.get('account')).toBe('all');
    expect(url.searchParams.get('metric')).toBe('messages');
    expect(url.searchParams.get('chat')).toBe('');
    expect(previewBodies[0]).toEqual({
      template: 'summary', title: 'Мои переписки', style: 'dark', palette: 'lavender', hide_names: false, hide_avatars: false,
    });
    expect(screen.getByRole('status')).toHaveTextContent('Без фото: 1');
    const image = screen.getByRole('img', { name: 'Предпросмотр карточки' });
    expect(image).toHaveAttribute('src', 'blob:card');
    fireEvent.click(screen.getByRole('button', { name: 'Отправить в бота' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Отправлено'));
    expect(sendBodies).toEqual([{ token: 'tok-9' }]);
  });

  it('sends selected template, metric, chat, period and privacy flags', async () => {
    const { previewCalls, previewBodies } = renderCards('/cards?period=7&chat=201');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Создать карточку' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Топ собеседников' }));
    fireEvent.click(screen.getByLabelText('Показатель'));
    fireEvent.click(screen.getByRole('option', { name: 'Удаления у собеседника' }));
    fireEvent.click(screen.getByLabelText('Скрыть имена'));
    fireEvent.click(screen.getByLabelText('Стиль'));
    fireEvent.click(screen.getByRole('option', { name: 'Светлый' }));
    fireEvent.click(screen.getByLabelText('Палитра'));
    fireEvent.click(screen.getByRole('option', { name: 'Океан' }));
    fireEvent.click(screen.getByRole('button', { name: 'Создать карточку' }));
    await waitFor(() => expect(screen.getByRole('img', { name: 'Предпросмотр карточки' })).toBeInTheDocument());
    const url = previewCalls.at(-1)!;
    expect(url.searchParams.get('period')).toBe('7');
    expect(url.searchParams.get('metric')).toBe('deleted');
    expect(url.searchParams.get('chat')).toBe('201');
    expect(previewBodies.at(-1)).toMatchObject({
      template: 'top', style: 'light', palette: 'ocean', hide_names: true,
    });
  });

  it('shows paywall when preview reports pro_required', async () => {
    renderCards('/cards', { responder: () => jsonResponse({ error: 'Нужен Pro', code: 'pro_required' }, 403) });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Создать карточку' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Создать карточку' }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Карточки доступны в Pro' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
  });

  it('shows error details from the preview endpoint', async () => {
    renderCards('/cards', { responder: () => jsonResponse({ error: 'Не удалось загрузить все аватарки' }, 503) });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Создать карточку' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Создать карточку' }));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Не удалось загрузить все аватарки'));
  });
});
