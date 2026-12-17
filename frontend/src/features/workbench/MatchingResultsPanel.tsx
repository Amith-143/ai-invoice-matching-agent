import { CheckCircle2, Info, ShieldAlert } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  SeverityBadge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from "@/components/ui";
import { formatInvoiceDate } from "@/features/invoices/invoiceFormat";
import { formatDecimalString, formatInr } from "@/lib/format";
import type { InvoiceDetail, MatchingFinding } from "@/types/invoice";
import {
  isPriceVarianceOverridable,
  type WorkbenchPermissions,
} from "./permissions";

function groupFindings(findings: MatchingFinding[]) {
  const blockers = findings.filter((f) => f.severity === "Blocker");
  const warnings = findings.filter((f) => f.severity === "Warning");
  const info = findings.filter((f) => f.severity !== "Blocker" && f.severity !== "Warning");
  return { blockers, warnings, info };
}

function FindingCard({
  finding,
  permissions,
  onOpenOverride,
}: {
  finding: MatchingFinding;
  permissions: WorkbenchPermissions;
  onOpenOverride: (finding: MatchingFinding) => void;
}) {
  const canOverride = isPriceVarianceOverridable(finding, permissions);

  return (
    <div className="rounded-md border border-border bg-surface p-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge
            severity={
              finding.severity === "Blocker" ||
              finding.severity === "Warning" ||
              finding.severity === "Info"
                ? finding.severity
                : "Info"
            }
          />
          <span className="font-mono text-xs font-semibold text-ink">
            {finding.finding_code}
          </span>
          {finding.is_overridden && (
            <Badge tone="matched" icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
              Overridden
            </Badge>
          )}
          {finding.severity === "Blocker" && !finding.is_overridden && (
            <Badge
              tone={
                finding.finding_code === "PRICE_VARIANCE" && finding.is_overridable
                  ? "amber"
                  : "slate"
              }
            >
              {finding.finding_code === "PRICE_VARIANCE" && finding.is_overridable
                ? "Overridable with evidence"
                : "Non-overridable"}
            </Badge>
          )}
        </div>

        {canOverride && (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => onOpenOverride(finding)}
          >
            <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Override Blocker</span>
          </Button>
        )}
      </div>

      <p className="text-xs leading-5 text-ink">{finding.explanation}</p>

      {(finding.expected_value !== null ||
        finding.actual_value !== null ||
        finding.amount_impact !== null) && (
        <div className="flex flex-wrap gap-4 rounded bg-surface-muted px-2.5 py-1.5 text-xs font-mono tabular-nums text-ink-muted">
          {finding.expected_value !== null && (
            <span>
              Expected: <strong className="text-ink">{finding.expected_value}</strong>
            </span>
          )}
          {finding.actual_value !== null && (
            <span>
              Actual: <strong className="text-ink">{finding.actual_value}</strong>
            </span>
          )}
          {finding.amount_impact !== null && (
            <span>
              Impact:{" "}
              <strong className="text-ink">{formatInr(finding.amount_impact)}</strong>
            </span>
          )}
        </div>
      )}

      {finding.override && (
        <div className="rounded border border-matched-border bg-matched-bg px-3 py-2 text-xs space-y-1">
          <p className="font-semibold text-matched">
            Reviewer #{finding.override.reviewer_id} override ·{" "}
            {formatInvoiceDate(finding.override.created_at, true)}
          </p>
          <p className="text-ink">Reason: {finding.override.reason}</p>
          <p className="text-ink-muted">Evidence: {finding.override.evidence_note}</p>
        </div>
      )}
    </div>
  );
}

export function MatchingResultsPanel({
  invoice,
  permissions,
  onOpenOverride,
}: {
  invoice: InvoiceDetail;
  permissions: WorkbenchPermissions;
  onOpenOverride: (finding: MatchingFinding) => void;
}) {
  const findings = invoice.current_matching_run?.findings ?? [];
  const { blockers, warnings, info } = groupFindings(findings);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Tax & Three-Way Header Snapshot</CardTitle>
          {invoice.current_matching_run && (
            <span className="font-mono text-xs text-ink-muted">
              Rules {invoice.current_matching_run.rules_version}
            </span>
          )}
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-3 sm:grid-cols-3 text-xs">
          <div>
            <p className="text-ink-muted">PO Reference</p>
            <p className="mt-0.5 font-mono font-medium text-ink">
              {invoice.po_ref_raw || "—"}
              {invoice.po_id !== null ? ` (PO #${invoice.po_id})` : ""}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">Supplier GSTIN</p>
            <p className="mt-0.5 font-mono text-ink">
              {invoice.supplier_gstin_raw || "—"}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">Buyer GSTIN</p>
            <p className="mt-0.5 font-mono text-ink">
              {invoice.buyer_gstin_raw || "—"}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">Place of Supply / Tax Type</p>
            <p className="mt-0.5 font-medium text-ink">
              {invoice.place_of_supply || "—"} · {invoice.tax_type || "—"}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">Taxable Value</p>
            <p className="mt-0.5 font-mono tabular-nums text-ink">
              {formatInr(invoice.taxable_value)}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">CGST / SGST / IGST</p>
            <p className="mt-0.5 font-mono tabular-nums text-ink">
              {formatInr(invoice.cgst_amount)} / {formatInr(invoice.sgst_amount)} /{" "}
              {formatInr(invoice.igst_amount)}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">Round-off</p>
            <p className="mt-0.5 font-mono tabular-nums text-ink">
              {formatInr(invoice.round_off_amount)}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">Grand Total</p>
            <p className="mt-0.5 font-mono font-semibold tabular-nums text-ink">
              {formatInr(invoice.grand_total)}
            </p>
          </div>
        </CardContent>
      </Card>

      {invoice.linked_po_summary && (
        <Card>
          <CardHeader>
            <CardTitle>
              Linked Purchase Order &amp; GRNs —{" "}
              <span className="font-mono">{invoice.linked_po_summary.po_number}</span>
            </CardTitle>
            <Badge
              tone={
                (invoice.linked_grns?.length ?? 0) > 0 ? "emerald" : "crimson"
              }
            >
              {(invoice.linked_grns?.length ?? 0) > 0
                ? `${invoice.linked_grns?.length} GRN(s) Available`
                : "No GRNs Recorded"}
            </Badge>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-3 rounded-md border border-border bg-surface-muted p-2.5 sm:grid-cols-4">
              <div>
                <p className="text-ink-muted">PO Delivery Status</p>
                <p className="font-semibold text-ink">
                  {invoice.linked_po_summary.delivery_status}
                </p>
              </div>
              <div>
                <p className="text-ink-muted">PO Ordered Qty</p>
                <p className="font-mono font-semibold text-ink">
                  {invoice.linked_po_summary.total_ordered_qty}
                </p>
              </div>
              <div>
                <p className="text-ink-muted">GRN Accepted Qty</p>
                <p className="font-mono font-semibold text-emerald">
                  {invoice.linked_po_summary.total_accepted_qty}
                </p>
              </div>
              <div>
                <p className="text-ink-muted">GRN Rejected Qty</p>
                <p className="font-mono font-semibold text-crimson">
                  {invoice.linked_po_summary.total_rejected_qty}
                </p>
              </div>
            </div>

            {(invoice.linked_grns?.length ?? 0) === 0 ? (
              <p className="text-crimson">
                No Goods Received Notes submitted yet for this PO. Three-way matching
                keeps Missing GRN active until a Receiver submits a GRN.
              </p>
            ) : (
              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>GRN Number</TableHeaderCell>
                    <TableHeaderCell>Received Date</TableHeaderCell>
                    <TableHeaderCell>Received</TableHeaderCell>
                    <TableHeaderCell>Accepted</TableHeaderCell>
                    <TableHeaderCell>Rejected</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {invoice.linked_grns!.map((grn) => (
                    <TableRow key={grn.id}>
                      <TableCell className="font-mono font-semibold">
                        {grn.grn_number}
                      </TableCell>
                      <TableCell>{grn.received_date}</TableCell>
                      <TableCell className="font-mono">
                        {grn.total_received_qty}
                      </TableCell>
                      <TableCell className="font-mono text-emerald">
                        {grn.total_accepted_qty}
                      </TableCell>
                      <TableCell className="font-mono text-crimson">
                        {grn.total_rejected_qty}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Active Invoice Lines</CardTitle>
          <span className="font-mono text-xs tabular-nums text-ink-muted">
            {invoice.lines.length} active · {invoice.all_line_versions_count} total version rows
          </span>
        </CardHeader>
        <CardContent className="p-0">
          {invoice.lines.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No extracted line items"
                description="Line items appear once extraction produces active invoice lines."
              />
            </div>
          ) : (
            <Table aria-label="Active invoice line items">
              <TableHead>
                <tr>
                  <TableHeaderCell>#</TableHeaderCell>
                  <TableHeaderCell>Item</TableHeaderCell>
                  <TableHeaderCell>HSN</TableHeaderCell>
                  <TableHeaderCell align="right">Qty</TableHeaderCell>
                  <TableHeaderCell align="right">Unit Price</TableHeaderCell>
                  <TableHeaderCell align="right">GST %</TableHeaderCell>
                  <TableHeaderCell align="right">Line Total</TableHeaderCell>
                  <TableHeaderCell>PO Binding</TableHeaderCell>
                </tr>
              </TableHead>
              <TableBody>
                {invoice.lines.map((line) => (
                  <TableRow key={line.id}>
                    <TableCell monospace>{line.line_no}</TableCell>
                    <TableCell>
                      <p className="font-medium text-ink">{line.item_name}</p>
                      <p className="font-mono text-[11px] text-ink-muted">
                        {line.line_type}
                        {line.item_code ? ` · ${line.item_code}` : ""}
                        {line.is_human_corrected ? " · Human Corrected" : ""}
                      </p>
                    </TableCell>
                    <TableCell monospace>{line.hsn_code || "—"}</TableCell>
                    <TableCell align="right" monospace>
                      {formatDecimalString(line.qty, 4)}
                    </TableCell>
                    <TableCell align="right" monospace>
                      {formatDecimalString(line.unit_price, 4)}
                    </TableCell>
                    <TableCell align="right" monospace>
                      {line.gst_rate !== null ? `${line.gst_rate}%` : "—"}
                    </TableCell>
                    <TableCell align="right" monospace>
                      {formatInr(line.line_total)}
                    </TableCell>
                    <TableCell monospace>
                      {line.matched_po_line_id !== null
                        ? `PO Line #${line.matched_po_line_id}`
                        : "Unlinked"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Deterministic Matching Findings</CardTitle>
          <span className="font-mono text-xs tabular-nums text-ink-muted">
            {findings.length} finding(s)
          </span>
        </CardHeader>
        <CardContent className="space-y-4">
          {findings.length === 0 ? (
            <div className="flex items-start gap-2 rounded-md border border-emerald-border bg-emerald-bg px-3.5 py-2.5 text-xs text-emerald-950">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
              <p>
                Zero matching discrepancies recorded for the active run.
                {invoice.is_preliminary &&
                  " Extraction/grounding uncertainty remains preliminary until verified."}
              </p>
            </div>
          ) : (
            <>
              {blockers.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-xs font-semibold text-crimson">
                    Blockers ({blockers.length})
                  </h3>
                  {blockers.map((f) => (
                    <FindingCard
                      key={f.id}
                      finding={f}
                      permissions={permissions}
                      onOpenOverride={onOpenOverride}
                    />
                  ))}
                </div>
              )}

              {warnings.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-xs font-semibold text-amber">
                    Warnings ({warnings.length})
                  </h3>
                  {warnings.map((f) => (
                    <FindingCard
                      key={f.id}
                      finding={f}
                      permissions={permissions}
                      onOpenOverride={onOpenOverride}
                    />
                  ))}
                </div>
              )}

              {info.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-xs font-semibold text-ink-muted">
                    Informational ({info.length})
                  </h3>
                  {info.map((f) => (
                    <FindingCard
                      key={f.id}
                      finding={f}
                      permissions={permissions}
                      onOpenOverride={onOpenOverride}
                    />
                  ))}
                </div>
              )}
            </>
          )}

          <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3 py-2 text-xs text-ink-muted">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-matched" aria-hidden="true" />
            <p className="leading-5">
              Three-way PO and GRN comparisons are computed server-side by the Python rules
              engine. Missing PO, missing GRN, absent PO items, cumulative quantity
              overbilling, arithmetic errors, GST mismatches, invalid GSTIN, and confirmed
              duplicates are non-overridable.
            </p>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
