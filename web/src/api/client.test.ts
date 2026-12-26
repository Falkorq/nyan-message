import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, apiFetchBlob, setCsrfToken } from './client';

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
}

afterEach(() => setCsrfToken(''));

describe('apiFetch', () => {
  it('sends credentials and omits undefined query params', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ ok: true }));
    vi.stubGlobal('fetch', fetchMock);
    const result = await apiFetch<{ ok: boolean }>('/api/overview', {
      query: { period: '30', q: undefined, account: null, ranking: 0 },
    });
    expect(result).toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/overview?period=30&ranking=0');
    expect(init.credentials).toBe('same-origin');
    expect(init.cache).toBe('no-store');
    expect(init.headers.Accept).toBe('application/json');
  });

  it('adds JSON content type and CSRF header for non-GET after token is set', async () => {
    setCsrfToken('abc');
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ saved: true }));
    vi.stubGlobal('fetch', fetchMock);
    await apiFetch('/api/preferences', { method: 'PATCH', body: { paused: true } });
    const [, init] = fetchMock.mock.calls[0];
    expect(init.method).toBe('PATCH');
    expect(init.headers['Content-Type']).toBe('application/json');
    expect(init.headers['X-CSRF-Token']).toBe('abc');
    expect(JSON.parse(init.body)).toEqual({ paused: true });
  });

  it('does not send CSRF header on GET', async () => {
    setCsrfToken('abc');
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal('fetch', fetchMock);
    await apiFetch('/api/overview');
    const [, init] = fetchMock.mock.calls[0];
    expect(init.headers['X-CSRF-Token']).toBeUndefined();
  });

  it('maps error envelopes to ApiError with code and status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ error: 'Нужен Pro', code: 'pro_required' }, 403)));
    await expect(apiFetch('/api/archive')).rejects.toMatchObject({ message: 'Нужен Pro', code: 'pro_required', status: 403 });
  });

  it('parses Retry-After for 429 responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ error: 'Слишком много запросов', code: 'rate_limit' }, 429, { 'Retry-After': '5' })));
    try {
      await apiFetch('/api/avatars/refresh', { method: 'POST' });
      throw new Error('expected rejection');
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).retryAfter).toBe(5);
      expect((error as ApiError).status).toBe(429);
    }
  });

  it('dispatches nyan:unauthorized on 401', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ error: 'Войди', code: 'auth_expired' }, 401)));
    const listener = vi.fn();
    window.addEventListener('nyan:unauthorized', listener);
    await expect(apiFetch('/api/chats/1')).rejects.toMatchObject({ status: 401 });
    window.removeEventListener('nyan:unauthorized', listener);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it('returns raw blob and headers with apiFetchBlob', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(new Blob(['png']), { status: 200, headers: { 'X-Card-Token': 'tok' } }));
    vi.stubGlobal('fetch', fetchMock);
    const result = await apiFetchBlob('/api/cards/preview', { method: 'POST', body: { template: 'summary' } });
    expect(result.headers.get('X-Card-Token')).toBe('tok');
    expect(result.blob.size).toBeGreaterThan(0);
  });
});
