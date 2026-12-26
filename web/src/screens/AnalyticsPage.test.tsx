import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { AnalyticsPage } from './AnalyticsPage';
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

const payload = {
  accounts: [{ id: 1, name: 'Main' }, { id: 2, name: 'Work' }],
  summary: { messages: 200, own: 90, peer: 110, chats: 2 },
  days: [{ day: 1766707200, own: 10, peer: 12 }],
  media_summary: { voice: 4, voice_seconds: 300, video_note: 1, video: 2, edits: 3, deleted: 5 },
  mine: { messages: 90, voice: 4, length_mean: 42.5, voice_seconds: 300, voice_missing: 0, deleted: 2, edits: 1, starts: 3 },
  rank_comparison: { available: true },
  chats: [
    { account_id: 1, chat_id: 201, display_name: 'Петя', total_messages: 120, peer_messages: 80, voice: 4, voice_seconds: 300, deleted: 3, own_deleted: 1, account_ids: [1], avatar_account_id: 1 },
    { account_id: 1, chat_id: 202, display_name: 'Маша', total_messages: 80, peer_messages: 50, voice: 2, voice_seconds: 100, deleted: 10, own_deleted: 5, account_ids: [1], avatar_account_id: 1 },
  ],
  pagination: { offset: 0, limit: 50, total: 2, has_more: false },
  membership: { plan: 'pro', pro_until: 0, complimentary: false },
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname + location.search}</div>;
}

function ChatTarget() {
  const location = useLocation();
  return <div>target:{location.pathname + location.search}</div>;
}

function renderAnalytics(body: unknown = payload) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/overview') return Promise.resolve(jsonResponse(body));
    if (url.pathname === '/api/avatars/status') return Promise.resolve(jsonResponse({ items: {} }));
    return Promise.resolve(jsonResponse({}));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('IntersectionObserver', ImmediateObserver);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/analytics']}>
        <AvatarStatusProvider>
          <Routes>
            <Route path="/analytics" element={<><AnalyticsPage /><LocationProbe /></>} />
            <Route path="/chats/:chatId" element={<ChatTarget />} />
          </Routes>
        </AvatarStatusProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock };
}

function overviewCalls(fetchMock: ReturnType<typeof vi.fn>) {
  return fetchMock.mock.calls
    .map(([input]) => new URL(String(input), 'http://localhost'))
    .filter((url) => url.pathname === '/api/overview');
}

describe('AnalyticsPage', () => {
  it('loads summary with ranking=1 and switches views without refetching', async () => {
    const { fetchMock } = renderAnalytics();
    await waitFor(() => expect(screen.getByText('Твоё общение')).toBeInTheDocument());
    const firstUrl = overviewCalls(fetchMock)[0];
    expect(firstUrl.searchParams.get('ranking')).toBe('1');
    expect(firstUrl.searchParams.get('period')).toBe('30');
    expect(firstUrl.searchParams.get('sort')).toBe('messages');
    expect(overviewCalls(fetchMock).length).toBe(1);
    fireEvent.click(screen.getByRole('tab', { name: 'Твои цифры' }));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toContain('view=mine'));
    expect(screen.getByText('Твоих сообщений')).toBeInTheDocument();
    expect(overviewCalls(fetchMock).length).toBe(1);
  });

  it('changes ranking metric, sorts rows and navigates to a chat from picker', async () => {
    const { fetchMock } = renderAnalytics();
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Рейтинги' })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('tab', { name: 'Рейтинги' }));
    await waitFor(() => expect(screen.getByLabelText('Показатель рейтинга')).toBeInTheDocument());
    fireEvent.click(screen.getByLabelText('Показатель рейтинга'));
    fireEvent.click(screen.getByRole('option', { name: 'Удаления' }));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toContain('rank=deleted'));
    await waitFor(() => {
      expect(overviewCalls(fetchMock).some((url) => url.searchParams.get('sort') === 'deleted')).toBe(true);
    });
    await waitFor(() => {
      const rows = Array.from(document.querySelectorAll('a[data-chat-id]'));
      expect(rows[0]?.getAttribute('data-chat-id')).toBe('202');
    });
    const picker = screen.getByLabelText('Открыть чат');
    fireEvent.click(picker);
    fireEvent.click(screen.getByRole('option', { name: 'Петя' }));
    await waitFor(() => expect(screen.getByText('target:/chats/201?account=1')).toBeInTheDocument());
  });

  it('shows paywall for free payload', async () => {
    renderAnalytics({ ...payload, membership: { plan: 'free', pro_until: 0, complimentary: false } });
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Аналитика доступна в Pro' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
  });

  it('shows paywall on pro_required error', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse({ error: 'Нужен Pro', code: 'pro_required' }, 403)));
    vi.stubGlobal('fetch', fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/analytics']}>
          <Routes><Route path="/analytics" element={<AnalyticsPage />} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Аналитика доступна в Pro' })).toBeInTheDocument());
  });
});
