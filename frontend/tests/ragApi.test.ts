import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiAuth } from "@/services/apiClient";
import { ragApi } from "@/services/ragApi";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ragApi", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    configureApiAuth({
      getCsrfToken: () => "csrf-test-token",
      refreshCsrfToken: async () => "csrf-refreshed",
      onUnauthorized: () => {},
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
    configureApiAuth({
      getCsrfToken: () => null,
      refreshCsrfToken: async () => null,
      onUnauthorized: () => {},
    });
  });

  it("fetches RAG health status with credentials included", async () => {
    const healthData = {
      status: "ok",
      isolated_from_sql_matching: true,
      embedding_model: "local_hybrid_feature_512_v1",
      embedding_dim: 512,
      generator_mode: "deterministic_grounded_offline",
      total_documents: 8,
      current_documents: 7,
      total_chunks: 22,
      index_size_bytes: 172032,
    };
    fetchMock.mockResolvedValueOnce(jsonResponse(healthData));

    const result = await ragApi.getHealth();
    expect(result).toEqual(healthData);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/rag/health");
    expect(fetchMock.mock.calls[0]?.[1]?.credentials).toBe("include");
  });

  it("lists authorized RAG documents with include_outdated flag and abort signal", async () => {
    const controller = new AbortController();
    const listData = { items: [], total: 0 };
    fetchMock.mockResolvedValueOnce(jsonResponse(listData));

    const result = await ragApi.listDocuments(true, controller.signal);
    expect(result).toEqual(listData);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/rag/documents?include_outdated=true");
    expect(fetchMock.mock.calls[0]?.[1]?.signal).toBe(controller.signal);
  });

  it("queries grounded RAG knowledge with X-CSRF-Token header and structured filters", async () => {
    const queryRes = {
      question: "What is the price variance threshold?",
      abstained: false,
      answer: "Direct evidence from retrieved documents:",
      direct_evidence: ["[DOC-INV-POL v2.0, p.3] Only PRICE_VARIANCE is conditionally overridable."],
      interpretation: "Summary based strictly on 1 cited passage(s).",
      citations: [],
      conflicts: [],
      security_warnings: [],
      retrieved_passages: [],
      generator_mode: "deterministic_grounded_offline",
      retrieval_latency_ms: 12.3,
      generation_latency_ms: 1.5,
      read_only_guarantee: true,
    };
    fetchMock.mockResolvedValueOnce(jsonResponse(queryRes));

    const result = await ragApi.queryKnowledge({
      question: "What is the price variance threshold?",
      top_k: 5,
      document_type: "invoice_policy",
      supplier_name: "Konkan Steel",
      include_outdated: false,
    });
    expect(result).toEqual(queryRes);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/v1/rag/query");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("csrf-test-token");
  });

  it("surfaces backend ApiError envelope cleanly without swallowing details", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        { error_code: "CSRF_INVALID", message: "Invalid X-CSRF-Token header." },
        403,
      ),
    );
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        { error_code: "CSRF_INVALID", message: "Invalid X-CSRF-Token header." },
        403,
      ),
    );

    await expect(ragApi.queryKnowledge({ question: "tolerance?" })).rejects.toMatchObject({
      status: 403,
      errorCode: "CSRF_INVALID",
    });
  });
});
