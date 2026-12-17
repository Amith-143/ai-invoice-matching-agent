import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import {
  ArrowLeft,
  Building2,
  Eye,
  EyeOff,
  LockKeyhole,
  ShieldCheck,
  UserPlus,
} from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  LoadingIndicator,
} from "@/components/ui";
import { ApiError } from "@/services/apiClient";
import { authApi } from "@/services/authApi";
import type { PortalType, SetupStatusResponse } from "@/types/auth";
import { resolveDefaultDashboardPath, useAuth } from "./AuthContext";
import {
  extractValidationErrorMessage,
  validateRegistrationFields,
  type RegistrationFieldErrors,
} from "./userValidation";

interface PortalMetadata {
  title: string;
  subtitle: string;
  allowsSignUp: boolean;
  defaultDashboard: string;
  roleLabel: string;
  signUpHeading?: string;
  signUpButtonLabel?: string;
}

const PORTAL_CONFIG: Record<PortalType, PortalMetadata> = {
  uploader: {
    title: "Invoice Uploader Portal",
    subtitle: "Upload supplier invoice PDFs and track extraction & matching progress.",
    allowsSignUp: true,
    defaultDashboard: "/uploader/dashboard",
    roleLabel: "Uploader",
    signUpHeading: "Create Uploader Account",
    signUpButtonLabel: "Sign Up as Uploader",
  },
  receiver: {
    title: "Goods Receiver Portal",
    subtitle: "Verify incoming deliveries and submit Goods Received Notes (GRNs).",
    allowsSignUp: true,
    defaultDashboard: "/receiver/dashboard",
    roleLabel: "Receiver",
    signUpHeading: "Create Receiver Account",
    signUpButtonLabel: "Sign Up as Receiver",
  },
  reviewer: {
    title: "Financial Reviewer Portal",
    subtitle: "Inspect three-way matches, resolve exceptions, and approve or reject invoices.",
    allowsSignUp: false,
    defaultDashboard: "/reviewer/dashboard",
    roleLabel: "Reviewer",
  },
  admin: {
    title: "Administrator Portal",
    subtitle: "Restricted access for the designated Deccan Retail Administrator.",
    allowsSignUp: false,
    defaultDashboard: "/admin/dashboard",
    roleLabel: "Admin",
  },
};

function isNextPathAllowedForPortal(path: string, portal: PortalType): boolean {
  if (portal === "uploader") {
    return path.startsWith("/uploader/") || path === "/invoices" || path.startsWith("/invoices/");
  }
  if (portal === "receiver") {
    return path.startsWith("/receiver/");
  }
  if (portal === "reviewer") {
    return (
      path.startsWith("/reviewer/") ||
      path === "/invoices" ||
      /^\/invoices\/\d+(\/|$|\?)/.test(path)
    );
  }
  if (portal === "admin") {
    return (
      path.startsWith("/admin/") ||
      path === "/audit" ||
      path === "/invoices" ||
      /^\/invoices\/\d+(\/|$|\?)/.test(path)
    );
  }
  return false;
}

function resolveSafePortalRedirect(
  rawNext: string | null,
  fallback: string,
  portal: PortalType,
): string {
  const trimmed = rawNext?.trim() ?? "";
  if (
    trimmed.startsWith("/") &&
    !trimmed.startsWith("//") &&
    !/^\/(login|setup|uploader\/auth|receiver\/auth|reviewer\/login|admin\/login|admin\/setup)(\?|$)/.test(
      trimmed,
    ) &&
    isNextPathAllowedForPortal(trimmed, portal)
  ) {
    return trimmed;
  }
  return fallback;
}

function mapSignInError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 401 || err.errorCode === "INVALID_CREDENTIALS") {
      return "Invalid username or password.";
    }
    if (err.status === 403 && err.errorCode === "ACCOUNT_DISABLED") {
      return "Your account is disabled. Contact the Administrator.";
    }
    if (err.status === 403 && err.errorCode === "PORTAL_ROLE_MISMATCH") {
      return err.message;
    }
    if (err.isNetworkError) {
      return "Unable to reach the authentication server. Verify the backend is running.";
    }
    return err.message;
  }
  return "Sign-in failed. Please try again.";
}

export function PortalAuthPage({ portal }: { portal: PortalType }) {
  const meta = PORTAL_CONFIG[portal];
  const {
    status,
    isAuthenticated,
    user,
    login,
    logout,
    registerUploader,
    registerReceiver,
    revalidateSession,
  } = useAuth();
  const [searchParams] = useSearchParams();
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [isSwitchingAccount, setIsSwitchingAccount] = useState(false);
  const [isVerifyingPortalSession, setIsVerifyingPortalSession] = useState(false);
  const verifiedPortalRef = useRef<PortalType | null>(null);

  // Sign In form state
  const [loginUsername, setLoginUsername] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [showLoginPassword, setShowLoginPassword] = useState(false);
  const [loginErrors, setLoginErrors] = useState<{
    username?: string;
    password?: string;
  }>({});

  // Sign Up form state (Uploader / Receiver only)
  const [fullName, setFullName] = useState("");
  const [regUsername, setRegUsername] = useState("");
  const [regEmail, setRegEmail] = useState("");
  const [regPassword, setRegPassword] = useState("");
  const [regConfirmPassword, setRegConfirmPassword] = useState("");
  const [showRegPassword, setShowRegPassword] = useState(false);
  const [regErrors, setRegErrors] = useState<RegistrationFieldErrors>({});

  const [submitError, setSubmitError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [adminSetupStatus, setAdminSetupStatus] = useState<SetupStatusResponse | null>(
    null,
  );

  useEffect(() => {
    setMode("signin");
    setSubmitError(null);
    setLoginErrors({});
    setRegErrors({});
  }, [portal]);

  useEffect(() => {
    if (status === "initializing") {
      return;
    }
    if (verifiedPortalRef.current === portal) {
      setIsVerifyingPortalSession(false);
      return;
    }
    let active = true;
    setIsVerifyingPortalSession(true);
    void revalidateSession()
      .catch(() => {})
      .finally(() => {
        if (active) {
          verifiedPortalRef.current = portal;
          setIsVerifyingPortalSession(false);
        }
      });
    return () => {
      active = false;
    };
  }, [portal, revalidateSession, status]);

  useEffect(() => {
    if (portal !== "admin") {
      setAdminSetupStatus(null);
      return;
    }
    const controller = new AbortController();
    authApi
      .getSetupStatus(controller.signal)
      .then((res) => setAdminSetupStatus(res))
      .catch(() => {});
    return () => controller.abort();
  }, [portal]);

  if (status === "initializing" || isVerifyingPortalSession) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <LoadingIndicator label="Verifying active session..." />
      </div>
    );
  }

  if (isAuthenticated && user) {
    if (user.roles.includes(meta.roleLabel)) {
      const target = resolveSafePortalRedirect(
        searchParams.get("next"),
        meta.defaultDashboard,
        portal,
      );
      return <Navigate to={target} replace />;
    }

    const currentWorkspacePath = resolveDefaultDashboardPath(user.roles);
    const handleSwitchAccount = async () => {
      setSubmitError(null);
      setIsSwitchingAccount(true);
      try {
        await logout();
      } catch (err) {
        setSubmitError(
          extractValidationErrorMessage(
            err,
            "Unable to sign out the current session. Please retry.",
          ),
        );
      } finally {
        setIsSwitchingAccount(false);
      }
    };

    return (
      <div className="min-h-screen bg-bg text-ink flex flex-col justify-center px-4 py-10 sm:px-6">
        <div className="mx-auto w-full max-w-md space-y-5">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Workspaces</span>
          </Link>

          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border bg-slate-900 text-white">
              <Building2 className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-lg font-semibold tracking-tight text-ink">
                {meta.title}
              </h1>
              <p className="text-xs text-ink-muted">{meta.subtitle}</p>
            </div>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Active Session in Another Role</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {submitError && (
                <AlertBanner variant="error" title="Sign-out unsuccessful">
                  {submitError}
                </AlertBanner>
              )}

              <AlertBanner variant="warning" title="Portal role mismatch">
                You are currently signed in as{" "}
                <strong>{user.roles.join(", ")}</strong> ({user.username}). Sign out to
                switch to the <strong>{meta.roleLabel}</strong> portal.
              </AlertBanner>

              <div className="flex items-center justify-between rounded-md border border-border bg-surface-muted px-3 py-2 text-xs">
                <span className="text-ink-muted">Current signed-in role</span>
                <div className="flex flex-wrap gap-1">
                  {user.roles.map((r) => (
                    <Badge key={r} tone="slate">
                      {r}
                    </Badge>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <Button
                  type="button"
                  variant="primary"
                  loading={isSwitchingAccount}
                  className="w-full"
                  onClick={() => {
                    void handleSwitchAccount();
                  }}
                >
                  <LockKeyhole className="h-4 w-4" aria-hidden="true" />
                  <span>
                    {isSwitchingAccount
                      ? "Signing out..."
                      : "Sign Out & Continue"}
                  </span>
                </Button>

                {currentWorkspacePath !== "/" && (
                  <Link
                    to={currentWorkspacePath}
                    className="inline-flex h-9 w-full items-center justify-center rounded-md border border-border bg-surface px-3.5 text-xs font-medium text-ink hover:bg-surface-muted"
                  >
                    Return to {user.roles[0]} Dashboard
                  </Link>
                )}
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  const handleSignIn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = loginUsername.trim();
    const nextErrors: { username?: string; password?: string } = {};
    if (!trimmed) nextErrors.username = "Username is required.";
    if (!loginPassword) nextErrors.password = "Password is required.";
    setLoginErrors(nextErrors);
    setSubmitError(null);
    if (nextErrors.username || nextErrors.password) return;

    setIsSubmitting(true);
    try {
      await login({ username: trimmed, password: loginPassword, portal });
    } catch (err) {
      setSubmitError(mapSignInError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSignUp = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!meta.allowsSignUp) return;

    const { errors, cleaned } = validateRegistrationFields({
      fullName,
      username: regUsername,
      email: regEmail,
      password: regPassword,
      confirmPassword: regConfirmPassword,
    });
    setRegErrors(errors);
    setSubmitError(null);
    if (Object.keys(errors).length > 0) return;

    setIsSubmitting(true);
    try {
      if (portal === "uploader") {
        await registerUploader(cleaned);
      } else if (portal === "receiver") {
        await registerReceiver(cleaned);
      }
    } catch (err) {
      setSubmitError(
        extractValidationErrorMessage(
          err,
          "Unable to complete registration. Please check your details.",
        ),
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-bg text-ink flex flex-col justify-center px-4 py-10 sm:px-6">
      <div className="mx-auto w-full max-w-md space-y-5">
        <div className="flex items-center justify-between gap-2">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Workspaces</span>
          </Link>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border bg-slate-900 text-white">
            <Building2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-ink">
              {meta.title}
            </h1>
            <p className="text-xs text-ink-muted">{meta.subtitle}</p>
          </div>
        </div>

        {meta.allowsSignUp && (
          <div
            role="tablist"
            aria-label={`${meta.roleLabel} authentication mode`}
            className="grid grid-cols-2 rounded-lg border border-border bg-surface-muted p-1"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === "signin"}
              onClick={() => {
                setMode("signin");
                setSubmitError(null);
              }}
              className={`h-8 rounded-md text-xs font-semibold transition-colors ${
                mode === "signin"
                  ? "bg-surface text-ink shadow-xs"
                  : "text-ink-muted hover:text-ink"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "signup"}
              onClick={() => {
                setMode("signup");
                setSubmitError(null);
              }}
              className={`h-8 rounded-md text-xs font-semibold transition-colors ${
                mode === "signup"
                  ? "bg-surface text-ink shadow-xs"
                  : "text-ink-muted hover:text-ink"
              }`}
            >
              Sign Up
            </button>
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle>
              {mode === "signup" && meta.allowsSignUp
                ? meta.signUpHeading
                : portal === "admin"
                  ? "Administrator Sign In"
                  : "Sign in to continue"}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {status === "session_expired" && !submitError && (
              <AlertBanner variant="warning" title="Session expired">
                Your session expired or was signed out. Sign in to continue.
              </AlertBanner>
            )}

            {submitError && (
              <AlertBanner
                variant="error"
                title={
                  mode === "signup" ? "Registration unsuccessful" : "Sign-in unsuccessful"
                }
              >
                {submitError}
              </AlertBanner>
            )}

            {mode === "signin" || !meta.allowsSignUp ? (
              <form onSubmit={handleSignIn} noValidate className="space-y-4">
                <div>
                  <Label htmlFor="portal-login-username" required>
                    Username
                  </Label>
                  <Input
                    id="portal-login-username"
                    name="username"
                    type="text"
                    autoComplete="username"
                    placeholder="Enter your username"
                    value={loginUsername}
                    disabled={isSubmitting}
                    error={loginErrors.username}
                    onChange={(e) => {
                      setLoginUsername(e.target.value);
                      if (loginErrors.username) {
                        setLoginErrors((p) => ({ ...p, username: undefined }));
                      }
                    }}
                  />
                </div>

                <div>
                  <Label htmlFor="portal-login-password" required>
                    Password
                  </Label>
                  <div className="relative">
                    <Input
                      id="portal-login-password"
                      name="password"
                      type={showLoginPassword ? "text" : "password"}
                      autoComplete="current-password"
                      placeholder="Enter your password"
                      className="pr-10"
                      value={loginPassword}
                      disabled={isSubmitting}
                      error={loginErrors.password}
                      onChange={(e) => {
                        setLoginPassword(e.target.value);
                        if (loginErrors.password) {
                          setLoginErrors((p) => ({ ...p, password: undefined }));
                        }
                      }}
                    />
                    <button
                      type="button"
                      aria-label={showLoginPassword ? "Hide password" : "Show password"}
                      aria-pressed={showLoginPassword}
                      disabled={isSubmitting}
                      onClick={() => setShowLoginPassword((prev) => !prev)}
                      className="absolute top-0 right-0 flex h-9 w-9 items-center justify-center rounded-r-md text-ink-muted hover:text-ink"
                    >
                      {showLoginPassword ? (
                        <EyeOff className="h-4 w-4" aria-hidden="true" />
                      ) : (
                        <Eye className="h-4 w-4" aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>

                <Button
                  type="submit"
                  variant="primary"
                  loading={isSubmitting}
                  className="w-full"
                >
                  <LockKeyhole className="h-4 w-4" aria-hidden="true" />
                  <span>{isSubmitting ? "Signing in..." : "Sign In"}</span>
                </Button>
              </form>
            ) : (
              <form onSubmit={handleSignUp} noValidate className="space-y-4">
                <div>
                  <Label htmlFor="portal-reg-full-name" required>
                    Full Name
                  </Label>
                  <Input
                    id="portal-reg-full-name"
                    name="full_name"
                    type="text"
                    autoComplete="name"
                    placeholder="Enter your full name"
                    value={fullName}
                    disabled={isSubmitting}
                    error={regErrors.fullName}
                    onChange={(e) => {
                      setFullName(e.target.value);
                      if (regErrors.fullName) {
                        setRegErrors((p) => ({ ...p, fullName: undefined }));
                      }
                    }}
                  />
                </div>

                <div>
                  <Label htmlFor="portal-reg-username" required>
                    Username
                  </Label>
                  <Input
                    id="portal-reg-username"
                    name="username"
                    type="text"
                    autoComplete="username"
                    placeholder="e.g. employee.name"
                    helperText="3-80 characters using letters, numbers, dots, underscores, or hyphens."
                    value={regUsername}
                    disabled={isSubmitting}
                    error={regErrors.username}
                    onChange={(e) => {
                      setRegUsername(e.target.value);
                      if (regErrors.username) {
                        setRegErrors((p) => ({ ...p, username: undefined }));
                      }
                    }}
                  />
                </div>

                <div>
                  <Label htmlFor="portal-reg-email" required>
                    Email
                  </Label>
                  <Input
                    id="portal-reg-email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    placeholder="employee@deccanretail.in"
                    value={regEmail}
                    disabled={isSubmitting}
                    error={regErrors.email}
                    onChange={(e) => {
                      setRegEmail(e.target.value);
                      if (regErrors.email) {
                        setRegErrors((p) => ({ ...p, email: undefined }));
                      }
                    }}
                  />
                </div>

                <div>
                  <Label htmlFor="portal-reg-password" required>
                    Password
                  </Label>
                  <div className="relative">
                    <Input
                      id="portal-reg-password"
                      name="password"
                      type={showRegPassword ? "text" : "password"}
                      autoComplete="new-password"
                      placeholder="Minimum 8 characters"
                      className="pr-10"
                      value={regPassword}
                      disabled={isSubmitting}
                      error={regErrors.password}
                      onChange={(e) => {
                        setRegPassword(e.target.value);
                        if (regErrors.password) {
                          setRegErrors((p) => ({ ...p, password: undefined }));
                        }
                      }}
                    />
                    <button
                      type="button"
                      aria-label={showRegPassword ? "Hide password" : "Show password"}
                      aria-pressed={showRegPassword}
                      disabled={isSubmitting}
                      onClick={() => setShowRegPassword((prev) => !prev)}
                      className="absolute top-0 right-0 flex h-9 w-9 items-center justify-center rounded-r-md text-ink-muted hover:text-ink"
                    >
                      {showRegPassword ? (
                        <EyeOff className="h-4 w-4" aria-hidden="true" />
                      ) : (
                        <Eye className="h-4 w-4" aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>

                <div>
                  <Label htmlFor="portal-reg-confirm-password" required>
                    Confirm Password
                  </Label>
                  <Input
                    id="portal-reg-confirm-password"
                    name="confirm_password"
                    type={showRegPassword ? "text" : "password"}
                    autoComplete="new-password"
                    placeholder="Re-enter your password"
                    value={regConfirmPassword}
                    disabled={isSubmitting}
                    error={regErrors.confirmPassword}
                    onChange={(e) => {
                      setRegConfirmPassword(e.target.value);
                      if (regErrors.confirmPassword) {
                        setRegErrors((p) => ({
                          ...p,
                          confirmPassword: undefined,
                        }));
                      }
                    }}
                  />
                </div>

                <div className="flex items-center gap-2 rounded-md border border-border bg-surface-muted px-3 py-2 text-xs text-ink-muted">
                  <ShieldCheck className="h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
                  <span>
                    Assigned role: <strong className="text-ink">{meta.roleLabel}</strong>{" "}
                    (enforced server-side)
                  </span>
                </div>

                <Button
                  type="submit"
                  variant="primary"
                  loading={isSubmitting}
                  className="w-full"
                >
                  <UserPlus className="h-4 w-4" aria-hidden="true" />
                  <span>
                    {isSubmitting ? "Creating account..." : meta.signUpButtonLabel}
                  </span>
                </Button>
              </form>
            )}
          </CardContent>
        </Card>

        {portal === "admin" && adminSetupStatus?.setup_required && (
          <div className="rounded-md border border-border bg-surface px-3.5 py-2.5 text-center text-xs text-ink-muted">
            Designated owner not yet initialized?{" "}
            <Link
              to="/admin/setup"
              className="font-semibold text-ink hover:underline"
            >
              Open Protected Admin Setup
            </Link>
          </div>
        )}

        <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs text-ink-muted">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
          <p className="leading-5">
            {portal === "admin"
              ? "Administrator access is restricted to the single designated owner account. Public Admin registration is permanently disabled."
              : "Passwords are hashed with Argon2id and sessions are managed strictly via HTTP-only cookies."}
          </p>
        </div>
      </div>
    </div>
  );
}
