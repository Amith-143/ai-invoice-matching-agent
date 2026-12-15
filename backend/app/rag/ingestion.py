"""Controlled idempotent document ingestion pipeline for Stage 8 RAG."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from app.core.config import Settings
from app.rag.chunking import chunk_loaded_document
from app.rag.document_loader import load_knowledge_document
from app.rag.embeddings import LocalHybridFeatureEmbedder, build_embedding_provider
from app.rag.security import allowed_roles_for_classification, resolve_rag_storage_path
from app.rag.store import LocalSqliteVectorStore, build_vector_store
from app.schemas.rag import (
    DocumentClassification,
    DocumentType,
    IngestionResult,
    RagError,
    SourceKind,
)

logger = logging.getLogger(__name__)


def _store_knowledge_bytes(settings: Settings, *, relative_key: str, raw_bytes: bytes) -> bool:
    """Persist validated raw document artifact safely inside private RAG storage."""
    target = resolve_rag_storage_path(settings, relative_key)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return False
    fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw_bytes)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return True


def _cleanup_knowledge_file(settings: Settings, relative_key: str) -> None:
    try:
        target = resolve_rag_storage_path(settings, relative_key)
        if target.is_file():
            target.unlink()
    except Exception:
        pass


def ingest_knowledge_document(
    *,
    raw_bytes: bytes,
    filename: str,
    document_id: str,
    document_type: DocumentType,
    version: str,
    source: str,
    source_kind: SourceKind,
    classification: DocumentClassification,
    settings: Settings,
    supplier_name: str | None = None,
    store: LocalSqliteVectorStore | None = None,
    embedder: LocalHybridFeatureEmbedder | None = None,
) -> IngestionResult:
    """Execute full 12-step RAG ingestion: validate -> hash -> extract -> chunk -> embed -> persist."""
    started = time.perf_counter()
    active_store = store or build_vector_store(settings)
    active_embedder = embedder or build_embedding_provider(settings)

    loaded = load_knowledge_document(
        raw_bytes=raw_bytes,
        filename=filename,
        document_id=document_id,
        document_type=document_type,
        version=version,
        source=source,
        source_kind=source_kind,
        classification=classification,
        settings=settings,
        supplier_name=supplier_name,
    )

    # 1. Exact version/content idempotency check
    existing_ver = active_store.find_document_by_id_and_version(loaded.document_id, loaded.version)
    if existing_ver is not None:
        if existing_ver.content_sha256 == loaded.file_sha256:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return IngestionResult(
                document=existing_ver,
                status="duplicate_noop",
                deduplicated=True,
                embedding_model=active_embedder.model_name,
                chunks_indexed=0,
                ingestion_latency_ms=elapsed_ms,
            )
        raise RagError(
            409,
            "IMMUTABLE_VERSION_CONFLICT",
            f"Document '{loaded.document_id}' version '{loaded.version}' already exists with different content; bump version.",
        )

    # 2. Cross-document exact SHA-256 duplicate guard
    existing_sha = active_store.find_document_by_sha256(loaded.file_sha256)
    if existing_sha is not None and existing_sha.is_current:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return IngestionResult(
            document=existing_sha,
            status="duplicate_noop",
            deduplicated=True,
            embedding_model=active_embedder.model_name,
            chunks_indexed=0,
            ingestion_latency_ms=elapsed_ms,
        )

    # 3. Chunk structure-aware & page-aware text
    chunks = chunk_loaded_document(loaded, settings=settings)
    if not chunks:
        raise RagError(422, "EMPTY_CHUNKS", "No chunks could be produced from the document.")

    allowed_roles = allowed_roles_for_classification(loaded.classification)
    storage_rel_path = f"{loaded.document_id}/{loaded.version}/{loaded.file_sha256}{loaded.file_ext}"
    created_file = False
    try:
        created_file = _store_knowledge_bytes(
            settings,
            relative_key=storage_rel_path,
            raw_bytes=raw_bytes,
        )
        doc_rec, superseded = active_store.persist_document_and_chunks(
            loaded=loaded,
            chunks=chunks,
            allowed_roles=allowed_roles,
            storage_rel_path=storage_rel_path,
            embedder=active_embedder,
        )
    except Exception:
        if created_file:
            _cleanup_knowledge_file(settings, storage_rel_path)
        raise

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    logger.info(
        "Stage 8 knowledge document indexed",
        extra={
            "extra_data": {
                "document_id": doc_rec.document_id,
                "version": doc_rec.version,
                "document_type": doc_rec.document_type,
                "classification": doc_rec.classification,
                "chunks_indexed": len(chunks),
                "latency_ms": elapsed_ms,
            }
        },
    )
    return IngestionResult(
        document=doc_rec,
        status="indexed",
        deduplicated=False,
        superseded_versions=superseded,
        embedding_model=active_embedder.model_name,
        chunks_indexed=len(chunks),
        ingestion_latency_ms=elapsed_ms,
    )
