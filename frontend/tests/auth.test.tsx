import { StrictMode } from "react";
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

    renderWithAuth(["/reviewer/dashboard"]);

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

    renderWithAuth(["/uploader/dashboard"]);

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

    renderWithAuth(["/login"]);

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

    const protectedShellRoute = appRoutes.find((r) => Array.isArray(r.children));
    const client = new QueryClient();
    const router = createMemoryRouter(
      [
        ...appRoutes.slice(0, 1),
        {
          path: "/",
          element: protectedShellRoute?.element ?? null,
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

  it("allows Uploader Sign Up at /uploader/auth without role selection and redirects to Uploader Dashboard", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
      }
      if (url === "/api/v1/auth/uploader/register") {
        return jsonResponse(
          {
            user: {
              id: 21,
              full_name: "Sita Employee",
              username: "sita.uploader",
              email: "sita@deccanretail.in",
              roles: ["Uploader"],
            },
            csrf_token: "csrf-uploader-signup",
            expires_at: "2026-12-17T12:00:00Z",
          },
          201,
        );
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
    });

    renderWithAuth(["/uploader/auth"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Sign Up" }));
    await user.type(screen.getByLabelText(/Full Name/i), "Sita Employee");
    await user.type(screen.getByLabelText(/Username/i), "sita.uploader");
    await user.type(screen.getByLabelText(/Email/i), "sita@deccanretail.in");
    await user.type(screen.getByLabelText(/^Password/i), "UploaderPass#2026");
    await user.type(screen.getByLabelText(/^Confirm Password/i), "UploaderPass#2026");
    await user.click(screen.getByRole("button", { name: /Sign Up as Uploader/i }));

    expect(
      await screen.findByRole("heading", { name: "Invoice Uploader Dashboard" }),
    ).toBeInTheDocument();

    const regCall = fetchMock.mock.calls.find(
      ([url]) => String(url) === "/api/v1/auth/uploader/register",
    );
    expect(regCall).toBeDefined();
    const sent = JSON.parse(String(regCall![1]?.body));
    expect(sent.roles).toBeUndefined();
  });

  it("renders Admin Sign In only at /admin/login and protects /admin/setup", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
      }
      if (url === "/api/v1/auth/admin/setup-status") {
        return jsonResponse({
          setup_required: false,
          admin_initialized: true,
          designated_admin_name: "Amith Ratna",
          bootstrap_configured: true,
        });
      }
      return jsonResponse({});
    });

    renderWithAuth(["/admin/login"]);
    expect(
      await screen.findByRole("heading", { name: "Administrator Portal" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Sign Up" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Open Protected Admin Setup/i)).not.toBeInTheDocument();
  });

  it("redirects /admin/setup to /admin/login once designated Admin is already initialized", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
      }
      if (url === "/api/v1/auth/admin/setup-status") {
        return jsonResponse({
          setup_required: false,
          admin_initialized: true,
          designated_admin_name: "Amith Ratna",
          bootstrap_configured: true,
        });
      }
      return jsonResponse({});
    });

    renderWithAuth(["/admin/setup"]);
    expect(
      await screen.findByRole("heading", { name: "Administrator Portal" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Initialize Designated Admin" }),
    ).not.toBeInTheDocument();
  });

  it("shows Sign Out & Switch Account instead of redirecting to Admin dashboard when Admin opens Uploader or Receiver portal", async () => {
    let signedIn = true;
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        if (signedIn) {
          return jsonResponse({
            user: {
              id: 2,
              full_name: "Amith Ratna",
              username: "amith.ratna",
              email: "amith@deccanretail.in",
              roles: ["Admin"],
            },
            csrf_token: "csrf-admin-active",
            expires_at: "2026-12-17T12:00:00Z",
          });
        }
        return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
      }
      if (url === "/api/v1/auth/logout") {
        signedIn = false;
        return jsonResponse({ logged_out: true });
      }
      return jsonResponse({});
    });

    renderWithAuth(["/uploader/auth"]);
    expect(
      await screen.findByRole("heading", { name: "Active Session in Another Role" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/You are currently signed in as/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Sign out to switch to the/i)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Administrator Dashboard" })).not.toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Sign Out & Continue/i }));

    expect(await screen.findByRole("tab", { name: "Sign Up" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Invoice Uploader Portal" })).toBeInTheDocument();
  });

  it("does not allow ?next=/admin/dashboard on /uploader/auth to hijack Uploader redirect", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
      }
      if (url === "/api/v1/auth/login") {
        return jsonResponse({
          user: {
            id: 9,
            full_name: "Multi Role",
            username: "multi.user",
            email: "multi@deccanretail.in",
            roles: ["Uploader", "Admin"],
          },
          csrf_token: "csrf-multi",
          expires_at: "2026-12-17T12:00:00Z",
        });
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
    });

    renderWithAuth(["/uploader/auth?next=%2Fadmin%2Fdashboard"]);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/Username/i), "multi.user");
    await user.type(screen.getByLabelText(/^Password/i), "Password123!");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    expect(
      await screen.findByRole("heading", { name: "Invoice Uploader Dashboard" }),
    ).toBeInTheDocument();
  });

  it("covers all portal switching scenarios: unauthenticated -> auth page, active matching -> dashboard, cross-role -> Sign Out & Continue, wrong-role error, and refresh after logout", async () => {
    let activeUser: {
      id: number;
      full_name: string;
      username: string;
      email: string;
      roles: string[];
    } | null = null;
    let csrfToken = "csrf-test";

    fetchMock.mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/v1/auth/me") {
        if (!activeUser) {
          return jsonResponse({ error_code: "UNAUTHENTICATED", message: "No session" }, 401);
        }
        return jsonResponse({
          user: activeUser,
          csrf_token: csrfToken,
          expires_at: "2026-12-17T12:00:00Z",
        });
      }
      if (url === "/api/v1/auth/logout") {
        activeUser = null;
        return jsonResponse({ logged_out: true });
      }
      if (url === "/api/v1/auth/login") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.username === "amith.admin" && body.portal === "uploader") {
          return jsonResponse(
            {
              error_code: "PORTAL_ROLE_MISMATCH",
              message: "This account does not have access to the Uploader portal. Sign in through your assigned portal.",
            },
            403,
          );
        }
        if (body.username === "aman.uploader" && body.portal === "uploader") {
          activeUser = {
            id: 3,
            full_name: "Aman Uploader",
            username: "aman.uploader",
            email: "aman@deccanretail.in",
            roles: ["Uploader"],
          };
          csrfToken = "csrf-uploader-new";
          return jsonResponse({
            user: activeUser,
            csrf_token: csrfToken,
            expires_at: "2026-12-17T12:00:00Z",
          });
        }
      }
      if (url === "/api/v1/auth/admin/setup-status") {
        return jsonResponse({
          setup_required: false,
          admin_initialized: true,
          designated_admin_name: "Amith Ratna",
          bootstrap_configured: true,
        });
      }
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
    });

    // 1. No session -> Landing -> Click Uploader -> Uploader login/signup page (Scenario A)
    const user = userEvent.setup();
    const first = renderWithAuth(["/"]);
    await user.click(await screen.findByRole("link", { name: /Enter Uploader Portal/i }));
    expect(await screen.findByRole("heading", { name: "Invoice Uploader Portal" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Invoice Uploader Dashboard" })).not.toBeInTheDocument();

    // Scenario E: Admin account rejected on Uploader login
    await user.type(screen.getByLabelText(/Username/i), "amith.admin");
    await user.type(screen.getByLabelText(/^Password/i), "AdminPass#123");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));
    expect(
      await screen.findByText(/This account does not have access to the Uploader portal/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Administrator Dashboard" })).not.toBeInTheDocument();
    first.unmount();

    // 2. Existing Receiver / Reviewer / Admin session -> click Uploader -> Sign Out & Continue (Scenarios C & D)
    for (const role of ["Admin", "Receiver", "Reviewer"]) {
      activeUser = {
        id: 20,
        full_name: `${role} User`,
        username: `${role.toLowerCase()}.user`,
        email: `${role.toLowerCase()}@deccanretail.in`,
        roles: [role],
      };
      const view = renderWithAuth(["/"]);
      await user.click(await screen.findByRole("link", { name: /Enter Uploader Portal/i }));
      expect(await screen.findByRole("heading", { name: "Active Session in Another Role" })).toBeInTheDocument();
      expect(screen.getByText(/Sign out to switch to the/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Sign Out & Continue/i })).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: /Sign Out & Continue/i }));
      expect(await screen.findByRole("heading", { name: "Invoice Uploader Portal" })).toBeInTheDocument();
      expect(activeUser).toBeNull();
      view.unmount();
    }

    // 3. Uploader logs in -> Dashboard; refresh preserves session; Logout -> refresh stays logged out
    const upView = renderWithAuth(["/uploader/auth"]);
    await user.type(await screen.findByLabelText(/Username/i), "aman.uploader");
    await user.type(screen.getByLabelText(/^Password/i), "UploaderPass#123");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));
    expect(await screen.findByRole("heading", { name: "Invoice Uploader Dashboard" })).toBeInTheDocument();
    upView.unmount();

    // Refresh with active Uploader session -> Landing -> Click Uploader -> Dashboard (Scenario B)
    const refreshView = renderWithAuth(["/"]);
    await user.click(await screen.findByRole("link", { name: /Enter Uploader Portal/i }));
    expect(await screen.findByRole("heading", { name: "Invoice Uploader Dashboard" })).toBeInTheDocument();

    // Direct URL to /admin/dashboard while signed in as Uploader -> Access restricted
    refreshView.unmount();
    const adminBlockedView = renderWithAuth(["/admin/dashboard"]);
    expect(await screen.findByText(/Access restricted/i)).toBeInTheDocument();
    adminBlockedView.unmount();

    // Logout -> simulate refresh -> session is NOT restored
    activeUser = null;
    const afterLogout = renderWithAuth(["/uploader/dashboard"]);
    expect(await screen.findByRole("heading", { name: "Invoice Uploader Portal" })).toBeInTheDocument();
    afterLogout.unmount();
  });

  it("does not deadlock on Verifying active session under React StrictMode when navigating from LandingPage", async () => {
    fetchMock.mockImplementation(async () =>
      jsonResponse({
        user: {
          id: 2,
          full_name: "Amith Ratna",
          username: "Amith-143",
          email: "amith@deccanretail.in",
          roles: ["Admin"],
        },
        csrf_token: "csrf-strict",
        expires_at: "2026-12-17T12:00:00Z",
      }),
    );

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const router = createMemoryRouter(appRoutes, { initialEntries: ["/"] });
    render(
      <StrictMode>
        <QueryClientProvider client={client}>
          <AuthProvider>
            <RouterProvider router={router} />
          </AuthProvider>
        </QueryClientProvider>
      </StrictMode>,
    );

    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: /Enter Uploader Portal/i }));
    expect(
      await screen.findByRole("heading", { name: "Active Session in Another Role" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign Out & Continue/i })).toBeInTheDocument();
  });
});
