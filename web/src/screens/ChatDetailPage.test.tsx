import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { ChatDetailPage } from './ChatDetailPage';
import { AvatarStatusProvider } from '../components/Avatar';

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

const detail = {
  chat_id: 200,
  name: 'Петя',
  own: 3,
  peer: 4,
  account_name: 'Home',
  account_ids: [1],
  avatar_account_id: 1,
  active_days: 2,
  series: [{ day: 1766707200, own: 1, peer: 2 }, { day: 1766793600, own: 2, peer: 2 }],
  replies: {
    o: { normal: { median: 120, mean: 150, count: 4 }, long: { count: 1, median: 6000 }, starts: 2 },
    p: { normal: { median: 300, mean: 320, count: 5 }, long: { count: 0, median: null }, starts: 1 },
  },
  weekdays: [1, 2, 3, 4, 5, 6, 7],
  hours: Array.from({ length: 24 }, (_, i) => i),
  events: {
    o: { deleted: 1, edited: 2, edits: 3 },
    p: { deleted: 2, edited: 1, edits: 2 },
  },
  records: { day: '2026-12-26', day_messages: 5, streak: 2 },
  lengths: { o: { mean: 42 }, p: { mean: 30 } },
  comparison: { available: true, previous: 3, current: 7, percent: 133 },
  media: [{ kind: 'photo', name: 'Фото', own: 1, peer: 2, total: 3 }],
  words: [{ word: 'привет', count: 5 }],
  coverage: { undetailed: 0, detailed: 7 },
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname + location.search}</div>;
}

function renderDetail(path = '/chats/200?account=all&period=30', responder?: (url: URL) => Response | Promise<Response>) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname.startsWith('/api/chats/')) {
      if (responder) return Promise.resolve(responder(url));
      return Promise.resolve(jsonResponse(detail));
    }
    if (url.pathname === '/api/avatars/status') return Promise.resolve(jsonResponse({ items: {} }));
    return Promise.resolve(jsonResponse({}));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('IntersectionObserver', ImmediateObserver);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AvatarStatusProvider>
          <Routes>
            <Route path="/chats/:chatId" element={<><ChatDetailPage /><LocationProbe /></>} />
          </Routes>
        </AvatarStatusProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock };
}

describe('ChatDetailPage', () => {
  it('loads detail with legacy sections and renders totals', async () => {
    const { fetchMock } = renderDetail();
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Петя' })).toBeInTheDocument());
    const url = new URL(String(fetchMock.mock.calls[0][0]), 'http://localhost');
    expect(url.pathname).toBe('/api/chats/200');
    expect(url.searchParams.get('section')).toBe('words');
    expect(url.searchParams.get('side')).toBe('both');
    expect(url.searchParams.get('account')).toBe('all');
    expect(url.searchParams.get('period')).toBe('30');
    expect(screen.getByText('Сообщений')).toBeInTheDocument();
    expect(screen.getByText('7')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Карточка/ })).toHaveAttribute('href', '/cards?chat=200&account=all');
    expect(screen.getByRole('link', { name: /Архив/ })).toHaveAttribute('href', '/archive/100?account=all'.replace('100', '200'));
  });

  it('switches tab and side in URL and requests activity data', async () => {
    const { fetchMock } = renderDetail();
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Ритм и события' })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('tab', { name: 'Ритм и события' }));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toContain('section=activity'));
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'));
      expect(urls.some((url) => url.pathname === '/api/chats/200' && url.searchParams.get('section') === 'activity')).toBe(true);
    });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Ты' })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Ты' }));
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'));
      expect(urls.some((url) => url.searchParams.get('side') === 'o')).toBe(true);
    });
  });

  it('downloads CSV and shows status notice', async () => {
    const createObjectURL = vi.fn(() => 'blob:csv');
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, 'createObjectURL', { writable: true, configurable: true, value: createObjectURL });
    Object.defineProperty(URL, 'revokeObjectURL', { writable: true, configurable: true, value: revokeObjectURL });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    renderDetail();
    await waitFor(() => expect(screen.getByRole('button', { name: /Скачать CSV/ })).not.toBeDisabled());
    fireEvent.click(screen.getByRole('button', { name: /Скачать CSV/ }));
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(clickSpy).toHaveBeenCalled();
    expect(screen.getByRole('status')).toHaveTextContent('CSV подготовлен к скачиванию');
  });

  it('shows paywall on pro_required', async () => {
    renderDetail('/chats/200?account=all', () => jsonResponse({ error: 'Эта функция доступна в Pro', code: 'pro_required' }, 403));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Эта функция доступна в Pro' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
  });

  it('shows not found state on 404', async () => {
    renderDetail('/chats/999?account=all', () => jsonResponse({ error: 'Чат не найден', code: 'chat_unavailable' }, 404));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Чат не найден' })).toBeInTheDocument());
  });
});
