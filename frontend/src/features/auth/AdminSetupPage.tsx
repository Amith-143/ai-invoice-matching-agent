import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import {
  ArrowLeft,
  Building2,
  Eye,
  EyeOff,
  KeyRound,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  AlertBanner,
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
import type { SetupStatusResponse } from "@/types/auth";
import { useAuth } from "./AuthContext";
import {
  extractValidationErrorMessage,
  validateRegistrationFields,
  type RegistrationFieldErrors,
} from "./userValidation";

interface AdminSetupFieldErrors extends RegistrationFieldErrors {
  bootstrapSecret?: string;
}

export function AdminSetupPage() {
  const { status, isAuthenticated, user, setupInitialAdmin } = useAuth();

  const [setupStatus, setSetupStatus] = useState<SetupStatusResponse | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState<string | null>(null);

  const [fullName, setFullName] = useState("Amith Ratna");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [bootstrapSecret, setBootstrapSecret] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<AdminSetupFieldErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setStatusLoading(true);
    authApi
      .getSetupStatus(controller.signal)
      .then((res) => {
        setSetupStatus(res);
        setFullName(res.designated_admin_name || "Amith Ratna");
        setStatusError(null);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setStatusError(
          extractValidationErrorMessage(err, "Unable to check Admin setup status."),
        );
      })
      .finally(() => setStatusLoading(false));
    return () => controller.abort();
  }, []);

  if (status === "initializing" || statusLoading) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <LoadingIndicator label="Checking protected Administrator initialization status..." />
      </div>
    );
  }

  if (setupStatus?.admin_initialized) {
    return <Navigate to="/admin/login" replace />;
  }

  if (isAuthenticated && user && user.roles.includes("Admin")) {
    return <Navigate to="/admin/dashboard" replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitError(null);

    const { errors, cleaned } = validateRegistrationFields({
      fullName,
      username,
      email,
      password,
      confirmPassword,
    });
    const nextErrors: AdminSetupFieldErrors = { ...errors };
    if (!bootstrapSecret.trim() || bootstrapSecret.trim().length < 12) {
      nextErrors.bootstrapSecret =
        "Valid local bootstrap secret (12+ characters) is required.";
    }

    setFieldErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setIsSubmitting(true);
    try {
      await setupInitialAdmin({
        ...cleaned,
        bootstrap_secret: bootstrapSecret.trim(),
      });
    } catch (err) {
      if (err instanceof ApiError && err.errorCode === "SETUP_ALREADY_COMPLETED") {
        setSetupStatus((prev) =>
          prev ? { ...prev, setup_required: false, admin_initialized: true } : prev,
        );
      }
      setSubmitError(
        extractValidationErrorMessage(
          err,
          "Protected Administrator initialization failed.",
        ),
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-bg text-ink flex flex-col justify-center px-4 py-10 sm:px-6">
      <div className="mx-auto w-full max-w-md space-y-5">
        <Link
          to="/admin/login"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Back to Administrator Sign In</span>
        </Link>

        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border bg-slate-900 text-white">
            <Building2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-ink">
              Protected Administrator Initialization
            </h1>
            <p className="text-xs text-ink-muted">
              One-time setup restricted strictly to the designated owner (
              {setupStatus?.designated_admin_name ?? "Amith Ratna"}).
            </p>
          </div>
        </div>

        <Card>
          <CardHeader>
            <CardTitle>Initialize Designated Admin</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {statusError && (
              <AlertBanner variant="error" title="Status check failed">
                {statusError}
              </AlertBanner>
            )}

            {setupStatus && !setupStatus.bootstrap_configured && (
              <AlertBanner
                variant="warning"
                title="Local bootstrap configuration required"
              >
                Protected setup is currently disabled. Configure{" "}
                <code>ADMIN_BOOTSTRAP_SECRET</code>,{" "}
                <code>DESIGNATED_ADMIN_USERNAME</code>, and{" "}
                <code>DESIGNATED_ADMIN_EMAIL</code> in your local server{" "}
                <code>.env</code> file before submitting.
              </AlertBanner>
            )}

            {submitError && (
              <AlertBanner variant="error" title="Initialization rejected">
                {submitError}
              </AlertBanner>
            )}

            <form onSubmit={handleSubmit} noValidate className="space-y-4">
              <div>
                <Label htmlFor="admin-setup-full-name" required>
                  Designated Full Name
                </Label>
                <Input
                  id="admin-setup-full-name"
                  name="full_name"
                  type="text"
                  value={fullName}
                  disabled={isSubmitting}
                  error={fieldErrors.fullName}
                  onChange={(e) => {
                    setFullName(e.target.value);
                    if (fieldErrors.fullName) {
                      setFieldErrors((p) => ({ ...p, fullName: undefined }));
                    }
                  }}
                />
              </div>

              <div>
                <Label htmlFor="admin-setup-username" required>
                  Designated Admin Username
                </Label>
                <Input
                  id="admin-setup-username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  placeholder="Must match DESIGNATED_ADMIN_USERNAME"
                  value={username}
                  disabled={isSubmitting}
                  error={fieldErrors.username}
                  onChange={(e) => {
                    setUsername(e.target.value);
                    if (fieldErrors.username) {
                      setFieldErrors((p) => ({ ...p, username: undefined }));
                    }
                  }}
                />
              </div>

              <div>
                <Label htmlFor="admin-setup-email" required>
                  Designated Admin Email
                </Label>
                <Input
                  id="admin-setup-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  placeholder="Must match DESIGNATED_ADMIN_EMAIL"
                  value={email}
                  disabled={isSubmitting}
                  error={fieldErrors.email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (fieldErrors.email) {
                      setFieldErrors((p) => ({ ...p, email: undefined }));
                    }
                  }}
                />
              </div>

              <div>
                <Label htmlFor="admin-setup-secret" required>
                  Local Bootstrap Secret
                </Label>
                <div className="relative">
                  <Input
                    id="admin-setup-secret"
                    name="bootstrap_secret"
                    type={showSecret ? "text" : "password"}
                    autoComplete="off"
                    placeholder="Enter ADMIN_BOOTSTRAP_SECRET from local .env"
                    className="pr-10"
                    value={bootstrapSecret}
                    disabled={isSubmitting}
                    error={fieldErrors.bootstrapSecret}
                    onChange={(e) => {
                      setBootstrapSecret(e.target.value);
                      if (fieldErrors.bootstrapSecret) {
                        setFieldErrors((p) => ({ ...p, bootstrapSecret: undefined }));
                      }
                    }}
                  />
                  <button
                    type="button"
                    aria-label={showSecret ? "Hide bootstrap secret" : "Show bootstrap secret"}
                    aria-pressed={showSecret}
                    disabled={isSubmitting}
                    onClick={() => setShowSecret((prev) => !prev)}
                    className="absolute top-0 right-0 flex h-9 w-9 items-center justify-center rounded-r-md text-ink-muted hover:text-ink"
                  >
                    {showSecret ? (
                      <EyeOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>
              </div>

              <div>
                <Label htmlFor="admin-setup-password" required>
                  Password
                </Label>
                <div className="relative">
                  <Input
                    id="admin-setup-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    placeholder="Minimum 8 characters"
                    className="pr-10"
                    value={password}
                    disabled={isSubmitting}
                    error={fieldErrors.password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (fieldErrors.password) {
                        setFieldErrors((p) => ({ ...p, password: undefined }));
                      }
                    }}
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    disabled={isSubmitting}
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
                <Label htmlFor="admin-setup-confirm-password" required>
                  Confirm Password
                </Label>
                <Input
                  id="admin-setup-confirm-password"
                  name="confirm_password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  placeholder="Re-enter password"
                  value={confirmPassword}
                  disabled={isSubmitting}
                  error={fieldErrors.confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (fieldErrors.confirmPassword) {
                      setFieldErrors((p) => ({ ...p, confirmPassword: undefined }));
                    }
                  }}
                />
              </div>

              <Button
                type="submit"
                variant="primary"
                loading={isSubmitting}
                disabled={setupStatus ? !setupStatus.bootstrap_configured : false}
                className="w-full"
              >
                <KeyRound className="h-4 w-4" aria-hidden="true" />
                <span>
                  {isSubmitting
                    ? "Initializing Admin..."
                    : "Initialize Admin Account"}
                </span>
              </Button>
            </form>
          </CardContent>
        </Card>

        <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs text-ink-muted">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber" aria-hidden="true" />
          <p className="leading-5">
            Once the single designated Administrator is initialized, this route disables
            permanently and cannot create another Admin account.
          </p>
        </div>

        <div className="flex items-center justify-center gap-2 text-xs text-ink-muted">
          <ShieldCheck className="h-3.5 w-3.5 text-emerald" aria-hidden="true" />
          <span>Argon2id hashed • Audit-chained • Local secret verified</span>
        </div>
      </div>
    </div>
  );
}
