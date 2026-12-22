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
import { BrandLogo } from '../common/BrandLogo';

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
      setError(
        isRegisterMode
          ? err instanceof Error
            ? err.message
            : t('authRegisterFailed')
          : t('authInvalidCredentials'),
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className={
        modal
          ? 'rounded-xl border border-border/25 bg-card p-5'
          : 'flex min-h-screen items-center justify-center bg-background p-6'
      }
    >
      <div className="oa-box w-full max-w-sm space-y-5 rounded-2xl p-7 text-foreground shadow-sm">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <BrandLogo size={38} />
            <div>
              <h1 className="font-serif text-[20px] font-medium leading-tight tracking-tight text-foreground">
                {t('authLoginTitle')}
              </h1>
              <p className="mt-0.5 text-[12px] text-muted-foreground">{t('authLoginSubtitle')}</p>
            </div>
          </div>
        </div>
        <div className="oa-seal-badge inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-mono text-[10.5px] font-medium">
          <span className="h-1.5 w-1.5 rounded-full bg-seal" />
          <span>{t('authProvenanceBadge')}</span>
        </div>
        {authMode === 'oidc-placeholder' ? (
          <button
            type="button"
            className="w-full rounded-lg border border-border bg-primary px-3.5 py-2.5 text-sm font-medium text-primary-foreground transition hover:brightness-95"
            onClick={oidcLogin}
          >
            {t('authSsoButton')}
          </button>
        ) : (
          <form className="space-y-3.5" onSubmit={submit}>
            {isRegisterMode && (
              <label className="block text-[13px] font-medium text-foreground">
                {t('authDisplayNameLabel')}
                <input
                  className="mt-1 w-full rounded-lg border border-border/30 bg-muted px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground transition focus:border-border focus:bg-background focus:outline-none focus:ring-2 focus:ring-ring/40"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  autoComplete="name"
                  placeholder={t('authDisplayNamePlaceholder')}
                />
              </label>
            )}
            <label className="block text-[13px] font-medium text-foreground">
              {t('authUsernameLabel')}
              <input
                className="mt-1 w-full rounded-lg border border-border/30 bg-muted px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground transition focus:border-border focus:bg-background focus:outline-none focus:ring-2 focus:ring-ring/40"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
              />
            </label>
            <label className="block text-[13px] font-medium text-foreground">
              {t('authPasswordLabel')}
              <input
                type="password"
                className="mt-1 w-full rounded-lg border border-border/30 bg-muted px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground transition focus:border-border focus:bg-background focus:outline-none focus:ring-2 focus:ring-ring/40"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={isRegisterMode ? 'new-password' : 'current-password'}
              />
            </label>
            {error ? (
              <p className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-[12.5px] leading-snug text-destructive">
                {error}
              </p>
            ) : null}
            {isLocked ? (
              <p className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[12.5px] text-amber-900 dark:text-amber-200">
                {t('authRateLimitNotice', { seconds: retryAfter })}
              </p>
            ) : null}
            <button
              type="submit"
              disabled={submitting || isLocked}
              className="w-full rounded-lg border border-border bg-primary px-3.5 py-2.5 text-sm font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting
                ? isRegisterMode
                  ? t('authRegistering')
                  : t('authLoggingIn')
                : isRegisterMode
                  ? t('authRegister')
                  : t('authLogin')}
            </button>
            {config?.registration_enabled && authMode === 'local' && (
              <button
                type="button"
                className="w-full text-center text-[13px] text-muted-foreground transition hover:text-foreground"
                onClick={() => {
                  setIsRegisterMode(!isRegisterMode);
                  setError(null);
                }}
              >
                {isRegisterMode ? t('authSwitchToLogin') : t('authSwitchToRegister')}
              </button>
            )}
          </form>
        )}
        {config?.mode === 'local' ? (
          <p className="text-[11.5px] text-muted-foreground">{t('authSecurityTip')}</p>
        ) : null}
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

  if (!ready) {
    return (
      <div className="flex h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        {t('authLoading')}
      </div>
    );
  }
  if (forcedLogout) {
    return (
      <div className="flex h-screen items-center justify-center bg-background p-6 text-foreground">
        <div className="oa-box rounded-xl p-6">
          <h1 className="font-serif text-lg font-medium">{t('authForcedLogoutTitle')}</h1>
          <button
            type="button"
            className="mt-4 rounded-lg border border-border bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground transition hover:brightness-95"
            onClick={() => (window.location.href = sameOriginLoginUrl())}
          >
            {t('authRelogin')}
          </button>
        </div>
      </div>
    );
  }
  if (loginRequired) return <LoginScreen />;
  return (
    <>
      {children}
      {sessionExpired ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/30 p-6 backdrop-blur-xs">
          <div className="oa-box w-full max-w-md rounded-xl p-6 text-foreground shadow-xl">
            <h2 className="font-serif text-lg font-medium">{t('authSessionExpiredTitle')}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{t('authSessionExpiredDesc')}</p>
            <div className="mt-4 flex flex-col gap-3">
              <button
                type="button"
                className="w-fit rounded-lg border border-border bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground transition hover:brightness-95"
                onClick={() => void retryAuth()}
              >
                {t('authRetry')}
              </button>
              <LoginScreen modal />
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
