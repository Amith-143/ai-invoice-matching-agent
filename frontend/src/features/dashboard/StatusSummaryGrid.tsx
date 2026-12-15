import { Link } from "react-router-dom";
import { Layers } from "lucide-react";
import { Badge, Skeleton, StatusBadge } from "@/components/ui";
import { type InvoiceStatus } from "@/types/domain";

export interface StatusCountItem {
  status: InvoiceStatus;
  count: number | undefined;
  isLoading: boolean;
  isError: boolean;
}

export function StatusSummaryGrid({
  totalCount,
  isTotalLoading,
  isTotalError,
  statusCounts,
}: {
  totalCount: number | undefined;
  isTotalLoading: boolean;
  isTotalError: boolean;
  statusCounts: StatusCountItem[];
}) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
      <Link
        to="/invoices"
        className="group rounded-lg border border-border bg-surface p-3.5 transition-colors hover:border-slate-400 hover:bg-surface-muted"
      >
        <div className="flex items-center justify-between gap-2">
          <Badge tone="slate" icon={<Layers className="h-3.5 w-3.5" />}>
            Total Invoices
          </Badge>
        </div>
        <div className="mt-3">
          {isTotalLoading ? (
            <Skeleton className="h-7 w-14" />
          ) : (
            <p className="font-mono text-2xl font-semibold tabular-nums text-ink">
              {isTotalError || totalCount === undefined ? "—" : totalCount}
            </p>
          )}
        </div>
      </Link>

      {statusCounts.map((entry) => (
        <Link
          key={entry.status}
          to={`/invoices?status=${encodeURIComponent(entry.status)}`}
          className="group rounded-lg border border-border bg-surface p-3.5 transition-colors hover:border-slate-400 hover:bg-surface-muted"
        >
          <div className="flex items-center justify-between gap-2">
            <StatusBadge status={entry.status} />
          </div>
          <div className="mt-3">
            {entry.isLoading ? (
              <Skeleton className="h-7 w-12" />
            ) : (
              <p className="font-mono text-2xl font-semibold tabular-nums text-ink">
                {entry.isError || entry.count === undefined ? "—" : entry.count}
              </p>
            )}
          </div>
        </Link>
      ))}
    </div>
  );
}
