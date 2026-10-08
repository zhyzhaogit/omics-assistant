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
      if (url === '/auth/csrf') {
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
      authenticatedFetch('/chat/projects/a', { method: 'PATCH' }),
      authenticatedFetch('/chat/sessions/b/files/upload', { method: 'POST' }),
    ]);

    expect(fetchMock.mock.calls.filter(([input]) => String(input) === '/auth/csrf')).toHaveLength(1);
    expect(calls).toEqual([
      { url: '/chat/projects/a', token: 'csrf-shared' },
      { url: '/chat/sessions/b/files/upload', token: 'csrf-shared' },
    ]);
  });

  it('uses the current CSRF cookie when another browser context rotated it', async () => {
    document.cookie = 'biomni_csrf=csrf-current; path=/';
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init: RequestInit = {}) => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const { authenticatedFetch, setAuthMode } = await import('./authClient');
    setAuthMode('local');
    await authenticatedFetch('/chat/projects/a', { method: 'PATCH' });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('X-CSRF-Token')).toBe('csrf-current');
  });
});
