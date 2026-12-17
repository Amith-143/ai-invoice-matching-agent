import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
import { StatusSummaryGrid, type StatusCountItem } from "@/features/dashboard/StatusSummaryGrid";
import { InvoiceTable } from "@/features/invoices/InvoiceTable";
import { ApiError } from "@/services/apiClient";
import { invoicesApi } from "@/services/invoicesApi";
import { INVOICE_STATUSES } from "@/types/domain";

type UploaderTab = "all" | "extraction" | "matching" | "needs_review" | "history";

const TAB_LABELS: { id: UploaderTab; label: string; statuses?: string[] }[] = [
  { id: "all", label: "My Invoices" },
  {
    id: "extraction",
    label: "Extraction Results",
    statuses: ["Uploaded", "Extracting", "Extraction Failed", "Needs Review"],
  },
  {
    id: "matching",
    label: "Matching Results",
    statuses: ["Matched", "Flagged", "Duplicate"],
  },
  {
    id: "needs_review",
    label: "Needs Review",
    statuses: ["Needs Review"],
  },
  {
    id: "history",
    label: "Invoice History",
    statuses: ["Approved", "Rejected"],
  },
];

export function UploaderDashboardPage() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<UploaderTab>("all");

  const listQuery = useQuery({
    queryKey: ["uploader", "invoices", "recent"],
    queryFn: ({ signal }) => invoicesApi.listInvoices({ page: 1, page_size: 50 }, signal),
  });

  const statusQueries = useQuery({
    queryKey: ["uploader", "status-counts"],
    queryFn: async ({ signal }) => {
      const results = await Promise.all(
        INVOICE_STATUSES.map(async (status) => {
          const res = await invoicesApi.listInvoices(
            { status, page: 1, page_size: 1 },
            signal,
          );
          return [status, res.total] as const;
        }),
      );
      return Object.fromEntries(results);
    },
  });

  const statusItems: StatusCountItem[] = useMemo(
    () =>
      INVOICE_STATUSES.map((status) => ({
        status,
        count: statusQueries.data?.[status],
        isLoading: statusQueries.isLoading,
        isError: statusQueries.isError,
      })),
    [statusQueries.data, statusQueries.isLoading, statusQueries.isError],
  );

  const filteredItems = useMemo(() => {
    const items = listQuery.data?.items ?? [];
    const tabMeta = TAB_LABELS.find((t) => t.id === activeTab);
    if (!tabMeta?.statuses) return items;
    const allowed = new Set(tabMeta.statuses);
    return items.filter((item) => allowed.has(item.status));
  }, [activeTab, listQuery.data?.items]);

  const isRefreshing = listQuery.isFetching || statusQueries.isFetching;
  const errorObj = listQuery.error ?? statusQueries.error ?? null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            Invoice Uploader Dashboard
          </h1>
          <p className="text-xs text-ink-muted">
            Upload supplier invoice PDFs, inspect extraction grounding, and monitor
            three-way matching progress.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void queryClient.invalidateQueries({ queryKey: ["uploader"] });
            }}
            disabled={isRefreshing}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </Button>
          <Link
            to="/invoices/upload"
            className="inline-flex h-8 items-center gap-1.5 rounded-md bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800"
          >
            <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Upload Invoice</span>
          </Link>
        </div>
      </div>

      {errorObj && (
        <AlertBanner
          variant="error"
          title="Unable to load uploader invoice data"
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                void queryClient.invalidateQueries({ queryKey: ["uploader"] });
              }}
            >
              Retry
            </Button>
          }
        >
          {errorObj instanceof ApiError
            ? errorObj.message
            : "An unexpected error occurred."}
        </AlertBanner>
      )}

      <AlertBanner variant="info" title="Uploader role permissions">
        You can upload invoices and inspect extraction, evidence grounding, and matching
        results for your submissions. Final financial overrides and approvals are handled
        separately by a Reviewer.
      </AlertBanner>

      <section aria-labelledby="uploader-status-heading" className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 id="uploader-status-heading" className="text-sm font-semibold text-ink">
            My Submission Overview
          </h2>
          <Link
            to="/invoices"
            className="text-xs font-medium text-matched hover:underline"
          >
            Open full queue
          </Link>
        </div>
        <StatusSummaryGrid
          totalCount={listQuery.data?.total}
          isTotalLoading={listQuery.isLoading}
          isTotalError={listQuery.isError}
          statusCounts={statusItems}
        />
      </section>

      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle>Submission Tracking</CardTitle>
          <div role="tablist" aria-label="Uploader invoice views" className="flex flex-wrap gap-1.5">
            {TAB_LABELS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`h-7 rounded-md px-2.5 text-xs font-medium transition-colors ${
                  activeTab === tab.id
                    ? "bg-slate-900 text-white"
                    : "border border-border bg-surface text-ink-muted hover:text-ink"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </CardHeader>
        <CardContent>
          {listQuery.isLoading ? (
            <div className="space-y-2.5">
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
            </div>
          ) : filteredItems.length === 0 ? (
            <EmptyState
              icon={<FileSpreadsheet className="h-6 w-6" aria-hidden="true" />}
              title="No invoices in this view"
              description="Upload a supplier invoice PDF to trigger validation, extraction, and matching."
              action={
                <Link
                  to="/invoices/upload"
                  className="inline-flex h-8 items-center gap-1.5 rounded-md bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800"
                >
                  <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Upload Invoice</span>
                </Link>
              }
            />
          ) : (
            <InvoiceTable items={filteredItems} />
          )}
        </CardContent>
      </Card>

      <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs text-ink-muted">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-matched" aria-hidden="true" />
        <p className="leading-5">
          Open any invoice row above to inspect detailed extraction evidence, PO/GRN
          line-item matching findings, and audit history.
        </p>
      </div>
    </div>
  );
}
