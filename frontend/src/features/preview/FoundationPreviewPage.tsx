import { useEffect, useRef, useState } from "react";
import { HelpCircle, ShieldAlert } from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Label,
  LoadingIndicator,
  Modal,
  Pagination,
  SeverityBadge,
  Skeleton,
  StatusBadge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  Tooltip,
} from "@/components/ui";
import { formatDecimalString, formatInr } from "@/lib/format";
import type { FindingSeverity, InvoiceStatus } from "@/types/domain";

const ALL_STATUSES: InvoiceStatus[] = [
  "Uploaded",
  "Extracting",
  "Extraction Failed",
  "Needs Review",
  "Flagged",
  "Matched",
  "Approved",
  "Rejected",
  "Duplicate",
];

const ALL_SEVERITIES: FindingSeverity[] = ["Blocker", "Warning", "Info"];

const COLOR_TOKENS = [
  { name: "Primary Workspace", hex: "#FFFFFF", usage: "Main cards & review panes", swatch: "bg-surface border border-border" },
  { name: "Secondary Surface", hex: "#F8FAFC", usage: "Shell chrome & table headers", swatch: "bg-surface-muted border border-border" },
  { name: "Structural Border", hex: "#E2E8F0", usage: "1px grid dividers & frames", swatch: "bg-border" },
  { name: "Crimson State", hex: "#B91C1C", usage: "Blocker, Flagged, Rejected, Failed", swatch: "bg-crimson" },
  { name: "Amber State", hex: "#92400E", usage: "Warning, Needs Review, Duplicate", swatch: "bg-amber" },
  { name: "Matched Slate Blue", hex: "#1D4ED8", usage: "Matched (pre-approval only)", swatch: "bg-matched" },
  { name: "Emerald Approved", hex: "#047857", usage: "Approved & Verified grounding", swatch: "bg-emerald" },
  { name: "Cool Slate", hex: "#334155", usage: "Uploaded, Extracting, Info", swatch: "bg-slate-state" },
];

interface PreviewLineRow {
  lineNo: number;
  itemCode: string;
  description: string;
  hsn: string;
  qty: string;
  unitPrice: string;
  total: string;
  severity: FindingSeverity;
}

const PREVIEW_ROWS: PreviewLineRow[] = [
  {
    lineNo: 1,
    itemCode: "BOX-5PLY-1812",
    description: "Corrugated Box 5-Ply 18x12x12 in",
    hsn: "4819",
    qty: "1000.0000",
    unitPrice: "42.5000",
    total: "50150.00",
    severity: "Info",
  },
  {
    lineNo: 2,
    itemCode: "BUBBLE-1X100",
    description: "Bubble Wrap Roll 1m x 100m",
    hsn: "3923",
    qty: "50.0000",
    unitPrice: "1150.0000",
    total: "67850.00",
    severity: "Warning",
  },
  {
    lineNo: 3,
    itemCode: "COPY-A4-70G",
    description: "A4 Copier Paper 70 GSM (Ream of 500)",
    hsn: "4802",
    qty: "150.0000",
    unitPrice: "265.0000",
    total: "44520.00",
    severity: "Blocker",
  },
];

export function FoundationPreviewPage() {
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [gstinInput, setGstinInput] = useState("36ABBFS7731M1ZR");
  const [gstinError, setGstinError] = useState<string | undefined>(undefined);
  const [page, setPage] = useState(1);
  const [modalOpen, setModalOpen] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleValidateGstin = () => {
    const cleaned = gstinInput.trim().toUpperCase();
    if (!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(cleaned)) {
      setGstinError("GSTIN must match 15-character Indian tax format (e.g. 36ABBFS7731M1ZR).");
      return;
    }
    setGstinError(undefined);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-ink">
            Design System &amp; Foundation Preview
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Stage 6B.1 UI primitives, financial formatting tokens, and accessible component states.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="secondary" onClick={() => setModalOpen(true)}>
            Open Confirmation Modal
          </Button>
          <Button
            variant="primary"
            loading={loadingDemo}
            onClick={() => {
              setLoadingDemo(true);
              if (timerRef.current !== null) {
                window.clearTimeout(timerRef.current);
              }
              timerRef.current = window.setTimeout(() => setLoadingDemo(false), 600);
            }}
          >
            Test Loading State
          </Button>
        </div>
      </div>

      {/* 1. Typography & Financial Formatting */}
      <Card id="typography">
        <CardHeader>
          <CardTitle>Typography &amp; Decimal-Safe Financial Formatting</CardTitle>
          <Badge tone="slate">Tabular Numerals</Badge>
        </CardHeader>
        <CardContent className="grid gap-6 md:grid-cols-2">
          <div className="space-y-2.5">
            <p className="text-base font-semibold text-ink">
              UI Sans Hierarchy (Inter / System Sans)
            </p>
            <p className="text-sm text-ink-muted leading-6">
              High-clarity operational body text at 14px for findings, audit reasons, and form validation guidance.
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <StatusBadge status="Matched" />
              <span className="text-xs text-ink-muted">vs.</span>
              <StatusBadge status="Approved" />
              <Tooltip content="Matched means zero automated blockers; human Reviewer approval is still required.">
                <button
                  type="button"
                  aria-label="Explain Matched vs Approved distinction"
                  className="inline-flex items-center text-ink-muted hover:text-ink cursor-pointer"
                >
                  <HelpCircle className="h-4 w-4" aria-hidden="true" />
                </button>
              </Tooltip>
            </div>
          </div>

          <dl className="grid grid-cols-2 gap-3 rounded-md border border-border bg-surface-muted p-3 text-xs">
            <div>
              <dt className="text-ink-muted">Invoice Number</dt>
              <dd className="mt-0.5 font-mono font-medium text-ink tabular-nums">
                SBP/26-27/0417
              </dd>
            </div>
            <div>
              <dt className="text-ink-muted">Supplier GSTIN</dt>
              <dd className="mt-0.5 font-mono font-medium text-ink tabular-nums">
                36ABBFS7731M1ZR
              </dd>
            </div>
            <div>
              <dt className="text-ink-muted">Grand Total (&quot;162250.00&quot;)</dt>
              <dd className="mt-0.5 font-mono text-sm font-semibold text-ink tabular-nums">
                {formatInr("162250.00")}
              </dd>
            </div>
            <div>
              <dt className="text-ink-muted">Negative Round Off (&quot;-0.50&quot;)</dt>
              <dd className="mt-0.5 font-mono text-sm font-semibold text-crimson tabular-nums">
                {formatInr("-0.50")}
              </dd>
            </div>
          </dl>
        </CardContent>
      </Card>

      {/* 2. Color Tokens */}
      <Card>
        <CardHeader>
          <CardTitle>Color Tokens &amp; Surface Palette</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {COLOR_TOKENS.map((token) => (
            <div key={token.name} className="rounded-md border border-border bg-surface p-2.5">
              <div className={`h-8 w-full rounded ${token.swatch}`} aria-hidden="true" />
              <p className="mt-2 text-xs font-semibold text-ink">{token.name}</p>
              <p className="font-mono text-xs text-ink-muted">{token.hex}</p>
              <p className="mt-0.5 text-xs text-ink-muted">{token.usage}</p>
            </div>
          ))}
        </CardContent>
      </Card>

      {/* 3. Status & Severity Badges */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>9 Lifecycle Status Badges (Icon + Label)</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {ALL_STATUSES.map((st) => (
              <StatusBadge key={st} status={st} />
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Finding Severity &amp; Button Variants</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              {ALL_SEVERITIES.map((sev) => (
                <SeverityBadge key={sev} severity={sev} />
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
              <Button variant="primary">Primary Action</Button>
              <Button variant="secondary">Secondary</Button>
              <Button variant="danger">Reject / Danger</Button>
              <Button variant="ghost">Ghost</Button>
              <Button variant="primary" disabled>
                Disabled
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* 4. Form Controls & Alert Banners */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Form Controls &amp; Inline Validation</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div>
              <Label htmlFor="preview-gstin" required>
                Supplier GSTIN
              </Label>
              <div className="flex gap-2">
                <Input
                  id="preview-gstin"
                  monospace
                  value={gstinInput}
                  onChange={(e) => setGstinInput(e.target.value)}
                  error={gstinError}
                  helperText="Enter a 15-character GSTIN to preview error/valid states."
                />
                <Button variant="secondary" onClick={handleValidateGstin}>
                  Validate
                </Button>
              </div>
            </div>
            <div>
              <Label htmlFor="preview-readonly">Disabled Read-Only Input</Label>
              <Input
                id="preview-readonly"
                monospace
                value="PO-2026-1001"
                disabled
                readOnly
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Alert Banners</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2.5">
            <AlertBanner variant="info" title="Deterministic Matching Complete">
              Rules v1.0 evaluated all 3 invoice line items against PO and GRN snapshots.
            </AlertBanner>
            <AlertBanner variant="success" title="Evidence Grounded">
              Critical header and line amounts verified against PDF page quotes.
            </AlertBanner>
            <AlertBanner variant="warning" title="Needs Human Review">
              Preliminary status prevents approval until missing fields are confirmed.
            </AlertBanner>
            <AlertBanner variant="error" title="Non-Overridable Blocker">
              Missing Purchase Order blocks approval until master data is updated.
            </AlertBanner>
          </CardContent>
        </Card>
      </div>

      {/* 5. Table & Pagination */}
      <Card>
        <CardHeader>
          <CardTitle>Structured Financial Line Table (Preview Sample)</CardTitle>
          <Badge tone="slate">Read-Only Sample</Badge>
        </CardHeader>
        <Table>
          <TableHead>
            <TableRow>
              <TableHeaderCell>#</TableHeaderCell>
              <TableHeaderCell>SKU / Item Code</TableHeaderCell>
              <TableHeaderCell>Description</TableHeaderCell>
              <TableHeaderCell>HSN</TableHeaderCell>
              <TableHeaderCell align="right">Qty</TableHeaderCell>
              <TableHeaderCell align="right">Unit Price</TableHeaderCell>
              <TableHeaderCell align="right">Line Total (INR)</TableHeaderCell>
              <TableHeaderCell>Finding</TableHeaderCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {PREVIEW_ROWS.map((row) => (
              <TableRow key={row.lineNo}>
                <TableCell monospace>{row.lineNo}</TableCell>
                <TableCell monospace>{row.itemCode}</TableCell>
                <TableCell>{row.description}</TableCell>
                <TableCell monospace>{row.hsn}</TableCell>
                <TableCell align="right" monospace>
                  {formatDecimalString(row.qty, 4)}
                </TableCell>
                <TableCell align="right" monospace>
                  {formatDecimalString(row.unitPrice, 4)}
                </TableCell>
                <TableCell align="right" monospace className="font-medium">
                  {formatInr(row.total)}
                </TableCell>
                <TableCell>
                  <SeverityBadge severity={row.severity} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination page={page} pageSize={3} total={9} onPageChange={setPage} />
      </Card>

      {/* 6. Loading & Empty States */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Skeleton &amp; Loading States</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <LoadingIndicator label="Verifying PDF structure and matching rules..." />
            <div className="space-y-2 pt-1">
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Empty State Primitive</CardTitle>
          </CardHeader>
          <CardContent>
            <EmptyState
              title="No matching invoices in this view"
              description="Adjust status filters or clear the invoice number search to display queued records."
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setPage(1);
                    setGstinInput("36ABBFS7731M1ZR");
                    setGstinError(undefined);
                  }}
                >
                  Reset Filters
                </Button>
              }
            />
          </CardContent>
        </Card>
      </div>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="Confirm Blocker Action (Preview Only)"
        footer={
          <>
            <Button variant="secondary" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => setModalOpen(false)}>
              Acknowledge
            </Button>
          </>
        }
      >
        <div className="flex items-start gap-2.5 text-sm text-ink-muted">
          <ShieldAlert className="mt-0.5 h-4 w-4 text-amber shrink-0" aria-hidden="true" />
          <p>
            This preview demonstrates accessible dialog focus management and Escape-key dismissal without triggering any backend mutation.
          </p>
        </div>
      </Modal>
    </div>
  );
}
