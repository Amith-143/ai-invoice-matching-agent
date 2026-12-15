import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  BookOpen,
  FileText,
  Info,
  Layers,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Label,
  LoadingIndicator,
} from "@/components/ui";
import { ApiError } from "@/services/apiClient";
import { ragApi } from "@/services/ragApi";
import type {
  DocumentType,
  IndexedDocumentRecord,
  RagCitation,
  RagQueryRequest,
  RagQueryResponse,
} from "@/types/rag";

export const POLICY_DISCLAIMER_TEXT =
  "Policy information only. Final invoice decisions must follow the deterministic matching workflow and authorized human approval process.";

export const SYNTHETIC_SOURCE_LABEL =
  "Synthetic Evaluation Document — Not Official Company Policy.";

const DOCUMENT_TYPE_OPTIONS: ReadonlyArray<{ value: DocumentType; label: string }> = [
  { value: "invoice_policy", label: "Invoice Processing Policy" },
  { value: "po_policy", label: "Purchase Order Policy" },
  { value: "grn_policy", label: "Goods Receipt Policy" },
  { value: "supplier_contract", label: "Supplier Contract" },
  { value: "payment_terms", label: "Payment Terms" },
  { value: "price_variance_policy", label: "Price Variance Policy" },
  { value: "gst_reference", label: "GST Compliance Reference" },
  { value: "approval_policy", label: "Financial Approval Authority" },
  { value: "audit_runbook", label: "Audit Escalation Runbook" },
];

export interface PolicyAssistantWorkbenchProps {
  invoiceId?: number;
  vendorName?: string | null;
  findingCodes?: string[];
  onClose?: () => void;
}

function buildContextPrompts(
  vendorName?: string | null,
  findingCodes: string[] = [],
): string[] {
  const prompts: string[] = [];
  if (findingCodes.includes("PRICE_VARIANCE")) {
    prompts.push("What does invoice processing policy require before overriding PRICE_VARIANCE?");
  }
  if (findingCodes.includes("GST_MISMATCH") || findingCodes.includes("INVALID_GSTIN")) {
    prompts.push("What does GST reference policy say about CGST/SGST vs IGST and GSTIN checksum limits?");
  }
  if (findingCodes.includes("CUMULATIVE_QTY_EXCEEDED") || findingCodes.includes("MISSING_PO")) {
    prompts.push("What does PO and goods receipt policy say about cumulative GRN billing and missing POs?");
  }
  if (vendorName?.trim()) {
    prompts.push(
      `What does the ${vendorName.trim()} supplier agreement say about pricing, surcharges, or freight timelines?`,
    );
  }
  if (prompts.length === 0) {
    prompts.push(
      "What are the line arithmetic tolerance, invoice grand total tolerance, and round-off rules?",
      "What does financial approval authority policy say about separation of duties?",
    );
  }
  return prompts.slice(0, 3);
}

export function PolicyAssistantWorkbench({
  invoiceId,
  vendorName,
  findingCodes = [],
  onClose,
}: PolicyAssistantWorkbenchProps) {
  const [question, setQuestion] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [topK, setTopK] = useState<number>(5);
  const [documentType, setDocumentType] = useState<DocumentType | "">("");
  const [scopeToVendor, setScopeToVendor] = useState<boolean>(false);
  const [includeOutdated, setIncludeOutdated] = useState<boolean>(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<RagQueryResponse | null>(null);
  const [lastPayload, setLastPayload] = useState<RagQueryRequest | null>(null);
  const [authorizedDocs, setAuthorizedDocs] = useState<IndexedDocumentRecord[] | null>(null);
  const [sourcesOpen, setSourcesOpen] = useState(false);

  const queryAbortRef = useRef<AbortController | null>(null);
  const docsAbortRef = useRef<AbortController | null>(null);

  const headingId = useId();
  const questionInputId = useId();
  const topKId = useId();
  const docTypeId = useId();
  const vendorScopeId = useId();
  const outdatedId = useId();

  // Cancel any in-flight RAG requests and clear stale answers when switching invoices or unmounting.
  useEffect(() => {
    queryAbortRef.current?.abort();
    docsAbortRef.current?.abort();
    setLoading(false);
    setResponse(null);
    setError(null);
    setValidationError(null);
    setLastPayload(null);
    setScopeToVendor(false);

    return () => {
      queryAbortRef.current?.abort();
      docsAbortRef.current?.abort();
    };
  }, [invoiceId]);

  useEffect(() => {
    docsAbortRef.current?.abort();
    const controller = new AbortController();
    docsAbortRef.current = controller;

    ragApi
      .listDocuments(includeOutdated, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setAuthorizedDocs(res.items);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setAuthorizedDocs(null);
        }
      });

    return () => {
      controller.abort();
    };
  }, [invoiceId, includeOutdated]);

  const executeQuery = async (payload: RagQueryRequest) => {
    queryAbortRef.current?.abort();
    const controller = new AbortController();
    queryAbortRef.current = controller;

    setLoading(true);
    setError(null);
    setLastPayload(payload);

    try {
      const res = await ragApi.queryKnowledge(payload, controller.signal);
      if (!controller.signal.aborted) {
        setResponse(res);
      }
    } catch (err) {
      if ((err instanceof Error && err.name === "AbortError") || controller.signal.aborted) {
        return;
      }
      if (!controller.signal.aborted) {
        setError(
          err instanceof ApiError
            ? err.message
            : "Unable to query the Policy Assistant right now.",
        );
      }
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  };

  const handleAsk = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 2) {
      setValidationError("Enter at least 2 characters to ask a policy question.");
      return;
    }
    setValidationError(null);

    await executeQuery({
      question: trimmed,
      top_k: topK,
      document_type: documentType || undefined,
      supplier_name: scopeToVendor && vendorName?.trim() ? vendorName.trim() : undefined,
      include_outdated: includeOutdated,
    });
  };

  const contextPrompts = buildContextPrompts(vendorName, findingCodes);
  const hasSyntheticSource = Boolean(
    response &&
      (response.citations.some((c) => c.source_kind === "synthetic_eval") ||
        response.retrieved_passages.some((p) => p.source_kind === "synthetic_eval")),
  );
  const hasOutdatedCitation = Boolean(response?.citations.some((c) => !c.is_current));

  return (
    <section aria-labelledby={headingId} className="space-y-4">
      <div className="flex items-start justify-between gap-3 border-b border-border pb-3">
        <div className="space-y-1">
          <h2 id={headingId} className="text-base font-semibold text-ink flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-matched shrink-0" aria-hidden="true" />
            <span>Policy &amp; Contract Assistant</span>
          </h2>
          <p className="text-[11px] text-ink-muted">
            Read-only retrieval using lightweight local keyword &amp; subword matching (not neural semantic search).
          </p>
        </div>

        {onClose && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label="Close Policy Assistant"
            onClick={onClose}
          >
            <X className="h-4 w-4" aria-hidden="true" />
            <span>Close</span>
          </Button>
        )}
      </div>

      <AlertBanner variant="info" title="Informational Policy Lookup Only">
        {POLICY_DISCLAIMER_TEXT}
      </AlertBanner>

      <Card>
        <CardHeader className="pb-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
              Ask Authorized Knowledge Base
            </CardTitle>
            {authorizedDocs !== null && (
              <button
                type="button"
                aria-expanded={sourcesOpen}
                onClick={() => setSourcesOpen((prev) => !prev)}
                className="text-[11px] font-medium text-matched hover:underline cursor-pointer"
              >
                Authorized Sources ({authorizedDocs.length})
              </button>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {sourcesOpen && authorizedDocs !== null && (
            <div className="rounded-md border border-border bg-surface-muted p-2.5 space-y-1.5 text-[11px]">
              {authorizedDocs.length === 0 ? (
                <p className="text-ink-muted">No policy documents are currently indexed for your role.</p>
              ) : (
                authorizedDocs.map((doc) => (
                  <div
                    key={`${doc.document_id}-${doc.version}`}
                    className="flex flex-wrap items-center justify-between gap-1.5 border-b border-border/60 pb-1 last:border-b-0 last:pb-0"
                  >
                    <div className="min-w-0">
                      <span className="font-mono font-medium text-ink">{doc.filename}</span>{" "}
                      <span className="text-ink-muted">
                        ({doc.document_id} v{doc.version}
                        {!doc.is_current ? " · Superseded" : ""})
                      </span>
                    </div>
                    {doc.source_kind === "synthetic_eval" && (
                      <Badge tone="amber">{SYNTHETIC_SOURCE_LABEL}</Badge>
                    )}
                  </div>
                ))
              )}
            </div>
          )}

          <form onSubmit={handleAsk} className="space-y-3" noValidate>
            <div className="space-y-1">
              <Label htmlFor={questionInputId} required>
                Policy question
              </Label>
              <Input
                id={questionInputId}
                type="text"
                maxLength={1000}
                value={question}
                onChange={(e) => {
                  setQuestion(e.target.value);
                  if (validationError) setValidationError(null);
                }}
                placeholder="Ask about price variance rules, GST rates, PO/GRN limits, or approval SOP..."
                aria-describedby={validationError ? `${questionInputId}-err` : undefined}
              />
              {validationError && (
                <p id={`${questionInputId}-err`} role="alert" className="text-xs text-crimson">
                  {validationError}
                </p>
              )}
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor={docTypeId}>Document Type</Label>
                <select
                  id={docTypeId}
                  value={documentType}
                  onChange={(e) => setDocumentType(e.target.value as DocumentType | "")}
                  className="h-9 w-full rounded-md border border-border bg-surface px-2.5 text-xs text-ink"
                >
                  <option value="">All Authorized Types</option>
                  {DOCUMENT_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1">
                <Label htmlFor={topKId}>Top Passages</Label>
                <select
                  id={topKId}
                  value={topK}
                  onChange={(e) => setTopK(Number(e.target.value))}
                  className="h-9 w-full rounded-md border border-border bg-surface px-2.5 text-xs text-ink"
                >
                  <option value={3}>3 Passages</option>
                  <option value={5}>5 Passages</option>
                  <option value={10}>10 Passages</option>
                </select>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3 text-xs text-ink">
                {vendorName?.trim() && (
                  <label htmlFor={vendorScopeId} className="inline-flex items-center gap-1.5 cursor-pointer">
                    <input
                      id={vendorScopeId}
                      type="checkbox"
                      checked={scopeToVendor}
                      onChange={(e) => setScopeToVendor(e.target.checked)}
                      className="h-4 w-4 rounded border-border"
                    />
                    <span>Filter to {vendorName.trim()}</span>
                  </label>
                )}

                <label htmlFor={outdatedId} className="inline-flex items-center gap-1.5 cursor-pointer">
                  <input
                    id={outdatedId}
                    type="checkbox"
                    checked={includeOutdated}
                    onChange={(e) => setIncludeOutdated(e.target.checked)}
                    className="h-4 w-4 rounded border-border"
                  />
                  <span>Include superseded versions</span>
                </label>
              </div>

              <Button type="submit" size="sm" loading={loading}>
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Ask Assistant</span>
              </Button>
            </div>

            <div className="border-t border-border pt-2.5 space-y-1.5">
              <p className="text-[11px] font-medium text-ink-muted">Suggested policy questions:</p>
              <div className="flex flex-wrap gap-1.5">
                {contextPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => {
                      setQuestion(prompt);
                      setValidationError(null);
                    }}
                    className="rounded border border-border bg-surface-muted px-2 py-1 text-left text-[11px] text-ink hover:bg-slate-200/70 transition-colors cursor-pointer"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          </form>
        </CardContent>
      </Card>

      <div aria-live="polite" className="space-y-3">
        {loading && <LoadingIndicator label="Searching authorized policy documents..." />}

        {error && (
          <AlertBanner
            variant="error"
            title="Policy lookup failed"
            action={
              lastPayload ? (
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    void executeQuery(lastPayload);
                  }}
                >
                  Retry
                </Button>
              ) : undefined
            }
          >
            {error}
          </AlertBanner>
        )}

        {!loading && !error && !response && (
          <EmptyState
            title="No policy query run yet"
            description="Submit a policy question above to retrieve cited clauses from authorized SOPs, GST references, and supplier contracts."
          />
        )}

        {!loading && response && (
          <div className="space-y-3">
            {hasSyntheticSource && (
              <AlertBanner variant="warning" title={SYNTHETIC_SOURCE_LABEL}>
                This response includes passages from synthetic evaluation fixtures rather than official company contracts or CBIC legal circulars.
              </AlertBanner>
            )}

            {response.security_warnings.map((warn, idx) => (
              <AlertBanner key={idx} variant="error" title="Untrusted passage directive neutralized">
                {warn}
              </AlertBanner>
            ))}

            {hasOutdatedCitation && (
              <AlertBanner variant="warning" title="Superseded document version cited">
                One or more citations originate from a non-current policy version. Rely on current active versions for operational review.
              </AlertBanner>
            )}

            {response.conflicts.length > 0 && (
              <AlertBanner variant="warning" title="Conflicting policies detected">
                <div className="space-y-1.5">
                  {response.conflicts.map((conflict, idx) => (
                    <div key={idx} className="text-xs">
                      <p className="font-semibold">
                        {conflict.topic}: {conflict.first_source} vs {conflict.second_source}
                      </p>
                      <p>{conflict.summary}</p>
                    </div>
                  ))}
                </div>
              </AlertBanner>
            )}

            {response.abstained ? (
              <AlertBanner variant="info" title="Insufficient evidence in authorized documents">
                <p>{response.answer}</p>
                {scopeToVendor && vendorName?.trim() && (
                  <p className="mt-1">
                    Tip: uncheck &ldquo;Filter to {vendorName.trim()}&rdquo; to include general company SOPs and GST guides.
                  </p>
                )}
              </AlertBanner>
            ) : (
              <>
                <Card>
                  <CardHeader className="pb-2 flex flex-row flex-wrap items-center justify-between gap-2">
                    <CardTitle className="text-xs font-semibold flex items-center gap-1.5">
                      <ShieldAlert className="h-3.5 w-3.5 text-matched" aria-hidden="true" />
                      <span>Grounded Policy Evidence &amp; Summary</span>
                    </CardTitle>
                    <span className="text-[11px] font-mono text-ink-muted">
                      {response.generator_mode} · {response.retrieval_latency_ms.toFixed(1)}ms
                    </span>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {response.direct_evidence.length > 0 ? (
                      <div className="space-y-1.5">
                        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                          Direct Evidence (Verbatim)
                        </h3>
                        <ul className="space-y-1.5">
                          {response.direct_evidence.map((ev, idx) => (
                            <li
                              key={idx}
                              className="rounded border border-border bg-surface-muted p-2.5 text-xs font-mono text-ink"
                            >
                              {ev}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : (
                      <div className="rounded border border-border bg-surface-muted p-2.5 text-xs text-ink whitespace-pre-wrap">
                        {response.answer}
                      </div>
                    )}

                    {response.interpretation && (
                      <div className="space-y-1 border-t border-border pt-2.5">
                        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted flex items-center gap-1">
                          <Info className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Interpretation (Non-Authoritative)</span>
                        </h3>
                        <p className="rounded border border-matched-border bg-matched-bg p-2.5 text-xs text-ink">
                          {response.interpretation}
                        </p>
                      </div>
                    )}
                  </CardContent>
                </Card>

                <div className="space-y-2">
                  <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted flex items-center gap-1.5">
                    <Layers className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Verified Source Citations ({response.citations.length})</span>
                  </h3>

                  {response.citations.length === 0 ? (
                    <p className="text-xs text-ink-muted">No source citations returned.</p>
                  ) : (
                    <div className="space-y-2">
                      {response.citations.map((citation, idx) => (
                        <CitationCard key={`${citation.chunk_id}-${citation.page_start}-${idx}`} citation={citation} />
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function CitationCard({ citation }: { citation: RagCitation }) {
  const isSynthetic = citation.source_kind === "synthetic_eval";
  const isSuperseded = !citation.is_current;
  const pageLabel =
    citation.page_end > citation.page_start
      ? `Pages ${citation.page_start}–${citation.page_end}`
      : `Page ${citation.page_start}`;

  return (
    <Card className={isSuperseded ? "border-amber-border bg-amber-bg/30" : undefined}>
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 space-y-1">
            <CardTitle className="text-xs font-semibold text-ink flex items-center gap-1.5">
              <FileText className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
              <span className="truncate font-mono">{citation.filename}</span>
            </CardTitle>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="slate">{citation.document_id}</Badge>
              <Badge tone="slate">v{citation.version}</Badge>
              <Badge tone={isSuperseded ? "amber" : "emerald"}>
                {isSuperseded ? "Superseded" : "Current"}
              </Badge>
              <Badge tone="matched">{pageLabel}</Badge>
              {citation.section_heading && (
                <Badge tone="slate">{citation.section_heading}</Badge>
              )}
            </div>
          </div>
          <span className="shrink-0 text-[11px] font-mono text-ink-muted">
            {(citation.relevance_score * 100).toFixed(0)}%
          </span>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        <blockquote className="rounded border border-border bg-surface-muted p-2 text-[11px] font-mono text-ink leading-relaxed">
          &ldquo;{citation.quoted_excerpt}&rdquo;
        </blockquote>

        {isSynthetic && (
          <div className="flex items-center gap-1.5 rounded border border-amber-border bg-amber-bg px-2 py-1 text-[11px] font-medium text-amber">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{SYNTHETIC_SOURCE_LABEL}</span>
          </div>
        )}

        {isSuperseded && (
          <div className="flex items-center gap-1.5 rounded border border-amber-border bg-amber-bg px-2 py-1 text-[11px] font-medium text-amber">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Superseded version: verify against latest active policy.</span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
