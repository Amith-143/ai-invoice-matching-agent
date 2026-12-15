import { useEffect, useState } from "react";
import { AlertBanner, Button, Input, Label, Modal } from "@/components/ui";
import { formatInr } from "@/lib/format";
import type { InvoiceDetail, MatchingFinding } from "@/types/invoice";

export function OverrideBlockerModal({
  finding,
  isSubmitting,
  error,
  onClose,
  onConfirm,
}: {
  finding: MatchingFinding | null;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (payload: {
    matching_finding_id: number;
    reason: string;
    evidence_note: string;
  }) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [evidenceNote, setEvidenceNote] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setReason("");
    setEvidenceNote("");
    setValidationError(null);
  }, [finding?.id]);

  return (
    <Modal
      open={finding !== null}
      onClose={isSubmitting ? () => {} : onClose}
      title="Override Eligible Price Variance Blocker"
      footer={
        <>
          <Button variant="secondary" disabled={isSubmitting} onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={isSubmitting}
            onClick={() => {
              if (!finding) return;
              if (!reason.trim() || !evidenceNote.trim()) {
                setValidationError("Both override reason and evidence note are required.");
                return;
              }
              setValidationError(null);
              void onConfirm({
                matching_finding_id: finding.id,
                reason: reason.trim(),
                evidence_note: evidenceNote.trim(),
              });
            }}
          >
            Confirm Override
          </Button>
        </>
      }
    >
      {finding && (
        <div className="space-y-3 text-xs">
          <p className="text-ink-muted">
            Overriding <strong className="font-mono text-ink">{finding.finding_code}</strong>{" "}
            preserves the original finding in the audit trail while allowing matching evaluation
            to continue.
          </p>
          <div className="rounded border border-border bg-surface-muted px-3 py-2 font-mono">
            Expected: {finding.expected_value ?? "—"} · Actual: {finding.actual_value ?? "—"}
            {finding.amount_impact ? ` · Impact: ${formatInr(finding.amount_impact)}` : ""}
          </div>
          {error && (
            <AlertBanner variant="error" title="Override rejected">
              {error}
            </AlertBanner>
          )}
          <div>
            <Label htmlFor="override-reason" required>
              Override reason
            </Label>
            <textarea
              id="override-reason"
              rows={2}
              maxLength={2000}
              disabled={isSubmitting}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Explain why the price variance is acceptable..."
              className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink"
            />
          </div>
          <div>
            <Label htmlFor="override-evidence-note" required>
              Evidence / approval reference note
            </Label>
            <Input
              id="override-evidence-note"
              type="text"
              maxLength={2000}
              disabled={isSubmitting}
              value={evidenceNote}
              onChange={(e) => setEvidenceNote(e.target.value)}
              placeholder="e.g. Procurement email approval ref PROC-2026-884"
            />
          </div>
          {validationError && (
            <p role="alert" className="text-xs font-medium text-crimson">
              {validationError}
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}

export function ReprocessInvoiceModal({
  open,
  allowedModes,
  isSubmitting,
  error,
  onClose,
  onConfirm,
}: {
  open: boolean;
  allowedModes: Array<"auto" | "matching" | "extraction">;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (payload: {
    mode: "auto" | "matching" | "extraction";
    reason?: string;
  }) => Promise<void>;
}) {
  const [mode, setMode] = useState<"auto" | "matching" | "extraction">(
    allowedModes[0] ?? "auto",
  );
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (open) {
      setMode(allowedModes[0] ?? "auto");
      setReason("");
    }
    // Intentionally reset only when opening the modal, not on parent array re-allocations.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  return (
    <Modal
      open={open}
      onClose={isSubmitting ? () => {} : onClose}
      title="Reprocess Invoice"
      footer={
        <>
          <Button variant="secondary" disabled={isSubmitting} onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={isSubmitting}
            onClick={() => {
              void onConfirm({
                mode,
                reason: reason.trim() || undefined,
              });
            }}
          >
            Start Reprocessing
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-xs">
        <p className="text-ink-muted leading-5">
          Reprocessing re-runs PDF/LLM extraction or re-evaluates three-way matching rules
          against current PO/GRN masters. If re-extraction fails after a prior succeeded
          attempt, previously valid extraction data is preserved safely.
        </p>
        {error && (
          <AlertBanner variant="error" title="Reprocessing failed">
            {error}
          </AlertBanner>
        )}
        <div>
          <Label htmlFor="reprocess-mode">Reprocess mode</Label>
          <select
            id="reprocess-mode"
            disabled={isSubmitting}
            value={mode}
            onChange={(e) =>
              setMode(e.target.value as "auto" | "matching" | "extraction")
            }
            className="w-full h-9 rounded-md border border-border bg-surface px-2.5 text-sm text-ink"
          >
            {allowedModes.map((m) => (
              <option key={m} value={m}>
                {m === "matching"
                  ? "Matching rules only"
                  : m === "extraction"
                    ? "Full PDF extraction + matching"
                    : "Auto (matching or failed extraction recovery)"}
              </option>
            ))}
          </select>
        </div>
        <div>
          <Label htmlFor="reprocess-reason">Reason (optional)</Label>
          <Input
            id="reprocess-reason"
            type="text"
            maxLength={1000}
            disabled={isSubmitting}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. PO added to transactional master"
          />
        </div>
      </div>
    </Modal>
  );
}

export function DecisionModal({
  mode,
  invoice,
  isSubmitting,
  error,
  onClose,
  onConfirm,
}: {
  mode: "approve" | "reject" | null;
  invoice: InvoiceDetail;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (text: string) => Promise<void>;
}) {
  const [text, setText] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setText("");
    setValidationError(null);
  }, [mode]);

  const isApprove = mode === "approve";

  return (
    <Modal
      open={mode !== null}
      onClose={isSubmitting ? () => {} : onClose}
      title={isApprove ? "Confirm Invoice Approval" : "Confirm Invoice Rejection"}
      footer={
        <>
          <Button variant="secondary" disabled={isSubmitting} onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant={isApprove ? "primary" : "danger"}
            loading={isSubmitting}
            onClick={() => {
              if (!isApprove && !text.trim()) {
                setValidationError("Rejection reason is required.");
                return;
              }
              setValidationError(null);
              void onConfirm(text.trim());
            }}
          >
            {isApprove ? "Confirm Approval" : "Confirm Rejection"}
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-xs">
        <div className="rounded border border-border bg-surface-muted p-3 space-y-1">
          <p className="font-medium text-ink">
            Invoice:{" "}
            <span className="font-mono">
              {invoice.invoice_number_raw || `#${invoice.id}`}
            </span>
          </p>
          <p className="text-ink-muted">
            Vendor: {invoice.vendor_name ?? (invoice.vendor_id ? `#${invoice.vendor_id}` : "—")} ·
            Total:{" "}
            <span className="font-mono font-semibold text-ink">
              {formatInr(invoice.grand_total)}
            </span>
          </p>
          <p className="font-mono text-ink-muted">
            Unresolved blockers: {invoice.findings_summary.unresolved_blockers} · Overridden:{" "}
            {invoice.findings_summary.overridden_blockers} · Warnings:{" "}
            {invoice.findings_summary.warnings}
          </p>
        </div>

        <p className="text-ink-muted leading-5">
          {isApprove
            ? "Approving finalizes this invoice, commits cumulative billed quantities against the PO/GRN inside a server transaction lock, and writes an immutable audit event."
            : "Rejecting marks this invoice as terminally Rejected while preserving all extraction, matching, and duplicate history."}
        </p>

        {error && (
          <AlertBanner variant="error" title="Decision rejected by backend">
            {error}
          </AlertBanner>
        )}

        <div>
          <Label htmlFor="decision-note" required={!isApprove}>
            {isApprove ? "Approval comment (optional)" : "Rejection reason"}
          </Label>
          <textarea
            id="decision-note"
            rows={3}
            maxLength={isApprove ? 1000 : 2000}
            disabled={isSubmitting}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              if (validationError) setValidationError(null);
            }}
            placeholder={
              isApprove
                ? "Optional reviewer note..."
                : "Required explanation for rejecting this invoice..."
            }
            className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink"
          />
        </div>

        {validationError && (
          <p role="alert" className="text-xs font-medium text-crimson">
            {validationError}
          </p>
        )}
      </div>
    </Modal>
  );
}
