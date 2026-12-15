import { ChevronLeft, ChevronRight, ExternalLink, FileText, ZoomIn, ZoomOut } from "lucide-react";
import { Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { formatFileSize } from "@/features/upload/UploadDropzone";
import { invoicesApi } from "@/services/invoicesApi";
import type { UploadedDocumentSummary } from "@/types/invoice";

const ZOOM_STEPS = [75, 100, 125, 150] as const;

export function PdfDocumentViewer({
  invoiceId,
  document,
  page,
  zoom,
  onPageChange,
  onZoomChange,
}: {
  invoiceId: number;
  document: UploadedDocumentSummary;
  page: number;
  zoom: number;
  onPageChange: (nextPage: number) => void;
  onZoomChange: (nextZoom: number) => void;
}) {
  const maxPages = document.page_count ?? undefined;
  const pdfUrl = invoicesApi.getPdfUrl(invoiceId, page, zoom);

  return (
    <Card className="flex flex-col">
      <CardHeader>
        <div className="min-w-0">
          <CardTitle className="flex items-center gap-1.5">
            <FileText className="h-4 w-4 shrink-0 text-matched" aria-hidden="true" />
            <span className="truncate">{document.original_filename}</span>
          </CardTitle>
          <p className="mt-0.5 text-xs text-ink-muted font-mono tabular-nums">
            {formatFileSize(document.file_size_bytes)} ·{" "}
            {document.page_count !== null ? `${document.page_count} page(s)` : "Pages unknown"} ·
            SHA-256 {document.file_sha256.slice(0, 12)}…
          </p>
        </div>

        <a
          href={pdfUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex h-8 items-center gap-1 rounded-md border border-border bg-surface px-2.5 text-xs font-medium text-ink hover:bg-surface-muted"
        >
          <span>Open PDF</span>
          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
        </a>
      </CardHeader>

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-muted px-4 py-2">
        <div className="flex items-center gap-1.5">
          <Button
            size="sm"
            variant="secondary"
            disabled={page <= 1}
            onClick={() => onPageChange(Math.max(1, page - 1))}
            aria-label="Previous PDF page"
          >
            <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
          <span className="text-xs font-mono tabular-nums text-ink px-1">
            Page {page}
            {maxPages !== undefined ? ` / ${maxPages}` : ""}
          </span>
          <Button
            size="sm"
            variant="secondary"
            disabled={maxPages !== undefined && page >= maxPages}
            onClick={() => onPageChange(page + 1)}
            aria-label="Next PDF page"
          >
            <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
        </div>

        <div className="flex items-center gap-1.5">
          <Button
            size="sm"
            variant="secondary"
            disabled={zoom <= ZOOM_STEPS[0]}
            onClick={() => {
              const prev = [...ZOOM_STEPS].reverse().find((z) => z < zoom);
              if (prev) onZoomChange(prev);
            }}
            aria-label="Zoom out PDF"
          >
            <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
          <span className="text-xs font-mono tabular-nums text-ink px-1">{zoom}%</span>
          <Button
            size="sm"
            variant="secondary"
            disabled={zoom >= ZOOM_STEPS[ZOOM_STEPS.length - 1]!}
            onClick={() => {
              const next = ZOOM_STEPS.find((z) => z > zoom);
              if (next) onZoomChange(next);
            }}
            aria-label="Zoom in PDF"
          >
            <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
        </div>
      </div>

      <CardContent className="p-0">
        <iframe
          key={pdfUrl}
          src={pdfUrl}
          title={`Original supplier PDF ${document.original_filename}`}
          className="h-[520px] w-full rounded-b-lg border-0 bg-slate-100 lg:h-[680px]"
        />
      </CardContent>
    </Card>
  );
}
