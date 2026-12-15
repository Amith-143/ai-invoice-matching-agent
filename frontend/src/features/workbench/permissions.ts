import type { UserProfile } from "@/types/auth";
import type { InvoiceDetail, MatchingFinding } from "@/types/invoice";

const TERMINAL_STATUSES = new Set(["Approved", "Rejected", "Duplicate"]);
const CORRECTABLE_STATUSES = new Set(["Needs Review", "Flagged", "Matched"]);

export interface WorkbenchPermissions {
  isReviewer: boolean;
  isAdmin: boolean;
  isUploader: boolean;
  isOwnUpload: boolean;
  isTerminal: boolean;
  canEditCorrections: boolean;
  canOverrideFindings: boolean;
  canApprove: boolean;
  canReject: boolean;
  canReprocess: boolean;
  allowedReprocessModes: Array<"auto" | "matching" | "extraction">;
  approvalBlockReason: string | null;
  reviewerActionBlockReason: string | null;
}

export function isPriceVarianceOverridable(
  finding: MatchingFinding,
  permissions: WorkbenchPermissions,
): boolean {
  return (
    permissions.canOverrideFindings &&
    finding.finding_code === "PRICE_VARIANCE" &&
    finding.severity === "Blocker" &&
    finding.is_overridable &&
    !finding.is_overridden
  );
}

export function computeWorkbenchPermissions(
  user: UserProfile | null,
  invoice: InvoiceDetail,
  hasSucceededExtraction: boolean,
): WorkbenchPermissions {
  const roles = new Set(user?.roles ?? []);
  const isReviewer = roles.has("Reviewer");
  const isAdmin = roles.has("Admin");
  const isUploader = roles.has("Uploader");
  const isOwnUpload = user !== null && invoice.uploaded_by === user.id;
  const isTerminal = TERMINAL_STATUSES.has(invoice.status);

  let reviewerActionBlockReason: string | null = null;
  if (isTerminal) {
    reviewerActionBlockReason = `Invoice is in terminal status '${invoice.status}' and cannot be modified.`;
  } else if (!isReviewer) {
    reviewerActionBlockReason = isAdmin
      ? "Admin users have read-only oversight here and do not hold Reviewer approval or edit permissions."
      : "Reviewer role is required for corrections, overrides, approval, and rejection.";
  } else if (isOwnUpload) {
    reviewerActionBlockReason =
      "Separation of duties: you cannot correct, override, approve, or reject an invoice you uploaded.";
  }

  const canActAsReviewer = isReviewer && !isOwnUpload && !isTerminal;

  const canEditCorrections =
    canActAsReviewer &&
    CORRECTABLE_STATUSES.has(invoice.status) &&
    hasSucceededExtraction;

  const canOverrideFindings =
    canActAsReviewer && invoice.current_matching_run_id !== null;

  const canReject = canActAsReviewer;

  let canApprove = false;
  let approvalBlockReason: string | null = reviewerActionBlockReason;

  if (canActAsReviewer) {
    if (invoice.is_preliminary) {
      approvalBlockReason =
        "Preliminary extraction/matching cannot be approved until uncertainty is resolved by a Reviewer.";
    } else if (invoice.findings_summary.unresolved_blockers > 0) {
      approvalBlockReason = `${invoice.findings_summary.unresolved_blockers} unresolved blocker(s) prevent approval.`;
    } else if (invoice.status !== "Matched") {
      approvalBlockReason = `Invoice status must be 'Matched' before approval (current: '${invoice.status}').`;
    } else {
      canApprove = true;
      approvalBlockReason = null;
    }
  }

  let canReprocess = false;
  let allowedReprocessModes: Array<"auto" | "matching" | "extraction"> = [];
  if (!isTerminal) {
    if (invoice.status === "Extraction Failed") {
      if (canActAsReviewer || (isUploader && isOwnUpload)) {
        canReprocess = true;
        allowedReprocessModes = ["extraction"];
      }
    } else if (canActAsReviewer && CORRECTABLE_STATUSES.has(invoice.status)) {
      canReprocess = true;
      allowedReprocessModes = hasSucceededExtraction
        ? ["auto", "matching", "extraction"]
        : ["auto", "extraction"];
    }
  }

  return {
    isReviewer,
    isAdmin,
    isUploader,
    isOwnUpload,
    isTerminal,
    canEditCorrections,
    canOverrideFindings,
    canApprove,
    canReject,
    canReprocess,
    allowedReprocessModes,
    approvalBlockReason,
    reviewerActionBlockReason,
  };
}
