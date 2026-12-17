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
import { queryClient } from "@/app/queryClient";
import { ApiError, configureApiAuth } from "@/services/apiClient";
import { authApi } from "@/services/authApi";
import type {
  EmployeeRegistrationRequest,
  LoginRequest,
  ProtectedAdminSetupRequest,
  UserProfile,
} from "@/types/auth";
import type { UserRole } from "@/types/domain";

type AuthStatus =
  | "initializing"
  | "unauthenticated"
  | "authenticated"
  | "session_expired"
  | "error";

interface AuthContextValue {
  status: AuthStatus;
  user: UserProfile | null;
  expiresAt: string | null;
  error: ApiError | null;
  isAuthenticated: boolean;
  setupRequired: boolean;
  login: (credentials: LoginRequest) => Promise<UserProfile>;
  registerUploader: (payload: EmployeeRegistrationRequest) => Promise<UserProfile>;
  registerReceiver: (payload: EmployeeRegistrationRequest) => Promise<UserProfile>;
  setupInitialAdmin: (payload: ProtectedAdminSetupRequest) => Promise<UserProfile>;
  refreshSetupStatus: () => Promise<boolean>;
  revalidateSession: (options?: { force?: boolean; maxAgeMs?: number }) => Promise<UserProfile | null>;
  logout: () => Promise<void>;
  retryBootstrap: () => Promise<void>;
  hasRole: (role: UserRole) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function resolveDefaultDashboardPath(roles: (UserRole | string)[]): string {
  if (roles.includes("Admin")) return "/admin/dashboard";
  if (roles.includes("Reviewer")) return "/reviewer/dashboard";
  if (roles.includes("Receiver")) return "/receiver/dashboard";
  if (roles.includes("Uploader")) return "/uploader/dashboard";
  return "/";
}

function extractSetupRequiredFromDetails(details: ApiError["details"]): boolean | null {
  if (
    details &&
    !Array.isArray(details) &&
    typeof details.setup_required === "boolean"
  ) {
    return details.setup_required;
  }
  return null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("initializing");
  const [user, setUser] = useState<UserProfile | null>(null);
  const [expiresAt, setExpiresAt] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [setupRequired, setSetupRequired] = useState<boolean>(false);

  // Kept in a mutable ref so tokens stay strictly in memory and callbacks never read stale state.
  const csrfTokenRef = useRef<string | null>(null);
  const refreshPromiseRef = useRef<Promise<string | null> | null>(null);
  const revalidatePromiseRef = useRef<Promise<UserProfile | null> | null>(null);
  const lastVerifiedAtRef = useRef<number>(0);
  const userRef = useRef<UserProfile | null>(null);
  const tabIdRef = useRef<string>(Math.random().toString(36).slice(2));
  const statusRef = useRef<AuthStatus>("initializing");
  statusRef.current = status;
  userRef.current = user;

  const broadcastAuthChange = useCallback(() => {
    if (typeof BroadcastChannel === "undefined") {
      return;
    }
    try {
      const channel = new BroadcastChannel("deccan-auth-sync");
      channel.postMessage({ type: "AUTH_CHANGED", senderId: tabIdRef.current, at: Date.now() });
      channel.close();
    } catch {
      // Ignore if BroadcastChannel is restricted
    }
  }, []);

  const clearSessionState = useCallback((nextStatus: "unauthenticated" | "session_expired") => {
    csrfTokenRef.current = null;
    lastVerifiedAtRef.current = Date.now();
    userRef.current = null;
    setUser(null);
    setExpiresAt(null);
    setError(null);
    setStatus(nextStatus);
    queryClient.clear();
  }, []);

  const applyAuthenticatedState = useCallback(
    (profile: UserProfile, csrfToken: string, sessionExpiresAt: string) => {
      csrfTokenRef.current = csrfToken;
      lastVerifiedAtRef.current = Date.now();
      userRef.current = profile;
      setUser(profile);
      setExpiresAt(sessionExpiresAt);
      setError(null);
      setStatus("authenticated");
    },
    [],
  );

  const bootstrapSession = useCallback(
    async (signal?: AbortSignal) => {
      setStatus("initializing");
      setError(null);
      try {
        const me = await authApi.getMe(signal);
        if (signal?.aborted) {
          return;
        }
        applyAuthenticatedState(me.user, me.csrf_token, me.expires_at);
      } catch (err) {
        if (
          signal?.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        if (
          err instanceof ApiError &&
          (err.status === 401 ||
            (err.status === 403 && err.errorCode === "ACCOUNT_DISABLED"))
        ) {
          const detectedSetupRequired = extractSetupRequiredFromDetails(err.details);
          setSetupRequired(detectedSetupRequired ?? false);
          clearSessionState("unauthenticated");
          return;
        }
        csrfTokenRef.current = null;
        setUser(null);
        setExpiresAt(null);
        setError(
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                errorCode: "UNKNOWN_ERROR",
                message: "Unexpected error while verifying session state.",
              }),
        );
        setStatus("error");
      }
    },
    [applyAuthenticatedState, broadcastAuthChange, clearSessionState],
  );

  const refreshCsrfToken = useCallback(async (): Promise<string | null> => {
    if (refreshPromiseRef.current) {
      return refreshPromiseRef.current;
    }

    const pending = (async () => {
      try {
        const me = await authApi.getMe();
        applyAuthenticatedState(me.user, me.csrf_token, me.expires_at);
        return me.csrf_token;
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 401 ||
            (err.status === 403 && err.errorCode === "ACCOUNT_DISABLED"))
        ) {
          const detectedSetupRequired = extractSetupRequiredFromDetails(err.details);
          if (detectedSetupRequired !== null) {
            setSetupRequired(detectedSetupRequired);
          }
          clearSessionState("session_expired");
        }
        return null;
      } finally {
        refreshPromiseRef.current = null;
      }
    })();

    refreshPromiseRef.current = pending;
    return pending;
  }, [applyAuthenticatedState, clearSessionState]);

  const handleUnauthorized = useCallback(() => {
    if (statusRef.current === "authenticated") {
      clearSessionState("session_expired");
    } else {
      clearSessionState("unauthenticated");
    }
  }, [clearSessionState]);

  configureApiAuth({
    getCsrfToken: () => csrfTokenRef.current,
    refreshCsrfToken,
    onUnauthorized: handleUnauthorized,
  });

  useEffect(() => {
    const controller = new AbortController();
    void bootstrapSession(controller.signal);
    return () => {
      controller.abort();
    };
  }, [bootstrapSession]);

  const login = useCallback(
    async (credentials: LoginRequest): Promise<UserProfile> => {
      try {
        const response = await authApi.login(credentials);
        if (response.user.roles.includes("Admin")) {
          setSetupRequired(false);
        }
        applyAuthenticatedState(
          response.user,
          response.csrf_token,
          response.expires_at,
        );
        broadcastAuthChange();
        return response.user;
      } catch (err) {
        clearSessionState("unauthenticated");
        throw err;
      }
    },
    [applyAuthenticatedState, broadcastAuthChange, clearSessionState],
  );

  const registerEmployeeSession = useCallback(
    async (
      fn: (payload: EmployeeRegistrationRequest) => Promise<{
        user: UserProfile;
        csrf_token: string;
        expires_at: string;
      }>,
      payload: EmployeeRegistrationRequest,
    ): Promise<UserProfile> => {
      try {
        const response = await fn(payload);
        applyAuthenticatedState(
          response.user,
          response.csrf_token,
          response.expires_at,
        );
        broadcastAuthChange();
        return response.user;
      } catch (err) {
        clearSessionState("unauthenticated");
        throw err;
      }
    },
    [applyAuthenticatedState, broadcastAuthChange, clearSessionState],
  );

  const registerUploader = useCallback(
    (payload: EmployeeRegistrationRequest) =>
      registerEmployeeSession(authApi.registerUploader, payload),
    [registerEmployeeSession],
  );

  const registerReceiver = useCallback(
    (payload: EmployeeRegistrationRequest) =>
      registerEmployeeSession(authApi.registerReceiver, payload),
    [registerEmployeeSession],
  );

  const setupInitialAdmin = useCallback(
    async (payload: ProtectedAdminSetupRequest): Promise<UserProfile> => {
      try {
        const response = await authApi.setupInitialAdmin(payload);
        setSetupRequired(false);
        applyAuthenticatedState(
          response.user,
          response.csrf_token,
          response.expires_at,
        );
        broadcastAuthChange();
        return response.user;
      } catch (err) {
        if (err instanceof ApiError && err.errorCode === "SETUP_ALREADY_COMPLETED") {
          setSetupRequired(false);
        }
        clearSessionState("unauthenticated");
        throw err;
      }
    },
    [applyAuthenticatedState, broadcastAuthChange, clearSessionState],
  );

  const refreshSetupStatus = useCallback(async (): Promise<boolean> => {
    const res = await authApi.getSetupStatus();
    setSetupRequired(Boolean(res.setup_required));
    return Boolean(res.setup_required);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    const wasAdmin = Boolean(user?.roles.includes("Admin"));
    try {
      await authApi.logout();
    } catch (err) {
      const isAlreadyExpired =
        err instanceof ApiError &&
        (err.status === 401 ||
          (err.status === 403 && statusRef.current !== "authenticated"));
      if (!isAlreadyExpired) {
        throw err;
      }
    }
    if (wasAdmin) {
      setSetupRequired(false);
    }
    clearSessionState("unauthenticated");
    broadcastAuthChange();
  }, [broadcastAuthChange, clearSessionState, user]);

  const revalidateSession = useCallback(
    async (options?: { force?: boolean; maxAgeMs?: number }): Promise<UserProfile | null> => {
      const maxAgeMs = options?.maxAgeMs ?? 1500;
      const age = Date.now() - lastVerifiedAtRef.current;
      if (
        !options?.force &&
        statusRef.current !== "initializing" &&
        lastVerifiedAtRef.current > 0 &&
        age < maxAgeMs
      ) {
        return userRef.current;
      }
      if (revalidatePromiseRef.current) {
        return revalidatePromiseRef.current;
      }
      const pending = (async () => {
        try {
          const me = await authApi.getMe();
          applyAuthenticatedState(me.user, me.csrf_token, me.expires_at);
          return me.user;
        } catch (err) {
          if (
            err instanceof ApiError &&
            (err.status === 401 ||
              (err.status === 403 && err.errorCode === "ACCOUNT_DISABLED"))
          ) {
            const detectedSetupRequired = extractSetupRequiredFromDetails(err.details);
            if (detectedSetupRequired !== null) {
              setSetupRequired(detectedSetupRequired);
            }
            const nextStatus =
              statusRef.current === "session_expired"
                ? "session_expired"
                : "unauthenticated";
            clearSessionState(nextStatus);
            return null;
          }
          throw err;
        } finally {
          revalidatePromiseRef.current = null;
        }
      })();
      revalidatePromiseRef.current = pending;
      return pending;
    },
    [applyAuthenticatedState, broadcastAuthChange, clearSessionState],
  );

  const retryBootstrap = useCallback(async (): Promise<void> => {
    await bootstrapSession();
  }, [bootstrapSession]);

  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") {
      return;
    }
    let channel: BroadcastChannel | null = null;
    try {
      channel = new BroadcastChannel("deccan-auth-sync");
      channel.onmessage = (event: MessageEvent<{ senderId?: string }>) => {
        if (event.data?.senderId === tabIdRef.current) {
          return;
        }
        void revalidateSession({ force: true }).catch(() => {});
      };
    } catch {
      return;
    }
    return () => {
      channel?.close();
    };
  }, [revalidateSession]);

  const hasRole = useCallback(
    (role: UserRole): boolean => Boolean(user?.roles.includes(role)),
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      expiresAt,
      error,
      isAuthenticated: status === "authenticated" && user !== null,
      setupRequired,
      login,
      registerUploader,
      registerReceiver,
      setupInitialAdmin,
      refreshSetupStatus,
      revalidateSession,
      logout,
      retryBootstrap,
      hasRole,
    }),
    [
      status,
      user,
      expiresAt,
      error,
      setupRequired,
      login,
      registerUploader,
      registerReceiver,
      setupInitialAdmin,
      refreshSetupStatus,
      revalidateSession,
      logout,
      retryBootstrap,
      hasRole,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider.");
  }
  return ctx;
}
