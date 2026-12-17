import { useEffect, useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import {
  Building2,
  ClipboardCheck,
  FileSpreadsheet,
  FileUp,
  LayoutDashboard,
  LogOut,
  Menu,
  PackageCheck,
  ScrollText,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { AlertBanner, Badge, Button, type BadgeTone } from "@/components/ui";
import { useAuth } from "@/features/auth/AuthContext";
import type { UserRole } from "@/types/domain";

interface NavItem {
  to: string;
  label: string;
  end?: boolean;
  allowedRoles: UserRole[];
  icon: typeof LayoutDashboard;
}

const NAV_ITEMS: NavItem[] = [
  {
    to: "/uploader/dashboard",
    label: "Uploader Dashboard",
    end: true,
    allowedRoles: ["Uploader"],
    icon: LayoutDashboard,
  },
  {
    to: "/receiver/dashboard",
    label: "Receiver Dashboard",
    end: true,
    allowedRoles: ["Receiver"],
    icon: PackageCheck,
  },
  {
    to: "/reviewer/dashboard",
    label: "Reviewer Dashboard",
    end: true,
    allowedRoles: ["Reviewer"],
    icon: ClipboardCheck,
  },
  {
    to: "/admin/dashboard",
    label: "Admin Dashboard",
    end: true,
    allowedRoles: ["Admin"],
    icon: ShieldCheck,
  },
  {
    to: "/invoices",
    label: "Invoice Queue",
    end: true,
    allowedRoles: ["Uploader", "Reviewer", "Admin"],
    icon: FileSpreadsheet,
  },
  {
    to: "/invoices/upload",
    label: "Upload Invoice",
    allowedRoles: ["Uploader"],
    icon: FileUp,
  },
  {
    to: "/admin/users",
    label: "User Management",
    allowedRoles: ["Admin"],
    icon: Users,
  },
  {
    to: "/admin/purchase-orders",
    label: "Purchase Orders",
    allowedRoles: ["Admin"],
    icon: FileSpreadsheet,
  },
  {
    to: "/admin/audit",
    label: "Global Audit Log",
    allowedRoles: ["Admin"],
    icon: ScrollText,
  },
];

const ROLE_TONES: Record<string, BadgeTone> = {
  Admin: "matched",
  Reviewer: "emerald",
  Receiver: "amber",
  Uploader: "slate",
};

export function AppShell() {
  const { user, logout, hasRole } = useAuth();
  const [navOpen, setNavOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  useEffect(() => {
    if (!navOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setNavOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [navOpen]);

  const visibleNavItems = NAV_ITEMS.filter((item) =>
    item.allowedRoles.some((role) => hasRole(role)),
  );

  const roleBadges = user?.roles.map((role) => (
    <Badge key={role} tone={ROLE_TONES[role] ?? "slate"}>
      {role}
    </Badge>
  ));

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
    <div className="min-h-screen bg-bg text-ink flex flex-col">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:bg-slate-900 focus:px-3 focus:py-2 focus:text-xs focus:font-medium focus:text-white"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-30 h-14 border-b border-border bg-surface px-4 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            className="lg:hidden inline-flex h-9 w-9 items-center justify-center rounded-md border border-border text-ink hover:bg-surface-muted"
            aria-label={navOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={navOpen}
            aria-controls="app-sidebar"
            onClick={() => setNavOpen((prev) => !prev)}
          >
            {navOpen ? (
              <X className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Menu className="h-4 w-4" aria-hidden="true" />
            )}
          </button>

          <Link to="/" className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-border bg-slate-900 text-white">
              <Building2 className="h-4 w-4" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-ink">
                Deccan Retail Pvt Ltd
              </p>
              <p className="truncate text-xs text-ink-muted">
                AI Invoice Matching System
              </p>
            </div>
          </Link>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          {user && (
            <>
              <div className="hidden sm:flex items-center gap-1.5">{roleBadges}</div>
              <span className="hidden md:inline text-xs font-medium text-ink">
                {user.username}
              </span>
            </>
          )}
          <Button
            variant="secondary"
            size="sm"
            loading={isLoggingOut}
            onClick={() => {
              void handleLogout();
            }}
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Log Out</span>
          </Button>
        </div>
      </header>

      <div className="flex-1 flex relative">
        {navOpen && (
          <div
            className="fixed inset-0 z-20 bg-slate-900/35 lg:hidden"
            aria-hidden="true"
            onClick={() => setNavOpen(false)}
          />
        )}

        <aside
          id="app-sidebar"
          className={`${navOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"
            } fixed top-14 bottom-0 left-0 z-20 w-60 border-r border-border bg-surface transition-transform duration-150 lg:static lg:block shrink-0`}
        >
          <nav
            aria-label="Primary navigation"
            className="flex h-full flex-col justify-between p-3 gap-4"
          >
            <div className="space-y-1">
              {visibleNavItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={() => setNavOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium transition-colors ${isActive
                        ? "bg-slate-900 text-white"
                        : "text-ink-muted hover:bg-surface-muted hover:text-ink"
                      }`
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{item.label}</span>
                  </NavLink>
                );
              })}
            </div>

            {user && (
              <div className="space-y-2 rounded-md border border-border bg-surface-muted p-3 text-xs text-ink-muted">
                <div>
                  <p className="font-medium text-ink truncate">{user.username}</p>
                  <p className="truncate">{user.email}</p>
                </div>
                <div className="flex flex-wrap gap-1 sm:hidden">{roleBadges}</div>
                <p className="leading-4">
                  Navigation visibility reflects your session roles; the backend enforces
                  all access controls.
                </p>
              </div>
            )}
          </nav>
        </aside>

        <main id="main-content" tabIndex={-1} className="flex-1 min-w-0 p-4 sm:p-6">
          <div className="mx-auto max-w-7xl space-y-4">
            {logoutError && (
              <AlertBanner variant="error" title="Sign-out error">
                {logoutError}
              </AlertBanner>
            )}
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
