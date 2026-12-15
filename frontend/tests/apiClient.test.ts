import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  apiClient,
  configureApiAuth,
} from "@/services/apiClient";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiClient", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    configureApiAuth({
      getCsrfToken: () => "csrf-initial",
      refreshCsrfToken: vi.fn(async () => "csrf-refreshed"),
      onUnauthorized: vi.fn(),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("uses relative /api/v1 paths, credentials include, and omits X-CSRF-Token on GET", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ ok: true }));

    const result = await apiClient.get<{ ok: boolean }>("/health");

    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const firstCall = fetchMock.mock.calls[0];
    expect(firstCall).toBeDefined();
    const [url, init] = firstCall!;
    expect(url).toBe("/api/v1/health");
    expect(init?.credentials).toBe("include");
    const headers = init?.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBeNull();
  });

  it("attaches X-CSRF-Token and JSON Content-Type on mutating requests", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ saved: true }));

    await apiClient.post("/invoices/1/approve", { decision: "approve" });

    const init = fetchMock.mock.calls[0]?.[1];
    const headers = init?.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("csrf-initial");
    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("does not set manual Content-Type for FormData multipart uploads", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ id: 42 }, 201));
    const form = new FormData();
    form.append("file", new Blob(["%PDF-1.4"], { type: "application/pdf" }), "inv.pdf");

    await apiClient.post("/invoices/upload", form);

    const init = fetchMock.mock.calls[0]?.[1];
    const headers = init?.headers as Headers;
    expect(headers.get("Content-Type")).toBeNull();
    expect(headers.get("X-CSRF-Token")).toBe("csrf-initial");
    expect(init?.body).toBe(form);
  });

  it("parses backend ErrorEnvelope responses into ApiError", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          error_code: "INVALID_CREDENTIALS",
          message: "Invalid username or password.",
          details: { field: "password" },
        },
        401,
      ),
    );

    await expect(
      apiClient.post("/auth/login", { username: "u", password: "p" }, { skipCsrf: true, skipAuthHandling: true }),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      errorCode: "INVALID_CREDENTIALS",
      message: "Invalid username or password.",
      details: { field: "password" },
    });
  });

  it("wraps fetch rejections into network ApiError", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await expect(apiClient.get("/auth/me", { skipAuthHandling: true })).rejects.toMatchObject({
      name: "ApiError",
      status: 0,
      errorCode: "NETWORK_ERROR",
      isNetworkError: true,
    });
  });

  it("refreshes CSRF once and retries at most once on 403 CSRF_INVALID", async () => {
    let activeToken = "csrf-stale";
    const refreshMock = vi.fn(async () => {
      activeToken = "csrf-fresh";
      return activeToken;
    });
    configureApiAuth({
      getCsrfToken: () => activeToken,
      refreshCsrfToken: refreshMock,
      onUnauthorized: vi.fn(),
    });

    fetchMock
      .mockResolvedValueOnce(
        jsonResponse(
          { error_code: "CSRF_INVALID", message: "Invalid CSRF token" },
          403,
        ),
      )
      .mockResolvedValueOnce(jsonResponse({ logged_out: true }, 200));

    const res = await apiClient.post<{ logged_out: boolean }>("/auth/logout");

    expect(res).toEqual({ logged_out: true });
    expect(refreshMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const secondHeaders = fetchMock.mock.calls[1]?.[1]?.headers as Headers;
    expect(secondHeaders.get("X-CSRF-Token")).toBe("csrf-fresh");
  });

  it("does not loop infinitely if retried mutation also returns 403 CSRF_INVALID", async () => {
    const refreshMock = vi.fn(async () => "csrf-fresh");
    configureApiAuth({
      getCsrfToken: () => "csrf-stale",
      refreshCsrfToken: refreshMock,
      onUnauthorized: vi.fn(),
    });

    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({ error_code: "CSRF_INVALID", message: "Bad CSRF" }, 403),
      )
      .mockResolvedValueOnce(
        jsonResponse({ error_code: "CSRF_INVALID", message: "Still bad CSRF" }, 403),
      );

    await expect(apiClient.post("/auth/logout")).rejects.toBeInstanceOf(ApiError);
    expect(refreshMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("invokes onUnauthorized on 401 when skipAuthHandling is not set", async () => {
    const onUnauthorized = vi.fn();
    configureApiAuth({
      getCsrfToken: () => "csrf-1",
      refreshCsrfToken: vi.fn(async () => null),
      onUnauthorized,
    });
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error_code: "UNAUTHENTICATED", message: "Expired" }, 401),
    );

    await expect(apiClient.get("/invoices")).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("rejects absolute external URLs", async () => {
    await expect(apiClient.get("https://evil.example/steal")).rejects.toThrow(
      "ApiClient accepts relative API paths only.",
    );
  });
});
