import { Link } from "react-router-dom";
import { Button, Modal } from "@/components/ui";
import { formatInvoiceDate } from "@/features/invoices/invoiceFormat";
import type { AuditEvent } from "@/types/invoice";

export function AuditEventModal({
  event,
  onClose,
}: {
  event: AuditEvent | null;
  onClose: () => void;
}) {
  return (
    <Modal
      open={event !== null}
      onClose={onClose}
      title={event ? `Audit Event #${event.sequence_no} (${event.action})` : "Audit Event"}
      footer={
        <Button variant="primary" onClick={onClose}>
          Close
        </Button>
      }
    >
      {event && (
        <div className="space-y-3 text-xs max-h-[70vh] overflow-y-auto pr-1">
          <div className="grid grid-cols-2 gap-2 rounded-md border border-border bg-surface-muted p-3">
            <div>
              <p className="text-ink-muted">Event ID / Seq #</p>
              <p className="font-mono font-medium text-ink">
                id #{event.id} · seq #{event.sequence_no}
              </p>
            </div>
            <div>
              <p className="text-ink-muted">Timestamp</p>
              <p className="font-medium text-ink">
                {formatInvoiceDate(event.created_at, true)}
              </p>
            </div>
            <div>
              <p className="text-ink-muted">Actor</p>
              <p className="font-mono text-ink">
                {event.actor_id !== null ? `User #${event.actor_id}` : "System"} (
                {event.actor_role_snapshot})
              </p>
            </div>
            <div>
              <p className="text-ink-muted">Resource</p>
              <p className="font-mono text-ink">
                {event.entity_type} #{event.entity_id}
                {event.invoice_id !== null && (
                  <>
                    {" "}
                    ·{" "}
                    <Link
                      to={`/invoices/${event.invoice_id}`}
                      onClick={onClose}
                      className="text-matched hover:underline"
                    >
                      Invoice #{event.invoice_id}
                    </Link>
                  </>
                )}
              </p>
            </div>
          </div>

          {event.reason && (
            <div className="space-y-1">
              <p className="font-semibold text-ink">Reason / Note</p>
              <p className="rounded border border-border bg-surface px-2.5 py-2 text-ink">
                {event.reason}
              </p>
            </div>
          )}

          <div className="space-y-1">
            <p className="font-semibold text-ink">SHA-256 Chain Metadata</p>
            <div className="rounded border border-border bg-surface-muted p-2.5 font-mono text-[11px] break-all space-y-1 text-ink-muted">
              <p>
                <span className="font-semibold text-ink">prev_hash:</span>{" "}
                {event.prev_hash}
              </p>
              <p>
                <span className="font-semibold text-ink">event_hash:</span>{" "}
                {event.event_hash}
              </p>
            </div>
          </div>

          {event.before_json && (
            <div className="space-y-1">
              <p className="font-semibold text-ink">Before Snapshot</p>
              <pre className="max-h-36 overflow-auto rounded border border-border bg-surface-muted p-2 font-mono text-[11px] text-ink">
                {JSON.stringify(event.before_json, null, 2)}
              </pre>
            </div>
          )}

          {event.after_json && (
            <div className="space-y-1">
              <p className="font-semibold text-ink">After Snapshot</p>
              <pre className="max-h-36 overflow-auto rounded border border-border bg-surface-muted p-2 font-mono text-[11px] text-ink">
                {JSON.stringify(event.after_json, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
