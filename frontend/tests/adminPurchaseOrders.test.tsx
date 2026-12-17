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

function renderAdminPoRoute() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(appRoutes, {
    initialEntries: ["/admin/purchase-orders"],
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("Admin Purchase Order Management", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("allows Admin to add supplier, create PO, and assign active Receiver", async () => {
    const vendors = [
      {
        id: 1,
        name: "Konkan Steel Supplies",
        gstin: "27AABCK1234L1Z9",
        state_name: "Maharashtra",
        state_code: "27",
        is_active: true,
        created_at: "2026-12-17T06:00:00Z",
      },
    ];
    const purchaseOrders: unknown[] = [];

    fetchMock.mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({
          user: {
            id: 1,
            full_name: "Amith Admin",
            username: "Amith-143",
            email: "admin@deccanretail.in",
            roles: ["Admin"],
          },
          csrf_token: "csrf-admin-1",
          expires_at: "2026-12-17T12:00:00Z",
        });
      }
      if (url === "/api/v1/admin/vendors") {
        return jsonResponse({ items: vendors, total: vendors.length });
      }
      if (url === "/api/v1/admin/users") {
        return jsonResponse({
          items: [
            {
              id: 21,
              full_name: "Ramesh Receiver",
              username: "ramesh.rec",
              email: "ramesh@deccanretail.in",
              roles: ["Receiver"],
              is_active: true,
              created_at: "2026-12-17T06:00:00Z",
            },
          ],
          total: 1,
        });
      }
      if (url === "/api/v1/admin/purchase-orders" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ items: purchaseOrders, total: purchaseOrders.length });
      }
      if (url === "/api/v1/admin/purchase-orders" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        const created = {
          po: {
            id: 101,
            po_number: body.po_number,
            vendor_id: body.vendor_id,
            supplier_name: "Konkan Steel Supplies",
            supplier_gstin: "27AABCK1234L1Z9",
            po_date: body.po_date,
            expected_delivery_date: body.expected_delivery_date,
            bill_to_state_code: body.bill_to_state_code,
            ship_to_state_code: body.ship_to_state_code,
            status: "open",
            delivery_status: "pending",
            assigned_receiver_id: body.assigned_receiver_id,
            assigned_receiver_username: body.assigned_receiver_id ? "ramesh.rec" : null,
            assigned_receiver_full_name: body.assigned_receiver_id ? "Ramesh Receiver" : null,
            line_count: body.lines.length,
            ordered_items_summary: body.lines[0].item_name,
            total_before_gst: "1000.00",
            total_gst_amount: "180.00",
            total_po_value: "1180.00",
            total_ordered_qty: "10.0000",
            total_received_qty: "0.0000",
            total_accepted_qty: "0.0000",
            total_rejected_qty: "0.0000",
            total_remaining_qty: "10.0000",
            grn_count: 0,
            created_at: "2026-12-17T06:00:00Z",
          },
          lines: [],
          grns: [],
        };
        purchaseOrders.push(created.po);
        return jsonResponse(created, 201);
      }
      return jsonResponse({});
    });

    renderAdminPoRoute();

    expect(
      await screen.findByRole("heading", { name: /Purchase Orders & Receiver Assignment/i }),
    ).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText(/PO Number/i), "PO-2026-5001");
    await user.selectOptions(screen.getByLabelText(/Supplier/i), "1");
    await user.selectOptions(screen.getByLabelText(/Assign Receiver/i), "21");
    await user.type(screen.getByLabelText(/Line 1 Item Description/i), "Steel Shelf");
    await user.type(screen.getByLabelText(/Line 1 HSN Code/i), "7326");

    await user.click(screen.getByRole("button", { name: /Save Purchase Order/i }));

    expect(
      await screen.findByText(/Purchase Order "PO-2026-5001" saved and assigned to Receiver "ramesh\.rec"/i),
    ).toBeInTheDocument();
  });
});
