import { useEffect, useState, type FormEvent } from "react";
import { RotateCcw, Search } from "lucide-react";
import { Button, Input, Label } from "@/components/ui";
import { isPositiveIntString } from "@/features/invoices/invoiceFormat";

export interface AuditFilterState {
  invoiceId: string;
  action: string;
  pageSize: number;
}

export const DEFAULT_AUDIT_PAGE_SIZE = 50;
const AUDIT_PAGE_SIZES = [20, 50, 100, 200] as const;

const KNOWN_AUDIT_ACTIONS = [
  "USER_LOGIN",
  "USER_LOGOUT",
  "INVOICE_UPLOADED",
  "MATCHING_COMPLETED",
  "FIELD_CORRECTED",
  "BLOCKER_OVERRIDDEN",
  "INVOICE_REPROCESSED",
  "INVOICE_APPROVED",
  "APPROVAL_BLOCKED",
  "INVOICE_REJECTED",
] as const;

export function AuditFilterBar({
  filters,
  onApply,
  onClear,
}: {
  filters: AuditFilterState;
  onApply: (next: AuditFilterState) => void;
  onClear: () => void;
}) {
  const [invoiceId, setInvoiceId] = useState(filters.invoiceId);
  const [action, setAction] = useState(filters.action);
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setInvoiceId(filters.invoiceId);
    setAction(filters.action);
    setValidationError(null);
  }, [filters.invoiceId, filters.action]);

  const submitFilters = (override?: Partial<AuditFilterState>) => {
    const rawInvoiceId = (override?.invoiceId ?? invoiceId).trim();
    if (rawInvoiceId && !isPositiveIntString(rawInvoiceId)) {
      setValidationError("Invoice ID must be a positive integer.");
      return;
    }

    setValidationError(null);
    onApply({
      invoiceId: rawInvoiceId,
      action: (override?.action ?? action).trim(),
      pageSize: override?.pageSize ?? filters.pageSize,
    });
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submitFilters();
  };

  const hasActiveFilters = Boolean(
    filters.invoiceId ||
      filters.action ||
      filters.pageSize !== DEFAULT_AUDIT_PAGE_SIZE,
  );

  return (
    <form
      onSubmit={handleSubmit}
      aria-label="Audit log filters"
      className="rounded-lg border border-border bg-surface p-4 space-y-3"
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div>
          <Label htmlFor="audit-filter-action">Event action</Label>
          <input
            id="audit-filter-action"
            name="action"
            list="known-audit-actions"
            type="text"
            maxLength={80}
            placeholder="All actions (e.g. INVOICE_APPROVED)"
            value={action}
            onChange={(e) => setAction(e.target.value)}
            className="w-full h-9 rounded-md border border-border bg-surface px-3 text-sm text-ink placeholder:text-slate-500 hover:border-slate-400 font-mono"
          />
          <datalist id="known-audit-actions">
            {KNOWN_AUDIT_ACTIONS.map((act) => (
              <option key={act} value={act} />
            ))}
          </datalist>
        </div>

        <div>
          <Label htmlFor="audit-filter-invoice-id">Invoice ID</Label>
          <Input
            id="audit-filter-invoice-id"
            name="invoice_id"
            type="number"
            min={1}
            step={1}
            monospace
            placeholder="e.g. 42"
            value={invoiceId}
            onChange={(e) => setInvoiceId(e.target.value)}
          />
        </div>

        <div>
          <Label htmlFor="audit-filter-page-size">Page size</Label>
          <select
            id="audit-filter-page-size"
            name="page_size"
            value={filters.pageSize}
            onChange={(e) => submitFilters({ pageSize: Number(e.target.value) })}
            className="w-full h-9 rounded-md border border-border bg-surface px-2.5 text-sm text-ink hover:border-slate-400"
          >
            {AUDIT_PAGE_SIZES.map((size) => (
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
              Ordered by sequence number descending. Date range, actor, and full-chain
              cryptographic verification endpoints are not exposed by the current backend.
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
