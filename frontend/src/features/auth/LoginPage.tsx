import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { Building2, Eye, EyeOff, LockKeyhole, ShieldCheck } from "lucide-react";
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
import { useAuth } from "./AuthContext";
import { InitialSetupForm } from "./InitialSetupForm";

function resolveSafeRedirect(rawNext: string | null): string {
  const trimmed = rawNext?.trim() ?? "";
  return trimmed.startsWith("/") &&
    !trimmed.startsWith("//") &&
    !/^\/(login|setup)(\?|$)/.test(trimmed)
    ? trimmed
    : "/";
}

function mapLoginError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 401 || err.errorCode === "INVALID_CREDENTIALS") {
      return "Invalid username or password.";
    }
    if (err.status === 403 && err.errorCode === "ACCOUNT_DISABLED") {
      return "Your account is disabled. Contact your system administrator.";
    }
    if (err.isNetworkError) {
      return "Unable to reach the authentication server. Verify the backend is running.";
    }
    return err.message;
  }
  return "Sign-in failed. Please try again.";
}

export function LoginPage() {
  const { status, isAuthenticated, setupRequired, login } = useAuth();
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const redirectTarget = resolveSafeRedirect(searchParams.get("next"));

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<{
    username?: string;
    password?: string;
  }>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (status === "initializing") {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <LoadingIndicator label="Verifying active session..." />
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate to={redirectTarget} replace />;
  }

  if (!setupRequired && location.pathname === "/setup") {
    return <Navigate to="/login" replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedUsername = username.trim();
    const nextErrors: { username?: string; password?: string } = {};

    if (!trimmedUsername) {
      nextErrors.username = "Username is required.";
    }
    if (!password) {
      nextErrors.password = "Password is required.";
    }

    setFieldErrors(nextErrors);
    setSubmitError(null);

    if (nextErrors.username || nextErrors.password) {
      return;
    }

    setIsSubmitting(true);
    try {
      await login({ username: trimmedUsername, password });
    } catch (err) {
      setSubmitError(mapLoginError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-bg text-ink flex flex-col justify-center px-4 py-10 sm:px-6">
      <div className="mx-auto w-full max-w-md space-y-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border bg-surface text-slate-900">
            <Building2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-ink">
              Deccan Retail Pvt Ltd
            </h1>
            <p className="text-xs text-ink-muted">
              AI Invoice Matching Workbench — Local Finance Verification
            </p>
          </div>
        </div>

        {setupRequired ? (
          <InitialSetupForm />
        ) : (
          <Card>
            <CardHeader>
              <CardTitle>Sign in to continue</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {status === "session_expired" && !submitError && (
                <AlertBanner variant="warning" title="Session expired">
                  Your session expired or was signed out. Enter your credentials to continue.
                </AlertBanner>
              )}

              {submitError && (
                <AlertBanner variant="error" title="Sign-in unsuccessful">
                  {submitError}
                </AlertBanner>
              )}

              <form onSubmit={handleSubmit} noValidate className="space-y-4">
                <div>
                  <Label htmlFor="login-username" required>
                    Username
                  </Label>
                  <Input
                    id="login-username"
                    name="username"
                    type="text"
                    autoComplete="username"
                    placeholder="Enter your username"
                    value={username}
                    disabled={isSubmitting}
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
                  <Label htmlFor="login-password" required>
                    Password
                  </Label>
                  <div className="relative">
                    <Input
                      id="login-password"
                      name="password"
                      type={showPassword ? "text" : "password"}
                      autoComplete="current-password"
                      placeholder="Enter your password"
                      className="pr-10"
                      value={password}
                      disabled={isSubmitting}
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
                      disabled={isSubmitting}
                      onClick={() => setShowPassword((prev) => !prev)}
                      className="absolute top-0 right-0 flex h-9 w-9 items-center justify-center rounded-r-md text-ink-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {showPassword ? (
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
            </CardContent>
          </Card>
        )}

        <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs text-ink-muted">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
          <p className="leading-5">
            {setupRequired
              ? "Passwords are stored using Argon2id hashing and sessions are managed locally via HTTP-only cookies."
              : "Sessions are managed locally via HTTP-only cookies. Access and actions are governed by your assigned Uploader, Reviewer, or Admin role."}
          </p>
        </div>
      </div>
    </div>
  );
}
