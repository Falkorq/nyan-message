export type QueryValue = string | number | boolean | null | undefined;
export type QueryParams = Record<string, QueryValue>;

export class ApiError extends Error {
  code: string;
  status: number;
  retryAfter: number | null;

  constructor(message: string, code: string, status: number, retryAfter: number | null = null) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

let csrfToken = '';

export function setCsrfToken(token: string) {
  csrfToken = token || '';
}

export type ApiOptions = {
  method?: string;
  query?: QueryParams;
  body?: unknown;
  form?: BodyInit;
  headers?: Record<string, string>;
  signal?: AbortSignal;
};

function buildUrl(path: string, query?: QueryParams): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined) continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  if (!qs) return path;
  return path + (path.includes('?') ? '&' : '?') + qs;
}

async function request(path: string, opts: ApiOptions = {}): Promise<Response> {
  const { method = 'GET', query, body, form, headers = {}, signal } = opts;
  const finalHeaders: Record<string, string> = { Accept: 'application/json', ...headers };
  let payload: BodyInit | undefined;
  if (form !== undefined) {
    payload = form;
  } else if (body !== undefined) {
    finalHeaders['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  if (method !== 'GET' && method !== 'HEAD' && csrfToken) {
    finalHeaders['X-CSRF-Token'] = csrfToken;
  }
  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      credentials: 'same-origin',
      cache: 'no-store',
      headers: finalHeaders,
      body: payload,
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    throw new ApiError('Не удалось подключиться. Проверь интернет и попробуй ещё раз.', 'network_error', 0);
  }
  if (response.status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('nyan:unauthorized'));
  }
  return response;
}

async function readError(response: Response, text: string): Promise<ApiError> {
  let data: { error?: unknown; code?: unknown } = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = {};
    }
  }
  const message =
    typeof data.error === 'string' && data.error
      ? data.error
      : response.status >= 500
        ? `Ошибка сервера (${response.status}). Попробуй позже.`
        : `Не удалось выполнить запрос (HTTP ${response.status}).`;
  const code = typeof data.code === 'string' && data.code ? data.code : 'request_error';
  const retry = Number(response.headers.get('Retry-After'));
  return new ApiError(message, code, response.status, Number.isFinite(retry) && retry > 0 ? retry : null);
}

export async function apiRaw(path: string, opts: ApiOptions = {}): Promise<Response> {
  return request(path, opts);
}

export async function apiFetch<T>(path: string, opts: ApiOptions = {}): Promise<T> {
  const response = await request(path, opts);
  const text = await response.text();
  if (!response.ok) throw await readError(response, text);
  if (!text) return {} as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError(`Получен некорректный ответ (HTTP ${response.status}).`, 'invalid_response', response.status);
  }
}

export async function apiFetchBlob(
  path: string,
  opts: ApiOptions = {},
): Promise<{ blob: Blob; headers: Headers; status: number }> {
  const response = await request(path, opts);
  if (!response.ok) {
    const text = await response.text();
    throw await readError(response, text);
  }
  const blob = await response.blob();
  return { blob, headers: response.headers, status: response.status };
}
