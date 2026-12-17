import { apiClient } from "./apiClient";
import type {
  AdminCreateUserRequest,
  AdminSystemOverviewResponse,
  AdminUserListResponse,
  AdminUserStatusUpdateRequest,
  AdminUserSummary,
  AuthMeResponse,
  EmployeeRegistrationRequest,
  HealthResponse,
  LoginRequest,
  LoginResponse,
  LogoutResponse,
  ProtectedAdminSetupRequest,
  SetupStatusResponse,
} from "@/types/auth";

export const authApi = {
  getSetupStatus(signal?: AbortSignal): Promise<SetupStatusResponse> {
    return apiClient.get<SetupStatusResponse>("/auth/admin/setup-status", {
      signal,
      skipAuthHandling: true,
    });
  },

  setupInitialAdmin(payload: ProtectedAdminSetupRequest): Promise<LoginResponse> {
    return apiClient.post<LoginResponse>("/auth/admin/setup", payload, {
      skipCsrf: true,
      skipAuthHandling: true,
      retryOnCsrf: false,
    });
  },

  registerUploader(payload: EmployeeRegistrationRequest): Promise<LoginResponse> {
    return apiClient.post<LoginResponse>("/auth/uploader/register", payload, {
      skipCsrf: true,
      skipAuthHandling: true,
      retryOnCsrf: false,
    });
  },

  registerReceiver(payload: EmployeeRegistrationRequest): Promise<LoginResponse> {
    return apiClient.post<LoginResponse>("/auth/receiver/register", payload, {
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

  updateAdminUserStatus(
    userId: number,
    payload: AdminUserStatusUpdateRequest,
  ): Promise<AdminUserSummary> {
    return apiClient.patch<AdminUserSummary>(`/admin/users/${userId}/status`, payload);
  },

  getAdminOverview(signal?: AbortSignal): Promise<AdminSystemOverviewResponse> {
    return apiClient.get<AdminSystemOverviewResponse>("/admin/overview", { signal });
  },

  getHealth(signal?: AbortSignal): Promise<HealthResponse> {
    return apiClient.get<HealthResponse>("/health", { signal });
  },
};
