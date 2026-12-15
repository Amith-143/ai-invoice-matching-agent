import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";
import type { AuditEvent } from "@/types/invoice";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SAMPLE_EVENTS: AuditEvent[] = [
  {
    id: 102,
    sequence_no: 12,
    invoice_id: 42,
    actor_id: 2,
    actor_role_snapshot: "Reviewer",
    action: "INVOICE_APPROVED",
    entity_type: "invoice",
    entity_id: "42",
    reason: "Verified against PO-2026-1099",
    before_json: { status: "Matched" },
    after_json: { status: "Approved" },
    prev_hash: "a".repeat(64),
    event_hash: "b".repeat(64),
    created_at: "2026-12-10T10:15:00Z",
  },
  {
    id: 101,
    sequence_no: 11,
    invoice_id: 42,
    actor_id: 9,
    actor_role_snapshot: "Uploader",
    action: "INVOICE_UPLOADED",
    entity_type: "invoice",
    entity_id: "42",
    reason: null,
    before_json: null,
    after_json: { status: "Matched" },
    prev_hash: "0".repeat(64),
    event_hash: "a".repeat(64),
    created_at: "2026-12-10T09:00:00Z",
  },
];

function renderAuditPage(
  roles: string[],
  auditHandler: (url: string) => Response | Promise<Response>,
  initialEntry = "/audit",
) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const url = String(input);
    if (url === "/api/v1/auth/me") {
      return jsonResponse({
        user: {
          id: 1,
          username: "audit.user",
          email: "audit@deccanretail.in",
          roles,
        },
        csrf_token: "csrf-audit",
        expires_at: "2026-12-15T10:00:00Z",
      });
    }
    return auditHandler(url);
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

describe("AdminAuditPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("renders Admin read-only audit overview, filters, pagination, hash-chain modal, and zero axe violations", async () => {
    const { container, router } = renderAuditPage(["Admin"], (url) => {
      const parsed = new URL(url, "http://localhost");
      const action = parsed.searchParams.get("action");
      const invoiceId = parsed.searchParams.get("invoice_id");
      const page = Number(parsed.searchParams.get("page") ?? "1");

      if (action === "NON_EXISTENT") {
        return jsonResponse({ items: [], total: 0, page: 1, page_size: 50 });
      }
      if (invoiceId === "42") {
        return jsonResponse({
          items: [SAMPLE_EVENTS[0]!],
          total: 1,
          page: 1,
          page_size: 50,
        });
      }
      return jsonResponse({
        items: page === 2 ? [SAMPLE_EVENTS[1]!] : SAMPLE_EVENTS,
        total: 80,
        page,
        page_size: 50,
      });
    });

    expect(await screen.findByText("#12")).toBeInTheDocument();
    expect(screen.getByText(/Seq #11–#12 · Link verified on page/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Read-only oversight \(no Reviewer approval or edit actions\)/i),
    ).toBeInTheDocument();

    // Confirm zero Reviewer/Approval buttons on Audit page
    expect(screen.queryByRole("button", { name: /Approve/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Override/i })).not.toBeInTheDocument();

    const user = userEvent.setup();

    // Inspect Event Modal -> verify SHA-256 hashes + snapshots -> close with Escape
    await user.click(screen.getByRole("button", { name: "Inspect audit event #12" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("a".repeat(64))).toBeInTheDocument();
    expect(screen.getByText("b".repeat(64))).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Pagination
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => {
      expect(router.state.location.search).toContain("page=2");
    });

    // Filter by invoice_id -> resets page
    await user.type(screen.getByLabelText("Invoice ID"), "42");
    await user.click(screen.getByRole("button", { name: /Apply Filters/i }));
    await waitFor(() => {
      expect(router.state.location.search).toContain("invoice_id=42");
      expect(router.state.location.search).not.toContain("page=2");
    });

    // Empty state on non-matching action
    await user.type(screen.getByLabelText("Event action"), "NON_EXISTENT");
    await user.click(screen.getByRole("button", { name: /Apply Filters/i }));
    expect(await screen.findByText("No audit events found")).toBeInTheDocument();

    // Clear filters
    await user.click(screen.getAllByRole("button", { name: /Clear Filters/i })[0]!);
    expect(await screen.findByText("#12")).toBeInTheDocument();

    const a11y = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(a11y.violations).toEqual([]);
  });

  it("blocks non-Admin users from Global Audit Log without hitting /api/v1/audit", async () => {
    const { fetchMock } = renderAuditPage(["Reviewer"], () =>
      jsonResponse({ items: [], total: 0, page: 1, page_size: 50 }),
    );

    expect(await screen.findByText("Access restricted")).toBeInTheDocument();
    const auditCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).startsWith("/api/v1/audit"),
    );
    expect(auditCalls).toHaveLength(0);
  });

  it("displays API error banner and retries on failure", async () => {
    let fail = true;
    renderAuditPage(["Admin"], () => {
      if (fail) {
        return jsonResponse(
          { error_code: "INTERNAL_SERVER_ERROR", message: "Audit table unavailable." },
          500,
        );
      }
      return jsonResponse({ items: SAMPLE_EVENTS, total: 2, page: 1, page_size: 50 });
    });

    expect(await screen.findByText("Failed to load global audit log")).toBeInTheDocument();
    expect(screen.getByText("Audit table unavailable.")).toBeInTheDocument();

    fail = false;
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("#12")).toBeInTheDocument();
  });
});
