import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { appRoutes } from "@/app/router";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderRouterAt(initialEntries: string[]) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(appRoutes, { initialEntries });
  const view = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, router };
}

describe("Routing, Role Navigation & Accessibility", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockReset();
    vi.clearAllMocks();
  });

  it("redirects unauthenticated access on protected route to /login with next param", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401),
    );

    const { router } = renderRouterAt(["/invoices"]);

    expect(await screen.findByRole("button", { name: /Sign In/i })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toBe("?next=%2Finvoices");
  });

  it("redirects authenticated user from /login to dashboard and blocks unsafe external next redirects", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 1,
          username: "reviewer1",
          email: "r1@deccanretail.in",
          roles: ["Reviewer"],
        },
        csrf_token: "csrf-1",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );

    const { router } = renderRouterAt(["/login?next=https://evil.example/phish"]);

    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/reviewer/dashboard");
  });

  it("filters shell navigation items by Uploader, Reviewer, and Admin roles", async () => {
    // 1. Uploader
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 11,
          username: "u.user",
          email: "u@deccanretail.in",
          roles: ["Uploader"],
        },
        csrf_token: "csrf-u",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );
    const first = renderRouterAt(["/uploader/dashboard"]);
    const firstNav = within(await screen.findByLabelText("Primary navigation"));
    expect(firstNav.getByRole("link", { name: "Upload Invoice" })).toBeInTheDocument();
    expect(firstNav.queryByRole("link", { name: "Global Audit Log" })).not.toBeInTheDocument();
    first.unmount();

    // 2. Admin (must not automatically get Upload Invoice without Uploader role)
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 12,
          username: "a.user",
          email: "a@deccanretail.in",
          roles: ["Admin"],
        },
        csrf_token: "csrf-a",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );
    const second = renderRouterAt(["/admin/dashboard"]);
    const secondNav = within(await screen.findByLabelText("Primary navigation"));
    expect(secondNav.getByRole("link", { name: "Global Audit Log" })).toBeInTheDocument();
    expect(secondNav.queryByRole("link", { name: "Upload Invoice" })).not.toBeInTheDocument();
    second.unmount();

    // 3. Reviewer accessing /audit directly gets Access restricted view
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 13,
          username: "rev.user",
          email: "rev@deccanretail.in",
          roles: ["Reviewer"],
        },
        csrf_token: "csrf-r",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );
    renderRouterAt(["/audit"]);
    expect(await screen.findByText(/Access restricted/i)).toBeInTheDocument();
    expect(screen.getByText(/requires the/i)).toBeInTheDocument();
  });

  it("renders NotFound view inside authenticated shell for unknown routes", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 1,
          username: "reviewer1",
          email: "r1@deccanretail.in",
          roles: ["Reviewer"],
        },
        csrf_token: "csrf-1",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );

    renderRouterAt(["/does-not-exist"]);

    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("link", { name: "Return to Dashboard" }));
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
  });

  it("has zero axe accessibility violations on LoginPage and AppShell", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401),
    );
    const loginView = renderRouterAt(["/login"]);
    await screen.findByRole("button", { name: /Sign In/i });
    const loginResults = await axe.run(loginView.container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(loginResults.violations).toEqual([]);
    loginView.unmount();

    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        user: {
          id: 1,
          username: "admin1",
          email: "admin@deccanretail.in",
          roles: ["Uploader", "Admin"],
        },
        csrf_token: "csrf-1",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );
    const shellView = renderRouterAt(["/admin/dashboard"]);
    await screen.findByRole("heading", { name: "Administrator Dashboard" });
    const shellResults = await axe.run(shellView.container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(shellResults.violations).toEqual([]);
  });

  it("renders three-portal LandingPage at / without admin setup form or axe violations", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401),
    );
    const landingView = renderRouterAt(["/"]);
    expect(await screen.findByRole("heading", { name: "Welcome to Deccan Retail" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Enter Uploader Portal/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Enter Receiver Portal/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Administrator Sign In/i })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Initialize Designated Admin/i })).not.toBeInTheDocument();

    const landingResults = await axe.run(landingView.container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(landingResults.violations).toEqual([]);
  });
});
