import type { UserRole } from "./domain";

export interface ApiErrorEnvelope {
  error_code: string;
  message: string;
  details?: Record<string, unknown> | unknown[] | null;
}

export interface UserProfile {
  id: number;
  full_name?: string | null;
  username: string;
  email: string;
  roles: (UserRole | string)[];
}

export interface SetupStatusResponse {
  setup_required: boolean;
}

export interface InitialSetupRequest {
  full_name: string;
  username: string;
  email: string;
  password: string;
  confirm_password: string;
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface LoginResponse {
  user: UserProfile;
  csrf_token: string;
  expires_at: string;
}

export type AuthMeResponse = LoginResponse;

export interface LogoutResponse {
  logged_out: boolean;
}

export interface AdminUserSummary {
  id: number;
  full_name?: string | null;
  username: string;
  email: string;
  roles: (UserRole | string)[];
  is_active: boolean;
  created_at: string;
}

export interface AdminUserListResponse {
  items: AdminUserSummary[];
  total: number;
}

export interface AdminCreateUserRequest {
  full_name: string;
  username: string;
  email: string;
  password: string;
  confirm_password: string;
  roles: UserRole[];
}
