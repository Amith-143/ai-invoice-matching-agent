"""Read-only Stage 8 RAG FastAPI routes (/api/v1/rag/*)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile

from app.auth.dependencies import get_app_settings, require_roles, require_roles_with_csrf
from app.auth.service import AuthContext
from app.core.config import Settings
from app.rag import service as rag_service
from app.schemas.rag import (
    DocumentClassification,
    DocumentListResponse,
    DocumentType,
    IngestionResult,
    RagError,
    RagHealthResponse,
    RagQueryRequest,
    RagQueryResponse,
    SourceKind,
)

router = APIRouter(prefix="/rag", tags=["rag"])


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        piece = await upload.read(65536)
        if not piece:
            break
        total += len(piece)
        if total > max_bytes:
            raise RagError(
                422,
                "DOCUMENT_TOO_LARGE",
                f"Uploaded knowledge file exceeds {max_bytes // (1024 * 1024)} MB limit.",
            )
        chunks.append(piece)
    return b"".join(chunks)


@router.get("/health", response_model=RagHealthResponse)
def rag_health(
    auth_ctx: AuthContext = Depends(require_roles("Uploader", "Reviewer", "Admin")),
    settings: Settings = Depends(get_app_settings),
) -> RagHealthResponse:
    return rag_service.get_rag_health(auth_ctx=auth_ctx, settings=settings)


@router.get("/documents", response_model=DocumentListResponse)
def list_rag_documents(
    include_outdated: bool = Query(default=False),
    auth_ctx: AuthContext = Depends(require_roles("Uploader", "Reviewer", "Admin")),
    settings: Settings = Depends(get_app_settings),
) -> DocumentListResponse:
    return rag_service.list_authorized_documents(
        auth_ctx=auth_ctx,
        settings=settings,
        include_outdated=include_outdated,
    )


@router.post("/documents/ingest", status_code=201, response_model=IngestionResult)
async def ingest_rag_document(
    file: UploadFile = File(...),
    document_id: str = Form(..., min_length=2, max_length=80),
    document_type: DocumentType = Form(...),
    version: str = Form(..., min_length=1, max_length=32),
    source: str = Form(default="admin_upload", max_length=160),
    source_kind: SourceKind = Form(default="uploaded_admin_doc"),
    classification: DocumentClassification = Form(default="public_internal"),
    supplier_name: Optional[str] = Form(default=None, max_length=200),
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    settings: Settings = Depends(get_app_settings),
) -> IngestionResult:
    max_bytes = settings.RAG_MAX_DOC_SIZE_MB * 1024 * 1024
    raw_bytes = await _read_bounded_upload(file, max_bytes)
    return rag_service.ingest_document_for_admin(
        auth_ctx=auth_ctx,
        settings=settings,
        raw_bytes=raw_bytes,
        filename=file.filename or "knowledge.txt",
        document_id=document_id,
        document_type=document_type,
        version=version,
        source=source,
        source_kind=source_kind,
        classification=classification,
        supplier_name=supplier_name,
    )


@router.post("/query", response_model=RagQueryResponse)
def query_rag_knowledge(
    payload: RagQueryRequest,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Uploader", "Reviewer", "Admin")),
    settings: Settings = Depends(get_app_settings),
) -> RagQueryResponse:
    return rag_service.query_grounded_knowledge(
        auth_ctx=auth_ctx,
        settings=settings,
        payload=payload,
    )
