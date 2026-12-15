"""MySQL-backed FastAPI RBAC, CSRF, logging-redaction, and read-only RAG API tests."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app

CORPUS_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "rag_corpus"


def _login(app, username: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": "TestPass#2026"})
    assert resp.status_code == 200
    return client, resp.json()["csrf_token"]


def test_rag_api_rbac_csrf_ingestion_query_and_log_safety(test_settings, clean_db, seed_users, tmp_path, caplog):
    rag_settings = test_settings.model_copy(
        update={
            "RAG_INDEX_DIR": tmp_path / "rag_index",
            "RAG_STORAGE_DIR": tmp_path / "rag_index" / "docs",
            "RAG_USE_MOCK_GENERATOR": True,
            "USE_MOCK_LLM": True,
        }
    )
    app = create_app(settings=rag_settings, session_factory=clean_db)
    caplog.set_level(logging.INFO)

    anon_client = TestClient(app)
    assert anon_client.get("/api/v1/rag/documents").status_code == 401
    assert anon_client.post("/api/v1/rag/query", json={"question": "tolerance"}).status_code == 401

    u_client, u_csrf = _login(app, "uploader1")
    r_client, r_csrf = _login(app, "reviewer1")
    a_client, a_csrf = _login(app, "admin1")

    # Uploader and Reviewer cannot ingest documents into knowledge corpus (Admin-only)
    pol_bytes = (CORPUS_DIR / "invoice_processing_policy_v2.md").read_bytes()
    assert (
        u_client.post(
            "/api/v1/rag/documents/ingest",
            data={"document_id": "DOC-INV-POL", "document_type": "invoice_policy", "version": "2.0"},
            files={"file": ("invoice_processing_policy_v2.md", pol_bytes, "text/markdown")},
            headers={"X-CSRF-Token": u_csrf},
        ).status_code
        == 403
    )
    assert (
        r_client.post(
            "/api/v1/rag/documents/ingest",
            data={"document_id": "DOC-INV-POL", "document_type": "invoice_policy", "version": "2.0"},
            files={"file": ("invoice_processing_policy_v2.md", pol_bytes, "text/markdown")},
            headers={"X-CSRF-Token": r_csrf},
        ).status_code
        == 403
    )

    # Admin missing CSRF rejected
    assert (
        a_client.post(
            "/api/v1/rag/documents/ingest",
            data={"document_id": "DOC-INV-POL", "document_type": "invoice_policy", "version": "2.0"},
            files={"file": ("invoice_processing_policy_v2.md", pol_bytes, "text/markdown")},
        ).status_code
        == 403
    )

    # Admin ingests public policy + restricted admin_only runbook
    ing1 = a_client.post(
        "/api/v1/rag/documents/ingest",
        data={
            "document_id": "DOC-INV-POL",
            "document_type": "invoice_policy",
            "version": "2.0",
            "classification": "public_internal",
            "source_kind": "synthetic_eval",
        },
        files={"file": ("invoice_processing_policy_v2.md", pol_bytes, "text/markdown")},
        headers={"X-CSRF-Token": a_csrf},
    )
    assert ing1.status_code == 201
    assert ing1.json()["status"] == "indexed"

    admin_bytes = (CORPUS_DIR / "admin_fraud_escalation_runbook_v1.md").read_bytes()
    ing2 = a_client.post(
        "/api/v1/rag/documents/ingest",
        data={
            "document_id": "DOC-AUDIT-ESC-v1",
            "document_type": "audit_runbook",
            "version": "1.0",
            "classification": "admin_only",
            "source_kind": "synthetic_eval",
        },
        files={"file": ("admin_fraud_escalation_runbook_v1.md", admin_bytes, "text/markdown")},
        headers={"X-CSRF-Token": a_csrf},
    )
    assert ing2.status_code == 201

    # Uploader/Reviewer see only public document; Admin sees both
    assert u_client.get("/api/v1/rag/documents").json()["total"] == 1
    assert r_client.get("/api/v1/rag/documents").json()["total"] == 1
    assert a_client.get("/api/v1/rag/documents").json()["total"] == 2

    # Query requires CSRF token on POST
    assert r_client.post("/api/v1/rag/query", json={"question": "tolerance"}).status_code == 403

    # Reviewer query hits public policy v2 cleanly with citations
    q_rev = r_client.post(
        "/api/v1/rag/query",
        json={"question": "What is the line arithmetic tolerance and round-off rule?"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert q_rev.status_code == 200
    body_rev = q_rev.json()
    assert body_rev["abstained"] is False
    assert body_rev["read_only_guarantee"] is True
    assert body_rev["citations"][0]["document_id"] == "DOC-INV-POL"
    assert body_rev["citations"][0]["page_start"] == 1

    # Uploader querying admin confidential runbook abstains without leakage
    q_up_secret = u_client.post(
        "/api/v1/rag/query",
        json={"question": "What confidential audit escalation case code DEC-AUD-901 applies?"},
        headers={"X-CSRF-Token": u_csrf},
    )
    assert q_up_secret.status_code == 200
    assert q_up_secret.json()["abstained"] is True
    assert q_up_secret.json()["citations"] == []

    # Admin querying same gets DEC-AUD-901
    q_admin_secret = a_client.post(
        "/api/v1/rag/query",
        json={"question": "What confidential audit escalation case code DEC-AUD-901 applies?"},
        headers={"X-CSRF-Token": a_csrf},
    )
    assert q_admin_secret.status_code == 200
    assert q_admin_secret.json()["abstained"] is False
    assert q_admin_secret.json()["citations"][0]["document_id"] == "DOC-AUDIT-ESC-v1"

    # Health check reflects isolated RAG state
    health = r_client.get("/api/v1/rag/health")
    assert health.status_code == 200
    assert health.json()["isolated_from_sql_matching"] is True
    assert health.json()["total_documents"] == 2

    # Verify application logs captured metadata cleanly without leaking raw confidential document body text
    assert "Stage 8 RAG query executed" in caplog.text
    assert "DEC-AUD-901" not in caplog.text
