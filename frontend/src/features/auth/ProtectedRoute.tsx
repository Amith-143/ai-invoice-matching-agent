import { type ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { RefreshCw, ShieldAlert } from "lucide-react";
import {
  AlertBanner,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  LoadingIndicator,
} from "@/components/ui";
import type { UserRole } from "@/types/domain";
import { resolveDefaultDashboardPath, useAuth } from "./AuthContext";

function resolvePortalLoginPath(pathname: string): string {
  if (pathname === "/invoices/upload" || pathname.startsWith("/uploader")) {
    return "/uploader/auth";
  }
  if (pathname.startsWith("/receiver")) return "/receiver/auth";
  if (pathname.startsWith("/reviewer")) return "/reviewer/login";
  if (pathname === "/audit" || pathname.startsWith("/admin")) return "/admin/login";
  return "/login";
}

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { status, error, retryBootstrap } = useAuth();
  const location = useLocation();
  const baseLoginPath = resolvePortalLoginPath(location.pathname);

  if (status === "initializing") {
    return (
      <div className="min-h-screen bg-bg flex flex-col items-center justify-center gap-3 p-6">
        <LoadingIndicator label="Loading authenticated session..." />
      </div>
    );
  }

  if (status === "error") {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <div className="w-full max-w-md">
          <Card>
            <CardHeader>
              <CardTitle>Unable to verify session</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <AlertBanner variant="error" title="Backend connection error">
                {error?.message ??
                  "The backend service did not respond while checking your session."}
              </AlertBanner>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="primary"
                  onClick={() => {
                    void retryBootstrap();
                  }}
                >
                  <RefreshCw className="h-4 w-4" aria-hidden="true" />
                  <span>Retry</span>
                </Button>
                <Link
                  to={baseLoginPath}
                  className="inline-flex h-9 items-center rounded-md border border-border bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-muted"
                >
                  Go to Sign In
                </Link>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  if (status === "unauthenticated" || status === "session_expired") {
    const requestedPath = `${location.pathname}${location.search}`;
    const loginUrl =
      requestedPath && requestedPath !== "/"
        ? `${baseLoginPath}?next=${encodeURIComponent(requestedPath)}`
        : baseLoginPath;
    return <Navigate to={loginUrl} replace />;
  }

  return <>{children}</>;
}

export function RoleRoute({
  requiredRole,
  allowedRoles,
  children,
}: {
  requiredRole?: UserRole;
  allowedRoles?: UserRole[];
  children: ReactNode;
}) {
  const { user, hasRole } = useAuth();
  const allowedList = allowedRoles ?? (requiredRole ? [requiredRole] : []);
  const authorized =
    allowedList.length === 0 || allowedList.some((role) => hasRole(role));

  if (!authorized) {
    const fallbackDashboard = user ? resolveDefaultDashboardPath(user.roles) : "/";
    return (
      <Card>
        <CardHeader>
          <CardTitle>Access restricted</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <AlertBanner variant="warning" title="Insufficient role for this view">
            This module requires the{" "}
            <strong>{allowedList.join(" or ")}</strong> role. Display rules reflect
            your signed-in profile; backend APIs enforce role permissions authoritatively.
          </AlertBanner>
          <div className="flex items-center gap-2 text-xs text-ink-muted">
            <ShieldAlert className="h-4 w-4 shrink-0 text-amber" aria-hidden="true" />
            <Link
              to={fallbackDashboard}
              className="font-medium text-matched hover:underline"
            >
              Return to Dashboard
            </Link>
          </div>
        </CardContent>
      </Card>
    );
  }

  return <>{children}</>;
}
