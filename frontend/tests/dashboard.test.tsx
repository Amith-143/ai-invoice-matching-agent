import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";
import { INVOICE_STATUSES } from "@/types/domain";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderDashboardApp(roles: string[] = ["Reviewer"], fetchMockImpl: typeof fetch) {
  vi.stubGlobal("fetch", fetchMockImpl);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });
  const router = createMemoryRouter(appRoutes, { initialEntries: ["/reviewer/dashboard"] });
  const view = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, client, router, roles };
}

function makeAuthFetch(
  roles: string[],
  invoiceHandler: (url: string) => Response | Promise<Response>,
) {
  return vi.fn<typeof fetch>(async (input) => {
    const url = String(input);
    if (url === "/api/v1/auth/me") {
      return jsonResponse({
        user: {
          id: 7,
          username: "ops.user",
          email: "ops@deccanretail.in",
          roles,
        },
        csrf_token: "csrf-dash",
        expires_at: "2026-12-15T10:00:00Z",
      });
    }
    return invoiceHandler(url);
  });
}

describe("DashboardPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("renders status counts, recent activity, Uploader shortcut, caches queries, and supports Refresh", async () => {
    const counts: Record<string, number> = {
      Uploaded: 2,
      Extracting: 1,
      "Extraction Failed": 1,
      "Needs Review": 4,
      Flagged: 3,
      Matched: 5,
      Approved: 12,
      Rejected: 2,
      Duplicate: 1,
    };

    const fetchMock = makeAuthFetch(["Uploader", "Reviewer"], (url) => {
      const parsed = new URL(url, "http://localhost");
      const statusParam = parsed.searchParams.get("status");
      if (!statusParam) {
        return jsonResponse({
          items: [
            {
              id: 101,
              status: "Needs Review",
              is_preliminary: true,
              uploaded_by: 7,
              vendor_id: 2,
              vendor_name: "Telangana Paper Mills",
              po_id: 5,
              po_ref_raw: "PO-2026-1005",
              invoice_number_raw: "TPM/2026/088",
              normalized_invoice_number: "TPM/2026/088",
              invoice_date: "2026-12-01",
              tax_type: "CGST_SGST",
              taxable_value: "100000.00",
              grand_total: "118000.00",
              current_extraction_attempt_id: 1,
              current_matching_run_id: 1,
              created_at: "2026-12-14T08:00:00Z",
              updated_at: "2026-12-14T08:00:00Z",
            },
          ],
          total: 31,
          page: 1,
          page_size: 5,
        });
      }
      return jsonResponse({
        items: [],
        total: counts[statusParam] ?? 0,
        page: 1,
        page_size: 1,
      });
    });

    const { container } = renderDashboardApp(["Uploader", "Reviewer"], fetchMock);

    expect(await screen.findByText("TPM/2026/088")).toBeInTheDocument();
    expect(screen.getByText("₹1,18,000.00")).toBeInTheDocument();
    expect(screen.getByText("31")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(
      within(screen.getByRole("main")).getByRole("link", { name: /Upload Invoice/i }),
    ).toBeInTheDocument();

    // 1 /auth/me + 1 unfiltered recent/total + 9 per-status count requests = 11
    for (const s of INVOICE_STATUSES) {
      expect(screen.getAllByText(s).length).toBeGreaterThanOrEqual(1);
    }
    const callsBeforeRefresh = fetchMock.mock.calls.length;
    expect(callsBeforeRefresh).toBe(11);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Refresh/i }));

    await waitFor(() => {
      expect(fetchMock.mock.calls.length).toBeGreaterThan(callsBeforeRefresh);
    });

    const a11y = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(a11y.violations).toEqual([]);
  });

  it("shows empty dashboard state without upload shortcut for Reviewer-only user", async () => {
    const fetchMock = makeAuthFetch(["Reviewer"], () =>
      jsonResponse({ items: [], total: 0, page: 1, page_size: 5 }),
    );

    renderDashboardApp(["Reviewer"], fetchMock);

    expect(await screen.findByText("No invoices found")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Upload Invoice/i })).not.toBeInTheDocument();
  });

  it("shows loading skeletons and surfaces API errors with Retry", async () => {
    let shouldFail = true;
    const pendingResolvers: Array<(res: Response) => void> = [];
    const fetchMock = makeAuthFetch(["Reviewer"], () => {
      if (shouldFail) {
        return new Promise<Response>((resolve) => {
          pendingResolvers.push(resolve);
        });
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 5 });
    });

    renderDashboardApp(["Reviewer"], fetchMock);

    expect(await screen.findByLabelText("Loading recent invoices")).toBeInTheDocument();

    await waitFor(() => {
      expect(pendingResolvers.length).toBeGreaterThanOrEqual(1);
    });
    for (const resolve of pendingResolvers) {
      resolve(
        jsonResponse({ error_code: "INTERNAL_SERVER_ERROR", message: "DB down" }, 500),
      );
    }

    expect(
      await screen.findByText("Unable to load complete dashboard counts"),
    ).toBeInTheDocument();

    shouldFail = false;
    const user = userEvent.setup();
    await user.click(screen.getAllByRole("button", { name: "Retry" })[0]!);

    expect(await screen.findByText("No invoices found")).toBeInTheDocument();
  });
});
