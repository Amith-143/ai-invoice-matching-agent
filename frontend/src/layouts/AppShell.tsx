import { useState, type ReactNode } from "react";
import { Building2, FileSpreadsheet, Menu, ShieldCheck, X } from "lucide-react";
import { Badge } from "@/components/ui";

export interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const [navOpen, setNavOpen] = useState(false);

  return (
    <div className="min-h-screen bg-surface-muted text-ink flex flex-col">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-2 focus:z-50 focus:rounded-md focus:bg-slate-900 focus:px-3 focus:py-2 focus:text-xs focus:font-medium focus:text-white"
      >
        Skip to main content
      </a>
      <header className="sticky top-0 z-30 border-b border-border bg-surface">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setNavOpen((prev) => !prev)}
              aria-expanded={navOpen}
              aria-controls="foundation-sidebar"
              aria-label="Toggle workspace navigation"
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-border bg-surface text-ink hover:bg-surface-muted lg:hidden cursor-pointer"
            >
              {navOpen ? <X className="h-4 w-4" aria-hidden="true" /> : <Menu className="h-4 w-4" aria-hidden="true" />}
            </button>
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-md bg-slate-900 text-white">
                <FileSpreadsheet className="h-4 w-4" aria-hidden="true" />
              </div>
              <div>
                <p className="text-sm font-semibold leading-tight text-ink">
                  Deccan Retail Pvt Ltd
                </p>
                <p className="text-xs leading-tight text-ink-muted">
                  AI Invoice Matching Workbench
                </p>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <Badge tone="matched" icon={<ShieldCheck className="h-3.5 w-3.5" />}>
              Stage 6B.1 Preview
            </Badge>
            <span className="hidden sm:inline-flex items-center gap-1.5 text-xs text-ink-muted">
              <Building2 className="h-3.5 w-3.5" aria-hidden="true" />
              Local Workbench
            </span>
          </div>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col lg:flex-row">
        <aside
          id="foundation-sidebar"
          aria-label="Foundation navigation"
          className={`${
            navOpen ? "block" : "hidden"
          } border-b border-border bg-surface px-4 py-4 lg:block lg:w-60 lg:shrink-0 lg:border-b-0 lg:border-r`}
        >
          <nav className="space-y-1 text-xs">
            <a
              href="#typography"
              aria-current="page"
              className="block rounded-md bg-slate-100 px-3 py-2 font-medium text-ink"
            >
              Design System Preview
            </a>
            <span className="block rounded-md px-3 py-2 text-ink-muted">
              Dashboard (Stage 6B.3)
            </span>
            <span className="block rounded-md px-3 py-2 text-ink-muted">
              Invoice Queue (Stage 6B.3)
            </span>
            <span className="block rounded-md px-3 py-2 text-ink-muted">
              Review Workbench (Stage 6B.4)
            </span>
            <span className="block rounded-md px-3 py-2 text-ink-muted">
              Audit History (Stage 6B.5)
            </span>
          </nav>
        </aside>

        <main id="main-content" className="min-w-0 flex-1 px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>
    </div>
  );
}
