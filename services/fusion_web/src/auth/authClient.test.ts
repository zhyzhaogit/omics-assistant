import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

describe('authenticatedFetch CSRF coordination', () => {
  beforeEach(() => {
    vi.resetModules();
    document.cookie = 'biomni_csrf=; Max-Age=0; path=/';
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shares one CSRF request across concurrent mutations', async () => {
    const calls: Array<{ url: string; token: string | null }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = String(input);
      if (url === '/api/v1/auth/csrf') {
        await Promise.resolve();
        document.cookie = 'biomni_csrf=csrf-shared; path=/';
        return new Response(JSON.stringify({ csrf_token: 'csrf-shared' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      calls.push({ url, token: new Headers(init.headers).get('X-CSRF-Token') });
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    vi.stubGlobal('fetch', fetchMock);

    const { authenticatedFetch, setAuthMode } = await import('./authClient');
    setAuthMode('local');

    await Promise.all([
      authenticatedFetch('/api/v1/projects/a', { method: 'PATCH' }),
      authenticatedFetch('/api/v1/sessions/b/files/upload', { method: 'POST' }),
    ]);

    expect(fetchMock.mock.calls.filter(([input]) => String(input) === '/api/v1/auth/csrf')).toHaveLength(1);
    expect(calls).toEqual([
      { url: '/api/v1/projects/a', token: 'csrf-shared' },
      { url: '/api/v1/sessions/b/files/upload', token: 'csrf-shared' },
    ]);
  });

  it('uses the current CSRF cookie when another browser context rotated it', async () => {
    document.cookie = 'biomni_csrf=csrf-current; path=/';
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init: RequestInit = {}) => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const { authenticatedFetch, setAuthMode } = await import('./authClient');
    setAuthMode('local');
    await authenticatedFetch('/api/v1/projects/a', { method: 'PATCH' });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('X-CSRF-Token')).toBe('csrf-current');
  });
});

describe('registerUser 422 validation error formatting', () => {
  beforeEach(() => {
    vi.resetModules();
    document.cookie = 'biomni_csrf=csrf-reg; path=/';
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('formats FastAPI Pydantic detail arrays into readable field messages without [object Object]', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: [
              { loc: ['body', 'username'], msg: 'String should have at least 1 character' },
              { loc: ['body', 'password'], msg: 'String should have at least 12 characters' },
            ],
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );

    const { registerUser } = await import('./authClient');
    await expect(registerUser('', 'short', '')).rejects.toThrow(
      '用户名或邮箱: String should have at least 1 character；密码: String should have at least 12 characters',
    );
  });

  it('preserves plain string 422 detail messages and falls back on invalid JSON', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Password must include a number' }), {
          status: 422,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(new Response('Unprocessable Entity', { status: 422 }));
    vi.stubGlobal('fetch', fetchMock);

    const { registerUser } = await import('./authClient');
    await expect(registerUser('alice', 'onlyletters!!', 'Alice')).rejects.toThrow('Password must include a number');
    await expect(registerUser('alice', 'onlyletters!!', 'Alice')).rejects.toThrow('输入不符合要求，请检查用户名与密码');
  });
});
