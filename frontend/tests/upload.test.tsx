import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";
import { MAX_UPLOAD_BYTES } from "@/features/upload/UploadDropzone";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

class MockXhr {
  static queue: Array<(xhr: MockXhr) => void> = [];
  static recorded: Array<{
    method: string;
    url: string;
    withCredentials: boolean;
    headers: Record<string, string>;
    body: unknown;
  }> = [];

  method = "";
  url = "";
  withCredentials = false;
  headers: Record<string, string> = {};
  status = 0;
  statusText = "";
  responseText = "";
  upload: {
    onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null;
    onload: (() => void) | null;
  } = { onprogress: null, onload: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;

  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }

  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }

  send(body: unknown) {
    MockXhr.recorded.push({
      method: this.method,
      url: this.url,
      withCredentials: this.withCredentials,
      headers: { ...this.headers },
      body,
    });
    const handler = MockXhr.queue.shift();
    if (handler) {
      handler(this);
    }
  }

  abort() {
    this.onabort?.();
  }
}

function renderUploadRoute(roles: string[] = ["Uploader"], refreshedCsrf = "csrf-refreshed") {
  vi.stubGlobal("XMLHttpRequest", MockXhr);
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      if (String(input) === "/api/v1/auth/me") {
        return jsonResponse({
          user: {
            id: 2,
            username: "up1",
            email: "up@deccanretail.in",
            roles,
          },
          csrf_token: MockXhr.recorded.length > 0 ? refreshedCsrf : "csrf-initial",
          expires_at: "2026-12-15T10:00:00Z",
        });
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
    }),
  );

  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(appRoutes, {
    initialEntries: ["/invoices/upload"],
  });
  return {
    ...render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>,
    ),
    router,
  };
}

describe("UploadInvoicePage", () => {
  beforeEach(() => {
    MockXhr.queue = [];
    MockXhr.recorded = [];
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("rejects non-PDF, empty, and oversized (>15 MB) files client-side", async () => {
    const { container } = renderUploadRoute(["Uploader"]);
    await screen.findByText("Supplier PDF upload");

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).not.toBeNull();
    const user = userEvent.setup({ applyAccept: false });

    const textFile = new File(["hello"], "notes.txt", { type: "text/plain" });
    await user.upload(fileInput, textFile);
    expect(
      await screen.findByText("Only PDF files (.pdf) are supported."),
    ).toBeInTheDocument();

    const emptyPdf = new File([], "empty.pdf", { type: "application/pdf" });
    await user.upload(fileInput, emptyPdf);
    expect(
      await screen.findByText("The selected PDF file is empty (0 bytes)."),
    ).toBeInTheDocument();

    const bigPdf = new File(["x"], "huge.pdf", { type: "application/pdf" });
    Object.defineProperty(bigPdf, "size", { value: MAX_UPLOAD_BYTES + 1 });
    await user.upload(fileInput, bigPdf);
    expect(
      await screen.findByText("File exceeds the 15 MB maximum upload limit."),
    ).toBeInTheDocument();
  });

  it("shows XHR upload progress, indeterminate processing state, CSRF header without Content-Type, and 201 navigation", async () => {
    let pendingXhr!: MockXhr;
    MockXhr.queue.push((xhr) => {
      pendingXhr = xhr;
    });

    const { container } = renderUploadRoute(["Uploader"]);
    await screen.findByText("Supplier PDF upload");

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const pdf = new File(["%PDF-1.4\n%test"], "invoice-s01.pdf", {
      type: "application/pdf",
    });
    const user = userEvent.setup();
    await user.upload(fileInput, pdf);

    expect(await screen.findByText("invoice-s01.pdf")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Upload & Process Invoice/i }));

    expect(MockXhr.recorded).toHaveLength(1);
    const req = MockXhr.recorded[0]!;
    expect(req.url).toBe("/api/v1/invoices/upload");
    expect(req.withCredentials).toBe(true);
    expect(req.headers["X-CSRF-Token"]).toBe("csrf-initial");
    expect(req.headers["Content-Type"]).toBeUndefined();

    // Byte transfer progress
    pendingXhr.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 100 });
    const progressBar = await screen.findByRole("progressbar");
    expect(progressBar).toHaveAttribute("aria-valuenow", "50");

    // Transfer finished -> backend synchronous processing state
    pendingXhr.upload.onload?.();
    expect(
      await screen.findByText(/Transfer complete\. Processing PDF extraction/i),
    ).toBeInTheDocument();

    // Complete 201 response
    pendingXhr.status = 201;
    pendingXhr.responseText = JSON.stringify({
      invoice_id: 42,
      deduplicated: false,
      status: "Matched",
      is_preliminary: false,
      file_sha256: "abc",
      extraction_attempt_no: 1,
      matching_run_version: 1,
      findings_summary: {
        blockers: 0,
        unresolved_blockers: 0,
        overridden_blockers: 0,
        warnings: 0,
        info: 0,
      },
      message: "Invoice matched with zero discrepancies.",
    });
    pendingXhr.onload?.();

    expect(await screen.findByText("Invoice #42 processed")).toBeInTheDocument();
    const openLink = screen.getByRole("link", { name: /Open Invoice #42/i });
    expect(openLink).toHaveAttribute("href", "/invoices/42");

    const a11y = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(a11y.violations).toEqual([]);
  });

  it("handles 200 duplicate responses, 403 CSRF bounded retry, and 422 backend upload failures", async () => {
    MockXhr.queue.push(
      (xhr) => {
        xhr.status = 403;
        xhr.responseText = JSON.stringify({
          error_code: "CSRF_INVALID",
          message: "Stale CSRF",
        });
        xhr.onload?.();
      },
      (xhr) => {
        xhr.status = 200;
        xhr.responseText = JSON.stringify({
          invoice_id: 19,
          deduplicated: true,
          status: "Approved",
          is_preliminary: false,
          file_sha256: "def",
          extraction_attempt_no: 1,
          matching_run_version: 1,
          findings_summary: {
            blockers: 0,
            unresolved_blockers: 0,
            overridden_blockers: 0,
            warnings: 0,
            info: 0,
          },
          message: "Exact SHA-256 duplicate of existing invoice #19.",
        });
        xhr.onload?.();
      },
      (xhr) => {
        xhr.status = 422;
        xhr.responseText = JSON.stringify({
          error_code: "UNSUPPORTED_PDF",
          message: "Scanned PDF contains no extractable text.",
        });
        xhr.onload?.();
      },
    );

    const { container } = renderUploadRoute(["Uploader"], "csrf-fresh-token");
    await screen.findByText("Supplier PDF upload");
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const user = userEvent.setup();

    // First upload: 403 CSRF_INVALID -> 1 bounded retry -> 200 duplicate
    await user.upload(fileInput, new File(["%PDF"], "dup.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: /Upload & Process Invoice/i }));

    expect(
      await screen.findByText("Existing invoice matched (no duplicate created)"),
    ).toBeInTheDocument();
    expect(MockXhr.recorded).toHaveLength(2);
    expect(MockXhr.recorded[1]?.headers["X-CSRF-Token"]).toBe("csrf-fresh-token");

    // Second upload: 422 error
    await user.upload(fileInput, new File(["%PDF"], "scan.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: /Upload & Process Invoice/i }));
    await waitFor(() => {
      expect(screen.getByText("Scanned PDF contains no extractable text.")).toBeInTheDocument();
    });
  });

  it("blocks non-Uploader Reviewer from accessing the upload interface", async () => {
    renderUploadRoute(["Reviewer"]);
    expect(await screen.findByText("Access restricted")).toBeInTheDocument();
    expect(screen.queryByText("Supplier PDF upload")).not.toBeInTheDocument();
  });
});
