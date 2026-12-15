import { useEffect, useState, type FormEvent } from "react";
import { Save } from "lucide-react";
import {
  AlertBanner,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
} from "@/components/ui";
import type {
  ApplyCorrectionsPayload,
  FieldEvidence,
  InvoiceDetail,
  InvoiceLine,
} from "@/types/invoice";
import type { WorkbenchPermissions } from "./permissions";

const HEADER_FIELD_OPTIONS: Array<{ path: string; label: string }> = [
  { path: "header.supplier_name", label: "Supplier Name" },
  { path: "header.supplier_gstin", label: "Supplier GSTIN" },
  { path: "header.buyer_gstin", label: "Buyer GSTIN" },
  { path: "header.invoice_number", label: "Invoice Number" },
  { path: "header.invoice_date", label: "Invoice Date (YYYY-MM-DD)" },
  { path: "header.supply_date", label: "Supply Date (YYYY-MM-DD)" },
  { path: "header.po_reference", label: "PO Reference" },
  { path: "header.place_of_supply", label: "Place of Supply" },
  { path: "header.tax_type", label: "Tax Type (CGST+SGST / IGST / MIXED / UNKNOWN)" },
  { path: "header.taxable_value", label: "Taxable Value" },
  { path: "header.cgst_amount", label: "CGST Amount" },
  { path: "header.sgst_amount", label: "SGST Amount" },
  { path: "header.igst_amount", label: "IGST Amount" },
  { path: "header.round_off_amount", label: "Round-off Amount" },
  { path: "header.grand_total", label: "Grand Total" },
];

const LINE_ATTR_OPTIONS: Array<{ attr: string; label: string }> = [
  { attr: "matched_po_line_id", label: "Matched PO Line ID" },
  { attr: "item_code", label: "Item Code / SKU" },
  { attr: "item_name", label: "Item Name" },
  { attr: "hsn_code", label: "HSN Code" },
  { attr: "qty", label: "Quantity" },
  { attr: "unit_price", label: "Unit Price" },
  { attr: "gst_rate", label: "GST Rate (%)" },
  { attr: "taxable_amount", label: "Taxable Amount" },
  { attr: "tax_amount", label: "Tax Amount" },
  { attr: "line_total", label: "Line Total" },
  { attr: "line_type", label: "Line Type (ITEM / ADDITIONAL_CHARGE / ROUND_OFF)" },
  { attr: "is_explicit_round_off_label", label: "Explicit Round-off Label (true/false)" },
];

const NULLABLE_LINE_ATTRS = new Set(["item_code", "hsn_code", "matched_po_line_id"]);

const HEADER_READERS: Record<string, (inv: InvoiceDetail) => string | null> = {
  "header.supplier_gstin": (i) => i.supplier_gstin_raw,
  "header.buyer_gstin": (i) => i.buyer_gstin_raw,
  "header.invoice_number": (i) => i.invoice_number_raw,
  "header.invoice_date": (i) => i.invoice_date,
  "header.po_reference": (i) => i.po_ref_raw,
  "header.place_of_supply": (i) => i.place_of_supply,
  "header.tax_type": (i) => i.tax_type,
  "header.taxable_value": (i) => i.taxable_value,
  "header.cgst_amount": (i) => i.cgst_amount,
  "header.sgst_amount": (i) => i.sgst_amount,
  "header.igst_amount": (i) => i.igst_amount,
  "header.round_off_amount": (i) => i.round_off_amount,
  "header.grand_total": (i) => i.grand_total,
};

function isNullableFieldPath(fieldPath: string): boolean {
  const m = /^lines\[(\d+)\]\.([a-zA-Z0-9_]+)$/.exec(fieldPath);
  return m !== null && NULLABLE_LINE_ATTRS.has(m[2] ?? "");
}

function buildFieldOptions(lines: InvoiceLine[]): Array<{ path: string; label: string }> {
  const lineOpts: Array<{ path: string; label: string }> = [];
  for (const ln of lines) {
    for (const attr of LINE_ATTR_OPTIONS) {
      lineOpts.push({
        path: `lines[${ln.line_no}].${attr.attr}`,
        label: `Line ${ln.line_no}: ${attr.label}`,
      });
    }
  }
  return [...HEADER_FIELD_OPTIONS, ...lineOpts];
}

function readCurrentFieldValue(
  invoice: InvoiceDetail,
  evidence: FieldEvidence[],
  fieldPath: string,
): string {
  const evidenceVal =
    evidence.find((e) => e.field_path === fieldPath)?.extracted_value ?? "";

  if (fieldPath === "header.supplier_name") {
    return evidenceVal || invoice.vendor_name || "";
  }

  const headerReader = HEADER_READERS[fieldPath];
  if (headerReader) {
    return headerReader(invoice) ?? evidenceVal;
  }

  const m = /^lines\[(\d+)\]\.([a-zA-Z0-9_]+)$/.exec(fieldPath);
  if (m) {
    const lineNo = Number(m[1]);
    const attr = m[2] as keyof InvoiceLine;
    const line = invoice.lines.find((l) => l.line_no === lineNo);
    const val = line?.[attr];
    if (val !== null && val !== undefined) {
      return String(val);
    }
  }

  return evidenceVal;
}

export function CorrectionsPanel({
  invoice,
  evidence,
  permissions,
  stagedCorrection,
  isSubmitting,
  submitError,
  onSubmitCorrection,
}: {
  invoice: InvoiceDetail;
  evidence: FieldEvidence[];
  permissions: WorkbenchPermissions;
  stagedCorrection: { fieldPath: string; newValue: string } | null;
  isSubmitting: boolean;
  submitError: string | null;
  onSubmitCorrection: (payload: ApplyCorrectionsPayload) => Promise<void>;
}) {
  const options = buildFieldOptions(invoice.lines);
  const [fieldPath, setFieldPath] = useState<string>(
    stagedCorrection?.fieldPath ?? HEADER_FIELD_OPTIONS[0]!.path,
  );
  const [newValue, setNewValue] = useState<string>(
    stagedCorrection?.newValue ??
      readCurrentFieldValue(invoice, evidence, HEADER_FIELD_OPTIONS[0]!.path),
  );
  const [clearToNull, setClearToNull] = useState(false);
  const [reason, setReason] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    if (stagedCorrection) {
      setFieldPath(stagedCorrection.fieldPath);
      setNewValue(stagedCorrection.newValue);
      setClearToNull(false);
      setValidationError(null);
    }
  }, [stagedCorrection]);

  const currentValue = readCurrentFieldValue(invoice, evidence, fieldPath);
  const allowClearToNull = isNullableFieldPath(fieldPath);

  const handleFieldSelect = (nextPath: string) => {
    setFieldPath(nextPath);
    setNewValue(readCurrentFieldValue(invoice, evidence, nextPath));
    setClearToNull(false);
    setValidationError(null);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedReason = reason.trim();
    if (!trimmedReason) {
      setValidationError("Correction reason is required.");
      return;
    }
    const willClear = allowClearToNull && clearToNull;
    if (!willClear && !newValue.trim()) {
      setValidationError(
        allowClearToNull
          ? "Enter a new value or check 'Clear field to null'."
          : "Enter a non-empty value for this field.",
      );
      return;
    }

    setValidationError(null);
    await onSubmitCorrection({
      corrections: [
        {
          field_path: fieldPath,
          new_value: willClear ? null : newValue.trim(),
          reason: trimmedReason,
        },
      ],
    });
    setReason("");
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Reviewer Field Corrections</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {!permissions.canEditCorrections ? (
          <AlertBanner variant="info" title="Field corrections unavailable">
            {permissions.reviewerActionBlockReason ??
              `Field edits are only permitted in Needs Review, Flagged, or Matched status with a succeeded extraction (current status: '${invoice.status}').`}
          </AlertBanner>
        ) : (
          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            <p className="text-xs text-ink-muted">
              Submitting a correction preserves the original extracted evidence, records an
              immutable <code className="font-mono">field_corrections</code> audit entry,
              versions active lines, and re-runs deterministic matching.
            </p>

            {submitError && (
              <AlertBanner variant="error" title="Correction failed">
                {submitError}
              </AlertBanner>
            )}

            <div>
              <Label htmlFor="correction-field-path" required>
                Field to correct
              </Label>
              <select
                id="correction-field-path"
                value={fieldPath}
                disabled={isSubmitting}
                onChange={(e) => handleFieldSelect(e.target.value)}
                className="w-full h-9 rounded-md border border-border bg-surface px-2.5 text-sm text-ink hover:border-slate-400"
              >
                {options.map((opt) => (
                  <option key={opt.path} value={opt.path}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="rounded-md border border-border bg-surface-muted px-3 py-2 text-xs">
              <span className="text-ink-muted">Current value: </span>
              <span className="font-mono font-medium text-ink">
                {currentValue || "— (null/empty)"}
              </span>
            </div>

            <div className="space-y-2">
              <Label htmlFor="correction-new-value" required={!clearToNull}>
                New value
              </Label>
              <Input
                id="correction-new-value"
                type="text"
                monospace
                disabled={isSubmitting || (allowClearToNull && clearToNull)}
                value={allowClearToNull && clearToNull ? "" : newValue}
                onChange={(e) => setNewValue(e.target.value)}
                placeholder="Enter corrected value"
              />
              {allowClearToNull && (
                <label className="inline-flex items-center gap-2 text-xs text-ink-muted cursor-pointer">
                  <input
                    type="checkbox"
                    checked={clearToNull}
                    disabled={isSubmitting}
                    onChange={(e) => setClearToNull(e.target.checked)}
                  />
                  <span>Clear optional field to null</span>
                </label>
              )}
            </div>

            <div>
              <Label htmlFor="correction-reason" required>
                Correction reason
              </Label>
              <textarea
                id="correction-reason"
                rows={3}
                maxLength={1000}
                disabled={isSubmitting}
                value={reason}
                onChange={(e) => {
                  setReason(e.target.value);
                  if (validationError) setValidationError(null);
                }}
                placeholder="Document what was verified in the PDF or PO/GRN record..."
                className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink placeholder:text-slate-500 hover:border-slate-400"
              />
            </div>

            {validationError && (
              <p role="alert" className="text-xs font-medium text-crimson">
                {validationError}
              </p>
            )}

            <Button type="submit" variant="primary" loading={isSubmitting}>
              <Save className="h-4 w-4" aria-hidden="true" />
              <span>{isSubmitting ? "Applying Correction..." : "Save Correction & Re-Match"}</span>
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
