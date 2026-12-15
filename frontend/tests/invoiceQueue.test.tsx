import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderQueue(initialUrl = "/invoices", fetchImpl: typeof fetch) {
  vi.stubGlobal("fetch", fetchImpl);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialUrl] });
  const view = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, router };
}

describe("InvoiceQueuePage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("lists invoices, applies URL-persisted filters, preserves filters on pagination, and clears filters", async () => {
    const requestedUrls: string[] = [];
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({
          user: { id: 1, username: "rev1", email: "r@deccanretail.in", roles: ["Reviewer"] },
          csrf_token: "csrf-q",
          expires_at: "2026-12-15T10:00:00Z",
        });
      }
      requestedUrls.push(url);
      const parsed = new URL(url, "http://localhost");
      const page = Number(parsed.searchParams.get("page") ?? "1");
      const status = parsed.searchParams.get("status");
      const invNo = parsed.searchParams.get("invoice_number");

      if (invNo === "MISSING") {
        return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
      }

      return jsonResponse({
        items: [
          {
            id: page === 2 ? 22 : 11,
            status: status ?? "Flagged",
            is_preliminary: false,
            uploaded_by: 3,
            vendor_id: 4,
            vendor_name: "Deccan Packaging Ltd",
            po_id: 8,
            po_ref_raw: "PO-2026-08",
            invoice_number_raw: page === 2 ? "DP/022" : "DP/011",
            normalized_invoice_number: page === 2 ? "DP/022" : "DP/011",
            invoice_date: "2026-12-05",
            tax_type: "IGST",
            taxable_value: "140000.00",
            grand_total: "162250.00",
            current_extraction_attempt_id: 2,
            current_matching_run_id: 2,
            created_at: "2026-12-10T09:30:00Z",
            updated_at: "2026-12-10T09:30:00Z",
          },
        ],
        total: 40,
        page,
        page_size: 20,
      });
    });

    const { container, router } = renderQueue("/invoices", fetchMock);

    expect(await screen.findByText("DP/011")).toBeInTheDocument();
    expect(screen.getByText("₹1,62,250.00")).toBeInTheDocument();

    const user = userEvent.setup();

    // Filter by status
    await user.selectOptions(screen.getByLabelText("Status"), "Flagged");
    await waitFor(() => {
      expect(router.state.location.search).toContain("status=Flagged");
    });

    // Paginate while keeping status=Flagged
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("DP/022")).toBeInTheDocument();
    expect(router.state.location.search).toContain("status=Flagged");
    expect(router.state.location.search).toContain("page=2");

    // Search non-matching invoice number resets to page 1 & shows empty state
    const invInput = screen.getByLabelText("Invoice number");
    await user.type(invInput, "MISSING");
    await user.click(screen.getByRole("button", { name: /Apply Filters/i }));
    expect(await screen.findByText("No matching invoices")).toBeInTheDocument();
    expect(router.state.location.search).toContain("invoice_number=MISSING");
    expect(router.state.location.search).not.toContain("page=2");

    // Clear filters
    await user.click(
      within(screen.getByRole("form", { name: "Invoice filters" })).getByRole("button", {
        name: /Clear Filters/i,
      }),
    );
    expect(await screen.findByText("DP/011")).toBeInTheDocument();
    expect(router.state.location.search).toBe("");

    // Date validation check
    await user.type(screen.getByLabelText("Date from"), "2026-12-10");
    await user.type(screen.getByLabelText("Date to"), "2026-12-01");
    expect(
      await screen.findByText("Date From cannot be later than Date To."),
    ).toBeInTheDocument();

    const a11y = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(a11y.violations).toEqual([]);
  });

  it("shows API error banner when invoice listing fails", async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      if (String(input) === "/api/v1/auth/me") {
        return jsonResponse({
          user: { id: 1, username: "rev1", email: "r@deccanretail.in", roles: ["Reviewer"] },
          csrf_token: "csrf-q",
          expires_at: "2026-12-15T10:00:00Z",
        });
      }
      return jsonResponse(
        { error_code: "INTERNAL_SERVER_ERROR", message: "Query timed out." },
        500,
      );
    });

    renderQueue("/invoices", fetchMock);
    expect(await screen.findByText("Failed to load invoices")).toBeInTheDocument();
    expect(screen.getByText("Query timed out.")).toBeInTheDocument();
  });
});
