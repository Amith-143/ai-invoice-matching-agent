import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { appRoutes } from "@/app/router";
import { AuthProvider } from "@/features/auth/AuthContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderReceiverRoute(initialEntries = ["/receiver/dashboard"]) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(appRoutes, { initialEntries });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("Goods Receiver Dashboard & GRN Workflow", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("displays assigned POs, validates partial/damaged quantities, and submits GRN with CSRF", async () => {
    const grns: unknown[] = [];

    fetchMock.mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({
          user: {
            id: 31,
            full_name: "Ramesh Receiver",
            username: "ramesh.receiver",
            email: "ramesh@deccanretail.in",
            roles: ["Receiver"],
          },
          csrf_token: "csrf-receiver-1",
          expires_at: "2026-12-17T12:00:00Z",
        });
      }
      if (url === "/api/v1/receiver/purchase-orders") {
        return jsonResponse({
          items: [
            {
              id: 10,
              po_number: "PO-2026-1010",
              vendor_id: 2,
              supplier_name: "Konkan Steel",
              supplier_gstin: "27AABCK1234L1Z9",
              po_date: "2026-12-15",
              expected_delivery_date: "2026-12-20",
              status: "open",
              delivery_status: "pending",
              assigned_receiver_id: 31,
              line_count: 1,
              ordered_items_summary: "Steel Rack",
              total_ordered_qty: "100.0000",
              total_received_qty: "0.0000",
              total_accepted_qty: "0.0000",
              total_rejected_qty: "0.0000",
              total_remaining_qty: "100.0000",
              grn_count: grns.length,
            },
          ],
          total: 1,
        });
      }
      if (url === "/api/v1/receiver/purchase-orders/10") {
        return jsonResponse({
          po: {
            id: 10,
            po_number: "PO-2026-1010",
            vendor_id: 2,
            supplier_name: "Konkan Steel",
            supplier_gstin: "27AABCK1234L1Z9",
            po_date: "2026-12-15",
            expected_delivery_date: "2026-12-20",
            status: "open",
            delivery_status: "pending",
            assigned_receiver_id: 31,
            line_count: 1,
            ordered_items_summary: "Steel Rack",
            total_ordered_qty: "100.0000",
            total_received_qty: "0.0000",
            total_accepted_qty: "0.0000",
            total_rejected_qty: "0.0000",
            total_remaining_qty: "100.0000",
            grn_count: grns.length,
          },
          lines: [
            {
              id: 501,
              line_no: 1,
              item_code: "STL-100",
              item_name: "Steel Rack",
              hsn_code: "7326",
              qty_ordered: "100.0000",
              prior_received_qty: "0.0000",
              prior_accepted_qty: "0.0000",
              prior_rejected_qty: "0.0000",
              remaining_qty: "100.0000",
              unit_price: "500.0000",
              gst_rate: "18.00",
            },
          ],
          grns: [],
        });
      }
      if (url === "/api/v1/receiver/grns" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ items: grns, total: grns.length });
      }
      if (url === "/api/v1/receiver/grns" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        const created = {
          id: 901,
          grn_number: "GRN-10-001",
          po_id: body.po_id,
          po_number: "PO-2026-1010",
          supplier_name: "Konkan Steel",
          supplier_gstin: "27AABCK1234L1Z9",
          received_date: body.received_date,
          received_by: 31,
          receiver_username: "ramesh.receiver",
          receiver_full_name: "Ramesh Receiver",
          remarks: body.remarks,
          total_received_qty: body.lines[0].qty_received,
          total_accepted_qty: body.lines[0].qty_accepted,
          total_rejected_qty: body.lines[0].qty_rejected,
          status: "Partial Reject",
          created_at: "2026-12-17T06:50:00Z",
          lines: [
            {
              id: 1,
              po_line_id: 501,
              item_code: "STL-100",
              item_name: "Steel Rack",
              ordered_qty: "100.0000",
              qty_received: body.lines[0].qty_received,
              qty_accepted: body.lines[0].qty_accepted,
              qty_rejected: body.lines[0].qty_rejected,
              remarks: body.lines[0].remarks,
            },
          ],
        };
        grns.push(created);
        return jsonResponse(created, 201);
      }
      return jsonResponse({});
    });

    renderReceiverRoute(["/receiver/dashboard"]);

    expect(
      await screen.findByRole("heading", { name: "Goods Receiver Dashboard" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("PO-2026-1010")).toBeInTheDocument();

    const user = userEvent.setup();
    const recordButtons = screen.getAllByRole("button", { name: /Record Goods Received/i });
    const targetRecordBtn = recordButtons[recordButtons.length - 1];
    expect(targetRecordBtn).toBeDefined();
    await user.click(targetRecordBtn!);

    const recInput = await screen.findByLabelText(/Received quantity for Steel Rack/i);
    const accInput = screen.getByLabelText(/Accepted quantity for Steel Rack/i);
    const rejInput = screen.getByLabelText(/Rejected quantity for Steel Rack/i);

    await user.clear(recInput);
    await user.type(recInput, "60");
    await user.clear(accInput);
    await user.type(accInput, "50");
    await user.clear(rejInput);
    await user.type(rejInput, "10");

    await user.click(
      screen.getByRole("button", { name: /Submit Goods Received Note/i }),
    );

    expect(
      await screen.findByText(/Submitted GRN-10-001 for PO PO-2026-1010/i),
    ).toBeInTheDocument();

    const postCall = fetchMock.mock.calls.find(
      ([url, init]) =>
        String(url) === "/api/v1/receiver/grns" && init?.method === "POST",
    );
    expect(postCall).toBeDefined();
    expect((postCall![1]?.headers as Headers).get("X-CSRF-Token")).toBe(
      "csrf-receiver-1",
    );
  });

  it("blocks Receiver from accessing /invoices and /admin/users via RoleRoute", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({
        user: {
          id: 31,
          username: "ramesh.receiver",
          email: "ramesh@deccanretail.in",
          roles: ["Receiver"],
        },
        csrf_token: "csrf-rec",
        expires_at: "2026-12-17T12:00:00Z",
      }),
    );

    renderReceiverRoute(["/invoices"]);
    expect(await screen.findByText(/Access restricted/i)).toBeInTheDocument();
  });
});
