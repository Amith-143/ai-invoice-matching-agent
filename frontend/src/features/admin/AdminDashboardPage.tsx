import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Activity,
  FilePlus2,
  FileSpreadsheet,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Users,
} from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  LoadingIndicator,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from "@/components/ui";
import { StatusSummaryGrid, type StatusCountItem } from "@/features/dashboard/StatusSummaryGrid";
import { extractValidationErrorMessage } from "@/features/auth/userValidation";
import { authApi } from "@/services/authApi";
import { INVOICE_STATUSES } from "@/types/domain";
import { PurchaseOrderManagementSection } from "./PurchaseOrderManagementSection";

export function AdminDashboardPage() {
  const queryClient = useQueryClient();

  const overviewQuery = useQuery({
    queryKey: ["admin", "overview"],
    queryFn: ({ signal }) => authApi.getAdminOverview(signal),
  });

  const healthQuery = useQuery({
    queryKey: ["system", "health"],
    queryFn: ({ signal }) => authApi.getHealth(signal),
  });

  const overview = overviewQuery.data;
  const statusItems: StatusCountItem[] = INVOICE_STATUSES.map((status) => ({
    status,
    count: overview?.invoices_by_status?.[status] ?? 0,
    isLoading: false,
    isError: false,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            Administrator Dashboard
          </h1>
          <p className="text-xs text-ink-muted">
            System overview, employee account counts, invoice monitoring, configuration
            tolerances, and application health.
          </p>
        </div>

        <Button
          variant="secondary"
          size="sm"
          onClick={() => {
            void queryClient.invalidateQueries({ queryKey: ["admin"] });
            void queryClient.invalidateQueries({ queryKey: ["system", "health"] });
          }}
          disabled={overviewQuery.isFetching || healthQuery.isFetching}
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${
              overviewQuery.isFetching || healthQuery.isFetching ? "animate-spin" : ""
            }`}
            aria-hidden="true"
          />
          <span>Refresh</span>
        </Button>
      </div>

      <AlertBanner variant="info" title="Separation of duties">
        Administrator oversees user access, system health, invoice status monitoring, and
        the immutable audit chain. Financial overrides and invoice approvals remain
        restricted strictly to Reviewers.
      </AlertBanner>

      {overviewQuery.isError && (
        <AlertBanner variant="error" title="Could not load system overview">
          {extractValidationErrorMessage(
            overviewQuery.error,
            "Failed to query Admin overview metrics.",
          )}
        </AlertBanner>
      )}

      {overviewQuery.isLoading ? (
        <LoadingIndicator label="Loading system overview..." />
      ) : overview ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-ink-muted">Uploader Accounts</p>
                <p className="mt-1 text-2xl font-semibold text-ink">
                  {overview.users_by_role?.Uploader ?? 0}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-ink-muted">Receiver Accounts</p>
                <p className="mt-1 text-2xl font-semibold text-ink">
                  {overview.users_by_role?.Receiver ?? 0}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-ink-muted">Reviewer Accounts</p>
                <p className="mt-1 text-2xl font-semibold text-ink">
                  {overview.users_by_role?.Reviewer ?? 0}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-ink-muted">Purchase Orders / GRNs</p>
                <p className="mt-1 text-2xl font-semibold text-ink">
                  {overview.total_purchase_orders} / {overview.total_grns}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-ink-muted">Audit Events</p>
                <p className="mt-1 text-2xl font-semibold text-ink">
                  {overview.total_audit_events}
                </p>
              </CardContent>
            </Card>
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle>Application Health</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-ink-muted">Backend API</span>
                  <Badge tone={healthQuery.data?.status === "ok" ? "emerald" : "crimson"}>
                    {healthQuery.data?.status ?? "checking"}
                  </Badge>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-ink-muted">MySQL 8 Database</span>
                  <Badge tone={healthQuery.data?.database === "ok" ? "emerald" : "crimson"}>
                    {healthQuery.data?.database ?? "checking"}
                  </Badge>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-ink-muted">Active / Disabled Users</span>
                  <span className="font-mono font-semibold text-ink">
                    {overview.active_users} / {overview.disabled_users}
                  </span>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Governance Shortcuts</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-col gap-2.5">
                <Link
                  to="/admin/users"
                  className="inline-flex h-9 items-center gap-2 rounded-md border border-border bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-muted"
                >
                  <Users className="h-4 w-4 text-matched" aria-hidden="true" />
                  <span>Manage Employee Accounts</span>
                </Link>
                <Link
                  to="/admin/audit"
                  className="inline-flex h-9 items-center gap-2 rounded-md border border-border bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-muted"
                >
                  <ScrollText className="h-4 w-4 text-emerald" aria-hidden="true" />
                  <span>Inspect Hash-Chained Audit Log</span>
                </Link>
                <Link
                  to="/admin/purchase-orders"
                  className="inline-flex h-9 items-center gap-2 rounded-md border border-border bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-muted"
                >
                  <FilePlus2 className="h-4 w-4 text-amber" aria-hidden="true" />
                  <span>Manage Purchase Orders</span>
                </Link>
                <Link
                  to="/invoices"
                  className="inline-flex h-9 items-center gap-2 rounded-md border border-border bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-muted"
                >
                  <FileSpreadsheet className="h-4 w-4 text-ink-muted" aria-hidden="true" />
                  <span>Monitor All Invoices</span>
                </Link>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Security Guardrails</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs text-ink-muted">
                <p className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
                  <span>Single designated Admin enforced</span>
                </p>
                <p className="flex items-center gap-2">
                  <Activity className="h-4 w-4 shrink-0 text-matched" aria-hidden="true" />
                  <span>Total tracked invoices: {overview.total_invoices}</span>
                </p>
                <p>
                  Argon2id hashing, CSRF validation, and append-only audit hash chaining
                  active.
                </p>
              </CardContent>
            </Card>
          </div>

          <PurchaseOrderManagementSection />

          <section aria-labelledby="admin-invoice-monitoring" className="space-y-3">
            <h2
              id="admin-invoice-monitoring"
              className="text-sm font-semibold text-ink"
            >
              Invoice Operations Monitoring
            </h2>
            <StatusSummaryGrid
              totalCount={overview.total_invoices}
              isTotalLoading={false}
              isTotalError={false}
              statusCounts={statusItems}
            />
          </section>

          <Card>
            <CardHeader>
              <CardTitle>System Configuration (Read-Only Tolerances)</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Config Key</TableHeaderCell>
                    <TableHeaderCell>Value</TableHeaderCell>
                    <TableHeaderCell>Type</TableHeaderCell>
                    <TableHeaderCell>Description</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {(overview.system_config ?? []).map((cfg) => (
                    <TableRow key={cfg.config_key}>
                      <TableCell className="font-mono text-xs font-medium">
                        {cfg.config_key}
                      </TableCell>
                      <TableCell className="font-mono text-xs font-semibold">
                        {cfg.config_value}
                      </TableCell>
                      <TableCell className="text-xs text-ink-muted">
                        {cfg.value_type}
                      </TableCell>
                      <TableCell className="text-xs text-ink-muted">
                        {cfg.description}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
