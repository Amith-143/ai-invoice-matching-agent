import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { FileSpreadsheet, FileUp, Info, RefreshCw } from "lucide-react";
import {
  AlertBanner,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Skeleton,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthContext";
import { InvoiceTable } from "@/features/invoices/InvoiceTable";
import { invoicesApi } from "@/services/invoicesApi";
import { INVOICE_STATUSES } from "@/types/domain";
import { StatusSummaryGrid } from "./StatusSummaryGrid";

export function DashboardPage() {
  const { hasRole } = useAuth();
  const queryClient = useQueryClient();
  const canUpload = hasRole("Uploader");
  const isOrgWideScope = hasRole("Reviewer") || hasRole("Admin");

  const recentQuery = useQuery({
    queryKey: ["invoices", "dashboard-recent"],
    queryFn: ({ signal }) =>
      invoicesApi.listInvoices({ page: 1, page_size: 5 }, signal),
  });

  const statusQueries = useQueries({
    queries: INVOICE_STATUSES.map((status) => ({
      queryKey: ["invoices", "count", status] as const,
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        invoicesApi.listInvoices({ status, page: 1, page_size: 1 }, signal),
    })),
  });

  const isRefreshing =
    recentQuery.isFetching || statusQueries.some((q) => q.isFetching);

  const anyError =
    recentQuery.error ?? statusQueries.find((q) => q.error)?.error ?? null;

  const handleRefresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["invoices"] });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            Dashboard
          </h1>
          <p className="text-xs text-ink-muted">
            {isOrgWideScope
              ? "Live invoice counts and recent activity across all submissions."
              : "Live invoice counts and recent activity for your uploaded invoices."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={isRefreshing}
            onClick={handleRefresh}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </Button>
          <Link
            to="/invoices"
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 text-xs font-medium text-ink hover:bg-surface-muted"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Open Queue</span>
          </Link>
          {canUpload && (
            <Link
              to="/invoices/upload"
              className="inline-flex h-8 items-center gap-1.5 rounded-md bg-slate-900 px-2.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Upload Invoice</span>
            </Link>
          )}
        </div>
      </div>

      {anyError && (
        <AlertBanner
          variant="error"
          title="Unable to load complete dashboard counts"
          action={
            <Button size="sm" variant="secondary" onClick={handleRefresh}>
              Retry
            </Button>
          }
        >
          {anyError instanceof Error
            ? anyError.message
            : "One or more invoice count requests failed."}
        </AlertBanner>
      )}

      <StatusSummaryGrid
        totalCount={recentQuery.data?.total}
        isTotalLoading={recentQuery.isPending}
        isTotalError={recentQuery.isError}
        statusCounts={INVOICE_STATUSES.map((status, idx) => {
          const query = statusQueries[idx];
          return {
            status,
            count: query?.data?.total,
            isLoading: Boolean(query?.isPending),
            isError: Boolean(query?.isError),
          };
        })}
      />

      <Card>
        <CardHeader>
          <CardTitle>Recent invoice activity</CardTitle>
          <Link
            to="/invoices"
            className="text-xs font-medium text-matched hover:underline"
          >
            View all
          </Link>
        </CardHeader>
        <CardContent className="p-0">
          {recentQuery.isPending ? (
            <div role="status" className="space-y-3 p-4" aria-label="Loading recent invoices">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : recentQuery.isError ? (
            <div className="p-4">
              <AlertBanner
                variant="error"
                title="Could not load recent invoices"
                action={
                  <Button size="sm" variant="secondary" onClick={handleRefresh}>
                    Retry
                  </Button>
                }
              >
                {recentQuery.error.message}
              </AlertBanner>
            </div>
          ) : recentQuery.data.items.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No invoices found"
                description={
                  canUpload
                    ? "Upload a supplier PDF invoice to start extraction and three-way matching."
                    : "No invoice records are currently available in your queue."
                }
                action={
                  canUpload ? (
                    <Link
                      to="/invoices/upload"
                      className="inline-flex h-9 items-center gap-2 rounded-md bg-slate-900 px-3.5 text-sm font-medium text-white hover:bg-slate-800"
                    >
                      <FileUp className="h-4 w-4" aria-hidden="true" />
                      <span>Upload Invoice PDF</span>
                    </Link>
                  ) : undefined
                }
              />
            </div>
          ) : (
            <InvoiceTable
              items={recentQuery.data.items}
              caption="Recent invoices"
            />
          )}
        </CardContent>
      </Card>

      <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs text-ink-muted">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-matched" aria-hidden="true" />
        <p className="leading-5">
          Counts are retrieved directly from <code className="font-mono">/api/v1/invoices</code>.
          Aggregate rupee totals, potential overpayments, and savings metrics are omitted
          until dedicated backend aggregation endpoints exist.
        </p>
      </div>
    </div>
  );
}
