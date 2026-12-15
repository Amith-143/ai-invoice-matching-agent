import { ApiError } from "@/services/apiClient";

export interface RegistrationFieldValues {
  fullName: string;
  username: string;
  email: string;
  password: string;
  confirmPassword: string;
}

export interface RegistrationFieldErrors {
  fullName?: string;
  username?: string;
  email?: string;
  password?: string;
  confirmPassword?: string;
}

const USERNAME_RE = /^[A-Za-z0-9._-]+$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function validateRegistrationFields(values: RegistrationFieldValues): {
  errors: RegistrationFieldErrors;
  cleaned: {
    full_name: string;
    username: string;
    email: string;
    password: string;
    confirm_password: string;
  };
} {
  const fullName = values.fullName.trim().replace(/\s+/g, " ");
  const username = values.username.trim();
  const email = values.email.trim().toLowerCase();
  const password = values.password;
  const confirmPassword = values.confirmPassword;

  const errors: RegistrationFieldErrors = {};

  if (!fullName) {
    errors.fullName = "Full name is required.";
  } else if (fullName.length < 2 || fullName.length > 120) {
    errors.fullName = "Full name must be between 2 and 120 characters.";
  }

  if (!username) {
    errors.username = "Username is required.";
  } else if (username.length < 3 || username.length > 80) {
    errors.username = "Username must be between 3 and 80 characters.";
  } else if (!USERNAME_RE.test(username)) {
    errors.username =
      "Username may contain only letters, numbers, dots, underscores, and hyphens.";
  }

  if (!email) {
    errors.email = "Email address is required.";
  } else if (email.length > 160 || !EMAIL_RE.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  if (!password) {
    errors.password = "Password is required.";
  } else if (password.length < 8 || password.length > 255) {
    errors.password = "Password must be at least 8 characters long.";
  } else if (!password.trim()) {
    errors.password = "Password cannot be blank.";
  }

  if (!confirmPassword) {
    errors.confirmPassword = "Please confirm your password.";
  } else if (password !== confirmPassword) {
    errors.confirmPassword = "Passwords do not match.";
  }

  return {
    errors,
    cleaned: {
      full_name: fullName,
      username,
      email,
      password,
      confirm_password: confirmPassword,
    },
  };
}

export function extractValidationErrorMessage(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) {
    return fallback;
  }
  if (err.isNetworkError) {
    return "Unable to reach the authentication server. Verify the backend is running.";
  }
  if (
    err.errorCode === "VALIDATION_ERROR" &&
    err.details &&
    !Array.isArray(err.details) &&
    Array.isArray(err.details.errors) &&
    err.details.errors.length > 0
  ) {
    const first = err.details.errors[0] as { msg?: unknown } | undefined;
    if (first && typeof first.msg === "string" && first.msg.trim()) {
      return first.msg.replace(/^Value error,\s*/i, "");
    }
  }
  return err.message || fallback;
}
