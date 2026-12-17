import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Building2,
  ClipboardCheck,
  FileUp,
  LogOut,
  PackageCheck,
  ShieldCheck,
  UserCog,
} from "lucide-react";
import { AlertBanner, Badge, Button, Card, CardContent } from "@/components/ui";
import { resolveDefaultDashboardPath, useAuth } from "@/features/auth/AuthContext";

export function LandingPage() {
  const { status, isAuthenticated, user, logout, revalidateSession } = useAuth();
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const verifiedLandingRef = useRef(false);
  const dashboardPath = user ? resolveDefaultDashboardPath(user.roles) : "/";

  useEffect(() => {
    if (status === "initializing" || verifiedLandingRef.current) {
      return;
    }
    verifiedLandingRef.current = true;
    void revalidateSession().catch(() => {});
  }, [revalidateSession, status]);

  const handleLogout = async () => {
    setLogoutError(null);
    setIsLoggingOut(true);
    try {
      await logout();
    } catch {
      setLogoutError("Unable to complete sign-out on the server. Please retry.");
    } finally {
      setIsLoggingOut(false);
    }
  };

  return (
    <div className="min-h-screen bg-bg text-ink flex flex-col justify-between px-4 py-8 sm:px-6 lg:px-8">
      <header className="mx-auto w-full max-w-6xl flex flex-wrap items-center justify-between gap-4 border-b border-border pb-5">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border bg-slate-900 text-white">
            <Building2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <p className="text-base font-semibold tracking-tight text-ink">
              Deccan Retail Pvt Ltd
            </p>
            <p className="text-xs text-ink-muted">AI Invoice Matching System</p>
          </div>
        </div>

        {isAuthenticated && user ? (
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-xs text-ink-muted">
              Signed in as <strong className="text-ink">{user.username}</strong>
            </span>
            {user.roles.map((role) => (
              <Badge key={role} tone="slate">
                {role}
              </Badge>
            ))}
            <Link
              to={dashboardPath}
              className="inline-flex h-8 items-center gap-1.5 rounded-md bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800"
            >
              <span>Open Workspace</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
            <Button
              variant="secondary"
              size="sm"
              loading={isLoggingOut}
              onClick={() => {
                void handleLogout();
              }}
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isLoggingOut ? "Signing out..." : "Log Out"}</span>
            </Button>
          </div>
        ) : (
          <div className="flex items-center gap-2 text-xs text-ink-muted">
            <ShieldCheck className="h-4 w-4 text-emerald" aria-hidden="true" />
            <span>Local Financial Control Portal</span>
          </div>
        )}
      </header>

      <main className="mx-auto w-full max-w-6xl py-10 space-y-8">
        {logoutError && (
          <AlertBanner variant="error" title="Sign-out unsuccessful">
            {logoutError}
          </AlertBanner>
        )}
        <div className="max-w-2xl space-y-2">
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-ink">
            Welcome to Deccan Retail
          </h1>
          <p className="text-sm sm:text-base text-ink-muted">
            Select your workspace to continue.
          </p>
        </div>

        <div className="grid gap-6 md:grid-cols-3">
          <Card className="flex flex-col justify-between transition-shadow hover:shadow-md">
            <CardContent className="pt-5 flex flex-col justify-between h-full space-y-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-matched-border bg-matched-bg text-matched">
                    <FileUp className="h-5 w-5" aria-hidden="true" />
                  </div>
                  {isAuthenticated && user && (
                    <Badge tone={user.roles.includes("Uploader") ? "emerald" : "amber"}>
                      {user.roles.includes("Uploader") ? "Active Session" : "Requires Sign Out"}
                    </Badge>
                  )}
                </div>
                <div className="space-y-1.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Employee Portal
                  </p>
                  <h2 className="text-lg font-semibold text-ink">Invoice Uploader</h2>
                  <p className="text-sm leading-6 text-ink-muted">
                    Upload supplier invoices, track extraction results, and monitor invoice
                    matching progress.
                  </p>
                </div>
              </div>

              <Link
                to="/uploader/auth"
                className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-slate-900 px-4 text-sm font-medium text-white hover:bg-slate-800 transition-colors"
              >
                <span>Enter Uploader Portal</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </CardContent>
          </Card>

          <Card className="flex flex-col justify-between transition-shadow hover:shadow-md">
            <CardContent className="pt-5 flex flex-col justify-between h-full space-y-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-emerald-border bg-emerald-bg text-emerald">
                    <PackageCheck className="h-5 w-5" aria-hidden="true" />
                  </div>
                  {isAuthenticated && user && (
                    <Badge tone={user.roles.includes("Receiver") ? "emerald" : "amber"}>
                      {user.roles.includes("Receiver") ? "Active Session" : "Requires Sign Out"}
                    </Badge>
                  )}
                </div>
                <div className="space-y-1.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Warehouse & Receiving
                  </p>
                  <h2 className="text-lg font-semibold text-ink">Goods Receiver</h2>
                  <p className="text-sm leading-6 text-ink-muted">
                    Manage incoming deliveries, verify received quantities, and create Goods
                    Received Notes.
                  </p>
                </div>
              </div>

              <Link
                to="/receiver/auth"
                className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-slate-900 px-4 text-sm font-medium text-white hover:bg-slate-800 transition-colors"
              >
                <span>Enter Receiver Portal</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </CardContent>
          </Card>

          <Card className="flex flex-col justify-between border-slate-300 transition-shadow hover:shadow-md">
            <CardContent className="pt-5 flex flex-col justify-between h-full space-y-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-border bg-surface-muted text-slate-900">
                    <UserCog className="h-5 w-5" aria-hidden="true" />
                  </div>
                  {isAuthenticated && user && (
                    <Badge tone={user.roles.includes("Admin") ? "emerald" : "amber"}>
                      {user.roles.includes("Admin") ? "Active Session" : "Requires Sign Out"}
                    </Badge>
                  )}
                </div>
                <div className="space-y-1.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Restricted Governance
                  </p>
                  <h2 className="text-lg font-semibold text-ink">Administrator</h2>
                  <p className="text-sm leading-6 text-ink-muted">
                    Manage employee access, monitor invoice operations, and review system
                    activity.
                  </p>
                </div>
              </div>

              <Link
                to="/admin/login"
                className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md border border-slate-900 bg-surface px-4 text-sm font-medium text-slate-900 hover:bg-surface-muted transition-colors"
              >
                <span>Administrator Sign In</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </CardContent>
          </Card>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface px-4 py-3 text-xs text-ink-muted">
          <div className="flex items-center gap-2">
            <ClipboardCheck className="h-4 w-4 text-emerald shrink-0" aria-hidden="true" />
            <span>
              Financial Reviewers verify three-way matches, resolve exceptions, and approve
              eligible invoices.
            </span>
          </div>
          <div className="flex items-center gap-3">
            {isAuthenticated && user && (
              <Badge tone={user.roles.includes("Reviewer") ? "emerald" : "amber"}>
                {user.roles.includes("Reviewer") ? "Active Session" : "Requires Sign Out"}
              </Badge>
            )}
            <Link
              to="/reviewer/login"
              className="inline-flex items-center gap-1 font-semibold text-ink hover:underline"
            >
              <span>Reviewer Sign In</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </main>

      <footer className="mx-auto w-full max-w-6xl border-t border-border pt-4 flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
        <span>Deccan Retail Pvt Ltd — Hyderabad, Telangana</span>
        <span>Deterministic Three-Way Matching • HTTP-Only Cookie Sessions • RBAC</span>
      </footer>
    </div>
  );
}
