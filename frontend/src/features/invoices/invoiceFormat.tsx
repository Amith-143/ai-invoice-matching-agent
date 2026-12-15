import { Badge, StatusBadge } from "@/components/ui";
import { INVOICE_STATUSES, type InvoiceStatus } from "@/types/domain";

const DATE_FMT = new Intl.DateTimeFormat("en-IN", {
  day: "2-digit",
  month: "short",
  year: "numeric",
});

const DATETIME_FMT = new Intl.DateTimeFormat("en-IN", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export function isInvoiceStatus(value: string): value is InvoiceStatus {
  return (INVOICE_STATUSES as readonly string[]).includes(value);
}

export function InvoiceStatusBadge({ status }: { status: string }) {
  if (isInvoiceStatus(status)) {
    return <StatusBadge status={status} />;
  }
  return <Badge tone="slate">{status}</Badge>;
}

export function isPositiveIntString(raw: string): boolean {
  return /^\d+$/.test(raw) && Number(raw) >= 1;
}

export function parsePositiveInt(
  raw: string | null,
  fallback: number,
  max?: number,
): number {
  if (!raw || !isPositiveIntString(raw)) {
    return fallback;
  }
  const parsed = Number(raw);
  return max !== undefined ? Math.min(parsed, max) : parsed;
}

export function formatInvoiceDate(
  value: string | null | undefined,
  withTime = false,
): string {
  if (!value) {
    return "—";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return withTime ? DATETIME_FMT.format(parsed) : DATE_FMT.format(parsed);
}
