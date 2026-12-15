import { useId, useRef, useState, type DragEvent } from "react";
import { FileText, FileUp, Trash2 } from "lucide-react";
import { Button } from "@/components/ui";

export const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function validatePdfFile(file: File): string | null {
  const hasPdfExtension = file.name.toLowerCase().endsWith(".pdf");
  const hasAcceptableMime = !file.type || file.type === "application/pdf";
  if (!hasPdfExtension || !hasAcceptableMime) {
    return "Only PDF files (.pdf) are supported.";
  }
  if (file.size === 0) {
    return "The selected PDF file is empty (0 bytes).";
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return "File exceeds the 15 MB maximum upload limit.";
  }
  return null;
}

export function UploadDropzone({
  selectedFile,
  disabled,
  validationError,
  onSelectFile,
  onClearFile,
}: {
  selectedFile: File | null;
  disabled: boolean;
  validationError: string | null;
  onSelectFile: (file: File) => void;
  onClearFile: () => void;
}) {
  const inputId = useId();
  const hintId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const handleFiles = (files: FileList | null) => {
    const file = files?.[0];
    if (file) {
      onSelectFile(file);
    }
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    if (!disabled) {
      handleFiles(event.dataTransfer.files);
    }
  };

  return (
    <div className="space-y-3">
      <div
        onDragEnter={(e) => {
          e.preventDefault();
          if (!disabled) {
            setIsDragging(true);
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) {
            setIsDragging(true);
          }
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          setIsDragging(false);
        }}
        onDrop={handleDrop}
        className={`flex flex-col items-center justify-center rounded-lg border border-dashed px-6 py-8 text-center transition-colors ${
          isDragging
            ? "border-slate-900 bg-slate-100"
            : validationError
              ? "border-crimson bg-crimson-bg/40"
              : "border-border bg-surface-muted"
        }`}
      >
        <div
          className="mb-3 rounded-full border border-border bg-surface p-2.5 text-ink-muted"
          aria-hidden="true"
        >
          <FileUp className="h-5 w-5" />
        </div>
        <p className="text-sm font-medium text-ink">
          Drag and drop a supplier invoice PDF here
        </p>
        <p id={hintId} className="mt-1 text-xs text-ink-muted">
          PDF files only (.pdf). Maximum file size: 15 MB.
        </p>

        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept=".pdf,application/pdf"
          disabled={disabled}
          aria-label="Choose supplier invoice PDF file"
          aria-describedby={hintId}
          className="sr-only"
          onChange={(e) => {
            handleFiles(e.target.files);
            e.target.value = "";
          }}
        />

        <div className="mt-4">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={disabled}
            onClick={() => inputRef.current?.click()}
          >
            Select PDF File
          </Button>
        </div>
      </div>

      {validationError && (
        <p role="alert" className="text-xs font-medium text-crimson">
          {validationError}
        </p>
      )}

      {selectedFile && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface px-3.5 py-2.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <FileText className="h-4 w-4 shrink-0 text-matched" aria-hidden="true" />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-ink">
                {selectedFile.name}
              </p>
              <p className="font-mono text-xs tabular-nums text-ink-muted">
                {formatFileSize(selectedFile.size)}
              </p>
            </div>
          </div>

          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={disabled}
            onClick={onClearFile}
            aria-label={`Remove ${selectedFile.name}`}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Remove</span>
          </Button>
        </div>
      )}
    </div>
  );
}
