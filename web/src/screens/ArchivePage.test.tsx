import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { ArchivePage } from './ArchivePage';
import { ArchiveChatPage } from './ArchiveChatPage';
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

const chatsPayload = {
  chats: [
    { account_id: 1, chat_id: 5, name: 'Петя', username: 'petya', messages: 42, deleted: 2, edited: 3, last_at: 1766707200 },
  ],
  has_more: false,
  cursor: null,
};

const editedItem = {
  id: 10, account_id: 1, chat_id: 5, message_id: 1, state: 'edited', kind: 'edit',
  record: { text: 'Привет, как дела?', name: 'Петя', sender_id: 5 },
  body_state: 'ready', body_is_current: true, versions: 2, edits: 1,
  observed_at: 1766707200, sent_at: 1766700000, history_available: true, history_entry: 9,
};

const deletedItem = {
  id: 12, account_id: 1, chat_id: 5, message_id: 2, state: 'deleted', kind: 'delete',
  record: { text: 'Секретное сообщение', name: 'Петя', sender_id: 5 },
  body_state: 'ready', body_is_current: false, versions: 1,
  observed_at: 1766710000, sent_at: 1766705000, history_available: true, history_entry: 11,
};

const unsavedItem = {
  id: 11, account_id: 1, chat_id: 5, message_id: 3, state: 'edited', kind: 'edit',
  record: null, body_state: 'not_saved', body_is_current: false, versions: 1,
  observed_at: 1766709000, sent_at: 1766708000, history_available: false, history_entry: null,
};

const historyPayload = {
  items: [
    { id: 2, kind: 'edit', observed_at: 1766707200, record: { text: 'Новая версия' } },
    { id: 1, kind: 'message', observed_at: 1766600000, record: { text: 'Старая версия' } },
  ],
  cursor: null,
  has_more: false,
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname + location.search}</div>;
}

function renderArchive(path: string, responder?: (url: URL) => Response | Promise<Response>) {
  const defaultResponder = (url: URL) => {
    if (url.pathname.endsWith('/history')) return jsonResponse(historyPayload);
    if (url.pathname === '/api/archive') {
      const chat = url.searchParams.get('chat');
      if (!chat) {
        if (url.searchParams.get('chat_q') === 'zzz') return jsonResponse({ chats: [], has_more: false, cursor: null });
        return jsonResponse(chatsPayload);
      }
      if (url.searchParams.get('q') === 'zzz') return jsonResponse({ items: [], has_more: false, cursor: null });
      const mode = url.searchParams.get('mode') || 'all';
      if (mode === 'deleted') return jsonResponse({ items: [deletedItem], has_more: false, cursor: null });
      if (mode === 'edited') return jsonResponse({ items: [editedItem, unsavedItem], has_more: false, cursor: null });
      return jsonResponse({ items: [editedItem, deletedItem, unsavedItem], has_more: false, cursor: null });
    }
    if (url.pathname === '/api/avatars/status') return jsonResponse({ items: {} });
    return jsonResponse({});
  };
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    return Promise.resolve(responder ? responder(url) : defaultResponder(url));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('IntersectionObserver', ImmediateObserver);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AvatarStatusProvider>
          <Routes>
            <Route path="/archive" element={<><ArchivePage /><LocationProbe /></>} />
            <Route path="/archive/:chatId" element={<><ArchiveChatPage /><LocationProbe /></>} />
          </Routes>
        </AvatarStatusProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock };
}

function archiveCalls(fetchMock: ReturnType<typeof vi.fn>) {
  return fetchMock.mock.calls
    .map(([input]) => new URL(String(input), 'http://localhost'))
    .filter((url) => url.pathname.startsWith('/api/archive'));
}

describe('Archive screens', () => {
  it('lists saved chats, searches by name and opens a chat scope', async () => {
    const { fetchMock } = renderArchive('/archive');
    await waitFor(() => expect(screen.getByText('Петя')).toBeInTheDocument());
    expect(screen.getByRole('heading', { name: 'Архив' })).toBeInTheDocument();
    const first = archiveCalls(fetchMock)[0];
    expect(first.pathname).toBe('/api/archive');
    expect(first.searchParams.get('feed')).toBe('logical');
    expect(first.searchParams.get('account')).toBe('all');
    fireEvent.change(screen.getByLabelText('Поиск чатов в архиве'), { target: { value: 'Петя' } });
    await waitFor(() => {
      expect(archiveCalls(fetchMock).some((url) => url.searchParams.get('chat_q') === 'Петя')).toBe(true);
    }, { timeout: 2000 });
    expect(screen.getByRole('link', { name: /Петя/ })).toHaveAttribute('href', '/archive/5?account=1');
    fireEvent.click(screen.getByRole('link', { name: /Петя/ }));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/archive/5?account=1'));
  });

  it('shows saved, unsaved and deleted entries and filters by mode', async () => {
    const { fetchMock } = renderArchive('/archive/5?account=1');
    await waitFor(() => expect(screen.getByText('Привет, как дела?')).toBeInTheDocument());
    const first = archiveCalls(fetchMock)[0];
    expect(first.searchParams.get('feed')).toBe('logical');
    expect(first.searchParams.get('chat')).toBe('5');
    expect(first.searchParams.get('account')).toBe('1');
    expect(screen.getByText('Секретное сообщение')).toBeInTheDocument();
    expect(screen.getByText('Текст не сохранился.')).toBeInTheDocument();
    expect(document.querySelectorAll('article[data-entry-id]').length).toBe(3);
    fireEvent.click(screen.getByRole('button', { name: 'Удаления' }));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toContain('mode=deleted'));
    await waitFor(() => {
      expect(archiveCalls(fetchMock).some((url) => url.searchParams.get('mode') === 'deleted')).toBe(true);
    });
    await waitFor(() => {
      expect(document.querySelectorAll('article[data-entry-id]').length).toBe(1);
    });
  });

  it('searches within the chat with q parameter', async () => {
    const { fetchMock } = renderArchive('/archive/5?account=1');
    await waitFor(() => expect(screen.getByText('Привет, как дела?')).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Поиск в архиве'), { target: { value: 'zzz' } });
    await waitFor(() => {
      expect(archiveCalls(fetchMock).some((url) => url.searchParams.get('q') === 'zzz')).toBe(true);
    }, { timeout: 2000 });
    await waitFor(() => expect(screen.getByText('По этому запросу ничего не найдено')).toBeInTheDocument());
  });

  it('loads version history on demand and renders old versions', async () => {
    const { fetchMock } = renderArchive('/archive/5?account=1');
    await waitFor(() => expect(screen.getByText('Привет, как дела?')).toBeInTheDocument());
    const historyButtons = screen.getAllByRole('button', { name: 'История версий' });
    fireEvent.click(historyButtons[0]);
    await waitFor(() => expect(screen.getByText('Старая версия')).toBeInTheDocument());
    const call = archiveCalls(fetchMock).find((url) => url.pathname === '/api/archive/9/history');
    expect(call).toBeTruthy();
    expect(screen.getByText('Новая версия')).toBeInTheDocument();
    expect(screen.getByText(/Изменено ·/)).toBeInTheDocument();
  });

  it('shows empty archive state', async () => {
    renderArchive('/archive?chat_q=zzz');
    await waitFor(() => expect(screen.getByText('Ничего не найдено')).toBeInTheDocument());
  });

  it('shows paywall on pro_required', async () => {
    renderArchive('/archive', () => jsonResponse({ error: 'Нужен Pro', code: 'pro_required' }, 403));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Эта функция доступна в Pro' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Оформить Pro' })).toHaveAttribute('href', '/pay');
  });
});
