"""Pydantic schemas and domain error types for Stage 8 isolated RAG module."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

DocumentType = Literal[
    "invoice_policy",
    "po_policy",
    "grn_policy",
    "supplier_contract",
    "payment_terms",
    "price_variance_policy",
    "gst_reference",
    "approval_policy",
    "audit_runbook",
]

DocumentClassification = Literal[
    "public_internal",
    "restricted_reviewer_admin",
    "admin_only",
]

SourceKind = Literal["approved_policy", "synthetic_eval", "uploaded_admin_doc"]

IngestionStatus = Literal["indexed", "duplicate_noop", "version_superseded", "rejected", "failed"]


class RagError(Exception):
    """Structured exception mapped cleanly to HTTP ErrorEnvelope in FastAPI."""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        *,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details or {}


class ExtractedPage(BaseModel):
    page_number: int = Field(ge=1)
    text: str


class LoadedDocument(BaseModel):
    document_id: str
    filename: str
    file_ext: Literal[".pdf", ".md", ".txt"]
    document_type: DocumentType
    version: str
    source: str
    source_kind: SourceKind
    classification: DocumentClassification
    supplier_name: Optional[str] = None
    file_sha256: str
    page_count: int = Field(ge=1)
    pages: tuple[ExtractedPage, ...]
    raw_bytes: bytes = Field(exclude=True, repr=False)


class DocumentChunk(BaseModel):
    chunk_id: str
    document_id: str
    version: str
    chunk_index: int = Field(ge=0)
    section_heading: str
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    text: str
    token_count: int = Field(ge=1)
    chunk_sha256: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class IndexedDocumentRecord(BaseModel):
    id: int
    document_id: str
    filename: str
    document_type: DocumentType
    version: str
    is_current: bool
    source: str
    source_kind: SourceKind
    classification: DocumentClassification
    allowed_roles: list[str]
    supplier_name: Optional[str] = None
    content_sha256: str
    page_count: int
    chunk_count: int
    ingestion_status: IngestionStatus
    ingested_at: datetime


class IngestionResult(BaseModel):
    document: IndexedDocumentRecord
    status: IngestionStatus
    deduplicated: bool = False
    superseded_versions: list[str] = Field(default_factory=list)
    embedding_model: str
    chunks_indexed: int = Field(ge=0)
    ingestion_latency_ms: float = Field(ge=0.0)


class DocumentListResponse(BaseModel):
    items: list[IndexedDocumentRecord]
    total: int


class RetrievalFilters(BaseModel):
    document_type: Optional[DocumentType] = None
    supplier_name: Optional[str] = None
    include_outdated: bool = False
    document_id: Optional[str] = None


class RetrievedPassage(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    document_type: DocumentType
    version: str
    is_current: bool
    source_kind: SourceKind
    classification: DocumentClassification
    supplier_name: Optional[str] = None
    section_heading: str
    page_start: int
    page_end: int
    text: str
    score: float
    dense_score: float
    lexical_score: float
    injection_flagged: bool = False
    injection_indicators: list[str] = Field(default_factory=list)


class RetrievalResult(BaseModel):
    query: str
    passages: list[RetrievedPassage]
    total_candidates_considered: int
    filtered_out_by_threshold: int
    timed_out: bool = False
    retrieval_latency_ms: float = Field(ge=0.0)


class RagCitation(BaseModel):
    document_id: str
    filename: str
    version: str
    is_current: bool
    source_kind: SourceKind
    chunk_id: str
    section_heading: str
    page_start: int
    page_end: int
    quoted_excerpt: str
    relevance_score: float


class PolicyConflictNote(BaseModel):
    topic: str
    first_source: str
    second_source: str
    summary: str


class RagQueryRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    document_type: Optional[DocumentType] = None
    supplier_name: Optional[str] = Field(default=None, max_length=200)
    document_id: Optional[str] = Field(default=None, max_length=80)
    include_outdated: bool = False


class RagQueryResponse(BaseModel):
    question: str
    abstained: bool
    answer: str
    direct_evidence: list[str] = Field(default_factory=list)
    interpretation: str = ""
    citations: list[RagCitation] = Field(default_factory=list)
    conflicts: list[PolicyConflictNote] = Field(default_factory=list)
    security_warnings: list[str] = Field(default_factory=list)
    retrieved_passages: list[RetrievedPassage] = Field(default_factory=list)
    generator_mode: str
    retrieval_latency_ms: float = Field(ge=0.0)
    generation_latency_ms: float = Field(ge=0.0)
    read_only_guarantee: bool = True


class RagHealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    isolated_from_sql_matching: bool = True
    embedding_model: str
    embedding_dim: int
    generator_mode: str
    total_documents: int
    current_documents: int
    total_chunks: int
    index_size_bytes: int
