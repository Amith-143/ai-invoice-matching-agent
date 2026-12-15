import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { Eye, Lock, RefreshCw, ShieldCheck } from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  LoadingIndicator,
  Pagination,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  type BadgeTone,
} from "@/components/ui";
import {
  formatInvoiceDate,
  isPositiveIntString,
  parsePositiveInt,
} from "@/features/invoices/invoiceFormat";
import { auditApi } from "@/services/auditApi";
import type { AuditEvent, AuditListParams } from "@/types/invoice";
import { AuditEventModal } from "./AuditEventModal";
import {
  AuditFilterBar,
  DEFAULT_AUDIT_PAGE_SIZE,
  type AuditFilterState,
} from "./AuditFilterBar";

function getActionTone(action: string): BadgeTone {
  if (action.includes("APPROVED")) return "emerald";
  if (action.includes("REJECTED") || action.includes("BLOCKED")) return "crimson";
  if (action.includes("OVERRIDDEN") || action.includes("CORRECTED")) return "amber";
  if (action.includes("MATCHING") || action.includes("UPLOADED")) return "matched";
  return "slate";
}

function verifyPageChainContinuity(items: AuditEvent[]): {
  status: "contiguous" | "broken" | "empty";
  spanLabel: string;
} {
  if (items.length === 0) {
    return { status: "empty", spanLabel: "No events loaded" };
  }
  const newest = items[0]!;
  const oldest = items[items.length - 1]!;
  let contiguous = true;
  for (let i = 0; i < items.length - 1; i += 1) {
    const newer = items[i]!;
    const older = items[i + 1]!;
    if (
      newer.sequence_no !== older.sequence_no + 1 ||
      newer.prev_hash !== older.event_hash
    ) {
      contiguous = false;
      break;
    }
  }
  return {
    status: contiguous ? "contiguous" : "broken",
    spanLabel: `Seq #${oldest.sequence_no}–#${newest.sequence_no}`,
  };
}

export function AdminAuditPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedEvent, setSelectedEvent] = useState<AuditEvent | null>(null);

  const rawInvoiceId = searchParams.get("invoice_id") ?? "";
  const invoiceId = isPositiveIntString(rawInvoiceId) ? rawInvoiceId : "";
  const action = searchParams.get("action") ?? "";
  const page = parsePositiveInt(searchParams.get("page"), 1);
  const pageSize = parsePositiveInt(
    searchParams.get("page_size"),
    DEFAULT_AUDIT_PAGE_SIZE,
    200,
  );

  const filterState: AuditFilterState = { invoiceId, action, pageSize };

  const queryParams: AuditListParams = {
    invoice_id: invoiceId ? Number(invoiceId) : undefined,
    action: action.trim() || undefined,
    page,
    page_size: pageSize,
  };

  const auditQuery = useQuery({
    queryKey: ["audit", "global", queryParams],
    queryFn: ({ signal }) => auditApi.listGlobalAuditEvents(queryParams, signal),
    placeholderData: keepPreviousData,
  });

  const updateSearchParams = (next: AuditFilterState, nextPage: number) => {
    const params = new URLSearchParams();
    if (next.invoiceId) params.set("invoice_id", next.invoiceId);
    if (next.action.trim()) params.set("action", next.action.trim());
    if (nextPage > 1) params.set("page", String(nextPage));
    if (next.pageSize !== DEFAULT_AUDIT_PAGE_SIZE) {
      params.set("page_size", String(next.pageSize));
    }
    setSearchParams(params);
  };

  const handleClear = () => {
    setSearchParams(new URLSearchParams());
  };

  const handleRefresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["audit"] });
  };

  const items = auditQuery.data?.items ?? [];
  const hasFilterActive = Boolean(invoiceId || action);
  const chainCheck = verifyPageChainContinuity(items);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            Global Audit Log
          </h1>
          <p className="text-xs text-ink-muted">
            Append-only SHA-256 hash-chained system and workflow events (read-only Admin
            oversight).
          </p>
        </div>

        <Button
          variant="secondary"
          size="sm"
          loading={auditQuery.isFetching}
          onClick={handleRefresh}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Refresh</span>
        </Button>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-lg border border-border bg-surface px-3.5 py-2.5">
          <p className="text-xs text-ink-muted">Matching Audit Events</p>
          {auditQuery.isPending ? (
            <Skeleton className="mt-1 h-7 w-16" />
          ) : (
            <p className="mt-1 font-mono text-xl font-semibold tabular-nums text-ink">
              {auditQuery.data?.total ?? "—"}
            </p>
          )}
        </div>

        <div className="rounded-lg border border-border bg-surface px-3.5 py-2.5">
          <p className="text-xs text-ink-muted flex items-center gap-1">
            <ShieldCheck className="h-3.5 w-3.5 text-matched" aria-hidden="true" />
            <span>Loaded Page Chain</span>
          </p>
          {auditQuery.isPending ? (
            <Skeleton className="mt-1 h-5 w-32" />
          ) : (
            <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-ink">
              {chainCheck.status === "empty"
                ? "—"
                : hasFilterActive
                  ? `${chainCheck.spanLabel} (filtered subset)`
                  : chainCheck.status === "contiguous"
                    ? `${chainCheck.spanLabel} · Link verified on page`
                    : `${chainCheck.spanLabel} · Link mismatch on page`}
            </p>
          )}
        </div>

        <div className="rounded-lg border border-border bg-surface px-3.5 py-2.5">
          <p className="text-xs text-ink-muted flex items-center gap-1">
            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Governance Boundary</span>
          </p>
          <p className="mt-1 text-xs font-medium text-ink">
            Read-only oversight (no Reviewer approval or edit actions)
          </p>
        </div>
      </div>

      <AuditFilterBar
        filters={filterState}
        onApply={(next) => updateSearchParams(next, 1)}
        onClear={handleClear}
      />

      <Card aria-busy={auditQuery.isFetching || undefined}>
        <CardHeader>
          <div className="flex items-center gap-3">
            <CardTitle>
              Audit Events
              {auditQuery.data !== undefined && (
                <span className="ml-2 font-mono text-xs font-normal tabular-nums text-ink-muted">
                  ({auditQuery.data.total})
                </span>
              )}
            </CardTitle>
            {auditQuery.isFetching && !auditQuery.isPending && (
              <LoadingIndicator label="Updating..." />
            )}
          </div>
        </CardHeader>

        <CardContent className="p-0">
          {auditQuery.isPending ? (
            <div role="status" aria-label="Loading audit events" className="space-y-3 p-4">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : auditQuery.isError ? (
            <div className="p-4">
              <AlertBanner
                variant="error"
                title="Failed to load global audit log"
                action={
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      void auditQuery.refetch();
                    }}
                  >
                    Retry
                  </Button>
                }
              >
                {auditQuery.error.message}
              </AlertBanner>
            </div>
          ) : items.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No audit events found"
                description="No hash-chained audit events matched the selected criteria."
                action={
                  hasFilterActive ? (
                    <Button variant="secondary" size="sm" onClick={handleClear}>
                      Clear Filters
                    </Button>
                  ) : undefined
                }
              />
            </div>
          ) : (
            <>
              <Table aria-label="Global audit log events">
                <TableHead>
                  <tr>
                    <TableHeaderCell>Seq #</TableHeaderCell>
                    <TableHeaderCell>Timestamp</TableHeaderCell>
                    <TableHeaderCell>Actor</TableHeaderCell>
                    <TableHeaderCell>Action</TableHeaderCell>
                    <TableHeaderCell>Resource</TableHeaderCell>
                    <TableHeaderCell>Reason / Outcome</TableHeaderCell>
                    <TableHeaderCell align="right">Details</TableHeaderCell>
                  </tr>
                </TableHead>
                <TableBody>
                  {items.map((ev) => (
                    <TableRow key={ev.id}>
                      <TableCell monospace>#{ev.sequence_no}</TableCell>
                      <TableCell className="text-ink-muted whitespace-nowrap">
                        {formatInvoiceDate(ev.created_at, true)}
                      </TableCell>
                      <TableCell monospace>
                        {ev.actor_id !== null ? `User #${ev.actor_id}` : "System"} (
                        {ev.actor_role_snapshot})
                      </TableCell>
                      <TableCell>
                        <Badge tone={getActionTone(ev.action)}>{ev.action}</Badge>
                      </TableCell>
                      <TableCell monospace>
                        {ev.entity_type} #{ev.entity_id}
                        {ev.invoice_id !== null && (
                          <Link
                            to={`/invoices/${ev.invoice_id}`}
                            className="ml-1.5 text-matched hover:underline"
                          >
                            (Invoice #{ev.invoice_id})
                          </Link>
                        )}
                      </TableCell>
                      <TableCell
                        className="max-w-xs truncate"
                        title={ev.reason || undefined}
                      >
                        {ev.reason || "—"}
                      </TableCell>
                      <TableCell align="right">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`Inspect audit event #${ev.sequence_no}`}
                          onClick={() => setSelectedEvent(ev)}
                        >
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Inspect</span>
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <Pagination
                page={auditQuery.data.page}
                pageSize={auditQuery.data.page_size}
                total={auditQuery.data.total}
                onPageChange={(nextPage) => updateSearchParams(filterState, nextPage)}
              />
            </>
          )}
        </CardContent>
      </Card>

      <AuditEventModal
        event={selectedEvent}
        onClose={() => setSelectedEvent(null)}
      />
    </div>
  );
}
