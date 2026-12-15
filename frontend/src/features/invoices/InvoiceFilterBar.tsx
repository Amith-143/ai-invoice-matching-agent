import { useEffect, useState, type FormEvent } from "react";
import { RotateCcw, Search } from "lucide-react";
import { Button, Input, Label } from "@/components/ui";
import { INVOICE_STATUSES, type InvoiceStatus } from "@/types/domain";
import { isInvoiceStatus, isPositiveIntString } from "./invoiceFormat";

export interface QueueFilterState {
  status: InvoiceStatus | "";
  dateFrom: string;
  dateTo: string;
  invoiceNumber: string;
  vendorId: string;
  pageSize: number;
}

export const DEFAULT_PAGE_SIZE = 20;
const PAGE_SIZE_OPTIONS = [10, 20, 50, 100] as const;

export function InvoiceFilterBar({
  filters,
  onApply,
  onClear,
}: {
  filters: QueueFilterState;
  onApply: (next: QueueFilterState) => void;
  onClear: () => void;
}) {
  const [invoiceNumber, setInvoiceNumber] = useState(filters.invoiceNumber);
  const [vendorId, setVendorId] = useState(filters.vendorId);
  const [dateFrom, setDateFrom] = useState(filters.dateFrom);
  const [dateTo, setDateTo] = useState(filters.dateTo);
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setInvoiceNumber(filters.invoiceNumber);
    setVendorId(filters.vendorId);
    setDateFrom(filters.dateFrom);
    setDateTo(filters.dateTo);
    setValidationError(null);
  }, [filters.invoiceNumber, filters.vendorId, filters.dateFrom, filters.dateTo]);

  const submitFilters = (
    override?: Partial<QueueFilterState>,
  ) => {
    const nextState: QueueFilterState = {
      status: override?.status ?? filters.status,
      dateFrom: override?.dateFrom ?? dateFrom,
      dateTo: override?.dateTo ?? dateTo,
      invoiceNumber: override?.invoiceNumber ?? invoiceNumber,
      vendorId: override?.vendorId ?? vendorId,
      pageSize: override?.pageSize ?? filters.pageSize,
    };

    if (nextState.dateFrom && nextState.dateTo && nextState.dateFrom > nextState.dateTo) {
      setValidationError("Date From cannot be later than Date To.");
      return;
    }

    const trimmedVendor = nextState.vendorId.trim();
    if (trimmedVendor && !isPositiveIntString(trimmedVendor)) {
      setValidationError("Vendor ID must be a positive integer.");
      return;
    }

    setValidationError(null);
    onApply({ ...nextState, vendorId: trimmedVendor });
  };

  const handleFormSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submitFilters();
  };

  const hasActiveFilters = Boolean(
    filters.status ||
      filters.dateFrom ||
      filters.dateTo ||
      filters.invoiceNumber ||
      filters.vendorId ||
      filters.pageSize !== DEFAULT_PAGE_SIZE,
  );

  return (
    <form
      onSubmit={handleFormSubmit}
      className="rounded-lg border border-border bg-surface p-4 space-y-3"
      aria-label="Invoice filters"
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <div>
          <Label htmlFor="filter-status">Status</Label>
          <select
            id="filter-status"
            name="status"
            value={filters.status}
            onChange={(e) => {
              const raw = e.target.value;
              const nextStatus = raw && isInvoiceStatus(raw) ? raw : "";
              submitFilters({ status: nextStatus });
            }}
            className="w-full h-9 rounded-md border border-border bg-surface px-2.5 text-sm text-ink hover:border-slate-400"
          >
            <option value="">All statuses</option>
            {INVOICE_STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
        </div>

        <div>
          <Label htmlFor="filter-invoice-number">Invoice number</Label>
          <Input
            id="filter-invoice-number"
            name="invoice_number"
            type="text"
            maxLength={80}
            placeholder="e.g. INV-2026-001"
            value={invoiceNumber}
            onChange={(e) => setInvoiceNumber(e.target.value)}
          />
        </div>

        <div>
          <Label htmlFor="filter-date-from">Date from</Label>
          <Input
            id="filter-date-from"
            name="date_from"
            type="date"
            value={dateFrom}
            onChange={(e) => {
              const next = e.target.value;
              setDateFrom(next);
              submitFilters({ dateFrom: next });
            }}
          />
        </div>

        <div>
          <Label htmlFor="filter-date-to">Date to</Label>
          <Input
            id="filter-date-to"
            name="date_to"
            type="date"
            value={dateTo}
            onChange={(e) => {
              const next = e.target.value;
              setDateTo(next);
              submitFilters({ dateTo: next });
            }}
          />
        </div>

        <div>
          <Label htmlFor="filter-vendor-id">Vendor ID</Label>
          <Input
            id="filter-vendor-id"
            name="vendor_id"
            type="number"
            min={1}
            step={1}
            placeholder="e.g. 1"
            monospace
            value={vendorId}
            onChange={(e) => setVendorId(e.target.value)}
          />
        </div>

        <div>
          <Label htmlFor="filter-page-size">Page size</Label>
          <select
            id="filter-page-size"
            name="page_size"
            value={filters.pageSize}
            onChange={(e) => {
              submitFilters({ pageSize: Number(e.target.value) });
            }}
            className="w-full h-9 rounded-md border border-border bg-surface px-2.5 text-sm text-ink hover:border-slate-400"
          >
            {PAGE_SIZE_OPTIONS.map((size) => (
              <option key={size} value={size}>
                {size} / page
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <div className="min-h-5">
          {validationError ? (
            <p role="alert" className="text-xs font-medium text-crimson">
              {validationError}
            </p>
          ) : (
            <p className="text-xs text-ink-muted">
              Ordered newest first. Vendor-name search, PO search, and custom sorting
              require additional backend support.
            </p>
          )}
        </div>

        <div className="flex items-center gap-2">
          {hasActiveFilters && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setValidationError(null);
                onClear();
              }}
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Clear Filters</span>
            </Button>
          )}
          <Button type="submit" variant="primary" size="sm">
            <Search className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Apply Filters</span>
          </Button>
        </div>
      </div>
    </form>
  );
}
