import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AvatarStatusProvider, Avatar } from './Avatar';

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

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function renderAvatar(chat: { chat_id: number; account_id?: number; avatar_account_id?: number; account_ids?: number[] }, name = 'Аня') {
  return render(
    <AvatarStatusProvider>
      <Avatar chat={chat} name={name} />
    </AvatarStatusProvider>,
  );
}

describe('Avatar', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('IntersectionObserver', ImmediateObserver);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('polls pending with backoff and renders a versioned image when ready', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ items: { '5': { state: 'pending', etag: null } } }))
      .mockResolvedValueOnce(jsonResponse({ items: { '5': { state: 'ready', etag: '"abc"' } } }));
    vi.stubGlobal('fetch', fetchMock);
    const { container } = renderAvatar({ chat_id: 5, account_id: 1 });
    expect(screen.getByRole('img', { name: 'Фото загружается' })).toBeInTheDocument();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const firstUrl = new URL(String(fetchMock.mock.calls[0][0]), 'http://localhost');
    expect(firstUrl.pathname).toBe('/api/avatars/status');
    expect(firstUrl.searchParams.get('account')).toBe('1');
    expect(firstUrl.searchParams.get('chats')).toBe('5');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const img = container.querySelector('img');
    expect(img).not.toBeNull();
    expect(img?.getAttribute('src')).toBe('/api/avatars/5?account=1&v=%22abc%22');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('batches chats per account and separates different accounts', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ items: {} }));
    vi.stubGlobal('fetch', fetchMock);
    render(
      <AvatarStatusProvider>
        <Avatar chat={{ chat_id: 1, account_id: 1 }} name="А" />
        <Avatar chat={{ chat_id: 2, account_id: 1 }} name="Б" />
        <Avatar chat={{ chat_id: 3, account_id: 1 }} name="В" />
        <Avatar chat={{ chat_id: 4, account_id: 2 }} name="Г" />
      </AvatarStatusProvider>,
    );
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const calls = fetchMock.mock.calls.map(([url]) => new URL(String(url), 'http://localhost'));
    const byAccount = Object.fromEntries(calls.map((u) => [u.searchParams.get('account'), u.searchParams.get('chats')]));
    expect(byAccount).toEqual({ '1': '1,2,3', '2': '4' });
  });

  it.each([
    ['none', 'Нет доступной фотографии'],
    ['forbidden', 'Фото недоступно по правам Telegram'],
    ['retry', 'Фото временно недоступно'],
  ])('renders initials with clean label for %s', async (state, label) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ items: { '5': { state, etag: null } } })));
    const { container } = renderAvatar({ chat_id: 5, account_id: 1 });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByRole('img', { name: label })).toBeInTheDocument();
    expect(container.textContent).toBe('А');
    expect(container.textContent).not.toMatch(/[…!×]/);
  });

  it('does not request status while the account is unknown', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ items: {} }));
    vi.stubGlobal('fetch', fetchMock);
    renderAvatar({ chat_id: 5, account_id: 0 });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('stops polling after unmount', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ items: { '5': { state: 'pending', etag: null } } }));
    vi.stubGlobal('fetch', fetchMock);
    const { unmount } = renderAvatar({ chat_id: 5, account_id: 1 });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
