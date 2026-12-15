import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowRight, CheckCircle2, FileUp, ShieldCheck } from "lucide-react";
import {
  AlertBanner,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  LoadingIndicator,
} from "@/components/ui";
import { InvoiceStatusBadge } from "@/features/invoices/invoiceFormat";
import { ApiError } from "@/services/apiClient";
import { invoicesApi } from "@/services/invoicesApi";
import type { InvoiceUploadResponse } from "@/types/invoice";
import { UploadDropzone, validatePdfFile } from "./UploadDropzone";

type UploadPhase = "idle" | "uploading" | "processing" | "success" | "error";

export function UploadInvoicePage() {
  const queryClient = useQueryClient();
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [phase, setPhase] = useState<UploadPhase>("idle");
  const [transferProgress, setTransferProgress] = useState(0);
  const [result, setResult] = useState<{
    data: InvoiceUploadResponse;
    status: number;
  } | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const isBusy = phase === "uploading" || phase === "processing";

  const handleSelectFile = (file: File) => {
    const err = validatePdfFile(file);
    setResult(null);
    setUploadError(null);
    if (err) {
      setSelectedFile(null);
      setValidationError(err);
      setPhase("idle");
      return;
    }
    setValidationError(null);
    setSelectedFile(file);
    setPhase("idle");
  };

  const handleClearFile = () => {
    setSelectedFile(null);
    setValidationError(null);
    setUploadError(null);
    setResult(null);
    setTransferProgress(0);
    setPhase("idle");
  };

  const handleUpload = async () => {
    if (!selectedFile) {
      setValidationError("Select a PDF invoice file before uploading.");
      return;
    }

    setValidationError(null);
    setUploadError(null);
    setResult(null);
    setTransferProgress(0);
    setPhase("uploading");

    try {
      const response = await invoicesApi.uploadInvoicePdf(selectedFile, {
        onUploadProgress: (pct) => {
          setTransferProgress(pct);
        },
        onTransferComplete: () => {
          setPhase("processing");
        },
      });
      setResult(response);
      setPhase("success");
      setSelectedFile(null);
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : "Upload failed due to an unexpected error.";
      setUploadError(message);
      setPhase("error");
    }
  };

  const isDuplicateResult =
    result !== null && (result.data.deduplicated || result.status === 200);

  return (
    <div className="space-y-5 max-w-3xl">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-ink">
          Upload Invoice
        </h1>
        <p className="text-xs text-ink-muted">
          Transfer a supplier invoice PDF for validation, extraction, grounding, and
          deterministic three-way matching.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Supplier PDF upload</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <UploadDropzone
            selectedFile={selectedFile}
            disabled={isBusy}
            validationError={validationError}
            onSelectFile={handleSelectFile}
            onClearFile={handleClearFile}
          />

          {phase === "uploading" && (
            <div className="space-y-2 rounded-md border border-border bg-surface-muted p-3">
              <div className="flex items-center justify-between text-xs font-medium text-ink">
                <span>Uploading PDF file...</span>
                <span className="font-mono tabular-nums">{transferProgress}%</span>
              </div>
              <div
                role="progressbar"
                aria-label="PDF file upload progress"
                aria-valuenow={transferProgress}
                aria-valuemin={0}
                aria-valuemax={100}
                className="h-2 w-full overflow-hidden rounded-full bg-slate-200"
              >
                <div
                  className="h-full bg-slate-900 transition-[width] duration-150"
                  style={{ width: `${transferProgress}%` }}
                />
              </div>
            </div>
          )}

          {phase === "processing" && (
            <div className="rounded-md border border-border bg-surface-muted p-3">
              <LoadingIndicator label="Transfer complete. Processing PDF extraction and three-way matching..." />
            </div>
          )}

          {phase === "error" && uploadError && (
            <AlertBanner variant="error" title="Invoice upload failed">
              {uploadError}
            </AlertBanner>
          )}

          {phase === "success" && result && (
            <AlertBanner
              variant={isDuplicateResult ? "warning" : "success"}
              title={
                isDuplicateResult
                  ? "Existing invoice matched (no duplicate created)"
                  : `Invoice #${result.data.invoice_id} processed`
              }
            >
              <div className="space-y-2 pt-0.5">
                <p>{result.data.message}</p>
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <span className="font-medium text-ink">
                    ID: <span className="font-mono">#{result.data.invoice_id}</span>
                  </span>
                  <InvoiceStatusBadge status={result.data.status} />
                  {result.data.is_preliminary && (
                    <span className="text-amber font-medium">Preliminary</span>
                  )}
                  <span className="font-mono tabular-nums text-ink-muted">
                    Blockers: {result.data.findings_summary.unresolved_blockers} · Warnings:{" "}
                    {result.data.findings_summary.warnings}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Link
                    to={`/invoices/${result.data.invoice_id}`}
                    className="inline-flex h-8 items-center gap-1.5 rounded-md bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800"
                  >
                    <span>Open Invoice #{result.data.invoice_id}</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                  <Link
                    to="/invoices"
                    className="inline-flex h-8 items-center rounded-md border border-border bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-muted"
                  >
                    View Queue
                  </Link>
                </div>
              </div>
            </AlertBanner>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <Button
              type="button"
              variant="primary"
              loading={isBusy}
              disabled={!selectedFile || isBusy}
              onClick={() => {
                void handleUpload();
              }}
            >
              {phase === "success" ? (
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              ) : (
                <FileUp className="h-4 w-4" aria-hidden="true" />
              )}
              <span>
                {phase === "uploading"
                  ? "Uploading..."
                  : phase === "processing"
                    ? "Processing..."
                    : "Upload & Process Invoice"}
              </span>
            </Button>

            {phase === "success" && (
              <Button type="button" variant="ghost" size="sm" onClick={handleClearFile}>
                Reset form
              </Button>
            )}
          </div>
        </CardContent>
      </Card>

      <div className="flex items-start gap-2 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs text-ink-muted">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald" aria-hidden="true" />
        <p className="leading-5">
          Uploads require an Uploader session and CSRF token verification. Uploaded PDFs
          are validated and stored privately by the backend.
        </p>
      </div>
    </div>
  );
}
