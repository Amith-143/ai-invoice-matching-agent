import { CheckCircle2, FileSearch, HelpCircle, ShieldCheck, XCircle } from "lucide-react";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, type BadgeTone } from "@/components/ui";
import { formatInvoiceDate } from "@/features/invoices/invoiceFormat";
import type {
  FieldCorrectionHistory,
  FieldEvidence,
  LineCandidateMatches,
} from "@/types/invoice";
import type { WorkbenchPermissions } from "./permissions";

const GROUNDING_META: Record<
  string,
  { tone: BadgeTone; label: string; Icon: typeof CheckCircle2 }
> = {
  Verified: { tone: "emerald", label: "Verified", Icon: CheckCircle2 },
  HumanConfirmed: { tone: "matched", label: "Human Confirmed", Icon: ShieldCheck },
  Failed: { tone: "crimson", label: "Unverified / Failed", Icon: XCircle },
  Missing: { tone: "amber", label: "Missing Evidence", Icon: HelpCircle },
};

function renderGroundingBadge(status: string) {
  const { tone, label, Icon } = GROUNDING_META[status] ?? {
    tone: "slate" as const,
    label: status,
    Icon: HelpCircle,
  };
  return (
    <Badge tone={tone} icon={<Icon className="h-3.5 w-3.5" />}>
      {label}
    </Badge>
  );
}

export function EvidenceGroundingPanel({
  evidence,
  lineCandidates,
  correctionHistory,
  permissions,
  onJumpToPage,
  onStagePoLineBinding,
}: {
  evidence: FieldEvidence[];
  lineCandidates: LineCandidateMatches[];
  correctionHistory: FieldCorrectionHistory[];
  permissions: WorkbenchPermissions;
  onJumpToPage: (page: number) => void;
  onStagePoLineBinding: (lineNo: number, poLineId: number) => void;
}) {
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-1.5">
            <FileSearch className="h-4 w-4 text-matched" aria-hidden="true" />
            <span>Field Evidence Grounding</span>
          </CardTitle>
          <span className="text-xs font-mono tabular-nums text-ink-muted">
            {evidence.length} field(s)
          </span>
        </CardHeader>
        <CardContent>
          {evidence.length === 0 ? (
            <EmptyState
              title="No field evidence recorded"
              description="Extraction evidence has not been generated for this invoice."
            />
          ) : (
            <div className="divide-y divide-border">
              {evidence.map((ev) => (
                <div key={ev.id} className="py-3 first:pt-0 last:pb-0 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-ink">
                      {ev.field_path}
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {renderGroundingBadge(ev.grounding_status)}
                      {ev.is_human_corrected && (
                        <Badge tone="matched">Human Corrected</Badge>
                      )}
                      {ev.page_number !== null && (
                        <button
                          type="button"
                          onClick={() => onJumpToPage(ev.page_number!)}
                          className="rounded border border-border bg-surface-muted px-2 py-0.5 font-mono text-xs text-matched hover:border-matched cursor-pointer"
                        >
                          Page {ev.page_number}
                        </button>
                      )}
                      {ev.confidence_score !== null && (
                        <span className="font-mono text-xs tabular-nums text-ink-muted">
                          conf {ev.confidence_score}
                        </span>
                      )}
                    </div>
                  </div>

                  <p className="text-sm font-medium text-ink font-mono break-all">
                    {ev.extracted_value ?? "—"}
                  </p>

                  {ev.corrected_from_value !== null && (
                    <p className="text-xs text-ink-muted">
                      Original extracted value:{" "}
                      <span className="font-mono line-through">
                        {ev.corrected_from_value}
                      </span>
                    </p>
                  )}

                  {ev.supporting_quote ? (
                    <blockquote className="rounded border border-border bg-surface-muted px-2.5 py-1.5 font-mono text-xs text-ink-muted">
                      “{ev.supporting_quote}”
                    </blockquote>
                  ) : (
                    <p className="text-xs text-ink-muted italic">
                      No supporting PDF text snippet stored.
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {lineCandidates.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>PO Line Identity & RapidFuzz Candidates</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {lineCandidates.map((lc) => (
              <div key={lc.line_no} className="rounded-md border border-border p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-ink">
                    Line #{lc.line_no}: {lc.item_name}
                  </p>
                  <div className="flex items-center gap-1.5">
                    <Badge tone={lc.matched_po_line_id ? "emerald" : "amber"}>
                      {lc.identity_status}
                    </Badge>
                    {lc.is_human_confirmed_match && (
                      <Badge tone="matched">Human Confirmed PO #{lc.matched_po_line_id}</Badge>
                    )}
                  </div>
                </div>

                {lc.candidates.length === 0 ? (
                  <p className="text-xs text-ink-muted">
                    No candidate PO lines suggested above similarity threshold.
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {lc.candidates.map((cand) => {
                      const isBound = lc.matched_po_line_id === cand.po_line_id;
                      return (
                        <div
                          key={cand.po_line_id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded bg-surface-muted px-2.5 py-1.5 text-xs"
                        >
                          <div className="min-w-0">
                            <span className="font-mono font-semibold text-ink">
                              PO Line #{cand.po_line_id}
                            </span>{" "}
                            · <span>{cand.item_name}</span>
                            {cand.item_code && (
                              <span className="ml-1.5 font-mono text-ink-muted">
                                [{cand.item_code}]
                              </span>
                            )}
                            <span className="ml-1.5 font-mono text-ink-muted">
                              HSN {cand.hsn_code} · {cand.similarity_score}% match
                            </span>
                          </div>

                          {permissions.canEditCorrections && (
                            <Button
                              size="sm"
                              variant={isBound ? "primary" : "secondary"}
                              disabled={isBound && lc.is_human_confirmed_match}
                              onClick={() =>
                                onStagePoLineBinding(lc.line_no, cand.po_line_id)
                              }
                            >
                              {isBound && lc.is_human_confirmed_match
                                ? "Confirmed"
                                : "Confirm Match"}
                            </Button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {correctionHistory.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Correction History</CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-border">
            {correctionHistory.map((item) => (
              <div key={item.id} className="py-2.5 first:pt-0 last:pb-0 text-xs space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-ink">
                    {item.field_path}
                  </span>
                  <span className="text-ink-muted">
                    Reviewer #{item.corrected_by} · {formatInvoiceDate(item.created_at, true)}
                  </span>
                </div>
                <p className="font-mono text-ink">
                  <span className="text-ink-muted line-through">
                    {item.previous_value ?? "—"}
                  </span>{" "}
                  → <span className="font-semibold">{item.new_value ?? "—"}</span>
                </p>
                {item.reason && <p className="text-ink-muted">Reason: {item.reason}</p>}
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
