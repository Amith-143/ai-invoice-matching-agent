import type { UserRole } from "./domain";

export type PortalType = "uploader" | "receiver" | "reviewer" | "admin";
export type ProvisionableRole = "Uploader" | "Receiver" | "Reviewer";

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
  admin_initialized: boolean;
  designated_admin_name: string;
  bootstrap_configured: boolean;
}

export interface EmployeeRegistrationRequest {
  full_name: string;
  username: string;
  email: string;
  password: string;
  confirm_password: string;
}

export interface ProtectedAdminSetupRequest extends EmployeeRegistrationRequest {
  bootstrap_secret: string;
}

export type InitialSetupRequest = ProtectedAdminSetupRequest;

export interface LoginRequest {
  username: string;
  password: string;
  portal?: PortalType;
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

export interface AdminCreateUserRequest extends EmployeeRegistrationRequest {
  roles: ProvisionableRole[];
}

export interface AdminUserStatusUpdateRequest {
  is_active: boolean;
}

export interface SystemConfigEntryDto {
  config_key: string;
  config_value: string;
  value_type: string;
  description: string;
}

export interface AdminSystemOverviewResponse {
  total_users: number;
  active_users: number;
  disabled_users: number;
  users_by_role: Record<string, number>;
  total_invoices: number;
  invoices_by_status: Record<string, number>;
  total_purchase_orders: number;
  total_grns: number;
  total_audit_events: number;
  system_config: SystemConfigEntryDto[];
}

export interface HealthResponse {
  status: string;
  database: string;
}
