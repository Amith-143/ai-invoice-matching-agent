"""RBAC-filtered Hybrid Retrieval (Vector Cosine + Okapi BM25 + RRF) for Stage 8 RAG."""

from __future__ import annotations

import math
import time

from app.core.config import Settings
from app.rag.embeddings import (
    LocalHybridFeatureEmbedder,
    build_embedding_provider,
    cosine_similarity,
    expand_query_terms,
    tokenize_terms,
)
from app.rag.security import detect_prompt_injection
from app.rag.store import LocalSqliteVectorStore, StoredChunkCandidate, build_vector_store
from app.schemas.rag import RetrievalFilters, RetrievalResult, RetrievedPassage


def _bm25_score(
    query_terms: list[str],
    candidate: StoredChunkCandidate,
    *,
    total_docs: int,
    avg_doc_len: float,
    df_map: dict[str, int],
    k1: float = 1.2,
    b: float = 0.5,
) -> float:
    if not query_terms or total_docs <= 0 or avg_doc_len <= 0.0:
        return 0.0
    doc_len = max(1, candidate.token_count)
    score = 0.0
    seen: set[str] = set()
    for term in query_terms:
        if term in seen:
            continue
        seen.add(term)
        tf = candidate.sparse_tf.get(term, 0)
        if tf <= 0:
            continue
        df = df_map.get(term, 0)
        idf = math.log((total_docs - df + 0.5) / (df + 0.5) + 1.0)
        denom = tf + k1 * (1.0 - b + b * (doc_len / avg_doc_len))
        score += max(0.0, idf) * ((tf * (k1 + 1.0)) / max(denom, 1e-9))
    return score


def _jaccard_tokens(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def retrieve_relevant_passages(
    *,
    query: str,
    caller_roles: set[str],
    settings: Settings,
    top_k: int | None = None,
    filters: RetrievalFilters | None = None,
    store: LocalSqliteVectorStore | None = None,
    embedder: LocalHybridFeatureEmbedder | None = None,
) -> RetrievalResult:
    """Retrieve RBAC-authorized, thresholded, deduplicated passages independent of SQL matching."""
    started = time.perf_counter()
    active_store = store or build_vector_store(settings)
    active_embedder = embedder or build_embedding_provider(settings)
    active_filters = filters or RetrievalFilters()
    limit = top_k if top_k is not None else settings.RAG_TOP_K

    candidates = active_store.query_candidates_for_roles(
        caller_roles=caller_roles,
        document_type=active_filters.document_type,
        supplier_name=active_filters.supplier_name,
        document_id=active_filters.document_id,
        include_outdated=active_filters.include_outdated,
    )
    if not candidates:
        return RetrievalResult(
            query=query,
            passages=[],
            total_candidates_considered=0,
            filtered_out_by_threshold=0,
            timed_out=False,
            retrieval_latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
        )

    total_docs, avg_doc_len, df_map, idf_map = active_store.get_corpus_stats()
    base_terms = tokenize_terms(query)
    query_terms = expand_query_terms(base_terms)
    if not query_terms:
        return RetrievalResult(
            query=query,
            passages=[],
            total_candidates_considered=len(candidates),
            filtered_out_by_threshold=len(candidates),
            timed_out=False,
            retrieval_latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
        )

    query_vec = active_embedder.embed_text(f"{query} {' '.join(query_terms)}", idf_weights=idf_map)
    query_term_set = set(query_terms)
    timeout_sec = settings.RAG_RETRIEVAL_TIMEOUT_MS / 1000.0

    scored_items: list[tuple[StoredChunkCandidate, float, float, int]] = []
    timed_out = False
    for idx, cand in enumerate(candidates):
        if idx % 50 == 0 and (time.perf_counter() - started) > timeout_sec:
            timed_out = True
            break
        dense = cosine_similarity(query_vec, cand.embedding)
        bm25 = _bm25_score(
            query_terms,
            cand,
            total_docs=total_docs,
            avg_doc_len=avg_doc_len,
            df_map=df_map,
        )
        overlap = len(query_term_set & set(cand.sparse_tf.keys()))
        scored_items.append((cand, dense, bm25, overlap))

    if not scored_items:
        return RetrievalResult(
            query=query,
            passages=[],
            total_candidates_considered=len(candidates),
            filtered_out_by_threshold=0,
            timed_out=timed_out,
            retrieval_latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
        )

    # Normalize BM25 relative to query ceiling and compute Reciprocal Rank Fusion + calibrated blend
    dense_ranks = {
        item[0].chunk_id: rank
        for rank, item in enumerate(sorted(scored_items, key=lambda x: x[1], reverse=True), start=1)
    }
    bm25_ranks = {
        item[0].chunk_id: rank
        for rank, item in enumerate(sorted(scored_items, key=lambda x: x[2], reverse=True), start=1)
    }
    max_bm25 = max(item[2] for item in scored_items) or 1.0
    unknown_idf = math.log(max(1, total_docs) + 1.0) + 0.5
    query_idf_total = sum(idf_map.get(t, unknown_idf) for t in query_term_set) or 1.0
    # Detect explicit rare alphanumeric codes/enum identifiers (e.g., dec-aud-901, missing_grn)
    explicit_codes = {
        t
        for t in query_term_set
        if ("_" in t) or (any(c.isdigit() for c in t) and any(c.isalpha() for c in t))
    }

    rrf_k = 30.0
    max_rrf = 2.0 / (rrf_k + 1.0)

    ranked: list[tuple[StoredChunkCandidate, float, float, float]] = []
    filtered_out = 0
    for cand, dense, bm25, overlap in scored_items:
        norm_bm25 = min(1.0, bm25 / max_bm25) if bm25 > 0.0 else 0.0
        rrf_norm = ((1.0 / (rrf_k + dense_ranks[cand.chunk_id])) + (1.0 / (rrf_k + bm25_ranks[cand.chunk_id]))) / max_rrf

        matched_terms = query_term_set & set(cand.sparse_tf.keys())
        matched_idf_share = sum(idf_map.get(t, unknown_idf) for t in matched_terms) / query_idf_total
        missing_code = bool(explicit_codes) and not explicit_codes.intersection(matched_terms)
        hybrid_score = round(0.45 * dense + 0.35 * norm_bm25 + 0.20 * rrf_norm, 6)

        if missing_code and len(explicit_codes) == 1 and matched_idf_share < 0.55:
            filtered_out += 1
            continue
        if overlap < settings.RAG_MIN_LEXICAL_OVERLAP and dense < 0.32:
            filtered_out += 1
            continue
        if bm25 <= 0.0 and dense < 0.28:
            filtered_out += 1
            continue
        if matched_idf_share < 0.12 and dense < 0.35:
            filtered_out += 1
            continue
        if matched_idf_share < 0.22 and bm25 < 6.0 and dense < 0.22:
            filtered_out += 1
            continue
        if hybrid_score < settings.RAG_MIN_HYBRID_SCORE:
            filtered_out += 1
            continue
        ranked.append((cand, hybrid_score, round(dense, 6), round(norm_bm25, 6)))

    ranked.sort(key=lambda x: x[1], reverse=True)
    if ranked:
        top_score = ranked[0][1]
        min_relative_score = max(settings.RAG_MIN_HYBRID_SCORE, top_score * 0.52)
        ranked_trimmed = [item for item in ranked if item[1] >= min_relative_score]
        filtered_out += len(ranked) - len(ranked_trimmed)
        ranked = ranked_trimmed

    # Near-duplicate passage suppression while selecting up to top_k
    passages: list[RetrievedPassage] = []
    seen_sha: set[str] = set()
    accepted_token_sets: list[set[str]] = []
    for cand, score, dense, norm_bm25 in ranked:
        if len(passages) >= limit:
            break
        if cand.chunk_sha256 in seen_sha:
            continue
        cand_tokens = set(cand.sparse_tf.keys())
        if any(_jaccard_tokens(cand_tokens, prev) >= 0.90 for prev in accepted_token_sets):
            continue
        seen_sha.add(cand.chunk_sha256)
        accepted_token_sets.append(cand_tokens)
        flagged, indicators = detect_prompt_injection(cand.text)
        passages.append(
            RetrievedPassage(
                chunk_id=cand.chunk_id,
                document_id=cand.document_id,
                filename=cand.filename,
                document_type=cand.document_type,
                version=cand.version,
                is_current=cand.is_current,
                source_kind=cand.source_kind,
                classification=cand.classification,
                supplier_name=cand.supplier_name,
                section_heading=cand.section_heading,
                page_start=cand.page_start,
                page_end=cand.page_end,
                text=cand.text,
                score=score,
                dense_score=dense,
                lexical_score=norm_bm25,
                injection_flagged=flagged,
                injection_indicators=indicators,
            )
        )

    return RetrievalResult(
        query=query,
        passages=passages,
        total_candidates_considered=len(candidates),
        filtered_out_by_threshold=filtered_out,
        timed_out=timed_out,
        retrieval_latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )
