export type DocumentType =
    | "invoice_policy"
    | "po_policy"
    | "grn_policy"
    | "supplier_contract"
    | "payment_terms"
    | "price_variance_policy"
    | "gst_reference"
    | "approval_policy"
    | "audit_runbook";

export type DocumentClassification =
    | "public_internal"
    | "restricted_reviewer_admin"
    | "admin_only";

export type SourceKind = "approved_policy" | "synthetic_eval" | "uploaded_admin_doc";

export type IngestionStatus =
  | "indexed"
  | "duplicate_noop"
  | "version_superseded"
  | "rejected"
  | "failed";

export interface IndexedDocumentRecord {
    id: number;
    document_id: string;
    filename: string;
    document_type: DocumentType;
    version: string;
    is_current: boolean;
    source: string;
    source_kind: SourceKind;
    classification: DocumentClassification;
    allowed_roles: string[];
    supplier_name?: string | null;
    content_sha256: string;
    page_count: number;
    chunk_count: number;
    ingestion_status: IngestionStatus;
    ingested_at: string;
}

export interface DocumentListResponse {
    items: IndexedDocumentRecord[];
    total: number;
}

export interface RetrievedPassage {
    chunk_id: string;
    document_id: string;
    filename: string;
    document_type: DocumentType;
    version: string;
    is_current: boolean;
    source_kind: SourceKind;
    classification: DocumentClassification;
    supplier_name?: string | null;
    section_heading: string;
    page_start: number;
    page_end: number;
    text: string;
    score: number;
    dense_score: number;
    lexical_score: number;
    injection_flagged: boolean;
    injection_indicators: string[];
}

export interface RagCitation {
    document_id: string;
    filename: string;
    version: string;
    is_current: boolean;
    source_kind: SourceKind;
    chunk_id: string;
    section_heading: string;
    page_start: number;
    page_end: number;
    quoted_excerpt: string;
    relevance_score: number;
}

export interface PolicyConflictNote {
    topic: string;
    first_source: string;
    second_source: string;
    summary: string;
}

export interface RagQueryRequest {
    question: string;
    top_k?: number;
    document_type?: DocumentType | null;
    supplier_name?: string | null;
    document_id?: string | null;
    include_outdated?: boolean;
}

export interface RagQueryResponse {
    question: string;
    abstained: boolean;
    answer: string;
    direct_evidence: string[];
    interpretation: string;
    citations: RagCitation[];
    conflicts: PolicyConflictNote[];
    security_warnings: string[];
    retrieved_passages: RetrievedPassage[];
    generator_mode: string;
    retrieval_latency_ms: number;
    generation_latency_ms: number;
    read_only_guarantee: boolean;
}

export interface RagHealthResponse {
    status: "ok";
    isolated_from_sql_matching: boolean;
    embedding_model: string;
    embedding_dim: number;
    generator_mode: string;
    total_documents: number;
    current_documents: number;
    total_chunks: number;
    index_size_bytes: number;
}
