import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { FileUp, RefreshCw } from "lucide-react";
import {
  AlertBanner,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  LoadingIndicator,
  Pagination,
  Skeleton,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthContext";
import { invoicesApi } from "@/services/invoicesApi";
import type { InvoiceListParams } from "@/types/invoice";
import {
  DEFAULT_PAGE_SIZE,
  InvoiceFilterBar,
  type QueueFilterState,
} from "./InvoiceFilterBar";
import {
  isInvoiceStatus,
  isPositiveIntString,
  parsePositiveInt,
} from "./invoiceFormat";
import { InvoiceTable } from "./InvoiceTable";

export function InvoiceQueuePage() {
  const { hasRole } = useAuth();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const canUpload = hasRole("Uploader");

  const rawStatus = searchParams.get("status") ?? "";
  const status = rawStatus && isInvoiceStatus(rawStatus) ? rawStatus : "";
  const dateFrom = searchParams.get("date_from") ?? "";
  const dateTo = searchParams.get("date_to") ?? "";
  const invoiceNumber = searchParams.get("invoice_number") ?? "";
  const rawVendorId = searchParams.get("vendor_id") ?? "";
  const vendorId = isPositiveIntString(rawVendorId) ? rawVendorId : "";
  const page = parsePositiveInt(searchParams.get("page"), 1);
  const pageSize = parsePositiveInt(searchParams.get("page_size"), DEFAULT_PAGE_SIZE, 100);

  const filterState: QueueFilterState = {
    status,
    dateFrom,
    dateTo,
    invoiceNumber,
    vendorId,
    pageSize,
  };

  const queryParams: InvoiceListParams = {
    status: status || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    invoice_number: invoiceNumber.trim() || undefined,
    vendor_id: vendorId ? Number(vendorId) : undefined,
    page,
    page_size: pageSize,
  };

  const listQuery = useQuery({
    queryKey: ["invoices", "list", queryParams],
    queryFn: ({ signal }) => invoicesApi.listInvoices(queryParams, signal),
    placeholderData: keepPreviousData,
  });

  const updateSearchParams = (next: QueueFilterState, nextPage: number) => {
    const params = new URLSearchParams();
    if (next.status) {
      params.set("status", next.status);
    }
    if (next.dateFrom) {
      params.set("date_from", next.dateFrom);
    }
    if (next.dateTo) {
      params.set("date_to", next.dateTo);
    }
    if (next.invoiceNumber.trim()) {
      params.set("invoice_number", next.invoiceNumber.trim());
    }
    if (next.vendorId) {
      params.set("vendor_id", next.vendorId);
    }
    if (nextPage > 1) {
      params.set("page", String(nextPage));
    }
    if (next.pageSize !== DEFAULT_PAGE_SIZE) {
      params.set("page_size", String(next.pageSize));
    }
    setSearchParams(params);
  };

  const handleClearFilters = () => {
    setSearchParams(new URLSearchParams());
  };

  const handleRefresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["invoices"] });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            Invoice Queue
          </h1>
          <p className="text-xs text-ink-muted">
            Filter and browse invoices scoped to your assigned role.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={listQuery.isFetching}
            onClick={handleRefresh}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </Button>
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

      <InvoiceFilterBar
        filters={filterState}
        onApply={(next) => updateSearchParams(next, 1)}
        onClear={handleClearFilters}
      />

      <Card>
        <CardHeader>
          <div className="flex items-center gap-3">
            <CardTitle>
              Invoices
              {listQuery.data !== undefined && (
                <span className="ml-2 font-mono text-xs font-normal tabular-nums text-ink-muted">
                  ({listQuery.data.total})
                </span>
              )}
            </CardTitle>
            {listQuery.isFetching && !listQuery.isPending && (
              <LoadingIndicator label="Updating..." />
            )}
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {listQuery.isPending ? (
            <div role="status" className="space-y-3 p-4" aria-label="Loading invoice queue">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : listQuery.isError ? (
            <div className="p-4">
              <AlertBanner
                variant="error"
                title="Failed to load invoices"
                action={
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      void listQuery.refetch();
                    }}
                  >
                    Retry
                  </Button>
                }
              >
                {listQuery.error.message}
              </AlertBanner>
            </div>
          ) : listQuery.data.items.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No matching invoices"
                description="No invoices match the current filter criteria or role visibility scope."
                action={
                  <Button variant="secondary" size="sm" onClick={handleClearFilters}>
                    Clear Filters
                  </Button>
                }
              />
            </div>
          ) : (
            <>
              <InvoiceTable
                items={listQuery.data.items}
                caption="Invoice queue results"
              />
              <Pagination
                page={listQuery.data.page}
                pageSize={listQuery.data.page_size}
                total={listQuery.data.total}
                onPageChange={(nextPage) => updateSearchParams(filterState, nextPage)}
              />
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
