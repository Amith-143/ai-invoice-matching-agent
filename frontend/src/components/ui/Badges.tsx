import type { ReactNode } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  Copy,
  FileCheck2,
  Flag,
  Info,
  Loader2,
  OctagonAlert,
  XCircle,
} from "lucide-react";
import type { FindingSeverity, InvoiceStatus } from "@/types/domain";

export type BadgeTone = "crimson" | "amber" | "matched" | "emerald" | "slate";

const TONE_CLASSES: Record<BadgeTone, string> = {
  crimson: "bg-crimson-bg text-crimson border-crimson-border",
  amber: "bg-amber-bg text-amber border-amber-border",
  matched: "bg-matched-bg text-matched border-matched-border",
  emerald: "bg-emerald-bg text-emerald border-emerald-border",
  slate: "bg-slate-state-bg text-slate-state border-slate-state-border",
};

export interface BadgeProps {
  tone?: BadgeTone;
  icon?: ReactNode;
  children: ReactNode;
  className?: string;
}

export function Badge({ tone = "slate", icon, children, className = "" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-medium leading-4 whitespace-nowrap ${TONE_CLASSES[tone]} ${className}`}
    >
      {icon && <span className="shrink-0" aria-hidden="true">{icon}</span>}
      <span>{children}</span>
    </span>
  );
}

const STATUS_META: Record<InvoiceStatus, { tone: BadgeTone; icon: ReactNode }> = {
  Uploaded: { tone: "slate", icon: <Clock className="h-3.5 w-3.5" /> },
  Extracting: { tone: "slate", icon: <Loader2 className="h-3.5 w-3.5 animate-spin" /> },
  "Extraction Failed": { tone: "crimson", icon: <XCircle className="h-3.5 w-3.5" /> },
  "Needs Review": { tone: "amber", icon: <AlertTriangle className="h-3.5 w-3.5" /> },
  Flagged: { tone: "crimson", icon: <Flag className="h-3.5 w-3.5" /> },
  Matched: { tone: "matched", icon: <FileCheck2 className="h-3.5 w-3.5" /> },
  Approved: { tone: "emerald", icon: <CheckCircle2 className="h-3.5 w-3.5" /> },
  Rejected: { tone: "crimson", icon: <Ban className="h-3.5 w-3.5" /> },
  Duplicate: { tone: "amber", icon: <Copy className="h-3.5 w-3.5" /> },
};

export function StatusBadge({ status }: { status: InvoiceStatus }) {
  const meta = STATUS_META[status];
  return (
    <Badge tone={meta.tone} icon={meta.icon}>
      {status}
    </Badge>
  );
}

const SEVERITY_META: Record<FindingSeverity, { tone: BadgeTone; icon: ReactNode }> = {
  Blocker: { tone: "crimson", icon: <OctagonAlert className="h-3.5 w-3.5" /> },
  Warning: { tone: "amber", icon: <AlertTriangle className="h-3.5 w-3.5" /> },
  Info: { tone: "slate", icon: <Info className="h-3.5 w-3.5" /> },
};

export function SeverityBadge({ severity }: { severity: FindingSeverity }) {
  const meta = SEVERITY_META[severity];
  return (
    <Badge tone={meta.tone} icon={meta.icon}>
      {severity}
    </Badge>
  );
}
