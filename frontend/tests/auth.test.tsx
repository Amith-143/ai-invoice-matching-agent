import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider, useAuth } from "@/features/auth/AuthContext";
import { appRoutes } from "@/app/router";
import { apiClient } from "@/services/apiClient";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderWithAuth(initialEntries: string[] = ["/"]) {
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

describe("Authentication & Session State Machine", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockReset();
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("shows loading indicator while initializing and restores session on 200 /auth/me without login flicker", async () => {
    let resolveMe!: (res: Response) => void;
    fetchMock.mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          resolveMe = resolve;
        }),
    );

    renderWithAuth(["/"]);

    expect(screen.getByText(/Loading authenticated session/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sign In/i })).not.toBeInTheDocument();

    resolveMe(
      jsonResponse({
        user: {
          id: 1,
          username: "ananya.reviewer",
          email: "ananya@deccanretail.in",
          roles: ["Reviewer"],
        },
        csrf_token: "csrf-secret-value",
        expires_at: "2026-12-15T10:00:00Z",
      }),
    );

    expect((await screen.findAllByText("ananya.reviewer")).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
  });

  it("keeps bootstrap errors in error state with retry instead of treating 503 as logout", async () => {
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse(
          { error_code: "DATABASE_UNAVAILABLE", message: "MySQL unreachable" },
          503,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          user: {
            id: 2,
            username: "kiran.uploader",
            email: "kiran@deccanretail.in",
            roles: ["Uploader"],
          },
          csrf_token: "csrf-2",
          expires_at: "2026-12-15T10:00:00Z",
        }),
      );

    renderWithAuth(["/"]);

    expect(await screen.findByText(/Unable to verify session/i)).toBeInTheDocument();
    expect(screen.getByText(/MySQL unreachable/i)).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Retry/i }));

    expect((await screen.findAllByText("kiran.uploader")).length).toBeGreaterThanOrEqual(1);
  });

  it("logs in with username + password, toggles password visibility, stores no secrets in storage, and logs out with CSRF", async () => {
    const logSpy = vi.spyOn(console, "log");
    const infoSpy = vi.spyOn(console, "info");
    const cookieSetterSpy = vi.fn();
    Object.defineProperty(document, "cookie", {
      configurable: true,
      get: () => "",
      set: cookieSetterSpy,
    });

    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
      }
      if (url === "/api/v1/auth/login") {
        return jsonResponse({
          user: {
            id: 10,
            username: "meera.admin",
            email: "meera@deccanretail.in",
            roles: ["Admin"],
          },
          csrf_token: "csrf-top-secret-token",
          expires_at: "2026-12-15T12:00:00Z",
        });
      }
      if (url === "/api/v1/auth/logout") {
        return jsonResponse({ logged_out: true });
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
    });

    renderWithAuth(["/"]);

    const usernameInput = await screen.findByLabelText(/Username/i);
    const passwordInput = screen.getByLabelText(/^Password/i);
    expect(passwordInput).toHaveAttribute("type", "password");

    const user = userEvent.setup();
    const toggleBtn = screen.getByRole("button", { name: /Show password/i });
    await user.click(toggleBtn);
    expect(passwordInput).toHaveAttribute("type", "text");
    await user.click(screen.getByRole("button", { name: /Hide password/i }));
    expect(passwordInput).toHaveAttribute("type", "password");

    // Client-side validation check
    await user.click(screen.getByRole("button", { name: /Sign In/i }));
    expect(screen.getByText("Username is required.")).toBeInTheDocument();
    expect(screen.getByText("Password is required.")).toBeInTheDocument();

    await user.type(usernameInput, "meera.admin");
    await user.type(passwordInput, "SuperSecretPassword!9");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    expect((await screen.findAllByText("meera.admin")).length).toBeGreaterThanOrEqual(1);
    expect(within(screen.getByRole("banner")).getByText("Admin")).toBeInTheDocument();

    // Verify login payload & absence of CSRF header on /auth/login
    const loginCall = fetchMock.mock.calls[1];
    expect(loginCall).toBeDefined();
    const [loginUrl, loginInit] = loginCall!;
    expect(loginUrl).toBe("/api/v1/auth/login");
    expect(JSON.parse(String(loginInit?.body))).toEqual({
      username: "meera.admin",
      password: "SuperSecretPassword!9",
    });
    expect((loginInit?.headers as Headers).get("X-CSRF-Token")).toBeNull();

    // Verify security invariants
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(cookieSetterSpy).not.toHaveBeenCalled();

    // Logout sends X-CSRF-Token and redirects to /login
    await user.click(screen.getByRole("button", { name: /Log Out/i }));
    expect(await screen.findByRole("button", { name: /Sign In/i })).toBeInTheDocument();

    const logoutCall = fetchMock.mock.calls.find(
      ([url]) => String(url) === "/api/v1/auth/logout",
    );
    expect(logoutCall).toBeDefined();
    const [logoutUrl, logoutInit] = logoutCall!;
    expect(logoutUrl).toBe("/api/v1/auth/logout");
    expect((logoutInit?.headers as Headers).get("X-CSRF-Token")).toBe(
      "csrf-top-secret-token",
    );

    const allLoggedArgs = [...logSpy.mock.calls, ...infoSpy.mock.calls].flat().join(" ");
    expect(allLoggedArgs).not.toContain("SuperSecretPassword!9");
    expect(allLoggedArgs).not.toContain("csrf-top-secret-token");
  });

  it("displays clear backend errors for 401 INVALID_CREDENTIALS and 403 ACCOUNT_DISABLED", async () => {
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { error_code: "INVALID_CREDENTIALS", message: "Invalid credentials" },
          401,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { error_code: "ACCOUNT_DISABLED", message: "Account disabled" },
          403,
        ),
      );

    renderWithAuth(["/login"]);

    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/Username/i), "baduser");
    await user.type(screen.getByLabelText(/^Password/i), "wrongpass");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    expect(
      await screen.findByText("Invalid username or password."),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Sign In/i }));
    expect(
      await screen.findByText(/Your account is disabled/i),
    ).toBeInTheDocument();
  });

  it("transitions to session_expired when a protected API call returns 401 and displays expired banner on /login", async () => {
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          user: {
            id: 5,
            username: "raj.reviewer",
            email: "raj@deccanretail.in",
            roles: ["Reviewer"],
          },
          csrf_token: "csrf-raj",
          expires_at: "2026-12-15T10:00:00Z",
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({ error_code: "UNAUTHENTICATED", message: "Expired" }, 401),
      );

    function SessionProbe() {
      const { isAuthenticated } = useAuth();
      return (
        <div>
          <span>{isAuthenticated ? "active" : "inactive"}</span>
          <button
            type="button"
            onClick={() => {
              void apiClient.get("/invoices").catch(() => {});
            }}
          >
            TriggerProtectedCall
          </button>
        </div>
      );
    }

    const client = new QueryClient();
    const router = createMemoryRouter(
      [
        ...appRoutes.slice(0, 1),
        {
          path: "/",
          element: appRoutes[1]?.element ?? null,
          children: [{ index: true, element: <SessionProbe /> }],
        },
      ],
      { initialEntries: ["/"] },
    );

    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>,
    );

    const trigger = await screen.findByRole("button", { name: "TriggerProtectedCall" });
    const user = userEvent.setup();
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText("Session expired")).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Your session expired or was signed out/i),
    ).toBeInTheDocument();
  });

  it("displays Create Your Admin Account when backend reports setup_required=true and logs in on completion", async () => {
    let createdAdmin = false;
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse(
          {
            error_code: "UNAUTHENTICATED",
            message: "No session",
            details: { setup_required: !createdAdmin },
          },
          401,
        );
      }
      if (url === "/api/v1/auth/setup") {
        createdAdmin = true;
        return jsonResponse(
          {
            user: {
              id: 1,
              full_name: "Amith Kumar",
              username: "amith.admin",
              email: "amith@deccanretail.in",
              roles: ["Admin"],
            },
            csrf_token: "csrf-setup-admin",
            expires_at: "2026-12-15T12:00:00Z",
          },
          201,
        );
      }
      if (url === "/api/v1/auth/logout") {
        return jsonResponse({ logged_out: true });
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
    });

    renderWithAuth(["/"]);

    expect(
      await screen.findByRole("heading", { name: "Create Your Admin Account" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Sign In$/i })).not.toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText(/Full Name/i), "Amith Kumar");
    await user.type(screen.getByLabelText(/Username/i), "amith.admin");
    await user.type(screen.getByLabelText(/Email/i), "amith@deccanretail.in");
    await user.type(screen.getByLabelText(/^Password/i), "AdminPass#2026");
    await user.type(screen.getByLabelText(/^Confirm Password/i), "Mismatch#2026");
    await user.click(screen.getByRole("button", { name: "Create Admin Account" }));

    expect(screen.getByText("Passwords do not match.")).toBeInTheDocument();

    const confirmInput = screen.getByLabelText(/^Confirm Password/i);
    await user.clear(confirmInput);
    await user.type(confirmInput, "AdminPass#2026");
    await user.click(screen.getByRole("button", { name: "Create Admin Account" }));

    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect((await screen.findAllByText("amith.admin")).length).toBeGreaterThanOrEqual(1);

    const setupCall = fetchMock.mock.calls.find(
      ([url]) => String(url) === "/api/v1/auth/setup",
    );
    expect(setupCall).toBeDefined();
    const sentPayload = JSON.parse(String(setupCall![1]?.body));
    expect(sentPayload).toEqual({
      full_name: "Amith Kumar",
      username: "amith.admin",
      email: "amith@deccanretail.in",
      password: "AdminPass#2026",
      confirm_password: "AdminPass#2026",
    });
    expect(sentPayload.roles).toBeUndefined();

    // After logout, Sign In page renders instead of registration
    await user.click(screen.getByRole("button", { name: /Log Out/i }));
    expect(await screen.findByRole("button", { name: /Sign In/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Create Your Admin Account" }),
    ).not.toBeInTheDocument();
  });

  it("redirects /setup to /login when setup_required is false", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          error_code: "UNAUTHENTICATED",
          message: "No session",
          details: { setup_required: false },
        },
        401,
      ),
    );

    renderWithAuth(["/setup"]);

    expect(await screen.findByRole("button", { name: /Sign In/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Create Your Admin Account" }),
    ).not.toBeInTheDocument();
  });
});
