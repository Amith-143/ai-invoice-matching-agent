"""Service layer for isolated read-only Stage 8 RAG operations with RBAC enforcement."""

from __future__ import annotations

import logging

from app.auth.service import AuthContext, AuthError
from app.core.config import Settings
from app.rag.embeddings import build_embedding_provider
from app.rag.generator import build_answer_generator
from app.rag.ingestion import ingest_knowledge_document
from app.rag.retriever import retrieve_relevant_passages
from app.rag.store import build_vector_store
from app.schemas.rag import (
    DocumentClassification,
    DocumentListResponse,
    DocumentType,
    IngestionResult,
    RagHealthResponse,
    RagQueryRequest,
    RagQueryResponse,
    RetrievalFilters,
    SourceKind,
)

logger = logging.getLogger(__name__)


def _require_rag_role(auth_ctx: AuthContext, *allowed_roles: str) -> None:
    if not auth_ctx.roles.intersection(allowed_roles):
        raise AuthError(
            403,
            "INSUFFICIENT_ROLE",
            f"Requires one of roles: {', '.join(sorted(allowed_roles))}.",
            details={"required_roles": sorted(allowed_roles)},
        )


def ingest_document_for_admin(
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    raw_bytes: bytes,
    filename: str,
    document_id: str,
    document_type: DocumentType,
    version: str,
    source: str,
    source_kind: SourceKind,
    classification: DocumentClassification,
    supplier_name: str | None = None,
) -> IngestionResult:
    """Authorize Admin caller and run isolated knowledge-document ingestion."""
    _require_rag_role(auth_ctx, "Admin")
    return ingest_knowledge_document(
        raw_bytes=raw_bytes,
        filename=filename,
        document_id=document_id,
        document_type=document_type,
        version=version,
        source=source,
        source_kind=source_kind,
        classification=classification,
        supplier_name=supplier_name,
        settings=settings,
    )


def list_authorized_documents(
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    include_outdated: bool = False,
) -> DocumentListResponse:
    """Return metadata for indexed knowledge documents accessible to caller roles."""
    _require_rag_role(auth_ctx, "Uploader", "Reviewer", "Admin")
    store = build_vector_store(settings)
    items = store.list_documents_for_roles(
        caller_roles=set(auth_ctx.roles),
        include_outdated=include_outdated,
    )
    return DocumentListResponse(items=items, total=len(items))


def query_grounded_knowledge(
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    payload: RagQueryRequest,
) -> RagQueryResponse:
    """Retrieve RBAC-filtered passages and generate a citation-verified read-only answer."""
    _require_rag_role(auth_ctx, "Uploader", "Reviewer", "Admin")
    store = build_vector_store(settings)
    embedder = build_embedding_provider(settings)
    generator = build_answer_generator(settings)

    retrieval = retrieve_relevant_passages(
        query=payload.question,
        caller_roles=set(auth_ctx.roles),
        settings=settings,
        top_k=payload.top_k,
        filters=RetrievalFilters(
            document_type=payload.document_type,
            supplier_name=payload.supplier_name,
            document_id=payload.document_id,
            include_outdated=payload.include_outdated,
        ),
        store=store,
        embedder=embedder,
    )
    response = generator.generate(question=payload.question, retrieval=retrieval)
    logger.info(
        "Stage 8 RAG query executed",
        extra={
            "extra_data": {
                "user_id": auth_ctx.user.id,
                "abstained": response.abstained,
                "citations_count": len(response.citations),
                "security_warnings_count": len(response.security_warnings),
                "retrieval_latency_ms": response.retrieval_latency_ms,
                "generation_latency_ms": response.generation_latency_ms,
            }
        },
    )
    return response


def get_rag_health(*, auth_ctx: AuthContext, settings: Settings) -> RagHealthResponse:
    """Report isolated vector-index health metrics without exposing document contents."""
    _require_rag_role(auth_ctx, "Uploader", "Reviewer", "Admin")
    store = build_vector_store(settings)
    embedder = build_embedding_provider(settings)
    generator = build_answer_generator(settings)
    stats = store.get_health_stats()
    return RagHealthResponse(
        status="ok",
        isolated_from_sql_matching=True,
        embedding_model=embedder.model_name,
        embedding_dim=embedder.dimension,
        generator_mode=generator.mode_name,
        total_documents=stats["total_documents"],
        current_documents=stats["current_documents"],
        total_chunks=stats["total_chunks"],
        index_size_bytes=stats["index_size_bytes"],
    )
