import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  FileWarning,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { AlertBanner, Badge, Button, Card, CardContent } from "@/components/ui";
import {
  formatInvoiceDate,
  InvoiceStatusBadge,
} from "@/features/invoices/invoiceFormat";
import { formatInr } from "@/lib/format";
import type {
  ExtractionAttempt,
  FieldEvidence,
  InvoiceDetail,
} from "@/types/invoice";
import type { WorkbenchPermissions } from "./permissions";

function summarizeEvidenceStats(evidence: FieldEvidence[]): {
  unverifiedCount: number;
  confidenceRangePct: string | null;
} {
  let unverifiedCount = 0;
  let confCount = 0;
  let confMin = Infinity;
  let confMax = -Infinity;

  for (const ev of evidence) {
    if (ev.grounding_status === "Failed" || ev.grounding_status === "Missing") {
      unverifiedCount += 1;
    }

    if (ev.confidence_score !== null && ev.confidence_score !== "") {
      const parsed = Number(ev.confidence_score);
      if (Number.isFinite(parsed)) {
        confCount += 1;
        if (parsed < confMin) confMin = parsed;
        if (parsed > confMax) confMax = parsed;
      }
    }
  }

  const confidenceRangePct =
    confCount === 0
      ? null
      : confMin === confMax
        ? `${Math.round(confMin * 100)}%`
        : `${Math.round(confMin * 100)}–${Math.round(confMax * 100)}%`;

  return { unverifiedCount, confidenceRangePct };
}

export function InvoiceHeaderSummary({
  invoice,
  latestAttempt,
  evidence,
  permissions,
  isRefreshing,
  isActionBusy,
  policyAssistantOpen,
  onTogglePolicyAssistant,
  onRefresh,
  onOpenReprocess,
  onOpenApprove,
  onOpenReject,
}: {
  invoice: InvoiceDetail;
  latestAttempt: ExtractionAttempt | null;
  evidence: FieldEvidence[];
  permissions: WorkbenchPermissions;
  isRefreshing: boolean;
  isActionBusy: boolean;
  policyAssistantOpen: boolean;
  onTogglePolicyAssistant: () => void;
  onRefresh: () => void;
  onOpenReprocess: () => void;
  onOpenApprove: () => void;
  onOpenReject: () => void;
}) {
  const invoiceNumber =
    invoice.invoice_number_raw || invoice.normalized_invoice_number || `Invoice #${invoice.id}`;
  const vendorLabel =
    invoice.vendor_name ??
    (invoice.vendor_id !== null ? `Vendor #${invoice.vendor_id}` : "Unresolved vendor");
  const evStats = summarizeEvidenceStats(evidence);
  const { findings_summary: summary, duplicate_info: dup } = invoice;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <Link
            to="/invoices"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-matched hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Invoice Queue</span>
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-lg font-semibold tracking-tight text-ink font-mono">
              {invoiceNumber}
            </h1>
            <InvoiceStatusBadge status={invoice.status} />
            {invoice.is_preliminary && (
              <Badge tone="amber" icon={<AlertTriangle className="h-3.5 w-3.5" />}>
                Preliminary (Uncertain Extraction)
              </Badge>
            )}
          </div>
          <p className="text-xs text-ink-muted">
            Invoice ID <span className="font-mono">#{invoice.id}</span> · Uploaded by User{" "}
            <span className="font-mono">#{invoice.uploaded_by}</span> · Document{" "}
            <span className="font-mono">{invoice.document.original_filename}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={isRefreshing}
            disabled={isActionBusy}
            onClick={onRefresh}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </Button>

          <Button
            id="policy-assistant-trigger"
            type="button"
            variant="secondary"
            size="sm"
            aria-expanded={policyAssistantOpen}
            aria-controls="policy-assistant-drawer"
            onClick={onTogglePolicyAssistant}
          >
            <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Policy Assistant</span>
          </Button>

          {permissions.canReprocess && (
            <Button
              variant="secondary"
              size="sm"
              disabled={isActionBusy}
              onClick={onOpenReprocess}
            >
              Reprocess
            </Button>
          )}

          {permissions.canReject && (
            <Button
              variant="danger"
              size="sm"
              disabled={isActionBusy}
              onClick={onOpenReject}
            >
              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Reject</span>
            </Button>
          )}

          {permissions.isReviewer && !permissions.isTerminal && (
            <Button
              variant="primary"
              size="sm"
              disabled={!permissions.canApprove || isActionBusy}
              title={permissions.approvalBlockReason ?? undefined}
              onClick={onOpenApprove}
            >
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Approve Invoice</span>
            </Button>
          )}
        </div>
      </div>

      {(dup.is_duplicate_status ||
        dup.confirmed_duplicate_of_invoice_id !== null ||
        dup.possible_duplicate_invoice_ids.length > 0) && (
        <AlertBanner
          variant={dup.confirmed_duplicate_of_invoice_id !== null ? "error" : "warning"}
          title={
            dup.confirmed_duplicate_of_invoice_id !== null
              ? "Confirmed duplicate invoice"
              : "Possible duplicate detected"
          }
        >
          {dup.confirmed_duplicate_of_invoice_id !== null && (
            <span>
              Duplicates existing{" "}
              <Link
                to={`/invoices/${dup.confirmed_duplicate_of_invoice_id}`}
                className="font-medium underline"
              >
                Invoice #{dup.confirmed_duplicate_of_invoice_id}
              </Link>
              . Non-overridable duplicate invoices cannot be approved.{" "}
            </span>
          )}
          {dup.possible_duplicate_invoice_ids.length > 0 && (
            <span>
              Near-duplicate candidates:{" "}
              {dup.possible_duplicate_invoice_ids.map((dupId, idx) => (
                <span key={dupId}>
                  {idx > 0 ? ", " : ""}
                  <Link to={`/invoices/${dupId}`} className="font-medium underline">
                    #{dupId}
                  </Link>
                </span>
              ))}
              .
            </span>
          )}
        </AlertBanner>
      )}

      {permissions.isTerminal && (
        <AlertBanner
          variant={invoice.status === "Approved" ? "success" : "info"}
          title={`Terminal status: ${invoice.status}`}
        >
          {invoice.status === "Approved" && invoice.approved_at
            ? `Approved on ${formatInvoiceDate(invoice.approved_at, true)} by Reviewer #${invoice.approved_by}.`
            : invoice.status === "Rejected" && invoice.rejected_at
              ? `Rejected on ${formatInvoiceDate(invoice.rejected_at, true)} by Reviewer #${invoice.rejected_by}. Reason: ${invoice.rejection_reason ?? "—"}`
              : "This record is finalized and read-only."}
        </AlertBanner>
      )}

      {!permissions.isTerminal && permissions.approvalBlockReason && (
        <AlertBanner
          variant={permissions.isReviewer && !permissions.isOwnUpload ? "warning" : "info"}
          title={
            permissions.reviewerActionBlockReason
              ? "Review action restrictions"
              : "Approval currently blocked"
          }
        >
          {permissions.approvalBlockReason}
        </AlertBanner>
      )}

      <Card>
        <CardContent className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
          <div>
            <p className="text-xs text-ink-muted">Vendor / Supplier</p>
            <p className="mt-0.5 text-sm font-medium text-ink truncate" title={vendorLabel}>
              {vendorLabel}
            </p>
          </div>
          <div>
            <p className="text-xs text-ink-muted">Invoice Date</p>
            <p className="mt-0.5 text-sm font-medium text-ink">
              {formatInvoiceDate(invoice.invoice_date)}
            </p>
          </div>
          <div>
            <p className="text-xs text-ink-muted">Uploaded</p>
            <p className="mt-0.5 text-sm font-medium text-ink">
              {formatInvoiceDate(invoice.created_at, true)}
            </p>
          </div>
          <div>
            <p className="text-xs text-ink-muted">Grand Total</p>
            <p className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-ink">
              {formatInr(invoice.grand_total)}
            </p>
          </div>
          <div>
            <p className="text-xs text-ink-muted">Extraction</p>
            <p className="mt-0.5 text-sm font-medium text-ink">
              {latestAttempt
                ? `Attempt #${latestAttempt.attempt_no} · ${latestAttempt.status}`
                : "Not available"}
            </p>
            {evStats.confidenceRangePct && (
              <p className="text-xs text-ink-muted font-mono">
                Confidence: {evStats.confidenceRangePct}
              </p>
            )}
          </div>
          <div>
            <p className="text-xs text-ink-muted">Matching Run</p>
            <p className="mt-0.5 text-sm font-medium text-ink">
              {invoice.current_matching_run
                ? `v${invoice.current_matching_run.version_no} · ${invoice.current_matching_run.resulting_status}`
                : "Pending"}
            </p>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        {(
          [
            ["Unresolved Blockers", summary.unresolved_blockers, "text-crimson", false],
            ["Overridden Blockers", summary.overridden_blockers, "text-matched", false],
            ["Warnings", summary.warnings, "text-amber", false],
            ["Info Findings", summary.info, "text-ink", false],
            ["Evidence Unverified", evStats.unverifiedCount, "text-ink", true],
          ] as const
        ).map(([label, value, valueClass, withWarningIcon]) => (
          <div key={label} className="rounded-lg border border-border bg-surface px-3.5 py-2.5">
            <p className="text-xs text-ink-muted flex items-center gap-1">
              {withWarningIcon && <FileWarning className="h-3.5 w-3.5" aria-hidden="true" />}
              <span>{label}</span>
            </p>
            <p className={`mt-1 font-mono text-xl font-semibold tabular-nums ${valueClass}`}>
              {value}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
