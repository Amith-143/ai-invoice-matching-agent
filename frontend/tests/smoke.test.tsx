import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";
import type { UserProfile } from "@/types/auth";
import type { AuditEvent, InvoiceDetail } from "@/types/invoice";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

class SmokeMockXhr {
  method = "";
  url = "";
  withCredentials = false;
  headers: Record<string, string> = {};
  status = 201;
  statusText = "";
  responseText = "";
  upload: { onprogress: ((e: unknown) => void) | null; onload: (() => void) | null } = {
    onprogress: null,
    onload: null,
  };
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

  send() {
    this.upload.onload?.();
    this.status = 201;
    this.responseText = JSON.stringify({
      invoice_id: 501,
      deduplicated: false,
      status: "Flagged",
      is_preliminary: false,
      file_sha256: "deadbeef1234",
      extraction_attempt_no: 1,
      matching_run_version: 1,
      findings_summary: {
        blockers: 1,
        unresolved_blockers: 1,
        overridden_blockers: 0,
        warnings: 0,
        info: 0,
      },
      message: "Invoice processed with 1 price variance blocker.",
    });
    this.onload?.();
  }

  abort() {
    this.onabort?.();
  }
}

describe("Stage 6B.5 End-to-End Frontend Smoke Flows", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("executes Auth -> Uploader Flow -> Reviewer Override/Approve -> Admin Audit read-only without storage leaks", async () => {
    let activeUser: UserProfile | null = null;
    let activeCsrf = "";

    let invoiceState: InvoiceDetail = {
      id: 501,
      status: "Flagged",
      is_preliminary: false,
      uploaded_by: 10,
      vendor_id: 3,
      vendor_name: "Deccan Logistics Pvt Ltd",
      po_id: 14,
      po_ref_raw: "PO-2026-501",
      invoice_number_raw: "<script>alert(1)</script>-INV-501",
      normalized_invoice_number: "INV-501",
      invoice_date: "2026-12-08",
      supplier_gstin_raw: "36AAACD1234E1Z5",
      buyer_gstin_raw: "36AAACD9999B1Z2",
      place_of_supply: "Telangana (36)",
      tax_type: "CGST+SGST",
      taxable_value: "10000.00",
      cgst_amount: "900.00",
      sgst_amount: "900.00",
      igst_amount: "0.00",
      round_off_amount: "0.00",
      grand_total: "11800.00",
      current_extraction_attempt_id: 1,
      current_matching_run_id: 1,
      approved_by: null,
      approved_at: null,
      rejected_by: null,
      rejected_at: null,
      rejection_reason: null,
      created_at: "2026-12-10T09:00:00Z",
      updated_at: "2026-12-10T09:00:00Z",
      document: {
        id: 501,
        file_sha256: "deadbeef1234",
        original_filename: "inv-501.pdf",
        mime_type: "application/pdf",
        file_size_bytes: 12000,
        page_count: 1,
        uploaded_by: 10,
        uploaded_at: "2026-12-10T09:00:00Z",
      },
      lines: [],
      all_line_versions_count: 0,
      current_matching_run: {
        id: 1,
        version_no: 1,
        extraction_attempt_id: 1,
        triggered_by: 10,
        trigger_type: "Initial",
        is_preliminary: false,
        resulting_status: "Flagged",
        rules_version: "stage3-v1",
        config_snapshot_json: {},
        created_at: "2026-12-10T09:00:00Z",
        findings: [
          {
            id: 701,
            matching_run_id: 1,
            invoice_line_id: null,
            finding_code: "PRICE_VARIANCE",
            severity: "Blocker",
            is_overridable: true,
            is_overridden: false,
            override: null,
            expected_value: "100.0000",
            actual_value: "105.0000",
            amount_impact: "500.00",
            explanation: "Rate difference approved in procurement.",
            related_invoice_id: null,
            created_at: "2026-12-10T09:00:00Z",
          },
        ],
      },
      findings_summary: {
        blockers: 1,
        unresolved_blockers: 1,
        overridden_blockers: 0,
        warnings: 0,
        info: 0,
      },
      duplicate_info: {
        is_duplicate_status: false,
        exact_sha256_match_invoice_id: null,
        confirmed_duplicate_of_invoice_id: null,
        possible_duplicate_invoice_ids: [],
      },
    };

    const auditEvents: AuditEvent[] = [];

    const usersByName: Record<string, { user: UserProfile; csrf: string }> = {
      "uploader.user": {
        user: { id: 10, username: "uploader.user", email: "up@deccanretail.in", roles: ["Uploader"] },
        csrf: "csrf-uploader",
      },
      "reviewer.user": {
        user: { id: 20, username: "reviewer.user", email: "rev@deccanretail.in", roles: ["Reviewer"] },
        csrf: "csrf-reviewer",
      },
      "admin.user": {
        user: { id: 30, username: "admin.user", email: "adm@deccanretail.in", roles: ["Admin"] },
        csrf: "csrf-admin",
      },
    };

    vi.stubGlobal("XMLHttpRequest", SmokeMockXhr);
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input, init) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();

        if (url === "/api/v1/auth/me") {
          if (!activeUser) {
            return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
          }
          return jsonResponse({
            user: activeUser,
            csrf_token: activeCsrf,
            expires_at: "2026-12-15T10:00:00Z",
          });
        }

        if (url === "/api/v1/auth/login" && method === "POST") {
          const payload = JSON.parse(String(init?.body)) as { username: string };
          const match = usersByName[payload.username];
          if (!match) {
            return jsonResponse({ error_code: "INVALID_CREDENTIALS", message: "Bad creds" }, 401);
          }
          activeUser = match.user;
          activeCsrf = match.csrf;
          return jsonResponse({
            user: activeUser,
            csrf_token: activeCsrf,
            expires_at: "2026-12-15T10:00:00Z",
          });
        }

        if (url === "/api/v1/auth/logout" && method === "POST") {
          expect((init?.headers as Headers).get("X-CSRF-Token")).toBe(activeCsrf);
          activeUser = null;
          activeCsrf = "";
          return jsonResponse({ logged_out: true });
        }

        if (url.startsWith("/api/v1/invoices/501/overrides") && method === "POST") {
          expect((init?.headers as Headers).get("X-CSRF-Token")).toBe("csrf-reviewer");
          invoiceState = {
            ...invoiceState,
            status: "Matched",
            findings_summary: {
              blockers: 1,
              unresolved_blockers: 0,
              overridden_blockers: 1,
              warnings: 0,
              info: 0,
            },
            current_matching_run: {
              ...invoiceState.current_matching_run!,
              resulting_status: "Matched",
              findings: [
                {
                  ...invoiceState.current_matching_run!.findings[0]!,
                  is_overridden: true,
                },
              ],
            },
          };
          auditEvents.unshift({
            id: 1,
            sequence_no: 1,
            invoice_id: 501,
            actor_id: 20,
            actor_role_snapshot: "Reviewer",
            action: "BLOCKER_OVERRIDDEN",
            entity_type: "blocker_override",
            entity_id: "1",
            reason: "Approved PO surcharge",
            before_json: { status: "Flagged" },
            after_json: { status: "Matched" },
            prev_hash: "0".repeat(64),
            event_hash: "1".repeat(64),
            created_at: "2026-12-10T10:00:00Z",
          });
          return jsonResponse({
            invoice_id: 501,
            override: {
              id: 1,
              matching_finding_id: 701,
              reviewer_id: 20,
              original_severity: "Blocker",
              overridden_status: "OVERRIDDEN",
              reason: "Approved PO surcharge",
              evidence_note: "EMAIL-501",
              evidence_document_path: null,
              created_at: "2026-12-10T10:00:00Z",
            },
            status: "Matched",
            is_preliminary: false,
            findings_summary: invoiceState.findings_summary,
          });
        }

        if (url.startsWith("/api/v1/invoices/501/approve") && method === "POST") {
          expect((init?.headers as Headers).get("X-CSRF-Token")).toBe("csrf-reviewer");
          invoiceState = {
            ...invoiceState,
            status: "Approved",
            approved_by: 20,
            approved_at: "2026-12-10T10:05:00Z",
          };
          auditEvents.unshift({
            id: 2,
            sequence_no: 2,
            invoice_id: 501,
            actor_id: 20,
            actor_role_snapshot: "Reviewer",
            action: "INVOICE_APPROVED",
            entity_type: "invoice",
            entity_id: "501",
            reason: "All checks cleared",
            before_json: { status: "Matched" },
            after_json: { status: "Approved" },
            prev_hash: "1".repeat(64),
            event_hash: "2".repeat(64),
            created_at: "2026-12-10T10:05:00Z",
          });
          return jsonResponse({
            invoice_id: 501,
            status: "Approved",
            decided_by: 20,
            decided_at: "2026-12-10T10:05:00Z",
            reason: "All checks cleared",
          });
        }

        if (url === "/api/v1/invoices/501") return jsonResponse(invoiceState);
        if (url === "/api/v1/invoices/501/evidence") {
          return jsonResponse({
            invoice_id: 501,
            current_extraction_attempt_id: 1,
            evidence: [],
            line_candidates: [],
            correction_history: [],
          });
        }
        if (url === "/api/v1/invoices/501/extraction-status") {
          return jsonResponse({
            invoice_id: 501,
            invoice_status: invoiceState.status,
            is_preliminary: false,
            current_extraction_attempt_id: 1,
            attempts: [],
          });
        }
        if (url === "/api/v1/invoices/501/matching-runs") {
          return jsonResponse({ invoice_id: 501, current_matching_run_id: 1, runs: [] });
        }
        if (url.startsWith("/api/v1/audit")) {
          return jsonResponse({
            items: auditEvents,
            total: auditEvents.length,
            page: 1,
            page_size: 50,
          });
        }
        if (url.startsWith("/api/v1/invoices")) {
          return jsonResponse({
            items: [invoiceState],
            total: 1,
            page: 1,
            page_size: 20,
          });
        }
        return jsonResponse({ error_code: "NOT_FOUND", message: "Unknown mock path" }, 404);
      }),
    );

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const router = createMemoryRouter(appRoutes, { initialEntries: ["/invoices"] });

    const { container } = render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>,
    );

    const user = userEvent.setup();

    // 1. Unauthenticated /invoices -> /login?next=%2Finvoices -> Login as Uploader
    await screen.findByRole("button", { name: /Sign In/i });
    await user.type(screen.getByLabelText(/Username/i), "uploader.user");
    await user.type(screen.getByLabelText(/^Password/i), "Password123!");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    // Redirected to Invoice Queue; verify XSS-safe literal invoice string rendering
    expect(await screen.findByText("<script>alert(1)</script>-INV-501")).toBeInTheDocument();

    // Navigate to Upload page and upload PDF
    await user.click(
      within(screen.getByRole("navigation", { name: "Primary navigation" })).getByRole(
        "link",
        { name: "Upload Invoice" },
      ),
    );
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(fileInput, new File(["%PDF-1.4"], "inv-501.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: /Upload & Process Invoice/i }));
    await user.click(await screen.findByRole("link", { name: /Open Invoice #501/i }));

    // Uploader sees Workbench as read-only
    expect(await screen.findByText(/Reviewer role is required/i)).toBeInTheDocument();

    // Logout -> login as Reviewer
    await user.click(screen.getByRole("button", { name: /Log Out/i }));
    await user.type(await screen.findByLabelText(/Username/i), "reviewer.user");
    await user.type(screen.getByLabelText(/^Password/i), "Password123!");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    // Reviewer resumes straight onto /invoices/501 (?next=%2Finvoices%2F501) -> Overrides -> Approves
    await user.click(await screen.findByRole("button", { name: /Override Blocker/i }));
    await user.type(await screen.findByLabelText(/Override reason/i), "Approved PO surcharge");
    await user.type(screen.getByLabelText(/Evidence \/ approval reference/i), "EMAIL-501");
    await user.click(screen.getByRole("button", { name: /Confirm Override/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Approve Invoice/i })).not.toBeDisabled();
    });
    await user.click(screen.getByRole("button", { name: /Approve Invoice/i }));
    await user.click(await screen.findByRole("button", { name: /Confirm Approval/i }));
    expect(await screen.findByText(/Terminal status: Approved/i)).toBeInTheDocument();

    // Logout -> login as Admin -> check Audit Log & verify read-only
    await user.click(screen.getByRole("button", { name: /Log Out/i }));
    await user.type(await screen.findByLabelText(/Username/i), "admin.user");
    await user.type(screen.getByLabelText(/^Password/i), "Password123!");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    await user.click(
      within(await screen.findByRole("navigation", { name: "Primary navigation" })).getByRole(
        "link",
        { name: "Global Audit Log" },
      ),
    );
    expect(await screen.findByText("INVOICE_APPROVED")).toBeInTheDocument();
    expect(screen.getByText("BLOCKER_OVERRIDDEN")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve/i })).not.toBeInTheDocument();

    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });
});
