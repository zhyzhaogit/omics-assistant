export type AuthMode = 'disabled' | 'local' | 'oidc-placeholder';

export interface AuthConfig {
  mode: AuthMode;
  csrf_required: boolean;
  oidc_login_url?: string | null;
  registration_enabled?: boolean;
}

export interface AuthUser {
  id: string;
  email?: string | null;
  username?: string | null;
  display_name?: string | null;
}

export interface AuthMeResponse {
  authenticated: boolean;
  mode: AuthMode;
  user: AuthUser;
}

export interface AuthSessionResponse {
  authenticated: boolean;
  mode: AuthMode;
  user: AuthUser | null;
}

export class AuthExpiredError extends Error {
  constructor(message = 'Session expired') {
    super(message);
    this.name = 'AuthExpiredError';
  }
}

export class RateLimitError extends Error {
  retryAfter: number;

  constructor(retryAfter: number, message = 'Too many attempts') {
    super(message);
    this.name = 'RateLimitError';
    this.retryAfter = retryAfter;
  }
}

let csrfToken: string | null = null;
let csrfTokenRequest: Promise<string> | null = null;
let authMode: AuthMode = 'disabled';

function csrfCookieToken(): string | null {
  if (typeof document === 'undefined') return null;
  const prefix = 'biomni_csrf=';
  const value = document.cookie
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith(prefix));
  return value ? decodeURIComponent(value.slice(prefix.length)) : null;
}

async function readJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T;
}

export function setAuthMode(mode: AuthMode): void {
  authMode = mode;
}

export async function getAuthConfig(): Promise<AuthConfig> {
  const response = await fetch('/api/v1/auth/config', { credentials: 'same-origin' });
  if (!response.ok) throw new Error(`Auth config failed: ${response.status}`);
  const config = await readJson<AuthConfig>(response);
  setAuthMode(config.mode);
  return config;
}

export async function getMe(): Promise<AuthMeResponse> {
  const response = await fetch('/api/v1/auth/me', { credentials: 'same-origin' });
  if (response.status === 401) throw new AuthExpiredError();
  if (!response.ok) throw new Error(`Auth me failed: ${response.status}`);
  const me = await readJson<AuthMeResponse>(response);
  setAuthMode(me.mode);
  return me;
}

export async function getAuthSession(): Promise<AuthSessionResponse> {
  const response = await fetch('/api/v1/auth/session', { credentials: 'same-origin' });
  if (!response.ok) throw new Error(`Auth session failed: ${response.status}`);
  const session = await readJson<AuthSessionResponse>(response);
  setAuthMode(session.mode);
  return session;
}

export async function fetchCsrfToken(): Promise<string> {
  const response = await fetch('/api/v1/auth/csrf', { credentials: 'same-origin' });
  if (!response.ok) throw new Error(`CSRF fetch failed: ${response.status}`);
  const payload = await readJson<{ csrf_token: string }>(response);
  csrfToken = payload.csrf_token;
  return csrfToken;
}

async function currentCsrfToken(): Promise<string> {
  const cookieToken = csrfCookieToken();
  if (cookieToken) csrfToken = cookieToken;
  if (csrfToken) return csrfToken;
  if (!csrfTokenRequest) {
    csrfTokenRequest = fetchCsrfToken().finally(() => {
      csrfTokenRequest = null;
    });
  }
  return csrfTokenRequest;
}

function isMutation(method: string): boolean {
  return !['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase());
}

function mergeHeaders(initHeaders: HeadersInit | undefined, csrf: string | null): Headers {
  const headers = new Headers(initHeaders);
  if (csrf) headers.set('X-CSRF-Token', csrf);
  return headers;
}

export async function authenticatedFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const method = init.method ?? 'GET';
  const csrf = authMode !== 'disabled' && isMutation(method) ? await currentCsrfToken() : null;
  const response = await fetch(input, {
    ...init,
    credentials: 'same-origin',
    headers: mergeHeaders(init.headers, csrf),
  });
  if (response.status === 401) {
    window.dispatchEvent(new CustomEvent('biomni:auth-expired'));
    throw new AuthExpiredError();
  }
  return response;
}

export function authenticatedKeepalivePut(input: RequestInfo | URL, body: unknown): void {
  const csrf = authMode !== 'disabled' ? (csrfCookieToken() ?? csrfToken) : null;
  const headers = mergeHeaders({ 'Content-Type': 'application/json' }, csrf);
  const serialized = JSON.stringify(body);
  const byteLength =
    typeof TextEncoder !== 'undefined' ? new TextEncoder().encode(serialized).length : serialized.length * 3;
  void fetch(input, {
    method: 'PUT',
    credentials: 'same-origin',
    keepalive: byteLength <= 60_000,
    headers,
    body: serialized,
  }).catch(() => undefined);
}

export async function loginWithPassword(username: string, password: string): Promise<AuthMeResponse> {
  const token = await currentCsrfToken();
  const response = await fetch('/api/v1/auth/login', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
    body: JSON.stringify({ username, password }),
  });
  if (response.status === 429) {
    const retryAfter = Number(response.headers.get('Retry-After') ?? '60');
    throw new RateLimitError(Number.isFinite(retryAfter) ? retryAfter : 60);
  }
  if (!response.ok) throw new Error('Invalid username or password');
  const me = await readJson<AuthMeResponse>(response);
  setAuthMode(me.mode);
  return me;
}

interface FastApiValidationItem {
  loc?: Array<string | number>;
  msg?: string;
}

const VALIDATION_FIELD_LABELS: Record<string, string> = {
  username: '用户名或邮箱',
  password: '密码',
  display_name: '显示名称',
};

export function formatValidationDetail(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') {
    const trimmed = detail.trim();
    return trimmed || fallback;
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === 'string') return item.trim();
        if (!item || typeof item !== 'object') return '';
        const { loc, msg } = item as FastApiValidationItem;
        const rawField = Array.isArray(loc) && loc.length > 0 ? String(loc[loc.length - 1]) : '';
        const label = VALIDATION_FIELD_LABELS[rawField] ?? rawField;
        const text = typeof msg === 'string' ? msg.trim() : '';
        if (!text) return '';
        return label ? `${label}: ${text}` : text;
      })
      .filter(Boolean);
    if (messages.length > 0) return messages.join('；');
  }
  return fallback;
}

export async function registerUser(username: string, password: string, displayName: string): Promise<AuthMeResponse> {
  const token = await currentCsrfToken();
  const response = await fetch('/api/v1/auth/register', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
    body: JSON.stringify({ username, password, display_name: displayName }),
  });
  if (response.status === 409) throw new Error('Username already taken');
  if (response.status === 422) {
    let detail: unknown = null;
    try {
      const data = await readJson<{ detail?: unknown }>(response);
      detail = data?.detail;
    } catch {
      detail = null;
    }
    throw new Error(formatValidationDetail(detail, '输入不符合要求，请检查用户名与密码'));
  }
  if (!response.ok) throw new Error('Registration failed');
  const me = await readJson<AuthMeResponse>(response);
  setAuthMode(me.mode);
  return me;
}

export async function logoutRequest(): Promise<void> {
  const token = await currentCsrfToken();
  await fetch('/api/v1/auth/logout', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'X-CSRF-Token': token },
  });
  csrfToken = null;
  csrfTokenRequest = null;
}

export async function logoutAllRequest(): Promise<void> {
  const response = await authenticatedFetch('/api/v1/auth/logout-all', {
    method: 'POST',
  });
  if (!response.ok) {
    throw new Error(`Logout all failed: ${response.status}`);
  }
  csrfToken = null;
  csrfTokenRequest = null;
}
