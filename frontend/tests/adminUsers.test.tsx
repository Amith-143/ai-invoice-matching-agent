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

function renderAdminUsers(initialEntries = ["/admin/users"]) {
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

describe("Admin User Management", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("allows Admin to view and provision new Uploader/Reviewer accounts with CSRF", async () => {
    const users = [
      {
        id: 1,
        full_name: "Amith Kumar",
        username: "amith.admin",
        email: "amith@deccanretail.in",
        roles: ["Admin"],
        is_active: true,
        created_at: "2026-12-15T10:00:00Z",
      },
    ];

    fetchMock.mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({
          user: {
            id: 1,
            full_name: "Amith Kumar",
            username: "amith.admin",
            email: "amith@deccanretail.in",
            roles: ["Admin"],
          },
          csrf_token: "csrf-admin-1",
          expires_at: "2026-12-15T12:00:00Z",
        });
      }
      if (url === "/api/v1/admin/users" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ items: users, total: users.length });
      }
      if (url === "/api/v1/admin/users" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        const created = {
          id: 2,
          full_name: body.full_name,
          username: body.username,
          email: body.email,
          roles: body.roles,
          is_active: true,
          created_at: "2026-12-15T10:05:00Z",
        };
        users.push(created);
        return jsonResponse(created, 201);
      }
      return jsonResponse({});
    });

    renderAdminUsers();

    expect(
      await screen.findByRole("heading", { name: "User Management" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Amith Kumar")).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText(/Full Name/i), "Kiran Rao");
    await user.type(screen.getByLabelText(/Username/i), "kiran.uploader");
    await user.type(screen.getByLabelText(/Email/i), "kiran@deccanretail.in");
    await user.type(screen.getByLabelText(/^Password/i), "UploaderPass#2026");
    await user.type(
      screen.getByLabelText(/Confirm Password/i),
      "UploaderPass#2026",
    );
    await user.click(screen.getByRole("button", { name: "Create User Account" }));

    expect(
      await screen.findByText(/User "kiran.uploader" created/i),
    ).toBeInTheDocument();

    expect(
      screen.queryByLabelText(/^Admin$/i),
    ).not.toBeInTheDocument();

    const postCall = fetchMock.mock.calls.find(
      ([url, init]) =>
        String(url) === "/api/v1/admin/users" && init?.method === "POST",
    );
    expect(postCall).toBeDefined();
    expect((postCall![1]?.headers as Headers).get("X-CSRF-Token")).toBe(
      "csrf-admin-1",
    );
  });

  it("blocks non-Admin users from /admin/users via RoleRoute", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 2,
          username: "reviewer1",
          email: "r1@deccanretail.in",
          roles: ["Reviewer"],
        },
        csrf_token: "csrf-rev",
        expires_at: "2026-12-15T12:00:00Z",
      }),
    );

    renderAdminUsers();

    expect(await screen.findByText(/Access restricted/i)).toBeInTheDocument();
  });
});
