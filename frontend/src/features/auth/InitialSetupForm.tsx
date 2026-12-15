import { useState, type FormEvent } from "react";
import { Eye, EyeOff, ShieldCheck, UserPlus } from "lucide-react";
import {
  AlertBanner,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
} from "@/components/ui";
import { ApiError } from "@/services/apiClient";
import { useAuth } from "./AuthContext";
import {
  extractValidationErrorMessage,
  validateRegistrationFields,
  type RegistrationFieldErrors,
} from "./userValidation";

export function InitialSetupForm() {
  const { setupInitialAdmin, refreshSetupStatus } = useAuth();

  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<RegistrationFieldErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isCheckingStatus, setIsCheckingStatus] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setStatusNotice(null);
    const { errors, cleaned } = validateRegistrationFields({
      fullName,
      username,
      email,
      password,
      confirmPassword,
    });

    setFieldErrors(errors);
    setSubmitError(null);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setIsSubmitting(true);
    try {
      await setupInitialAdmin(cleaned);
    } catch (err) {
      if (err instanceof ApiError && err.errorCode === "SETUP_ALREADY_COMPLETED") {
        setSubmitError(
          "An administrator account already exists. Please sign in with your credentials.",
        );
      } else {
        setSubmitError(
          extractValidationErrorMessage(
            err,
            "Unable to create the administrator account. Please review your details.",
          ),
        );
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRecheckStatus = async () => {
    setStatusNotice(null);
    setSubmitError(null);
    setIsCheckingStatus(true);
    try {
      const required = await refreshSetupStatus();
      if (required) {
        setStatusNotice(
          "No registered users exist in the database yet. Complete this form to create the initial Admin account.",
        );
      }
    } catch (err) {
      setSubmitError(
        extractValidationErrorMessage(
          err,
          "Unable to verify setup status with the backend.",
        ),
      );
    } finally {
      setIsCheckingStatus(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Create Your Admin Account</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <AlertBanner variant="info" title="First-time system setup">
          No user accounts exist yet. This initial account will be created with the{" "}
          <strong>Admin</strong> role automatically. Uploader and Reviewer accounts can be
          created after sign-in from User Management.
        </AlertBanner>

        {statusNotice && (
          <AlertBanner variant="warning" title="Setup still required">
            {statusNotice}
          </AlertBanner>
        )}

        {submitError && (
          <AlertBanner variant="error" title="Account creation unsuccessful">
            {submitError}
          </AlertBanner>
        )}

        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          <div>
            <Label htmlFor="setup-full-name" required>
              Full Name
            </Label>
            <Input
              id="setup-full-name"
              name="full_name"
              type="text"
              autoComplete="name"
              placeholder="e.g. Amith Kumar"
              value={fullName}
              disabled={isSubmitting}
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
            <Label htmlFor="setup-username" required>
              Username
            </Label>
            <Input
              id="setup-username"
              name="username"
              type="text"
              autoComplete="username"
              placeholder="e.g. amith.admin"
              helperText="3-80 characters using letters, numbers, dots, underscores, or hyphens."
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
            <Label htmlFor="setup-email" required>
              Email
            </Label>
            <Input
              id="setup-email"
              name="email"
              type="email"
              autoComplete="email"
              placeholder="e.g. admin@deccanretail.in"
              value={email}
              disabled={isSubmitting}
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
            <Label htmlFor="setup-password" required>
              Password
            </Label>
            <div className="relative">
              <Input
                id="setup-password"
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

          <div>
            <Label htmlFor="setup-confirm-password" required>
              Confirm Password
            </Label>
            <div className="relative">
              <Input
                id="setup-confirm-password"
                name="confirm_password"
                type={showConfirmPassword ? "text" : "password"}
                autoComplete="new-password"
                placeholder="Re-enter your password"
                className="pr-10"
                value={confirmPassword}
                disabled={isSubmitting}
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
              <button
                type="button"
                aria-label={
                  showConfirmPassword
                    ? "Hide confirm password"
                    : "Show confirm password"
                }
                aria-pressed={showConfirmPassword}
                disabled={isSubmitting}
                onClick={() => setShowConfirmPassword((prev) => !prev)}
                className="absolute top-0 right-0 flex h-9 w-9 items-center justify-center rounded-r-md text-ink-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
              >
                {showConfirmPassword ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2 rounded-md border border-border bg-surface-muted px-3 py-2 text-xs text-ink-muted">
            <ShieldCheck className="h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
            <span>
              Assigned role: <strong className="text-ink">Admin</strong> (fixed for initial
              system bootstrap)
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
              {isSubmitting ? "Creating Admin Account..." : "Create Admin Account"}
            </span>
          </Button>
        </form>

        <div className="border-t border-border pt-3 text-center">
          <button
            type="button"
            disabled={isSubmitting || isCheckingStatus}
            onClick={() => {
              void handleRecheckStatus();
            }}
            className="text-xs font-medium text-ink-muted hover:text-ink hover:underline disabled:opacity-50"
          >
            {isCheckingStatus
              ? "Checking database status..."
              : "Already created an Admin account? Check Sign In"}
          </button>
        </div>
      </CardContent>
    </Card>
  );
}
