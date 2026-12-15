import { Suspense, lazy, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  LoadingIndicator,
  Skeleton,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthContext";
import { formatInvoiceDate } from "@/features/invoices/invoiceFormat";
import { ApiError } from "@/services/apiClient";

const LazyPolicyAssistantWorkbench = lazy(() =>
  import("@/features/rag/PolicyAssistantWorkbench").then((mod) => ({
    default: mod.PolicyAssistantWorkbench,
  })),
);
import { invoicesApi } from "@/services/invoicesApi";
import type { ApplyCorrectionsPayload, MatchingFinding } from "@/types/invoice";
import { CorrectionsPanel } from "./CorrectionsPanel";
import { EvidenceGroundingPanel } from "./EvidenceGroundingPanel";
import { InvoiceHeaderSummary } from "./InvoiceHeaderSummary";
import { MatchingResultsPanel } from "./MatchingResultsPanel";
import { PdfDocumentViewer } from "./PdfDocumentViewer";
import { computeWorkbenchPermissions } from "./permissions";
import {
  DecisionModal,
  OverrideBlockerModal,
  ReprocessInvoiceModal,
} from "./WorkbenchActionModals";

type WorkbenchTab = "matching" | "evidence" | "corrections" | "history";
const TAB_ORDER: readonly WorkbenchTab[] = [
  "matching",
  "evidence",
  "corrections",
  "history",
];

export function InvoiceWorkbenchPage() {
  const { invoiceId: rawId } = useParams();
  const parsedId = rawId && /^\d+$/.test(rawId) ? Number(rawId) : null;
  const { user } = useAuth();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState<WorkbenchTab>("matching");
  const [pdfPage, setPdfPage] = useState(1);
  const [pdfZoom, setPdfZoom] = useState(100);
  const [stagedCorrection, setStagedCorrection] = useState<{
    fieldPath: string;
    newValue: string;
  } | null>(null);

  const [actionBanner, setActionBanner] = useState<string | null>(null);
  const [overrideTarget, setOverrideTarget] = useState<MatchingFinding | null>(null);
  const [reprocessOpen, setReprocessOpen] = useState(false);
  const [decisionMode, setDecisionMode] = useState<"approve" | "reject" | null>(null);
  const [policyAssistantOpen, setPolicyAssistantOpen] = useState(false);

  const [mutationPending, setMutationPending] = useState(false);
  const [mutationError, setMutationError] = useState<string | null>(null);
  const mutationLockRef = useRef(false);
  const tabRefs = useRef<Partial<Record<WorkbenchTab, HTMLButtonElement | null>>>({});

  const closePolicyAssistant = () => {
    setPolicyAssistantOpen(false);
    document.getElementById("policy-assistant-trigger")?.focus();
  };

  useEffect(() => {
    setActiveTab("matching");
    setPdfPage(1);
    setStagedCorrection(null);
    setActionBanner(null);
    setOverrideTarget(null);
    setReprocessOpen(false);
    setDecisionMode(null);
    setPolicyAssistantOpen(false);
    setMutationError(null);
  }, [parsedId]);

  useEffect(() => {
    if (!policyAssistantOpen) {
      return;
    }
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closePolicyAssistant();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [policyAssistantOpen]);

  const detailQuery = useQuery({
    queryKey: ["invoices", "detail", parsedId],
    enabled: parsedId !== null,
    queryFn: ({ signal }) => invoicesApi.getInvoiceDetail(parsedId!, signal),
  });

  const evidenceQuery = useQuery({
    queryKey: ["invoices", "evidence", parsedId],
    enabled: parsedId !== null,
    queryFn: ({ signal }) => invoicesApi.getInvoiceEvidence(parsedId!, signal),
  });

  const extractionQuery = useQuery({
    queryKey: ["invoices", "extraction-status", parsedId],
    enabled: parsedId !== null,
    queryFn: ({ signal }) => invoicesApi.getExtractionStatus(parsedId!, signal),
  });

  const runsQuery = useQuery({
    queryKey: ["invoices", "matching-runs", parsedId],
    enabled: parsedId !== null && activeTab === "history",
    queryFn: ({ signal }) => invoicesApi.getMatchingRuns(parsedId!, signal),
  });

  if (parsedId === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Invalid invoice identifier</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <AlertBanner variant="error" title="Malformed invoice route">
            Expected a numeric invoice ID in the URL.
          </AlertBanner>
          <Link to="/invoices" className="text-xs font-medium text-matched hover:underline">
            Return to Invoice Queue
          </Link>
        </CardContent>
      </Card>
    );
  }

  const invalidateInvoiceQueries = async () => {
    await queryClient.invalidateQueries({ queryKey: ["invoices"] });
  };

  const handleRefresh = () => {
    void invalidateInvoiceQueries();
  };

  if (detailQuery.isPending) {
    return (
      <div role="status" aria-label="Loading invoice workbench" className="space-y-4">
        <LoadingIndicator label="Loading invoice review workbench..." />
        <Skeleton className="h-24 w-full" />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <Skeleton className="h-96 lg:col-span-5" />
          <Skeleton className="h-96 lg:col-span-7" />
        </div>
      </div>
    );
  }

  if (detailQuery.isError) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Unable to load Invoice #{parsedId}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <AlertBanner
            variant="error"
            title="Invoice detail request failed"
            action={
              <Button size="sm" variant="secondary" onClick={handleRefresh}>
                Retry
              </Button>
            }
          >
            {detailQuery.error.message}
          </AlertBanner>
          <Link to="/invoices" className="text-xs font-medium text-matched hover:underline">
            Return to Invoice Queue
          </Link>
        </CardContent>
      </Card>
    );
  }

  const invoice = detailQuery.data;
  const attempts = extractionQuery.data?.attempts ?? [];
  // Backend orders attempts by attempt_no DESC; match current_extraction_attempt_id or newest attempt[0].
  const latestAttempt =
    attempts.find((a) => a.id === invoice.current_extraction_attempt_id) ??
    attempts[0] ??
    null;
  const hasSucceededExtraction = attempts.some(
    (a) => a.id === invoice.current_extraction_attempt_id && a.status === "Succeeded",
  );
  const evidence = evidenceQuery.data?.evidence ?? [];
  const permissions = computeWorkbenchPermissions(user, invoice, hasSucceededExtraction);

  const runMutation = async (fn: () => Promise<string>) => {
    if (mutationLockRef.current || mutationPending) return;
    mutationLockRef.current = true;
    setMutationPending(true);
    setMutationError(null);
    try {
      const successMsg = await fn();
      await invalidateInvoiceQueries();
      setActionBanner(successMsg);
      setOverrideTarget(null);
      setReprocessOpen(false);
      setDecisionMode(null);
    } catch (err) {
      setMutationError(
        err instanceof ApiError ? err.message : "Operation failed unexpectedly.",
      );
    } finally {
      mutationLockRef.current = false;
      setMutationPending(false);
    }
  };

  const handleApplyCorrection = async (payload: ApplyCorrectionsPayload) => {
    await runMutation(async () => {
      const res = await invoicesApi.applyCorrections(invoice.id, payload);
      setStagedCorrection(null);
      return `Applied ${res.corrections_applied} correction(s). Status is now '${res.status}' (Matching v${res.matching_run_version}).`;
    });
  };

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    currentIndex: number,
  ) => {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") {
      nextIndex = (currentIndex + 1) % TAB_ORDER.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (currentIndex - 1 + TAB_ORDER.length) % TAB_ORDER.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = TAB_ORDER.length - 1;
    }
    if (nextIndex === null) return;
    event.preventDefault();
    const nextTab = TAB_ORDER[nextIndex]!;
    setMutationError(null);
    setActiveTab(nextTab);
    tabRefs.current[nextTab]?.focus();
  };

  const tabMeta: Array<{ id: WorkbenchTab; label: string }> = [
    { id: "matching", label: "Matching & Findings" },
    { id: "evidence", label: `Evidence (${evidence.length})` },
    { id: "corrections", label: "Corrections" },
    { id: "history", label: "Run History" },
  ];

  return (
    <div className="space-y-5">
      <InvoiceHeaderSummary
        invoice={invoice}
        latestAttempt={latestAttempt}
        evidence={evidence}
        permissions={permissions}
        isRefreshing={detailQuery.isFetching || evidenceQuery.isFetching}
        isActionBusy={mutationPending}
        policyAssistantOpen={policyAssistantOpen}
        onTogglePolicyAssistant={() => setPolicyAssistantOpen((prev) => !prev)}
        onRefresh={handleRefresh}
        onOpenReprocess={() => {
          setMutationError(null);
          setReprocessOpen(true);
        }}
        onOpenApprove={() => {
          setMutationError(null);
          setDecisionMode("approve");
        }}
        onOpenReject={() => {
          setMutationError(null);
          setDecisionMode("reject");
        }}
      />

      {actionBanner && (
        <AlertBanner variant="success" title="Workbench updated">
          {actionBanner}
        </AlertBanner>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
        <div className="lg:col-span-5">
          <PdfDocumentViewer
            invoiceId={invoice.id}
            document={invoice.document}
            page={pdfPage}
            zoom={pdfZoom}
            onPageChange={setPdfPage}
            onZoomChange={setPdfZoom}
          />
        </div>

        <div className="lg:col-span-7 space-y-4">
          <div
            role="tablist"
            aria-label="Invoice review sections"
            className="flex flex-wrap gap-1 border-b border-border pb-2"
          >
            {tabMeta.map(({ id: tabId, label }, idx) => {
              const selected = activeTab === tabId;
              return (
                <button
                  key={tabId}
                  ref={(el) => {
                    tabRefs.current[tabId] = el;
                  }}
                  id={`wb-tab-${tabId}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  aria-controls={`wb-panel-${tabId}`}
                  tabIndex={selected ? 0 : -1}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  onClick={() => {
                    setMutationError(null);
                    setActiveTab(tabId);
                  }}
                  className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
                    selected
                      ? "bg-slate-900 text-white"
                      : "bg-surface text-ink-muted border border-border hover:bg-surface-muted hover:text-ink"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>

          <div
            id={`wb-panel-${activeTab}`}
            role="tabpanel"
            aria-labelledby={`wb-tab-${activeTab}`}
            tabIndex={0}
          >
            {activeTab === "matching" && (
              <MatchingResultsPanel
                invoice={invoice}
                permissions={permissions}
                onOpenOverride={(finding) => {
                  setMutationError(null);
                  setOverrideTarget(finding);
                }}
              />
            )}

            {activeTab === "evidence" && (
              <>
                {evidenceQuery.isPending ? (
                  <Skeleton className="h-48 w-full" />
                ) : evidenceQuery.isError ? (
                  <AlertBanner variant="error" title="Could not load evidence">
                    {evidenceQuery.error.message}
                  </AlertBanner>
                ) : (
                  <EvidenceGroundingPanel
                    evidence={evidenceQuery.data.evidence}
                    lineCandidates={evidenceQuery.data.line_candidates}
                    correctionHistory={evidenceQuery.data.correction_history}
                    permissions={permissions}
                    onJumpToPage={(page) => setPdfPage(page)}
                    onStagePoLineBinding={(lineNo, poLineId) => {
                      setStagedCorrection({
                        fieldPath: `lines[${lineNo}].matched_po_line_id`,
                        newValue: String(poLineId),
                      });
                      setActiveTab("corrections");
                    }}
                  />
                )}
              </>
            )}

            {activeTab === "corrections" && (
              <CorrectionsPanel
                key={invoice.id}
                invoice={invoice}
                evidence={evidence}
                permissions={permissions}
                stagedCorrection={stagedCorrection}
                isSubmitting={mutationPending}
                submitError={mutationError}
                onSubmitCorrection={handleApplyCorrection}
              />
            )}

            {activeTab === "history" && (
              <div className="space-y-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Extraction Attempts</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3 text-xs">
                    {extractionQuery.isPending ? (
                      <Skeleton className="h-24 w-full" />
                    ) : extractionQuery.isError ? (
                      <AlertBanner variant="error" title="Extraction status unavailable">
                        {extractionQuery.error.message}
                      </AlertBanner>
                    ) : extractionQuery.data.attempts.length === 0 ? (
                      <p className="text-ink-muted">No extraction attempts recorded.</p>
                    ) : (
                      extractionQuery.data.attempts.map((att) => (
                        <div key={att.id} className="rounded border border-border p-3 space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-ink">
                              Attempt #{att.attempt_no} · {att.provider} ({att.model_name})
                            </span>
                            <Badge tone={att.status === "Succeeded" ? "emerald" : "crimson"}>
                              {att.status}
                            </Badge>
                          </div>
                          <p className="text-ink-muted font-mono">
                            Prompt {att.prompt_version} · Retries {att.retry_count} ·{" "}
                            {formatInvoiceDate(att.created_at, true)}
                          </p>
                          {att.error_message && (
                            <p className="text-crimson">{att.error_message}</p>
                          )}
                          {att.raw_response_json && (
                            <details className="pt-1">
                              <summary className="cursor-pointer font-medium text-matched">
                                View sanitized extraction JSON
                              </summary>
                              <pre className="mt-2 max-h-48 overflow-auto rounded bg-surface-muted p-2 font-mono text-[11px] text-ink">
                                {JSON.stringify(att.raw_response_json, null, 2)}
                              </pre>
                            </details>
                          )}
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle>Matching Run Versions</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3 text-xs">
                    {runsQuery.isPending ? (
                      <Skeleton className="h-24 w-full" />
                    ) : runsQuery.isError ? (
                      <AlertBanner variant="error" title="Matching history unavailable">
                        {runsQuery.error.message}
                      </AlertBanner>
                    ) : runsQuery.data.runs.length === 0 ? (
                      <p className="text-ink-muted">No matching runs recorded yet.</p>
                    ) : (
                      runsQuery.data.runs.map((run) => (
                        <div key={run.id} className="rounded border border-border p-3 space-y-1">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-ink">
                              Run v{run.version_no} · {run.trigger_type}
                            </span>
                            <Badge tone={run.resulting_status === "Matched" ? "matched" : "slate"}>
                              {run.resulting_status}
                            </Badge>
                          </div>
                          <p className="text-ink-muted font-mono">
                            Rules {run.rules_version} · {run.findings.length} finding(s) ·{" "}
                            {formatInvoiceDate(run.created_at, true)}
                          </p>
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>
              </div>
            )}
          </div>
        </div>
      </div>

      <OverrideBlockerModal
        finding={overrideTarget}
        isSubmitting={mutationPending}
        error={mutationError}
        onClose={() => setOverrideTarget(null)}
        onConfirm={async (payload) => {
          await runMutation(async () => {
            const res = await invoicesApi.createOverride(invoice.id, payload);
            return `Override recorded. Status is now '${res.status}'.`;
          });
        }}
      />

      <ReprocessInvoiceModal
        open={reprocessOpen}
        allowedModes={permissions.allowedReprocessModes}
        isSubmitting={mutationPending}
        error={mutationError}
        onClose={() => setReprocessOpen(false)}
        onConfirm={async (payload) => {
          await runMutation(async () => {
            const res = await invoicesApi.reprocessInvoice(invoice.id, payload);
            return res.message;
          });
        }}
      />

      <DecisionModal
        mode={decisionMode}
        invoice={invoice}
        isSubmitting={mutationPending}
        error={mutationError}
        onClose={() => setDecisionMode(null)}
        onConfirm={async (text) => {
          if (decisionMode === "approve") {
            await runMutation(async () => {
              const res = await invoicesApi.approveInvoice(invoice.id, text);
              return `Invoice #${res.invoice_id} approved.`;
            });
          } else if (decisionMode === "reject") {
            await runMutation(async () => {
              const res = await invoicesApi.rejectInvoice(invoice.id, text);
              return `Invoice #${res.invoice_id} rejected.`;
            });
          }
        }}
      />

      {policyAssistantOpen && (
        <>
          <div
            className="fixed inset-0 top-14 z-20 bg-slate-900/20 lg:hidden"
            aria-hidden="true"
            onClick={closePolicyAssistant}
          />
          <aside
            id="policy-assistant-drawer"
            role="region"
            aria-label="Policy Assistant Drawer"
            className="fixed top-14 right-0 bottom-0 z-30 w-full max-w-xl overflow-y-auto border-l border-border bg-bg p-4 shadow-xl"
          >
            <Suspense fallback={<Skeleton className="h-64 w-full" />}>
              <LazyPolicyAssistantWorkbench
                invoiceId={invoice.id}
                vendorName={invoice.vendor_name}
                findingCodes={
                  invoice.current_matching_run?.findings.map((f) => f.finding_code) ?? []
                }
                onClose={closePolicyAssistant}
              />
            </Suspense>
          </aside>
        </>
      )}
    </div>
  );
}
