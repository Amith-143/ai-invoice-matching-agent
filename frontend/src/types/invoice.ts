import type { FindingSeverity, InvoiceStatus } from "./domain";

export interface FindingsSummary {
  blockers: number;
  unresolved_blockers: number;
  overridden_blockers: number;
  warnings: number;
  info: number;
}

export interface InvoiceUploadResponse {
  invoice_id: number;
  deduplicated: boolean;
  status: InvoiceStatus | string;
  is_preliminary: boolean;
  file_sha256: string;
  extraction_attempt_no: number | null;
  matching_run_version: number | null;
  findings_summary: FindingsSummary;
  message: string;
}

export interface InvoiceListItem {
  id: number;
  status: InvoiceStatus | string;
  is_preliminary: boolean;
  uploaded_by: number;
  vendor_id: number | null;
  vendor_name: string | null;
  po_id: number | null;
  po_ref_raw: string | null;
  invoice_number_raw: string | null;
  normalized_invoice_number: string | null;
  invoice_date: string | null;
  tax_type: string | null;
  taxable_value: string | null;
  grand_total: string | null;
  current_extraction_attempt_id: number | null;
  current_matching_run_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface InvoiceListResponse {
  items: InvoiceListItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface InvoiceListParams {
  status?: InvoiceStatus | "";
  date_from?: string;
  date_to?: string;
  invoice_number?: string;
  vendor_id?: number;
  page?: number;
  page_size?: number;
}

export interface InvoiceLine {
  id: number;
  version_no: number;
  line_no: number;
  line_type: string;
  item_code: string | null;
  item_name: string;
  hsn_code: string | null;
  qty: string | null;
  unit_price: string | null;
  gst_rate: string | null;
  taxable_amount: string | null;
  tax_amount: string | null;
  line_total: string | null;
  matched_po_line_id: number | null;
  match_confidence: string | null;
  is_human_corrected: boolean;
  is_active: boolean;
}

interface BlockerOverride {
  id: number;
  matching_finding_id: number;
  reviewer_id: number;
  original_severity: string;
  overridden_status: string;
  reason: string;
  evidence_note: string;
  evidence_document_path: string | null;
  created_at: string;
}

export interface MatchingFinding {
  id: number;
  matching_run_id: number;
  invoice_line_id: number | null;
  finding_code: string;
  severity: FindingSeverity | string;
  is_overridable: boolean;
  is_overridden: boolean;
  override: BlockerOverride | null;
  expected_value: string | null;
  actual_value: string | null;
  amount_impact: string | null;
  explanation: string;
  related_invoice_id: number | null;
  created_at: string;
}

interface MatchingRun {
  id: number;
  version_no: number;
  extraction_attempt_id: number | null;
  triggered_by: number | null;
  trigger_type: string;
  is_preliminary: boolean;
  resulting_status: string;
  rules_version: string;
  config_snapshot_json: Record<string, unknown>;
  created_at: string;
  findings: MatchingFinding[];
}

interface DuplicateSummary {
  is_duplicate_status: boolean;
  exact_sha256_match_invoice_id: number | null;
  confirmed_duplicate_of_invoice_id: number | null;
  possible_duplicate_invoice_ids: number[];
}

export interface UploadedDocumentSummary {
  id: number;
  file_sha256: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  page_count: number | null;
  uploaded_by: number;
  uploaded_at: string;
}

export interface LinkedGrnSummary {
  id: number;
  grn_number: string;
  received_date: string;
  total_received_qty: string;
  total_accepted_qty: string;
  total_rejected_qty: string;
  remarks: string | null;
}

export interface LinkedPoSummary {
  id: number;
  po_number: string;
  po_date: string;
  expected_delivery_date: string | null;
  status: string;
  delivery_status: string;
  total_ordered_qty: string;
  total_accepted_qty: string;
  total_rejected_qty: string;
}

export interface InvoiceDetail {
  id: number;
  status: InvoiceStatus | string;
  is_preliminary: boolean;
  uploaded_by: number;
  vendor_id: number | null;
  vendor_name: string | null;
  po_id: number | null;
  po_ref_raw: string | null;
  invoice_number_raw: string | null;
  normalized_invoice_number: string | null;
  invoice_date: string | null;
  supplier_gstin_raw: string | null;
  buyer_gstin_raw: string | null;
  place_of_supply: string | null;
  tax_type: string | null;
  taxable_value: string | null;
  cgst_amount: string | null;
  sgst_amount: string | null;
  igst_amount: string | null;
  round_off_amount: string | null;
  grand_total: string | null;
  current_extraction_attempt_id: number | null;
  current_matching_run_id: number | null;
  approved_by: number | null;
  approved_at: string | null;
  rejected_by: number | null;
  rejected_at: string | null;
  rejection_reason: string | null;
  created_at: string;
  updated_at: string;
  document: UploadedDocumentSummary;
  lines: InvoiceLine[];
  all_line_versions_count: number;
  current_matching_run: MatchingRun | null;
  findings_summary: FindingsSummary;
  duplicate_info: DuplicateSummary;
  linked_po_summary?: LinkedPoSummary | null;
  linked_grns?: LinkedGrnSummary[];
}

type GroundingStatus = "Verified" | "Failed" | "Missing" | "HumanConfirmed";

export interface FieldEvidence {
  id: number;
  extraction_attempt_id: number;
  field_path: string;
  extracted_value: string | null;
  page_number: number | null;
  supporting_quote: string | null;
  grounding_status: GroundingStatus | string;
  label_proximity_passed: boolean | null;
  confidence_score: string | null;
  is_human_corrected: boolean;
  corrected_from_value: string | null;
  verified_by: number | null;
  verified_at: string | null;
}

interface RapidFuzzCandidate {
  po_line_id: number;
  item_code: string | null;
  item_name: string;
  hsn_code: string;
  similarity_score: number;
}

export interface LineCandidateMatches {
  line_no: number;
  item_name: string;
  matched_po_line_id: number | null;
  is_human_confirmed_match: boolean;
  identity_status: string;
  candidates: RapidFuzzCandidate[];
}

export interface FieldCorrectionHistory {
  id: number;
  field_path: string;
  previous_value: string | null;
  new_value: string | null;
  previous_attempt_id: number | null;
  corrected_by: number;
  reason: string | null;
  created_at: string;
}

export interface InvoiceEvidenceResponse {
  invoice_id: number;
  current_extraction_attempt_id: number | null;
  evidence: FieldEvidence[];
  line_candidates: LineCandidateMatches[];
  correction_history: FieldCorrectionHistory[];
}

export interface ExtractionAttempt {
  id: number;
  attempt_no: number;
  provider: string;
  model_name: string;
  prompt_version: string;
  status: string;
  retry_count: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  latency_ms: number | null;
  error_message: string | null;
  raw_response_json: Record<string, unknown> | null;
  created_at: string;
}

export interface InvoiceExtractionStatusResponse {
  invoice_id: number;
  invoice_status: string;
  is_preliminary: boolean;
  current_extraction_attempt_id: number | null;
  attempts: ExtractionAttempt[];
}

export interface MatchingRunsResponse {
  invoice_id: number;
  current_matching_run_id: number | null;
  runs: MatchingRun[];
}

interface FieldCorrectionItemPayload {
  field_path: string;
  new_value: string | null;
  reason: string;
}

export interface ApplyCorrectionsPayload {
  corrections: FieldCorrectionItemPayload[];
}

export interface CorrectionResponse {
  invoice_id: number;
  status: string;
  is_preliminary: boolean;
  new_extraction_attempt_no: number;
  new_line_version_no: number;
  matching_run_version: number;
  corrections_applied: number;
  findings_summary: FindingsSummary;
}

export interface ReprocessPayload {
  mode: "auto" | "extraction" | "matching";
  reason?: string | null;
}

export interface ReprocessResponse {
  invoice_id: number;
  mode_executed: "extraction" | "matching";
  status: string;
  is_preliminary: boolean;
  preserved_prior_extraction: boolean;
  extraction_attempt_no: number | null;
  matching_run_version: number | null;
  findings_summary: FindingsSummary;
  message: string;
}

export interface CreateOverridePayload {
  matching_finding_id: number;
  reason: string;
  evidence_note: string;
}

export interface OverrideResponse {
  invoice_id: number;
  override: BlockerOverride;
  status: string;
  is_preliminary: boolean;
  findings_summary: FindingsSummary;
}

export interface DecisionResponse {
  invoice_id: number;
  status: string;
  decided_by: number;
  decided_at: string;
  reason: string | null;
}

export interface AuditEvent {
  id: number;
  sequence_no: number;
  invoice_id: number | null;
  actor_id: number | null;
  actor_role_snapshot: string;
  action: string;
  entity_type: string;
  entity_id: string;
  reason: string | null;
  before_json: Record<string, unknown> | null;
  after_json: Record<string, unknown> | null;
  prev_hash: string;
  event_hash: string;
  created_at: string;
}

export interface AuditLogListResponse {
  items: AuditEvent[];
  total: number;
  page: number;
  page_size: number;
}

export interface AuditListParams {
  invoice_id?: number;
  action?: string;
  page?: number;
  page_size?: number;
}
