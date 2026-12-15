"""Isolated local SQLite 3 persistent vector and metadata store for Stage 8 RAG."""

from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.core.config import Settings
from app.rag.embeddings import LocalHybridFeatureEmbedder, pack_vector, tokenize_terms, unpack_vector
from app.schemas.rag import (
    DocumentChunk,
    DocumentClassification,
    DocumentType,
    IndexedDocumentRecord,
    LoadedDocument,
    RagError,
    SourceKind,
)


@dataclass(frozen=True)
class StoredChunkCandidate:
    chunk_id: str
    document_id: str
    filename: str
    document_type: DocumentType
    version: str
    is_current: bool
    source_kind: SourceKind
    classification: DocumentClassification
    supplier_name: Optional[str]
    section_heading: str
    page_start: int
    page_end: int
    text: str
    token_count: int
    chunk_sha256: str
    embedding: list[float]
    sparse_tf: dict[str, int]


class LocalSqliteVectorStore:
    """ACID-safe local SQLite vector + metadata index isolated from transactional MySQL."""

    def __init__(self, index_dir: Path, *, embedding_dim: int = 512) -> None:
        self.index_dir = Path(index_dir)
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.index_dir / "rag_store.sqlite3"
        self.embedding_dim = embedding_dim
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rag_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    is_current INTEGER NOT NULL DEFAULT 1,
                    filename TEXT NOT NULL,
                    document_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    source_kind TEXT NOT NULL,
                    classification TEXT NOT NULL,
                    allowed_roles_json TEXT NOT NULL,
                    supplier_name TEXT,
                    content_sha256 TEXT NOT NULL,
                    page_count INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    storage_rel_path TEXT NOT NULL,
                    ingestion_status TEXT NOT NULL,
                    ingested_at TEXT NOT NULL,
                    UNIQUE(document_id, version)
                );

                CREATE INDEX IF NOT EXISTS ix_rag_docs_current ON rag_documents (is_current, document_type);
                CREATE INDEX IF NOT EXISTS ix_rag_docs_sha ON rag_documents (content_sha256);

                CREATE TABLE IF NOT EXISTS rag_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chunk_id TEXT NOT NULL UNIQUE,
                    document_pk INTEGER NOT NULL,
                    document_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    section_heading TEXT NOT NULL,
                    page_start INTEGER NOT NULL,
                    page_end INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    token_count INTEGER NOT NULL,
                    chunk_sha256 TEXT NOT NULL,
                    embedding_blob BLOB NOT NULL,
                    sparse_tf_json TEXT NOT NULL,
                    FOREIGN KEY(document_pk) REFERENCES rag_documents(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS ix_rag_chunks_doc_pk ON rag_chunks (document_pk);

                CREATE TABLE IF NOT EXISTS rag_corpus_stats (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    total_chunks INTEGER NOT NULL DEFAULT 0,
                    avg_doc_len REAL NOT NULL DEFAULT 0.0,
                    df_json TEXT NOT NULL DEFAULT '{}',
                    idf_json TEXT NOT NULL DEFAULT '{}'
                );

                INSERT OR IGNORE INTO rag_corpus_stats (id, total_chunks, avg_doc_len, df_json, idf_json)
                VALUES (1, 0, 0.0, '{}', '{}');
                """
            )
            conn.commit()

    @staticmethod
    def _row_to_doc_record(row: sqlite3.Row) -> IndexedDocumentRecord:
        return IndexedDocumentRecord(
            id=int(row["id"]),
            document_id=str(row["document_id"]),
            filename=str(row["filename"]),
            document_type=row["document_type"],
            version=str(row["version"]),
            is_current=bool(row["is_current"]),
            source=str(row["source"]),
            source_kind=row["source_kind"],
            classification=row["classification"],
            allowed_roles=json.loads(row["allowed_roles_json"]),
            supplier_name=row["supplier_name"],
            content_sha256=str(row["content_sha256"]),
            page_count=int(row["page_count"]),
            chunk_count=int(row["chunk_count"]),
            ingestion_status=row["ingestion_status"],
            ingested_at=datetime.fromisoformat(str(row["ingested_at"])),
        )

    def find_document_by_id_and_version(self, document_id: str, version: str) -> Optional[IndexedDocumentRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM rag_documents WHERE document_id = ? AND version = ?",
                (document_id, version),
            ).fetchone()
            return self._row_to_doc_record(row) if row else None

    def find_document_by_sha256(self, content_sha256: str) -> Optional[IndexedDocumentRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM rag_documents WHERE content_sha256 = ? ORDER BY id DESC LIMIT 1",
                (content_sha256,),
            ).fetchone()
            return self._row_to_doc_record(row) if row else None

    def persist_document_and_chunks(
        self,
        *,
        loaded: LoadedDocument,
        chunks: list[DocumentChunk],
        allowed_roles: list[str],
        storage_rel_path: str,
        embedder: LocalHybridFeatureEmbedder,
    ) -> tuple[IndexedDocumentRecord, list[str]]:
        """Persist document metadata, supersede earlier versions cleanly, and refresh corpus IDF + vectors."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior_rows = conn.execute(
                "SELECT id, version FROM rag_documents WHERE document_id = ? AND is_current = 1",
                (loaded.document_id,),
            ).fetchall()
            superseded_versions = [str(r["version"]) for r in prior_rows]
            if superseded_versions:
                conn.execute(
                    "UPDATE rag_documents SET is_current = 0, ingestion_status = 'version_superseded' "
                    "WHERE document_id = ? AND is_current = 1",
                    (loaded.document_id,),
                )

            cur = conn.execute(
                """
                INSERT INTO rag_documents (
                    document_id, version, is_current, filename, document_type,
                    source, source_kind, classification, allowed_roles_json,
                    supplier_name, content_sha256, page_count, chunk_count,
                    storage_rel_path, ingestion_status, ingested_at
                ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'indexed', ?)
                """,
                (
                    loaded.document_id,
                    loaded.version,
                    loaded.filename,
                    loaded.document_type,
                    loaded.source,
                    loaded.source_kind,
                    loaded.classification,
                    json.dumps(allowed_roles),
                    loaded.supplier_name,
                    loaded.file_sha256,
                    loaded.page_count,
                    len(chunks),
                    storage_rel_path,
                    now_iso,
                ),
            )
            doc_pk = int(cur.lastrowid)

            # Insert provisional chunks, then synchronize global DF/IDF & normalized embeddings atomically
            for chunk in chunks:
                terms = tokenize_terms(f"{chunk.section_heading}\n{chunk.text}")
                sparse_tf = dict(Counter(terms))
                conn.execute(
                    """
                    INSERT INTO rag_chunks (
                        chunk_id, document_pk, document_id, version, chunk_index,
                        section_heading, page_start, page_end, text, token_count,
                        chunk_sha256, embedding_blob, sparse_tf_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.chunk_id,
                        doc_pk,
                        chunk.document_id,
                        chunk.version,
                        chunk.chunk_index,
                        chunk.section_heading,
                        chunk.page_start,
                        chunk.page_end,
                        chunk.text,
                        len(terms) if terms else 1,
                        chunk.chunk_sha256,
                        b"",
                        json.dumps(sparse_tf),
                    ),
                )

            all_chunks = conn.execute(
                "SELECT id, section_heading, text, sparse_tf_json FROM rag_chunks"
            ).fetchall()
            total_chunks = len(all_chunks)
            df: Counter[str] = Counter()
            total_len = 0
            for ch in all_chunks:
                stf = json.loads(ch["sparse_tf_json"])
                total_len += sum(stf.values())
                for term in stf:
                    df[term] += 1

            avg_doc_len = (total_len / total_chunks) if total_chunks > 0 else 0.0
            idf_map = {
                term: round(math.log((total_chunks - freq + 0.5) / (freq + 0.5) + 1.0) + 0.5, 6)
                for term, freq in df.items()
            }

            for ch in all_chunks:
                vec = embedder.embed_text(f"{ch['section_heading']}\n{ch['text']}", idf_weights=idf_map)
                conn.execute(
                    "UPDATE rag_chunks SET embedding_blob = ? WHERE id = ?",
                    (pack_vector(vec), int(ch["id"])),
                )

            conn.execute(
                """
                UPDATE rag_corpus_stats
                SET total_chunks = ?, avg_doc_len = ?, df_json = ?, idf_json = ?
                WHERE id = 1
                """,
                (total_chunks, avg_doc_len, json.dumps(dict(df)), json.dumps(idf_map)),
            )
            inserted = conn.execute("SELECT * FROM rag_documents WHERE id = ?", (doc_pk,)).fetchone()
            conn.commit()

        assert inserted is not None
        return self._row_to_doc_record(inserted), superseded_versions

    def get_corpus_stats(self) -> tuple[int, float, dict[str, int], dict[str, float]]:
        with self._connect() as conn:
            row = conn.execute("SELECT total_chunks, avg_doc_len, df_json, idf_json FROM rag_corpus_stats WHERE id = 1").fetchone()
            if not row:
                return 0, 0.0, {}, {}
            return (
                int(row["total_chunks"]),
                float(row["avg_doc_len"]),
                json.loads(row["df_json"]),
                json.loads(row["idf_json"]),
            )

    def list_documents_for_roles(
        self,
        *,
        caller_roles: set[str],
        include_outdated: bool = False,
    ) -> list[IndexedDocumentRecord]:
        with self._connect() as conn:
            sql = "SELECT * FROM rag_documents"
            if not include_outdated:
                sql += " WHERE is_current = 1"
            sql += " ORDER BY document_id ASC, id DESC"
            rows = conn.execute(sql).fetchall()

        records: list[IndexedDocumentRecord] = []
        for row in rows:
            rec = self._row_to_doc_record(row)
            if caller_roles.intersection(rec.allowed_roles):
                records.append(rec)
        return records

    def query_candidates_for_roles(
        self,
        *,
        caller_roles: set[str],
        document_type: Optional[DocumentType] = None,
        supplier_name: Optional[str] = None,
        document_id: Optional[str] = None,
        include_outdated: bool = False,
    ) -> list[StoredChunkCandidate]:
        """Load strictly RBAC- and metadata-filtered chunks prior to scoring."""
        clauses = ["1=1"]
        params: list[object] = []
        if not include_outdated:
            clauses.append("d.is_current = 1")
        if document_type is not None:
            clauses.append("d.document_type = ?")
            params.append(document_type)
        if document_id is not None:
            clauses.append("d.document_id = ?")
            params.append(document_id)
        if supplier_name is not None and supplier_name.strip():
            clauses.append("LOWER(COALESCE(d.supplier_name, '')) = LOWER(?)")
            params.append(supplier_name.strip())

        sql = f"""
            SELECT
                c.chunk_id, c.section_heading, c.page_start, c.page_end, c.text,
                c.token_count, c.chunk_sha256, c.embedding_blob, c.sparse_tf_json,
                d.document_id, d.filename, d.document_type, d.version, d.is_current,
                d.source_kind, d.classification, d.allowed_roles_json, d.supplier_name
            FROM rag_chunks c
            JOIN rag_documents d ON d.id = c.document_pk
            WHERE {' AND '.join(clauses)}
        """
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        candidates: list[StoredChunkCandidate] = []
        for row in rows:
            allowed_roles = set(json.loads(row["allowed_roles_json"]))
            if not caller_roles.intersection(allowed_roles):
                continue
            candidates.append(
                StoredChunkCandidate(
                    chunk_id=str(row["chunk_id"]),
                    document_id=str(row["document_id"]),
                    filename=str(row["filename"]),
                    document_type=row["document_type"],
                    version=str(row["version"]),
                    is_current=bool(row["is_current"]),
                    source_kind=row["source_kind"],
                    classification=row["classification"],
                    supplier_name=row["supplier_name"],
                    section_heading=str(row["section_heading"]),
                    page_start=int(row["page_start"]),
                    page_end=int(row["page_end"]),
                    text=str(row["text"]),
                    token_count=int(row["token_count"]),
                    chunk_sha256=str(row["chunk_sha256"]),
                    embedding=unpack_vector(row["embedding_blob"], self.embedding_dim),
                    sparse_tf=json.loads(row["sparse_tf_json"]),
                )
            )
        return candidates

    def get_health_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            total_docs = int(conn.execute("SELECT COUNT(*) FROM rag_documents").fetchone()[0])
            current_docs = int(conn.execute("SELECT COUNT(*) FROM rag_documents WHERE is_current = 1").fetchone()[0])
            total_chunks = int(conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0])
        size_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {
            "total_documents": total_docs,
            "current_documents": current_docs,
            "total_chunks": total_chunks,
            "index_size_bytes": int(size_bytes),
        }


def build_vector_store(settings: Settings) -> LocalSqliteVectorStore:
    return LocalSqliteVectorStore(settings.RAG_INDEX_DIR, embedding_dim=settings.RAG_EMBEDDING_DIM)
