import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  type AuthConfig,
  type AuthMeResponse,
  type AuthMode,
  type AuthUser,
  getAuthSession,
  getAuthConfig,
  loginWithPassword,
  logoutRequest,
  RateLimitError,
  registerUser,
} from '../../auth/authClient';
import { clearSensitiveUserScopedStorage, setCurrentAuthUserId } from '../../auth/browserState';
import { disconnectActiveFusionStream } from '../../api/fusionClient';
import { useI18n } from '../../i18n';

interface AuthContextValue {
  authMode: AuthMode;
  config: AuthConfig | null;
  user: AuthUser | null;
  ready: boolean;
  sessionExpired: boolean;
  forcedLogout: boolean;
  retryAfter: number;
  login: (username: string, password: string) => Promise<void>;
  register: (username: string, password: string, displayName: string) => Promise<void>;
  logout: () => Promise<void>;
  retryAuth: () => Promise<void>;
  oidcLogin: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function validateNext(value: string | null): string {
  // The dashboard lives under /app; a missing or unsafe next must never
  // fall back to the bare root (which only redirect-hops to /app).
  if (!value) return '/app';
  try {
    const decoded = decodeURIComponent(value);
    if (!decoded.startsWith('/') || decoded.startsWith('//')) return '/app';
    return decoded;
  } catch {
    return '/app';
  }
}

function currentNext(): string {
  const params = new URLSearchParams(window.location.search);
  return validateNext(params.get('next'));
}

function sameOriginLoginUrl(): string {
  const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  const next = validateNext(current === '/login' ? currentNext() : current);
  return `/login?next=${encodeURIComponent(next)}`;
}

function shouldRenderLogin(mode: AuthMode, user: AuthUser | null): boolean {
  return mode !== 'disabled' && !user;
}

function broadcastLogout(channel: BroadcastChannel | null): void {
  channel?.postMessage({ type: 'LOGOUT' });
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [authMode, setAuthMode] = useState<AuthMode>('disabled');
  const [user, setUser] = useState<AuthUser | null>(null);
  const [ready, setReady] = useState(false);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [forcedLogout, setForcedLogout] = useState(false);
  const [retryAfter, setRetryAfter] = useState(0);
  const [channel, setChannel] = useState<BroadcastChannel | null>(null);

  const applyMe = useCallback((me: AuthMeResponse) => {
    setAuthMode(me.mode);
    setUser(me.user);
    setCurrentAuthUserId(me.user.id);
    setSessionExpired(false);
    setForcedLogout(false);
    window.dispatchEvent(new CustomEvent('biomni:auth-restored', { detail: { userId: me.user.id } }));
  }, []);

  const retryAuth = useCallback(async () => {
    const nextConfig = await getAuthConfig();
    setConfig(nextConfig);
    setAuthMode(nextConfig.mode);
    const session = await getAuthSession();
    if (session.authenticated && session.user) {
      applyMe({ authenticated: true, mode: session.mode, user: session.user });
    } else {
      setUser(null);
      setSessionExpired(false);
    }
    setReady(true);
  }, [applyMe]);

  useEffect(() => {
    void retryAuth().catch(() => setReady(true));
  }, [retryAuth]);

  useEffect(() => {
    const authChannel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('biomni_auth') : null;
    setChannel(authChannel);
    authChannel?.addEventListener('message', (event) => {
      if (event.data?.type === 'LOGOUT') {
        disconnectActiveFusionStream();
        setForcedLogout(true);
        setUser(null);
        setSessionExpired(false);
      }
    });
    return () => authChannel?.close();
  }, []);

  useEffect(() => {
    const onExpired = () => setSessionExpired(true);
    window.addEventListener('biomni:auth-expired', onExpired);
    return () => window.removeEventListener('biomni:auth-expired', onExpired);
  }, []);

  useEffect(() => {
    if (retryAfter <= 0) return;
    const timer = window.setInterval(() => setRetryAfter((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearInterval(timer);
  }, [retryAfter]);

  const login = useCallback(
    async (username: string, password: string) => {
      try {
        const me = await loginWithPassword(username, password);
        applyMe(me);
        window.history.replaceState({}, '', currentNext());
      } catch (error) {
        if (error instanceof RateLimitError) setRetryAfter(error.retryAfter);
        throw error;
      }
    },
    [applyMe],
  );

  const register = useCallback(
    async (username: string, password: string, displayName: string) => {
      const me = await registerUser(username, password, displayName);
      applyMe(me);
      window.history.replaceState({}, '', currentNext());
    },
    [applyMe],
  );

  const logout = useCallback(async () => {
    const userId = user?.id;
    disconnectActiveFusionStream();
    await logoutRequest().catch(() => undefined);
    if (userId) clearSensitiveUserScopedStorage(userId);
    broadcastLogout(channel);
    window.location.href = '/login';
  }, [channel, user?.id]);

  const oidcLogin = useCallback(() => {
    const target = config?.oidc_login_url || '/auth/oidc/login';
    const next = encodeURIComponent(currentNext());
    window.location.href = `${target}${target.includes('?') ? '&' : '?'}next=${next}`;
  }, [config?.oidc_login_url]);

  const value = useMemo<AuthContextValue>(
    () => ({ authMode, config, user, ready, sessionExpired, forcedLogout, retryAfter, login, register, logout, retryAuth, oidcLogin }),
    [authMode, config, user, ready, sessionExpired, forcedLogout, retryAfter, login, register, logout, retryAuth, oidcLogin],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}

export function LoginScreen({ modal = false }: { modal?: boolean }) {
  const { authMode, config, login, register, oidcLogin, retryAfter } = useAuth();
  const { t } = useI18n();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [isRegisterMode, setIsRegisterMode] = useState(false);
  const isLocked = retryAfter > 0;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (isLocked) return;
    if (isRegisterMode) {
      if (!username.trim()) {
        setError(t('authUsernameRequired'));
        return;
      }
      if (!password) {
        setError(t('authPasswordRequired'));
        return;
      }
    }
    setSubmitting(true);
    setError(null);
    try {
      if (isRegisterMode) {
        await register(username, password, displayName || username);
      } else {
        await login(username, password);
      }
    } catch (err) {
      setError(isRegisterMode
        ? (err instanceof Error ? err.message : t('authRegisterFailed'))
        : t('authInvalidCredentials'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className={modal ? 'rounded-xl border border-[#E6E4DD] bg-white p-5' : 'flex min-h-screen items-center justify-center bg-[#F8F7F4] p-6'}>
      <div className="w-full max-w-sm space-y-5 rounded-2xl border border-[#E6E4DD] bg-white p-7 text-slate-900 shadow-sm">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-slate-900 text-emerald-400 shadow-xs">
              <svg viewBox="0 0 24 24" className="h-5 w-5" role="img" aria-hidden="true">
                <path
                  d="M7 5c4.8 0 9 3.8 9 8.5 0 3.1-2.3 5.5-5.2 5.5-2.5 0-4.3-1.7-4.3-4 0-2 1.5-3.4 3.4-3.4h4.8"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
                <path
                  d="M17 19c-4.8 0-9-3.8-9-8.5C8 7.4 10.3 5 13.2 5c2.5 0 4.3 1.7 4.3 4 0 2-1.5 3.4-3.4 3.4H9.3"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
              </svg>
            </div>
            <div>
              <h1 className="text-[17px] font-semibold tracking-tight text-slate-900">{t('authLoginTitle')}</h1>
              <p className="mt-0.5 text-[12px] text-slate-500">{t('authLoginSubtitle')}</p>
            </div>
          </div>
        </div>
        {authMode === 'oidc-placeholder' ? (
          <button type="button" className="w-full rounded-lg bg-slate-900 px-3.5 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800" onClick={oidcLogin}>
            {t('authSsoButton')}
          </button>
        ) : (
          <form className="space-y-3.5" onSubmit={submit}>
            {isRegisterMode && (
              <label className="block text-[13px] font-medium text-slate-700">
                {t('authDisplayNameLabel')}
                <input
                  className="mt-1 w-full rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2 text-sm text-slate-900 transition focus:border-emerald-600/60 focus:bg-white focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  autoComplete="name"
                  placeholder={t('authDisplayNamePlaceholder')}
                />
              </label>
            )}
            <label className="block text-[13px] font-medium text-slate-700">
              {t('authUsernameLabel')}
              <input
                className="mt-1 w-full rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2 text-sm text-slate-900 transition focus:border-emerald-600/60 focus:bg-white focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
              />
            </label>
            <label className="block text-[13px] font-medium text-slate-700">
              {t('authPasswordLabel')}
              <input
                type="password"
                className="mt-1 w-full rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2 text-sm text-slate-900 transition focus:border-emerald-600/60 focus:bg-white focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={isRegisterMode ? 'new-password' : 'current-password'}
              />
            </label>
            {error ? (
              <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[12.5px] leading-snug text-rose-800">
                {error}
              </p>
            ) : null}
            {isLocked ? (
              <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900">
                {t('authRateLimitNotice', { seconds: retryAfter })}
              </p>
            ) : null}
            <button
              type="submit"
              disabled={submitting || isLocked}
              className="w-full rounded-lg bg-slate-900 px-3.5 py-2.5 text-sm font-medium text-white shadow-xs transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {submitting ? (isRegisterMode ? t('authRegistering') : t('authLoggingIn')) : (isRegisterMode ? t('authRegister') : t('authLogin'))}
            </button>
            {config?.registration_enabled && authMode === 'local' && (
              <button
                type="button"
                className="w-full text-center text-[13px] text-slate-500 transition hover:text-emerald-700"
                onClick={() => { setIsRegisterMode(!isRegisterMode); setError(null); }}
              >
                {isRegisterMode ? t('authSwitchToLogin') : t('authSwitchToRegister')}
              </button>
            )}
          </form>
        )}
        {config?.mode === 'local' ? <p className="text-[11.5px] text-slate-400">{t('authSecurityTip')}</p> : null}
      </div>
    </div>
  );
}

export function AuthGate({ children }: { children: ReactNode }) {
  const { ready, authMode, user, sessionExpired, forcedLogout, retryAuth } = useAuth();
  const { t } = useI18n();
  const loginRequired = shouldRenderLogin(authMode, user);
  useEffect(() => {
    if (!ready) return;
    if (loginRequired && window.location.pathname !== '/login') {
      window.history.replaceState({}, '', sameOriginLoginUrl());
    } else if (!loginRequired && window.location.pathname === '/login') {
      window.history.replaceState({}, '', currentNext());
    }
  }, [loginRequired, ready]);

  if (!ready) return <div className="flex h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">{t('authLoading')}</div>;
  if (forcedLogout) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-50 p-6 text-slate-900">
        <div className="rounded-lg border border-slate-200 bg-white p-6">
          <h1 className="text-lg font-semibold">{t('authForcedLogoutTitle')}</h1>
          <button className="mt-4 rounded-md bg-slate-700 px-3 py-2 text-sm text-white" onClick={() => (window.location.href = sameOriginLoginUrl())}>{t('authRelogin')}</button>
        </div>
      </div>
    );
  }
  if (loginRequired) return <LoginScreen />;
  return (
    <>
      {children}
      {sessionExpired ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/30 p-6">
          <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 text-slate-900">
            <h2 className="text-lg font-semibold">{t('authSessionExpiredTitle')}</h2>
            <p className="mt-1 text-sm text-slate-500">{t('authSessionExpiredDesc')}</p>
            <div className="mt-4 flex gap-2">
              <button className="rounded-md bg-slate-700 px-3 py-2 text-sm text-white" onClick={() => void retryAuth()}>{t('authRetry')}</button>
              <LoginScreen modal />
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
