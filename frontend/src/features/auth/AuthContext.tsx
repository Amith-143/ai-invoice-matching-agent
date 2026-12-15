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
  InitialSetupRequest,
  LoginRequest,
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
  setupInitialAdmin: (payload: InitialSetupRequest) => Promise<UserProfile>;
  refreshSetupStatus: () => Promise<boolean>;
  logout: () => Promise<void>;
  retryBootstrap: () => Promise<void>;
  hasRole: (role: UserRole) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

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
  const statusRef = useRef<AuthStatus>("initializing");
  statusRef.current = status;

  const clearSessionState = useCallback((nextStatus: "unauthenticated" | "session_expired") => {
    csrfTokenRef.current = null;
    setUser(null);
    setExpiresAt(null);
    setError(null);
    setStatus(nextStatus);
    queryClient.clear();
  }, []);

  const applyAuthenticatedState = useCallback(
    (profile: UserProfile, csrfToken: string, sessionExpiresAt: string) => {
      csrfTokenRef.current = csrfToken;
      setUser(profile);
      setExpiresAt(sessionExpiresAt);
      setError(null);
      setSetupRequired(false);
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
    [applyAuthenticatedState, clearSessionState],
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
        applyAuthenticatedState(
          response.user,
          response.csrf_token,
          response.expires_at,
        );
        return response.user;
      } catch (err) {
        clearSessionState("unauthenticated");
        throw err;
      }
    },
    [applyAuthenticatedState, clearSessionState],
  );

  const setupInitialAdmin = useCallback(
    async (payload: InitialSetupRequest): Promise<UserProfile> => {
      try {
        const response = await authApi.setupInitialAdmin(payload);
        applyAuthenticatedState(
          response.user,
          response.csrf_token,
          response.expires_at,
        );
        return response.user;
      } catch (err) {
        if (err instanceof ApiError && err.errorCode === "SETUP_ALREADY_COMPLETED") {
          setSetupRequired(false);
        }
        clearSessionState("unauthenticated");
        throw err;
      }
    },
    [applyAuthenticatedState, clearSessionState],
  );

  const refreshSetupStatus = useCallback(async (): Promise<boolean> => {
    const res = await authApi.getSetupStatus();
    setSetupRequired(Boolean(res.setup_required));
    return Boolean(res.setup_required);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    try {
      await authApi.logout();
    } catch (err) {
      if (err instanceof ApiError && err.status !== 401 && err.status !== 403) {
        throw err;
      }
    } finally {
      setSetupRequired(false);
      clearSessionState("unauthenticated");
    }
  }, [clearSessionState]);

  const retryBootstrap = useCallback(async (): Promise<void> => {
    await bootstrapSession();
  }, [bootstrapSession]);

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
      setupInitialAdmin,
      refreshSetupStatus,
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
      setupInitialAdmin,
      refreshSetupStatus,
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
