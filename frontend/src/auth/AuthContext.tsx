/**
 * Authentication state and the permission helpers the UI renders against.
 *
 * `can()` mirrors the backend's scope comparison so a control is hidden exactly
 * when the server would refuse it. This is a usability affordance, not a
 * security boundary - the corresponding route check in FastAPI is what actually
 * enforces access. Both read the same `resource:action` vocabulary, so the two
 * cannot drift apart silently.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  api,
  bootstrapSession,
  setAccessToken,
  setSessionLostHandler,
} from "@/lib/api";
import { SCOPE_RANK, type Scope, type TokenResponse, type UserContext } from "@/lib/types";

interface AuthContextValue {
  user: UserContext | null;
  /** True until the initial silent-refresh attempt has settled. */
  loading: boolean;
  login: (email: string, password: string) => Promise<UserContext>;
  register: (input: RegisterInput) => Promise<UserContext>;
  acceptInvite: (token: string, password: string, fullName?: string) => Promise<UserContext>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
  /** Does the caller hold this permission at or above `minScope`? */
  can: (permission: string, minScope?: Scope) => boolean;
  /** The scope actually granted, or "none". */
  scopeFor: (permission: string) => Scope;
  hasRole: (slug: string) => boolean;
}

export interface RegisterInput {
  organization_name: string;
  full_name: string;
  email: string;
  password: string;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * Re-authenticate slightly before the access token expires so an active user is
 * never interrupted by a 401 round-trip. The client also refreshes reactively
 * on 401; this is the proactive half.
 */
const REFRESH_MARGIN_SECONDS = 60;

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserContext | null>(null);
  const [loading, setLoading] = useState(true);
  const refreshTimer = useRef<number | null>(null);

  const clearTimer = useCallback(() => {
    if (refreshTimer.current !== null) {
      window.clearTimeout(refreshTimer.current);
      refreshTimer.current = null;
    }
  }, []);

  const scheduleRefresh = useCallback(
    (expiresIn: number) => {
      clearTimer();
      const delayMs = Math.max(expiresIn - REFRESH_MARGIN_SECONDS, 30) * 1000;
      refreshTimer.current = window.setTimeout(async () => {
        const session = await bootstrapSession();
        if (session) {
          setUser(session.user);
          scheduleRefresh(session.expires_in);
        } else {
          setUser(null);
        }
      }, delayMs);
    },
    [clearTimer],
  );

  const adopt = useCallback(
    (session: TokenResponse) => {
      setAccessToken(session.access_token);
      setUser(session.user);
      scheduleRefresh(session.expires_in);
      return session.user;
    },
    [scheduleRefresh],
  );

  // On load there is no access token in memory, but the httpOnly refresh cookie
  // may still be valid - so a page reload restores the session without the user
  // signing in again, and without ever putting a token in localStorage.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const session = await bootstrapSession();
      if (cancelled) return;
      if (session) adopt(session);
      setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [adopt]);

  useEffect(() => {
    setSessionLostHandler(() => {
      clearTimer();
      setAccessToken(null);
      setUser(null);
    });
    return () => setSessionLostHandler(null);
  }, [clearTimer]);

  useEffect(() => clearTimer, [clearTimer]);

  const login = useCallback(
    async (email: string, password: string) => {
      const session = await api.post<TokenResponse>(
        "/auth/login",
        { email, password },
        { skipAuthRetry: true },
      );
      return adopt(session);
    },
    [adopt],
  );

  const register = useCallback(
    async (input: RegisterInput) => {
      const session = await api.post<TokenResponse>("/auth/register", input, {
        skipAuthRetry: true,
      });
      return adopt(session);
    },
    [adopt],
  );

  const acceptInvite = useCallback(
    async (token: string, password: string, fullName?: string) => {
      const session = await api.post<TokenResponse>(
        "/auth/accept-invite",
        { token, password, full_name: fullName || undefined },
        { skipAuthRetry: true },
      );
      return adopt(session);
    },
    [adopt],
  );

  const logout = useCallback(async () => {
    try {
      await api.post<void>("/auth/logout", undefined, { skipAuthRetry: true });
    } finally {
      // Local state is cleared even if the call failed, so the user is never
      // stuck looking at a session they believe they ended.
      clearTimer();
      setAccessToken(null);
      setUser(null);
    }
  }, [clearTimer]);

  const refreshUser = useCallback(async () => {
    const fresh = await api.get<UserContext>("/auth/me");
    setUser(fresh);
  }, []);

  const scopeFor = useCallback(
    (permission: string): Scope => user?.permissions[permission] ?? "none",
    [user],
  );

  const can = useCallback(
    (permission: string, minScope: Scope = "own"): boolean =>
      SCOPE_RANK[scopeFor(permission)] >= SCOPE_RANK[minScope],
    [scopeFor],
  );

  const hasRole = useCallback(
    (slug: string) => Boolean(user?.roles.some((r) => r.slug === slug)),
    [user],
  );

  const value = useMemo(
    () => ({
      user,
      loading,
      login,
      register,
      acceptInvite,
      logout,
      refreshUser,
      can,
      scopeFor,
      hasRole,
    }),
    [user, loading, login, register, acceptInvite, logout, refreshUser, can, scopeFor, hasRole],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside an <AuthProvider>.");
  return ctx;
}
