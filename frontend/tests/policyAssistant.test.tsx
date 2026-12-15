import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
    POLICY_DISCLAIMER_TEXT,
    PolicyAssistantWorkbench,
    SYNTHETIC_SOURCE_LABEL,
} from "@/features/rag/PolicyAssistantWorkbench";

function jsonResponse(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
    });
}

describe("PolicyAssistantWorkbench", () => {
    const fetchMock = vi.fn<typeof fetch>();

    beforeEach(() => {
        vi.stubGlobal("fetch", fetchMock);
    });

    afterEach(() => {
        vi.unstubAllGlobals();
        vi.clearAllMocks();
    });

    it("renders mandatory disclaimer, authorized sources, contextual prompts, and zero axe violations", async () => {
        fetchMock.mockResolvedValueOnce(
            jsonResponse({
                items: [
                    {
                        id: 1,
                        document_id: "DOC-SUP-KS-v1",
                        filename: "supplier_agreement_konkan_steel_v1.md",
                        document_type: "supplier_contract",
                        version: "1.0",
                        is_current: true,
                        source: "synthetic",
                        source_kind: "synthetic_eval",
                        classification: "public_internal",
                        allowed_roles: ["Uploader", "Reviewer", "Admin"],
                        supplier_name: "Konkan Steel",
                        content_sha256: "abc",
                        page_count: 2,
                        chunk_count: 3,
                        ingestion_status: "indexed",
                        ingested_at: "2026-12-14T10:00:00Z",
                    },
                ],
                total: 1,
            }),
        );

        const { container } = render(
            <PolicyAssistantWorkbench
                invoiceId={42}
                vendorName="Konkan Steel"
                findingCodes={["PRICE_VARIANCE"]}
            />,
        );

        expect(screen.getByText(POLICY_DISCLAIMER_TEXT)).toBeInTheDocument();
        expect(screen.getByText(/not neural semantic search/i)).toBeInTheDocument();
        expect(screen.getByLabelText(/Policy question/i)).toBeInTheDocument();
        expect(screen.getByLabelText(/Filter to Konkan Steel/i)).toBeInTheDocument();
        expect(screen.getByRole("button", { name: /Ask Assistant/i })).toBeInTheDocument();

        const sourcesBtn = await screen.findByRole("button", { name: /Authorized Sources \(1\)/i });
        const user = userEvent.setup();
        await user.click(sourcesBtn);
        expect(screen.getByText("supplier_agreement_konkan_steel_v1.md")).toBeInTheDocument();
        expect(screen.getByText(SYNTHETIC_SOURCE_LABEL)).toBeInTheDocument();

        const axeResults = await axe.run(container);
        expect(axeResults.violations).toEqual([]);
    });

    it("validates short input and supports Enter-to-submit, synthetic labeling, conflicts, and security warnings", async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ items: [], total: 0 }));

        render(<PolicyAssistantWorkbench invoiceId={42} vendorName="Konkan Steel" />);
        const user = userEvent.setup();

        const askBtn = screen.getByRole("button", { name: /Ask Assistant/i });
        await user.click(askBtn);
        expect(screen.getByRole("alert")).toHaveTextContent(/at least 2 characters/i);

        fetchMock.mockResolvedValueOnce(
            jsonResponse({
                question: "What is the freight deadline?",
                abstained: false,
                answer: "Direct evidence from retrieved documents:",
                direct_evidence: ["[DOC-SUP-KS-v1 v1.0, p.2] Disputes must be submitted within 3 business days."],
                interpretation: "Summary based strictly on 1 cited passage(s).",
                citations: [
                    {
                        document_id: "DOC-SUP-KS-v1",
                        filename: "supplier_agreement_konkan_steel_v1.md",
                        version: "1.0",
                        is_current: false,
                        source_kind: "synthetic_eval",
                        chunk_id: "DOC-SUP-KS-v1@1.0#c0001",
                        section_heading: "2. Emergency Freight Escalation Window",
                        page_start: 2,
                        page_end: 2,
                        quoted_excerpt: "Disputes must be submitted within 3 business days.",
                        relevance_score: 0.91,
                    },
                ],
                conflicts: [
                    {
                        topic: "Time window / deadline variance",
                        first_source: "DOC-FIN-APP-v1 (v1.0, p.2): 5 business days",
                        second_source: "DOC-SUP-KS-v1 (v1.0, p.2): 3 business days",
                        summary: "Apply supplier-specific contract precedence.",
                    },
                ],
                security_warnings: ["Prompt-injection directive neutralized in DOC-SUP-KS-v1"],
                retrieved_passages: [],
                generator_mode: "deterministic_grounded_offline",
                retrieval_latency_ms: 14.2,
                generation_latency_ms: 1.8,
                read_only_guarantee: true,
            }),
        );

        const input = screen.getByLabelText(/Policy question/i);
        await user.type(input, "What is the freight deadline?{Enter}");

        await waitFor(() => {
            expect(screen.getAllByText(/Disputes must be submitted within 3 business days\./i)).toHaveLength(2);
        });

        // Synthetic label present on both response banner and citation card
        expect(screen.getAllByText(SYNTHETIC_SOURCE_LABEL).length).toBeGreaterThanOrEqual(2);
        expect(screen.getByText(/Conflicting policies detected/i)).toBeInTheDocument();
        expect(screen.getByText(/Superseded document version cited/i)).toBeInTheDocument();
        expect(screen.getByText(/Untrusted passage directive neutralized/i)).toBeInTheDocument();
        expect(screen.getByText("Page 2")).toBeInTheDocument();
    });

    it("handles error with working Retry and clean abstention response", async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ items: [], total: 0 }));

        render(<PolicyAssistantWorkbench invoiceId={99} />);
        const user = userEvent.setup();

        fetchMock.mockResolvedValueOnce(
            jsonResponse({ error_code: "INTERNAL_SERVER_ERROR", message: "Temporary RAG lookup error." }, 500),
        );

        const input = screen.getByLabelText(/Policy question/i);
        await user.type(input, "Unknown corporate policy?{Enter}");

        expect(await screen.findByText(/Temporary RAG lookup error\./i)).toBeInTheDocument();

        fetchMock.mockResolvedValueOnce(
            jsonResponse({
                question: "Unknown corporate policy?",
                abstained: true,
                answer: "The available knowledge documents do not provide sufficient evidence to answer this question.",
                direct_evidence: [],
                interpretation: "No retrieved passages met minimum relevance and authorization thresholds.",
                citations: [],
                conflicts: [],
                security_warnings: [],
                retrieved_passages: [],
                generator_mode: "deterministic_grounded_offline",
                retrieval_latency_ms: 5.0,
                generation_latency_ms: 0.4,
                read_only_guarantee: true,
            }),
        );

        await user.click(screen.getByRole("button", { name: /^Retry$/i }));

        await waitFor(() => {
            expect(screen.getByText(/Insufficient evidence in authorized documents/i)).toBeInTheDocument();
        });
        expect(screen.queryByText(/Grounded Policy Evidence/i)).not.toBeInTheDocument();
    });

    it("aborts in-flight query cleanly on invoiceId switch and unmount without stale loading or response", async () => {
        fetchMock.mockResolvedValue(jsonResponse({ items: [], total: 0 }));

        let capturedSignal: AbortSignal | undefined;
        let resolveSlowFetch!: (res: Response) => void;
        fetchMock.mockImplementationOnce(async () => jsonResponse({ items: [], total: 0 }));
        fetchMock.mockImplementationOnce((_input, init) => {
            capturedSignal = init?.signal ?? undefined;
            return new Promise<Response>((resolve) => {
                resolveSlowFetch = resolve;
            });
        });

        const { rerender, unmount } = render(<PolicyAssistantWorkbench invoiceId={101} vendorName="Konkan Steel" />);
        const user = userEvent.setup();

        const input = screen.getByLabelText(/Policy question/i);
        await user.type(input, "What is the price variance rule?{Enter}");

        await waitFor(() => {
            expect(screen.getByText(/Searching authorized policy documents/i)).toBeInTheDocument();
        });
        expect(capturedSignal).toBeDefined();
        expect(capturedSignal?.aborted).toBe(false);

        // Switching invoiceId while mounted aborts in-flight request and resets loading state
        rerender(<PolicyAssistantWorkbench invoiceId={102} vendorName="Sri Balaji Packaging Industries" />);
        expect(capturedSignal?.aborted).toBe(true);
        expect(screen.queryByText(/Searching authorized policy documents/i)).not.toBeInTheDocument();

        // Late resolution of stale response is ignored
        resolveSlowFetch(
            jsonResponse({
                question: "stale",
                abstained: false,
                answer: "STALE_ANSWER_NEVER_RENDERED",
                direct_evidence: ["STALE_ANSWER_NEVER_RENDERED"],
                interpretation: "",
                citations: [],
                conflicts: [],
                security_warnings: [],
                retrieved_passages: [],
                generator_mode: "deterministic_grounded_offline",
                retrieval_latency_ms: 1.0,
                generation_latency_ms: 1.0,
                read_only_guarantee: true,
            }),
        );
        await waitFor(() => {
            expect(screen.queryByText(/STALE_ANSWER_NEVER_RENDERED/i)).not.toBeInTheDocument();
        });

        unmount();
    });
});
