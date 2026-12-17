import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, EyeOff, RefreshCw, ShieldCheck, UserPlus, Users } from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Label,
  LoadingIndicator,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  type BadgeTone,
} from "@/components/ui";
import { formatInvoiceDate } from "@/features/invoices/invoiceFormat";
import {
  extractValidationErrorMessage,
  validateRegistrationFields,
  type RegistrationFieldErrors,
} from "@/features/auth/userValidation";
import { authApi } from "@/services/authApi";
import type { ProvisionableRole } from "@/types/auth";

const PROVISIONABLE_ROLES: { role: ProvisionableRole; description: string }[] = [
  {
    role: "Uploader",
    description: "Upload supplier invoice PDFs and track own submissions.",
  },
  {
    role: "Receiver",
    description: "Verify physical deliveries and submit Goods Received Notes (GRNs).",
  },
  {
    role: "Reviewer",
    description:
      "Review three-way matches, correct extracted fields, override eligible price variances, and approve/reject.",
  },
];

const ROLE_TONES: Record<string, BadgeTone> = {
  Admin: "matched",
  Reviewer: "emerald",
  Receiver: "amber",
  Uploader: "slate",
};

type RoleFilter = "All" | "Uploader" | "Receiver" | "Reviewer" | "Admin";

interface ProvisionFormErrors extends RegistrationFieldErrors {
  roles?: string;
}

export function AdminUsersPage() {
  const queryClient = useQueryClient();

  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [selectedRoles, setSelectedRoles] = useState<ProvisionableRole[]>(["Uploader"]);
  const [roleFilter, setRoleFilter] = useState<RoleFilter>("All");
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<ProvisionFormErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const usersQuery = useQuery({
    queryKey: ["admin", "users"],
    queryFn: ({ signal }) => authApi.listAdminUsers(signal),
  });

  const createMutation = useMutation({
    mutationFn: authApi.createAdminUser,
    onSuccess: (created) => {
      setFullName("");
      setUsername("");
      setEmail("");
      setPassword("");
      setConfirmPassword("");
      setSelectedRoles(["Uploader"]);
      setFieldErrors({});
      setFormError(null);
      setSuccessMessage(
        `User "${created.username}" created with role(s): ${created.roles.join(", ")}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
    onError: (err) => {
      setSuccessMessage(null);
      setFormError(
        extractValidationErrorMessage(err, "Unable to provision user account."),
      );
    },
  });

  const statusMutation = useMutation({
    mutationFn: ({ userId, isActive }: { userId: number; isActive: boolean }) =>
      authApi.updateAdminUserStatus(userId, { is_active: isActive }),
    onSuccess: (updated) => {
      setFormError(null);
      setSuccessMessage(
        `Account "${updated.username}" is now ${updated.is_active ? "Active" : "Disabled"}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
    onError: (err) => {
      setSuccessMessage(null);
      setFormError(
        extractValidationErrorMessage(err, "Unable to update account status."),
      );
    },
  });

  const toggleRole = (role: ProvisionableRole) => {
    setSelectedRoles((prev) =>
      prev.includes(role) ? prev.filter((item) => item !== role) : [...prev, role],
    );
    if (fieldErrors.roles) {
      setFieldErrors((prev) => ({ ...prev, roles: undefined }));
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSuccessMessage(null);
    setFormError(null);

    const { errors, cleaned } = validateRegistrationFields({
      fullName,
      username,
      email,
      password,
      confirmPassword,
    });
    const nextErrors: ProvisionFormErrors = { ...errors };
    if (selectedRoles.length === 0) {
      nextErrors.roles = "Assign at least one role.";
    }

    setFieldErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }

    createMutation.mutate({
      ...cleaned,
      roles: selectedRoles,
    });
  };

  const allUsers = usersQuery.data?.items ?? [];
  const filteredUsers = useMemo(() => {
    if (roleFilter === "All") return allUsers;
    return allUsers.filter((u) => u.roles.includes(roleFilter));
  }, [allUsers, roleFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            User Management
          </h1>
          <p className="text-xs text-ink-muted">
            Provision and manage Uploader, Receiver, and Reviewer accounts. Only one
            designated Admin account is permitted.
          </p>
        </div>

        <Button
          variant="secondary"
          size="sm"
          onClick={() => {
            void usersQuery.refetch();
          }}
          disabled={usersQuery.isFetching}
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${usersQuery.isFetching ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          <span>Refresh</span>
        </Button>
      </div>

      <AlertBanner variant="info" title="Separation of duties">
        Keep <strong>Uploader</strong>, <strong>Receiver</strong>, and{" "}
        <strong>Reviewer</strong> roles assigned separately. Uploaders cannot approve
        their own invoices, and Receivers cannot approve invoices or override blockers.
      </AlertBanner>

      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-5">
          <CardHeader>
            <CardTitle>Provision New Employee</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {successMessage && (
              <AlertBanner variant="success" title="User management updated">
                {successMessage}
              </AlertBanner>
            )}
            {formError && (
              <AlertBanner variant="error" title="Operation failed">
                {formError}
              </AlertBanner>
            )}

            <form onSubmit={handleSubmit} noValidate className="space-y-4">
              <div>
                <Label htmlFor="admin-create-full-name" required>
                  Full Name
                </Label>
                <Input
                  id="admin-create-full-name"
                  name="full_name"
                  type="text"
                  placeholder="e.g. Kiran Rao"
                  value={fullName}
                  disabled={createMutation.isPending}
                  error={fieldErrors.fullName}
                  onChange={(e) => {
                    setFullName(e.target.value);
                    if (fieldErrors.fullName) {
                      setFieldErrors((prev) => ({ ...prev, fullName: undefined }));
                    }
                  }}
                />
              </div>

              <div>
                <Label htmlFor="admin-create-username" required>
                  Username
                </Label>
                <Input
                  id="admin-create-username"
                  name="username"
                  type="text"
                  placeholder="e.g. kiran.uploader"
                  value={username}
                  disabled={createMutation.isPending}
                  error={fieldErrors.username}
                  onChange={(e) => {
                    setUsername(e.target.value);
                    if (fieldErrors.username) {
                      setFieldErrors((prev) => ({ ...prev, username: undefined }));
                    }
                  }}
                />
              </div>

              <div>
                <Label htmlFor="admin-create-email" required>
                  Email
                </Label>
                <Input
                  id="admin-create-email"
                  name="email"
                  type="email"
                  placeholder="e.g. kiran@deccanretail.in"
                  value={email}
                  disabled={createMutation.isPending}
                  error={fieldErrors.email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (fieldErrors.email) {
                      setFieldErrors((prev) => ({ ...prev, email: undefined }));
                    }
                  }}
                />
              </div>

              <div>
                <Label htmlFor="admin-create-password" required>
                  Password
                </Label>
                <div className="relative">
                  <Input
                    id="admin-create-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    placeholder="Minimum 8 characters"
                    className="pr-10"
                    value={password}
                    disabled={createMutation.isPending}
                    error={fieldErrors.password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (fieldErrors.password) {
                        setFieldErrors((prev) => ({ ...prev, password: undefined }));
                      }
                    }}
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    disabled={createMutation.isPending}
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute top-0 right-0 flex h-9 w-9 items-center justify-center rounded-r-md text-ink-muted hover:text-ink"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>
              </div>

              <div>
                <Label htmlFor="admin-create-confirm-password" required>
                  Confirm Password
                </Label>
                <Input
                  id="admin-create-confirm-password"
                  name="confirm_password"
                  type={showPassword ? "text" : "password"}
                  placeholder="Re-enter password"
                  value={confirmPassword}
                  disabled={createMutation.isPending}
                  error={fieldErrors.confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (fieldErrors.confirmPassword) {
                      setFieldErrors((prev) => ({
                        ...prev,
                        confirmPassword: undefined,
                      }));
                    }
                  }}
                />
              </div>

              <fieldset className="space-y-2">
                <legend className="text-xs font-medium text-ink">
                  Assigned Roles <span className="text-crimson">*</span>
                </legend>
                <div className="space-y-2 rounded-md border border-border bg-surface-muted p-3">
                  {PROVISIONABLE_ROLES.map(({ role, description }) => {
                    const checked = selectedRoles.includes(role);
                    return (
                      <label
                        key={role}
                        className="flex items-start gap-2.5 cursor-pointer text-xs"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={createMutation.isPending}
                          onChange={() => toggleRole(role)}
                          className="mt-0.5 h-4 w-4 rounded border-border text-slate-900"
                        />
                        <span>
                          <span className="font-semibold text-ink">{role}</span>
                          <span className="block text-ink-muted">{description}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
                {fieldErrors.roles && (
                  <p role="alert" className="text-xs text-crimson">
                    {fieldErrors.roles}
                  </p>
                )}
              </fieldset>

              <Button
                type="submit"
                variant="primary"
                loading={createMutation.isPending}
                className="w-full"
              >
                <UserPlus className="h-4 w-4" aria-hidden="true" />
                <span>
                  {createMutation.isPending ? "Provisioning..." : "Create User Account"}
                </span>
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="lg:col-span-7">
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>
              Registered Accounts ({filteredUsers.length} / {usersQuery.data?.total ?? 0})
            </CardTitle>
            <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter accounts by role">
              {(["All", "Uploader", "Receiver", "Reviewer", "Admin"] as const).map(
                (filter) => (
                  <button
                    key={filter}
                    type="button"
                    role="tab"
                    aria-selected={roleFilter === filter}
                    onClick={() => setRoleFilter(filter)}
                    className={`h-7 rounded-md px-2 text-xs font-medium transition-colors ${
                      roleFilter === filter
                        ? "bg-slate-900 text-white"
                        : "border border-border bg-surface text-ink-muted hover:text-ink"
                    }`}
                  >
                    {filter}
                  </button>
                ),
              )}
            </div>
          </CardHeader>
          <CardContent>
            {usersQuery.isLoading ? (
              <LoadingIndicator label="Loading registered accounts..." />
            ) : usersQuery.isError ? (
              <AlertBanner variant="error" title="Failed to load users">
                {extractValidationErrorMessage(
                  usersQuery.error,
                  "Unable to fetch user accounts.",
                )}
              </AlertBanner>
            ) : filteredUsers.length === 0 ? (
              <EmptyState
                icon={<Users className="h-6 w-6" aria-hidden="true" />}
                title="No users match this filter"
                description="Provision employee accounts or choose a different role filter."
              />
            ) : (
              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>ID</TableHeaderCell>
                    <TableHeaderCell>User</TableHeaderCell>
                    <TableHeaderCell>Roles</TableHeaderCell>
                    <TableHeaderCell>Status</TableHeaderCell>
                    <TableHeaderCell>Created</TableHeaderCell>
                    <TableHeaderCell>Action</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {filteredUsers.map((item) => {
                    const isAdminAccount = item.roles.includes("Admin");
                    return (
                      <TableRow key={item.id}>
                        <TableCell className="font-mono text-xs">{item.id}</TableCell>
                        <TableCell>
                          <div className="space-y-0.5">
                            <p className="text-xs font-semibold text-ink">
                              {item.full_name || item.username}
                            </p>
                            <p className="font-mono text-xs text-ink-muted">
                              {item.username}
                            </p>
                            <p className="text-xs text-ink-muted">{item.email}</p>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1">
                            {item.roles.map((role) => (
                              <Badge key={role} tone={ROLE_TONES[role] ?? "slate"}>
                                {role}
                              </Badge>
                            ))}
                          </div>
                        </TableCell>
                        <TableCell>
                          <Badge tone={item.is_active ? "emerald" : "crimson"}>
                            {item.is_active ? "Active" : "Disabled"}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-xs text-ink-muted">
                          {formatInvoiceDate(item.created_at)}
                        </TableCell>
                        <TableCell>
                          {isAdminAccount ? (
                            <span className="text-[11px] text-ink-muted">Protected</span>
                          ) : (
                            <Button
                              variant="secondary"
                              size="sm"
                              disabled={statusMutation.isPending}
                              onClick={() =>
                                statusMutation.mutate({
                                  userId: item.id,
                                  isActive: !item.is_active,
                                })
                              }
                            >
                              {item.is_active ? "Deactivate" : "Activate"}
                            </Button>
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}

            <div className="mt-4 flex items-center gap-2 text-xs text-ink-muted">
              <ShieldCheck className="h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
              <span>
                Argon2id password hashes are never exposed via API responses or audit
                logs.
              </span>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
