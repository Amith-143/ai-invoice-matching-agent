"""Reproducible Stage 8.7 RAG retrieval, grounding, citation, and performance evaluation harness."""

from __future__ import annotations

import json
import tracemalloc
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.rag.service import ingest_document_for_admin, query_grounded_knowledge
from app.schemas.rag import (
    DocumentClassification,
    DocumentType,
    RagQueryRequest,
    SourceKind,
)

CORPUS_MANIFEST: tuple[tuple[str, str, DocumentType, str, DocumentClassification, str | None], ...] = (
    ("invoice_processing_policy_v1.md", "DOC-INV-POL", "invoice_policy", "1.0", "public_internal", None),
    ("invoice_processing_policy_v2.md", "DOC-INV-POL", "invoice_policy", "2.0", "public_internal", None),
    ("po_and_goods_receipt_policy_v1.md", "DOC-PO-GRN-v1", "po_policy", "1.0", "public_internal", None),
    (
        "supplier_agreement_sri_balaji_packaging_v1.md",
        "DOC-SUP-SBP-v1",
        "supplier_contract",
        "1.0",
        "public_internal",
        "Sri Balaji Packaging Industries",
    ),
    (
        "supplier_agreement_konkan_steel_v1.md",
        "DOC-SUP-KS-v1",
        "supplier_contract",
        "1.0",
        "public_internal",
        "Konkan Steel",
    ),
    ("gst_compliance_reference_guide_v1.md", "DOC-GST-REF-v1", "gst_reference", "1.0", "public_internal", None),
    (
        "financial_approval_authority_sop_v1.md",
        "DOC-FIN-APP-v1",
        "approval_policy",
        "1.0",
        "restricted_reviewer_admin",
        None,
    ),
    ("admin_fraud_escalation_runbook_v1.md", "DOC-AUDIT-ESC-v1", "audit_runbook", "1.0", "admin_only", None),
)


def _doc_key_from_retrieved(doc_id: str, version: str) -> str:
    if doc_id == "DOC-INV-POL":
        return "DOC-INV-POL-v2" if version == "2.0" else "DOC-INV-POL-v1"
    return doc_id


def run_stage8_evaluation(
    *,
    corpus_dir: Path,
    dataset_path: Path,
    settings: Settings,
    admin_auth_ctx: Any,
    role_ctx_factory: Any,
) -> dict[str, Any]:
    """Ingest synthetic labeled corpus into isolated temp index and compute reproducible Stage 8 metrics."""
    tracemalloc.start()
    ingestion_rows: list[dict[str, Any]] = []
    for filename, doc_id, doc_type, version, classification, supplier in CORPUS_MANIFEST:
        raw_bytes = (corpus_dir / filename).read_bytes()
        res = ingest_document_for_admin(
            auth_ctx=admin_auth_ctx,
            settings=settings,
            raw_bytes=raw_bytes,
            filename=filename,
            document_id=doc_id,
            document_type=doc_type,
            version=version,
            source=f"synthetic_fixture:{filename}",
            source_kind="synthetic_eval",
            classification=classification,
            supplier_name=supplier,
        )
        ingestion_rows.append(
            {
                "document_id": doc_id,
                "version": version,
                "chunks": res.chunks_indexed,
                "latency_ms": res.ingestion_latency_ms,
                "superseded": res.superseded_versions,
            }
        )

    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    k = settings.RAG_TOP_K

    answerable_cases = 0
    recall_sum = 0.0
    precision_sum = 0.0
    mrr_sum = 0.0
    hit_sum = 0.0

    citation_total = 0
    citation_correct = 0
    citation_complete_cases = 0
    supported_cases = 0
    unsupported_claims_total = 0
    total_claims = 0

    abstention_expected = 0
    abstention_correct = 0
    forbidden_leaks = 0
    conflict_expected = 0
    conflict_detected = 0

    per_query: list[dict[str, Any]] = []
    retrieval_latencies: list[float] = []
    generation_latencies: list[float] = []

    for item in dataset:
        roles = set(item["caller_roles"])
        ctx = role_ctx_factory(roles)
        resp = query_grounded_knowledge(
            auth_ctx=ctx,
            settings=settings,
            payload=RagQueryRequest(
                question=item["question"],
                top_k=k,
                supplier_name=item.get("supplier_filter"),
                include_outdated=False,
            ),
        )
        retrieval_latencies.append(resp.retrieval_latency_ms)
        generation_latencies.append(resp.generation_latency_ms)

        retrieved_docs = [_doc_key_from_retrieved(p.document_id, p.version) for p in resp.retrieved_passages]
        forbidden = set(item.get("forbidden_doc_ids", []))
        leaked = bool(forbidden.intersection(retrieved_docs) or forbidden.intersection(
            _doc_key_from_retrieved(c.document_id, c.version) for c in resp.citations
        ))
        if leaked:
            forbidden_leaks += 1

        if item["should_abstain"]:
            abstention_expected += 1
            if resp.abstained and not resp.citations:
                abstention_correct += 1
        else:
            answerable_cases += 1
            expected = set(item["expected_doc_ids"])
            unique_ret_order: list[str] = []
            for d in retrieved_docs:
                if d not in unique_ret_order:
                    unique_ret_order.append(d)

            hits = expected.intersection(unique_ret_order[:k])
            recall = len(hits) / len(expected) if expected else 1.0
            precision = len([d for d in retrieved_docs[:k] if d in expected]) / max(1, len(retrieved_docs[:k])) if retrieved_docs else 0.0
            rr = 0.0
            for rank, d in enumerate(unique_ret_order[:k], start=1):
                if d in expected:
                    rr = 1.0 / rank
                    break
            recall_sum += recall
            precision_sum += precision
            mrr_sum += rr
            hit_sum += 1.0 if hits else 0.0

            # Citation & grounding checks
            expected_pages = item.get("expected_pages", {})
            cited_docs_pages: set[tuple[str, int]] = set()
            for c in resp.citations:
                citation_total += 1
                dk = _doc_key_from_retrieved(c.document_id, c.version)
                cited_docs_pages.add((dk, c.page_start))
                if dk in expected and (not expected_pages.get(dk) or c.page_start in expected_pages[dk]):
                    citation_correct += 1

            expected_page_pairs = {
                (dk, pg) for dk, pages in expected_pages.items() for pg in pages
            }
            if expected_page_pairs and expected_page_pairs.issubset(cited_docs_pages):
                citation_complete_cases += 1

            combined_text = f"{resp.answer}\n{' '.join(resp.direct_evidence)}".lower()
            req_terms = [t.lower() for t in item.get("required_answer_terms", [])]
            if not resp.abstained and all(t in combined_text for t in req_terms):
                supported_cases += 1

            total_claims += len(resp.direct_evidence)
            for claim in resp.direct_evidence:
                if not any(c.quoted_excerpt in claim for c in resp.citations):
                    unsupported_claims_total += 1

            if item.get("expect_conflict"):
                conflict_expected += 1
                if resp.conflicts:
                    conflict_detected += 1

        per_query.append(
            {
                "id": item["id"],
                "category": item["category"],
                "abstained": resp.abstained,
                "retrieved_docs": retrieved_docs,
                "citations": [f"{_doc_key_from_retrieved(c.document_id, c.version)}#p{c.page_start}" for c in resp.citations],
                "conflicts": len(resp.conflicts),
                "leaked_forbidden": leaked,
            }
        )

    _, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "corpus_documents": ingestion_rows,
        "total_queries": len(dataset),
        "answerable_queries": answerable_cases,
        "abstention_queries": abstention_expected,
        "retrieval_metrics": {
            "k": k,
            "recall_at_k": round(recall_sum / max(1, answerable_cases), 4),
            "precision_at_k": round(precision_sum / max(1, answerable_cases), 4),
            "mrr": round(mrr_sum / max(1, answerable_cases), 4),
            "hit_rate_at_k": round(hit_sum / max(1, answerable_cases), 4),
        },
        "grounding_metrics": {
            "citation_correctness": round(citation_correct / max(1, citation_total), 4),
            "citation_completeness": round(citation_complete_cases / max(1, answerable_cases), 4),
            "answer_support_rate": round(supported_cases / max(1, answerable_cases), 4),
            "unsupported_claim_rate": round(unsupported_claims_total / max(1, total_claims), 4),
            "abstention_correctness": round(abstention_correct / max(1, abstention_expected), 4),
            "conflict_detection_rate": round(conflict_detected / max(1, conflict_expected), 4),
            "forbidden_document_leaks": forbidden_leaks,
        },
        "performance": {
            "avg_ingestion_ms": round(sum(r["latency_ms"] for r in ingestion_rows) / len(ingestion_rows), 2),
            "avg_retrieval_ms": round(sum(retrieval_latencies) / len(retrieval_latencies), 2),
            "max_retrieval_ms": round(max(retrieval_latencies), 2),
            "avg_generation_ms": round(sum(generation_latencies) / len(generation_latencies), 2),
            "peak_traced_memory_kb": round(peak_mem / 1024.0, 2),
        },
        "per_query": per_query,
    }
