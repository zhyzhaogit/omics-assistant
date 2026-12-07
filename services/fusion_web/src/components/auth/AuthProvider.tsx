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
import { abortActiveFusionStream } from '../../api/fusionClient';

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
        abortActiveFusionStream();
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
    abortActiveFusionStream();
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
        setError('请输入用户名或邮箱');
        return;
      }
      if (!password) {
        setError('请输入密码');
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
        ? (err instanceof Error ? err.message : '注册失败')
        : '用户名或密码无效 / Invalid username or password');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className={modal ? 'rounded-lg border border-slate-200 bg-white p-5' : 'flex min-h-screen items-center justify-center bg-slate-50 p-6'}>
      <div className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 text-slate-900">
        <div>
          <h1 className="text-lg font-semibold">组学助手登录</h1>
          <p className="mt-1 text-sm text-slate-500">请输入凭据以继续，或使用企业 SSO。</p>
        </div>
        {authMode === 'oidc-placeholder' ? (
          <button type="button" className="w-full rounded-md bg-slate-700 px-3 py-2 text-sm font-medium text-white" onClick={oidcLogin}>
            通过 SSO / 身份提供商登录
          </button>
        ) : (
          <form className="space-y-3" onSubmit={submit}>
            {isRegisterMode && (
              <label className="block text-sm font-medium text-slate-700">
                显示名称
                <input
                  className="mt-1 w-full rounded-md border border-slate-200 px-3 py-2 text-sm text-slate-900"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  autoComplete="name"
                  placeholder="可选，默认使用用户名"
                />
              </label>
            )}
            <label className="block text-sm font-medium text-slate-700">
              用户名或邮箱
              <input
                className="mt-1 w-full rounded-md border border-slate-200 px-3 py-2 text-sm text-slate-900"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
              />
            </label>
            <label className="block text-sm font-medium text-slate-700">
              密码
              <input
                type="password"
                className="mt-1 w-full rounded-md border border-slate-200 px-3 py-2 text-sm text-slate-900"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={isRegisterMode ? 'new-password' : 'current-password'}
              />
            </label>
            {error ? <p className="text-sm text-red-700">{error}</p> : null}
            {isLocked ? <p className="text-sm text-red-700">尝试次数过多，请在 {retryAfter} 秒后重试</p> : null}
            <button
              type="submit"
              disabled={submitting || isLocked}
              className="w-full rounded-md bg-slate-700 px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {submitting ? (isRegisterMode ? '注册中…' : '登录中…') : (isRegisterMode ? '注册' : '登录')}
            </button>
            {config?.registration_enabled && authMode === 'local' && (
              <button
                type="button"
                className="w-full text-center text-sm text-slate-500 hover:text-slate-700"
                onClick={() => { setIsRegisterMode(!isRegisterMode); setError(null); }}
              >
                {isRegisterMode ? '已有账号？去登录' : '没有账号？去注册'}
              </button>
            )}
          </form>
        )}
        {config?.mode === 'local' ? <p className="text-xs text-slate-500">安全提示：失败原因会统一显示，防止账号枚举。</p> : null}
      </div>
    </div>
  );
}

export function AuthGate({ children }: { children: ReactNode }) {
  const { ready, authMode, user, sessionExpired, forcedLogout, retryAuth } = useAuth();
  const loginRequired = shouldRenderLogin(authMode, user);
  useEffect(() => {
    if (!ready) return;
    if (loginRequired && window.location.pathname !== '/login') {
      window.history.replaceState({}, '', sameOriginLoginUrl());
    } else if (!loginRequired && window.location.pathname === '/login') {
      window.history.replaceState({}, '', currentNext());
    }
  }, [loginRequired, ready]);

  if (!ready) return <div className="flex h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">Loading authentication…</div>;
  if (forcedLogout) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-50 p-6 text-slate-900">
        <div className="rounded-lg border border-slate-200 bg-white p-6">
          <h1 className="text-lg font-semibold">已在其他窗口退出登录</h1>
          <button className="mt-4 rounded-md bg-slate-700 px-3 py-2 text-sm text-white" onClick={() => (window.location.href = sameOriginLoginUrl())}>重新登录</button>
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
            <h2 className="text-lg font-semibold">会话已过期 / Session expired</h2>
            <p className="mt-1 text-sm text-slate-500">请重新登录，当前工作区视图会保留。</p>
            <div className="mt-4 flex gap-2">
              <button className="rounded-md bg-slate-700 px-3 py-2 text-sm text-white" onClick={() => void retryAuth()}>重试</button>
              <LoginScreen modal />
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
