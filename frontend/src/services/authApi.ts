import { apiClient } from "./apiClient";
import type {
  AdminCreateUserRequest,
  AdminUserListResponse,
  AdminUserSummary,
  AuthMeResponse,
  InitialSetupRequest,
  LoginRequest,
  LoginResponse,
  LogoutResponse,
  SetupStatusResponse,
} from "@/types/auth";

export const authApi = {
  getSetupStatus(signal?: AbortSignal): Promise<SetupStatusResponse> {
    return apiClient.get<SetupStatusResponse>("/auth/setup-status", {
      signal,
      skipAuthHandling: true,
    });
  },

  setupInitialAdmin(payload: InitialSetupRequest): Promise<LoginResponse> {
    return apiClient.post<LoginResponse>("/auth/setup", payload, {
      skipCsrf: true,
      skipAuthHandling: true,
      retryOnCsrf: false,
    });
  },

  login(credentials: LoginRequest): Promise<LoginResponse> {
    return apiClient.post<LoginResponse>("/auth/login", credentials, {
      skipCsrf: true,
      skipAuthHandling: true,
      retryOnCsrf: false,
    });
  },

  getMe(signal?: AbortSignal): Promise<AuthMeResponse> {
    return apiClient.get<AuthMeResponse>("/auth/me", {
      signal,
      skipAuthHandling: true,
    });
  },

  logout(): Promise<LogoutResponse> {
    return apiClient.post<LogoutResponse>("/auth/logout", undefined, {
      skipAuthHandling: true,
    });
  },

  listAdminUsers(signal?: AbortSignal): Promise<AdminUserListResponse> {
    return apiClient.get<AdminUserListResponse>("/admin/users", { signal });
  },

  createAdminUser(payload: AdminCreateUserRequest): Promise<AdminUserSummary> {
    return apiClient.post<AdminUserSummary>("/admin/users", payload);
  },
};
