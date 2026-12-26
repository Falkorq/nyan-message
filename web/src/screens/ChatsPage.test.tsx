import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { ChatsPage } from './ChatsPage';
import { AvatarStatusProvider } from '../components/Avatar';
import { buildOverviewQuery } from '../api/overview';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

class ImmediateObserver {
  callback: IntersectionObserverCallback;
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
  }
  observe(target: Element) {
    this.callback([{ isIntersecting: true, target } as IntersectionObserverEntry], this as unknown as IntersectionObserver);
  }
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return [];
  }
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname + location.search}</div>;
}

function chat(overrides: Record<string, unknown> = {}) {
  return {
    account_id: 1,
    chat_id: 201,
    display_name: 'Петя',
    username: 'petya',
    total_messages: 120,
    owner_messages: 60,
    peer_messages: 60,
    last_at: 1766707200,
    account_ids: [1],
    avatar_account_id: 1,
    ...overrides,
  };
}

function proOverview(overrides: Record<string, unknown> = {}) {
  const chats = [
    chat(),
    chat({ chat_id: 202, display_name: 'Маша', username: 'masha', total_messages: 80, account_ids: [1], avatar_account_id: 1 }),
  ];
  return {
    accounts: [{ id: 1, name: 'Main' }, { id: 2, name: 'Work' }],
    chats,
    top_chats: chats,
    summary: { messages: 200, own: 90, peer: 110, chats: 2 },
    pagination: { offset: 0, limit: 50, total: 2, has_more: false },
    membership: { plan: 'pro', pro_until: 0, complimentary: false },
    pricing: { price_rub: '149', price_stars: 199, trial_available: true, payment_bot_username: 'pay_bot', web_checkout_enabled: true },
    days: [{ day: 1766707200, own: 10, peer: 12 }],
    media_summary: { voice: 4, edits: 2, deleted: 1 },
    ...overrides,
  };
}

function renderChats(overview: (url: URL) => unknown) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/overview') return Promise.resolve(jsonResponse(overview(url)));
    if (url.pathname === '/api/avatars/status') return Promise.resolve(jsonResponse({ items: {} }));
    return Promise.resolve(jsonResponse({}));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('IntersectionObserver', ImmediateObserver);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/chats']}>
        <AvatarStatusProvider>
          <Routes>
            <Route path="/chats" element={<><ChatsPage /><LocationProbe /></>} />
          </Routes>
        </AvatarStatusProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock };
}

describe('ChatsPage', () => {
  it('requests 30 days by default and switches period in URL and query', async () => {
    const { fetchMock } = renderChats(() => proOverview());
    await waitFor(() => expect(screen.getAllByText('Петя').length).toBeGreaterThan(0));
    const first = new URL(String(fetchMock.mock.calls[0][0]), 'http://localhost');
    expect(first.pathname).toBe('/api/overview');
    expect(first.searchParams.get('period')).toBe('30');
    fireEvent.click(screen.getAllByRole('button', { name: '7 дней', hidden: true })[0]);
    await waitFor(() => expect(screen.getByTestId('location').textContent).toContain('period=7'));
    await waitFor(() => {
      const periods = fetchMock.mock.calls
        .map(([input]) => new URL(String(input), 'http://localhost'))
        .filter((url) => url.pathname === '/api/overview')
        .map((url) => url.searchParams.get('period'));
      expect(periods).toContain('7');
    });
  });

  it('updates search and sort query params', async () => {
    const { fetchMock } = renderChats((url) => {
      if (url.searchParams.get('q') === 'zzz') return proOverview({ chats: [], pagination: { offset: 0, limit: 50, total: 0, has_more: false } });
      return proOverview();
    });
    await waitFor(() => expect(screen.getAllByText('Петя').length).toBeGreaterThan(0));
    fireEvent.change(screen.getByPlaceholderText('Найти собеседника'), { target: { value: 'zzz' } });
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'));
      expect(urls.some((url) => url.pathname === '/api/overview' && url.searchParams.get('q') === 'zzz')).toBe(true);
    }, { timeout: 2000 });
    await waitFor(() => expect(screen.getByText('Ничего не найдено')).toBeInTheDocument());
    fireEvent.click(screen.getByLabelText('Сортировка'));
    fireEvent.click(screen.getByRole('option', { name: 'По сообщениям' }));
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'));
      expect(urls.some((url) => url.pathname === '/api/overview' && url.searchParams.get('sort') === 'messages')).toBe(true);
    });
  });

  it('renders free paywall with upgrade link and loads no avatars', async () => {
    const { fetchMock } = renderChats(() => ({
      messages: 120,
      edits: 3,
      deleted: 1,
      period: '7',
      membership: { plan: 'free', pro_until: 0, complimentary: false },
      pricing: { price_rub: '149', price_stars: 199, trial_available: true, payment_bot_username: 'pay_bot', web_checkout_enabled: true },
      accounts: [{ id: 1, name: 'Main' }],
    }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Чаты', level: 1 })).toBeInTheDocument());
    const link = screen.getByRole('link', { name: 'Оформить Pro' });
    expect(link).toHaveAttribute('href', '/pay');
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes('/api/avatars/status'))).toBe(false);
  });

  it('sorts pinned chats first and loads the next page at offset 50', async () => {
    localStorage.setItem('nyan-pins', JSON.stringify(['1:202']));
    const page2 = chat({ chat_id: 203, display_name: 'Ира', username: 'ira', total_messages: 5, account_ids: [1], avatar_account_id: 1 });
    const { fetchMock } = renderChats((url) => {
      const offset = url.searchParams.get('offset') || '0';
      if (offset === '50') {
        return proOverview({
          chats: [page2],
          pagination: { offset: 50, limit: 50, total: 3, has_more: false },
        });
      }
      return proOverview({
        pagination: { offset: 0, limit: 50, total: 3, has_more: true },
      });
    });
    await waitFor(() => expect(screen.getAllByText('Петя').length).toBeGreaterThan(0));
    const rows = Array.from(document.querySelectorAll('a[data-chat-id]'));
    expect(rows[0].getAttribute('data-chat-id')).toBe('202');
    expect(rows[0].getAttribute('data-pinned')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Показать ещё' }));
    await waitFor(() => expect(screen.getAllByText('Ира').length).toBeGreaterThan(0));
    const urls = fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'));
    expect(urls.some((url) => url.searchParams.get('offset') === '50' && url.pathname === '/api/overview')).toBe(true);
  });

  it('builds overview query matching the backend contract', () => {
    const query = buildOverviewQuery({
      period: '7', account: '1', q: 'петя', sort: 'messages', favorites: true,
      pins: ['1:10', '2:20'], offset: 0, ranking: false,
    });
    expect(query.get('ranking')).toBe('0');
    expect(query.get('period')).toBe('7');
    expect(query.get('account')).toBe('1');
    expect(query.get('q')).toBe('петя');
    expect(query.get('sort')).toBe('messages');
    expect(query.get('favorites')).toBe('1');
    expect(query.get('pins')).toBe('1:10,2:20');
    expect(query.has('offset')).toBe(false);
  });
});
