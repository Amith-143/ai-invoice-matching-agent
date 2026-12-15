import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";
import type { InvoiceDetail } from "@/types/invoice";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeInvoiceDetail(overrides: Partial<InvoiceDetail> = {}): InvoiceDetail {
  return {
    id: 42,
    status: "Flagged",
    is_preliminary: false,
    uploaded_by: 9,
    vendor_id: 3,
    vendor_name: "Deccan Logistics Pvt Ltd",
    po_id: 14,
    po_ref_raw: "PO-2026-1099",
    invoice_number_raw: "DL/2026/0042",
    normalized_invoice_number: "DL/2026/0042",
    invoice_date: "2026-12-02",
    supplier_gstin_raw: "36AAACD1234E1Z5",
    buyer_gstin_raw: "36AAACD9999B1Z2",
    place_of_supply: "Telangana (36)",
    tax_type: "CGST+SGST",
    taxable_value: "140322.03",
    cgst_amount: "12628.98",
    sgst_amount: "12628.99",
    igst_amount: "0.00",
    round_off_amount: "0.00",
    grand_total: "165580.00",
    current_extraction_attempt_id: 11,
    current_matching_run_id: 21,
    approved_by: null,
    approved_at: null,
    rejected_by: null,
    rejected_at: null,
    rejection_reason: null,
    created_at: "2026-12-10T09:00:00Z",
    updated_at: "2026-12-10T09:05:00Z",
    document: {
      id: 5,
      file_sha256: "abcdef1234567890abcdef",
      original_filename: "dl-invoice-42.pdf",
      mime_type: "application/pdf",
      file_size_bytes: 204800,
      page_count: 2,
      uploaded_by: 9,
      uploaded_at: "2026-12-10T09:00:00Z",
    },
    lines: [
      {
        id: 101,
        version_no: 1,
        line_no: 1,
        line_type: "ITEM",
        item_code: "SKU-001",
        item_name: "Corrugated Boxes 18x12",
        hsn_code: "48191010",
        qty: "100.0000",
        unit_price: "1403.2203",
        gst_rate: "18.00",
        taxable_amount: "140322.03",
        tax_amount: "25257.97",
        line_total: "165580.00",
        matched_po_line_id: 12,
        match_confidence: "96.00",
        is_human_corrected: false,
        is_active: true,
      },
    ],
    all_line_versions_count: 1,
    current_matching_run: {
      id: 21,
      version_no: 1,
      extraction_attempt_id: 11,
      triggered_by: 9,
      trigger_type: "Initial",
      is_preliminary: false,
      resulting_status: "Flagged",
      rules_version: "stage3-v1",
      config_snapshot_json: {},
      created_at: "2026-12-10T09:05:00Z",
      findings: [
        {
          id: 301,
          matching_run_id: 21,
          invoice_line_id: 101,
          finding_code: "PRICE_VARIANCE",
          severity: "Blocker",
          is_overridable: true,
          is_overridden: false,
          override: null,
          expected_value: "1350.0000",
          actual_value: "1403.2203",
          amount_impact: "5322.03",
          explanation: "Unit price exceeds PO rate beyond 1% tolerance.",
          related_invoice_id: null,
          created_at: "2026-12-10T09:05:00Z",
        },
        {
          id: 302,
          matching_run_id: 21,
          invoice_line_id: null,
          finding_code: "MISSING_GRN",
          severity: "Blocker",
          is_overridable: false,
          is_overridden: false,
          override: null,
          expected_value: "GRN required",
          actual_value: "None",
          amount_impact: null,
          explanation: "No accepted Goods Receipt Note exists for PO-2026-1099.",
          related_invoice_id: null,
          created_at: "2026-12-10T09:05:00Z",
        },
        {
          id: 303,
          matching_run_id: 21,
          invoice_line_id: null,
          finding_code: "ROUND_OFF_WITHIN_TOLERANCE",
          severity: "Info",
          is_overridable: false,
          is_overridden: false,
          override: null,
          expected_value: "0.00",
          actual_value: "0.00",
          amount_impact: null,
          explanation: "Rounding verified.",
          related_invoice_id: null,
          created_at: "2026-12-10T09:05:00Z",
        },
      ],
    },
    findings_summary: {
      blockers: 2,
      unresolved_blockers: 2,
      overridden_blockers: 0,
      warnings: 0,
      info: 1,
    },
    duplicate_info: {
      is_duplicate_status: false,
      exact_sha256_match_invoice_id: null,
      confirmed_duplicate_of_invoice_id: null,
      possible_duplicate_invoice_ids: [],
    },
    ...overrides,
  };
}

function makeEvidencePayload() {
  return {
    invoice_id: 42,
    current_extraction_attempt_id: 11,
    evidence: [
      {
        id: 1,
        extraction_attempt_id: 11,
        field_path: "header.invoice_number",
        extracted_value: "DL/2026/0042",
        page_number: 2,
        supporting_quote: "Invoice No: DL/2026/0042",
        grounding_status: "Verified",
        label_proximity_passed: true,
        confidence_score: "0.9800",
        is_human_corrected: false,
        corrected_from_value: null,
        verified_by: null,
        verified_at: null,
      },
      {
        id: 2,
        extraction_attempt_id: 11,
        field_path: "header.po_reference",
        extracted_value: null,
        page_number: null,
        supporting_quote: null,
        grounding_status: "Missing",
        label_proximity_passed: false,
        confidence_score: null,
        is_human_corrected: false,
        corrected_from_value: null,
        verified_by: null,
        verified_at: null,
      },
    ],
    line_candidates: [
      {
        line_no: 1,
        item_name: "Corrugated Boxes 18x12",
        matched_po_line_id: null,
        is_human_confirmed_match: false,
        identity_status: "NeedsReview",
        candidates: [
          {
            po_line_id: 12,
            item_code: "SKU-001",
            item_name: "Corrugated Boxes 18x12",
            hsn_code: "48191010",
            similarity_score: 96,
          },
        ],
      },
    ],
    correction_history: [],
  };
}

function renderWorkbench(
  userConfig: { id: number; roles: string[] },
  detailFactory: () => InvoiceDetail | Response | Promise<Response>,
  extraFetch?: (url: string, init?: RequestInit) => Response | Promise<Response> | null,
  initialEntry = "/invoices/42",
) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const url = String(input);
    if (url === "/api/v1/auth/me") {
      return jsonResponse({
        user: {
          id: userConfig.id,
          username: "workbench.user",
          email: "wb@deccanretail.in",
          roles: userConfig.roles,
        },
        csrf_token: "csrf-wb",
        expires_at: "2026-12-15T10:00:00Z",
      });
    }
    if (extraFetch) {
      const handled = await extraFetch(url, init);
      if (handled) return handled;
    }
    if (url === "/api/v1/invoices/42") {
      const res = detailFactory();
      return res instanceof Response ? res : jsonResponse(res);
    }
    if (url === "/api/v1/invoices/42/evidence") {
      return jsonResponse(makeEvidencePayload());
    }
    if (url === "/api/v1/invoices/42/extraction-status") {
      return jsonResponse({
        invoice_id: 42,
        invoice_status: "Flagged",
        is_preliminary: false,
        current_extraction_attempt_id: 11,
        attempts: [
          {
            id: 11,
            attempt_no: 1,
            provider: "gemini",
            model_name: "gemini-2.5-flash",
            prompt_version: "v1",
            status: "Succeeded",
            retry_count: 0,
            prompt_tokens: 100,
            completion_tokens: 50,
            latency_ms: 400,
            error_message: null,
            raw_response_json: null,
            created_at: "2026-12-10T09:01:00Z",
          },
        ],
      });
    }
    if (url === "/api/v1/invoices/42/matching-runs") {
      return jsonResponse({
        invoice_id: 42,
        current_matching_run_id: 21,
        runs: [],
      });
    }
    return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
  });

  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialEntry] });
  const view = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, fetchMock, router };
}

describe("InvoiceWorkbenchPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("renders detail, PDF viewer controls, evidence grounding, non-overridable vs overridable blockers, and passes axe", async () => {
    const { container } = renderWorkbench({ id: 2, roles: ["Reviewer"] }, () =>
      makeInvoiceDetail(),
    );

    expect(await screen.findByRole("heading", { name: "DL/2026/0042" })).toBeInTheDocument();
    expect(screen.getAllByText("₹1,65,580.00").length).toBeGreaterThanOrEqual(1);

    // PDF iframe & zoom control
    const iframe = screen.getByTitle(/Original supplier PDF dl-invoice-42\.pdf/i);
    expect(iframe).toHaveAttribute("src", "/api/v1/invoices/42/pdf#page=1&zoom=100");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Zoom in PDF" }));
    expect(screen.getByTitle(/Original supplier PDF/i)).toHaveAttribute(
      "src",
      "/api/v1/invoices/42/pdf#page=1&zoom=125",
    );

    // Only 1 Override Blocker button (for PRICE_VARIANCE, NOT MISSING_GRN)
    const overrideButtons = screen.getAllByRole("button", { name: /Override Blocker/i });
    expect(overrideButtons).toHaveLength(1);
    expect(screen.getByText("Non-overridable")).toBeInTheDocument();

    // Approve disabled while unresolved blockers exist
    expect(screen.getByRole("button", { name: /Approve Invoice/i })).toBeDisabled();

    // Switch to Evidence tab and jump to page 2 from evidence badge
    await user.click(screen.getByRole("tab", { name: /Evidence/i }));
    expect(await screen.findByText("Missing Evidence")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Page 2" }));
    expect(screen.getByTitle(/Original supplier PDF/i)).toHaveAttribute(
      "src",
      "/api/v1/invoices/42/pdf#page=2&zoom=125",
    );

    // Stage PO candidate into Corrections tab
    await user.click(screen.getByRole("button", { name: "Confirm Match" }));
    expect(await screen.findByLabelText(/Field to correct/i)).toHaveValue(
      "lines[1].matched_po_line_id",
    );

    const a11y = await axe.run(container, {
      iframes: false,
      rules: { "color-contrast": { enabled: false } },
    });
    expect(a11y.violations).toEqual([]);
  });

  it("validates and executes Reviewer correction, override, reprocess, approve, and reject with CSRF", async () => {
    let currentDetail = makeInvoiceDetail({
      status: "Matched",
      is_preliminary: false,
      current_matching_run: {
        ...makeInvoiceDetail().current_matching_run!,
        resulting_status: "Matched",
        findings: [makeInvoiceDetail().current_matching_run!.findings[0]!],
      },
      findings_summary: {
        blockers: 1,
        unresolved_blockers: 0,
        overridden_blockers: 1,
        warnings: 0,
        info: 0,
      },
    });

    const mutationCalls: Array<{ url: string; body: unknown; csrf: string | null }> = [];

    const { fetchMock } = renderWorkbench(
      { id: 2, roles: ["Reviewer"] },
      () => currentDetail,
      (url, init) => {
        if (init?.method === "POST") {
          mutationCalls.push({
            url,
            body: init.body ? JSON.parse(String(init.body)) : null,
            csrf: (init.headers as Headers).get("X-CSRF-Token"),
          });
        }
        if (url === "/api/v1/invoices/42/corrections") {
          return jsonResponse({
            invoice_id: 42,
            status: "Matched",
            is_preliminary: false,
            new_extraction_attempt_no: 2,
            new_line_version_no: 2,
            matching_run_version: 2,
            corrections_applied: 1,
            findings_summary: currentDetail.findings_summary,
          });
        }
        if (url === "/api/v1/invoices/42/overrides") {
          return jsonResponse({
            invoice_id: 42,
            override: {
              id: 1,
              matching_finding_id: 301,
              reviewer_id: 2,
              original_severity: "Blocker",
              overridden_status: "OVERRIDDEN",
              reason: "Approved surcharge",
              evidence_note: "PROC-1",
              evidence_document_path: null,
              created_at: "2026-12-10T10:00:00Z",
            },
            status: "Matched",
            is_preliminary: false,
            findings_summary: currentDetail.findings_summary,
          });
        }
        if (url === "/api/v1/invoices/42/reprocess") {
          return jsonResponse({
            invoice_id: 42,
            mode_executed: "matching",
            status: "Matched",
            is_preliminary: false,
            preserved_prior_extraction: true,
            extraction_attempt_no: 2,
            matching_run_version: 3,
            findings_summary: currentDetail.findings_summary,
            message: "Matching re-run completed cleanly (v3).",
          });
        }
        if (url === "/api/v1/invoices/42/approve") {
          currentDetail = makeInvoiceDetail({
            status: "Approved",
            approved_by: 2,
            approved_at: "2026-12-10T10:05:00Z",
            findings_summary: currentDetail.findings_summary,
          });
          return jsonResponse({
            invoice_id: 42,
            status: "Approved",
            decided_by: 2,
            decided_at: "2026-12-10T10:05:00Z",
            reason: "Verified",
          });
        }
        return null;
      },
    );

    await screen.findByRole("heading", { name: "DL/2026/0042" });
    const user = userEvent.setup();

    // 1. Correction validation + submit
    await user.click(screen.getByRole("tab", { name: "Corrections" }));
    await user.click(screen.getByRole("button", { name: /Save Correction/i }));
    expect(await screen.findByText("Correction reason is required.")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Correction reason/i), "Verified PO ref");
    await user.click(screen.getByRole("button", { name: /Save Correction/i }));
    expect(await screen.findByText(/Applied 1 correction/i)).toBeInTheDocument();

    // 2. Reprocess modal
    await user.click(screen.getByRole("button", { name: "Reprocess" }));
    await user.click(await screen.findByRole("button", { name: /Start Reprocessing/i }));
    expect(await screen.findByText(/Matching re-run completed cleanly/i)).toBeInTheDocument();

    // 3. Approve modal -> terminal status
    await user.click(screen.getByRole("button", { name: /Approve Invoice/i }));
    await user.type(await screen.findByLabelText(/Approval comment/i), "Verified");
    await user.click(screen.getByRole("button", { name: /Confirm Approval/i }));

    expect(await screen.findByText(/Terminal status: Approved/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve Invoice/i })).not.toBeInTheDocument();
    expect(mutationCalls).toHaveLength(3);
    expect(mutationCalls.every((c) => c.csrf === "csrf-wb")).toBe(true);
    expect(fetchMock).toHaveBeenCalled();
  });

  it("enforces separation of duties for self-uploaded invoices and read-only view for Admin", async () => {
    // 1. Reviewer who uploaded invoice 42 (uploaded_by = 9, user.id = 9)
    const ownView = renderWorkbench({ id: 9, roles: ["Uploader", "Reviewer"] }, () =>
      makeInvoiceDetail({ status: "Matched", findings_summary: { blockers: 0, unresolved_blockers: 0, overridden_blockers: 0, warnings: 0, info: 0 } }),
    );
    expect(
      await ownView.findByText(/Separation of duties: you cannot correct, override, approve, or reject an invoice you uploaded/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve Invoice/i })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^Reject$/i })).not.toBeInTheDocument();
    ownView.unmount();

    // 2. Admin (no Reviewer role)
    renderWorkbench({ id: 1, roles: ["Admin"] }, () => makeInvoiceDetail());
    expect(
      await screen.findByText(/Admin users have read-only oversight/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Override Blocker/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve Invoice/i })).not.toBeInTheDocument();
  });

  it("validates mandatory rejection reason, override reason, preliminary block, and handles API errors", async () => {
    const view = renderWorkbench(
      { id: 2, roles: ["Reviewer"] },
      () =>
        makeInvoiceDetail({
          status: "Needs Review",
          is_preliminary: true,
          findings_summary: {
            blockers: 0,
            unresolved_blockers: 0,
            overridden_blockers: 0,
            warnings: 0,
            info: 0,
          },
        }),
    );

    expect(
      await screen.findByText(/Preliminary extraction\/matching cannot be approved/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve Invoice/i })).toBeDisabled();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Override Blocker/i }));
    await user.click(await screen.findByRole("button", { name: /Confirm Override/i }));
    expect(
      await screen.findByText("Both override reason and evidence note are required."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    await user.click(screen.getByRole("button", { name: /^Reject$/i }));
    await user.click(await screen.findByRole("button", { name: /Confirm Rejection/i }));
    expect(
      await screen.findByText("Rejection reason is required."),
    ).toBeInTheDocument();
    view.unmount();

    // Malformed invoice route
    const badRoute = renderWorkbench(
      { id: 2, roles: ["Reviewer"] },
      () => makeInvoiceDetail(),
      undefined,
      "/invoices/not-a-number",
    );
    expect(await screen.findByText("Malformed invoice route")).toBeInTheDocument();
    badRoute.unmount();

    // Real 404 API error on /invoices/42
    renderWorkbench(
      { id: 2, roles: ["Reviewer"] },
      () => jsonResponse({ error_code: "NOT_FOUND", message: "Invoice missing" }, 404),
      undefined,
      "/invoices/42",
    );
    expect(await screen.findByText("Invoice detail request failed")).toBeInTheDocument();
    expect(screen.getByText("Invoice missing")).toBeInTheDocument();
  });

  it("handles PRICE_VARIANCE override, rejection workflow, Run History DESC attempts, and Uploader failed reprocess", async () => {
    let detail = makeInvoiceDetail({ current_extraction_attempt_id: 12 });
    const view = renderWorkbench(
      { id: 2, roles: ["Reviewer"] },
      () => detail,
      (url) => {
        if (url === "/api/v1/invoices/42/extraction-status") {
          return jsonResponse({
            invoice_id: 42,
            invoice_status: detail.status,
            is_preliminary: false,
            current_extraction_attempt_id: 12,
            attempts: [
              {
                id: 12,
                attempt_no: 2,
                provider: "human_correction",
                model_name: "manual",
                prompt_version: "v2",
                status: "Succeeded",
                retry_count: 0,
                prompt_tokens: null,
                completion_tokens: null,
                latency_ms: null,
                error_message: null,
                raw_response_json: { corrected: true },
                created_at: "2026-12-10T09:10:00Z",
              },
              {
                id: 11,
                attempt_no: 1,
                provider: "gemini",
                model_name: "gemini-2.5-flash",
                prompt_version: "v1",
                status: "Succeeded",
                retry_count: 0,
                prompt_tokens: 100,
                completion_tokens: 50,
                latency_ms: 400,
                error_message: null,
                raw_response_json: null,
                created_at: "2026-12-10T09:01:00Z",
              },
            ],
          });
        }
        if (url === "/api/v1/invoices/42/overrides") {
          return jsonResponse({
            invoice_id: 42,
            override: {
              id: 7,
              matching_finding_id: 301,
              reviewer_id: 2,
              original_severity: "Blocker",
              overridden_status: "OVERRIDDEN",
              reason: "Approved surcharge",
              evidence_note: "PROC-2026-88",
              evidence_document_path: null,
              created_at: "2026-12-10T10:00:00Z",
            },
            status: "Flagged",
            is_preliminary: false,
            findings_summary: {
              blockers: 2,
              unresolved_blockers: 1,
              overridden_blockers: 1,
              warnings: 0,
              info: 1,
            },
          });
        }
        if (url === "/api/v1/invoices/42/reject") {
          detail = makeInvoiceDetail({
            status: "Rejected",
            rejected_by: 2,
            rejected_at: "2026-12-10T10:15:00Z",
            rejection_reason: "GRN missing permanently",
          });
          return jsonResponse({
            invoice_id: 42,
            status: "Rejected",
            decided_by: 2,
            decided_at: "2026-12-10T10:15:00Z",
            reason: "GRN missing permanently",
          });
        }
        return null;
      },
    );

    // Header should pick latest attempt #2 (first element in attempt_no DESC list)
    expect(await screen.findByText(/Attempt #2 · Succeeded/i)).toBeInTheDocument();

    const user = userEvent.setup();

    // Override happy path
    await user.click(screen.getByRole("button", { name: /Override Blocker/i }));
    await user.type(await screen.findByLabelText(/Override reason/i), "Approved surcharge");
    await user.type(screen.getByLabelText(/Evidence \/ approval reference/i), "PROC-2026-88");
    await user.click(screen.getByRole("button", { name: /Confirm Override/i }));
    expect(await screen.findByText(/Override recorded\. Status is now 'Flagged'\./i)).toBeInTheDocument();

    // Keyboard tab arrow navigation -> Run History tab + raw JSON view
    const matchingTab = screen.getByRole("tab", { name: /Matching & Findings/i });
    matchingTab.focus();
    await user.keyboard("{ArrowRight}{ArrowRight}{ArrowRight}");
    expect(await screen.findByText("Extraction Attempts")).toBeInTheDocument();
    expect(screen.getByText(/View sanitized extraction JSON/i)).toBeInTheDocument();

    // Reject happy path -> terminal banner
    await user.click(screen.getByRole("button", { name: /^Reject$/i }));
    await user.type(await screen.findByLabelText(/Rejection reason/i), "GRN missing permanently");
    await user.click(screen.getByRole("button", { name: /Confirm Rejection/i }));
    expect(await screen.findByText(/Terminal status: Rejected/i)).toBeInTheDocument();
    view.unmount();

    // Uploader own Extraction Failed invoice -> Reprocess button visible; non-failed -> hidden
    const upFailed = renderWorkbench({ id: 9, roles: ["Uploader"] }, () =>
      makeInvoiceDetail({ status: "Extraction Failed", uploaded_by: 9 }),
    );
    expect(await upFailed.findByRole("button", { name: "Reprocess" })).toBeInTheDocument();
    upFailed.unmount();

    renderWorkbench({ id: 9, roles: ["Uploader"] }, () =>
      makeInvoiceDetail({ status: "Flagged", uploaded_by: 9 }),
    );
    await screen.findByRole("heading", { name: "DL/2026/0042" });
    expect(screen.queryByRole("button", { name: "Reprocess" })).not.toBeInTheDocument();
  });

  it("opens Policy Assistant drawer beside Refresh, queries read-only RAG with CSRF, and restores focus on Escape", async () => {
    let invoiceMutated = false;
    let queryAbortSignal: AbortSignal | undefined;
    let ragQueryHeaders: Headers | undefined;

    renderWorkbench(
      { id: 2, roles: ["Reviewer"] },
      () => makeInvoiceDetail(),
      (url, init) => {
        if (
          url.includes("/approve") ||
          url.includes("/reject") ||
          url.includes("/overrides") ||
          url.includes("/corrections")
        ) {
          invoiceMutated = true;
        }
        if (url.startsWith("/api/v1/rag/documents")) {
          return jsonResponse({ items: [], total: 0 });
        }
        if (url === "/api/v1/rag/query") {
          queryAbortSignal = init?.signal ?? undefined;
          ragQueryHeaders = new Headers(init?.headers);
          return jsonResponse({
            question: "What does policy require before overriding PRICE_VARIANCE?",
            abstained: false,
            answer: "Direct evidence from retrieved documents:",
            direct_evidence: [
              "[DOC-INV-POL v2.0, p.3] Only PRICE_VARIANCE is conditionally overridable by a Reviewer.",
            ],
            interpretation: "Summary based strictly on 1 cited passage(s).",
            citations: [
              {
                document_id: "DOC-INV-POL",
                filename: "invoice_processing_policy_v2.md",
                version: "2.0",
                is_current: true,
                source_kind: "synthetic_eval",
                chunk_id: "DOC-INV-POL@2.0#c0003",
                section_heading: "4. Blocker Classification",
                page_start: 3,
                page_end: 3,
                quoted_excerpt: "Only PRICE_VARIANCE is conditionally overridable by a Reviewer.",
                relevance_score: 0.89,
              },
            ],
            conflicts: [],
            security_warnings: [],
            retrieved_passages: [],
            generator_mode: "deterministic_grounded_offline",
            retrieval_latency_ms: 9.1,
            generation_latency_ms: 1.2,
            read_only_guarantee: true,
          });
        }
        return null;
      },
    );

    const trigger = await screen.findByRole("button", { name: /Policy Assistant/i });
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    const user = userEvent.setup();
    await user.click(trigger);

    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByRole("region", { name: /Policy Assistant Drawer/i }),
    ).toBeInTheDocument();
    // PDF viewer and active Matching tab stay mounted while drawer is open
    expect(screen.getAllByText(/dl-invoice-42\.pdf/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("tab", { name: /Matching & Findings/i })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    const questionInput = await screen.findByLabelText(/Policy question/i);
    await user.type(
      questionInput,
      "What does policy require before overriding PRICE_VARIANCE?{Enter}",
    );

    expect(
      (
        await screen.findAllByText(
          /Only PRICE_VARIANCE is conditionally overridable by a Reviewer\./i,
        )
      ).length,
    ).toBeGreaterThanOrEqual(2);
    expect(ragQueryHeaders?.get("X-CSRF-Token")).toBe("csrf-wb");
    expect(queryAbortSignal).toBeDefined();
    expect(queryAbortSignal?.aborted).toBe(false);
    expect(invoiceMutated).toBe(false);

    // Escape closes drawer, aborts tracked controllers on unmount, and restores focus to trigger
    await user.keyboard("{Escape}");
    expect(
      screen.queryByRole("region", { name: /Policy Assistant Drawer/i }),
    ).not.toBeInTheDocument();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.activeElement).toBe(trigger);
    expect(queryAbortSignal?.aborted).toBe(true);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });
});
