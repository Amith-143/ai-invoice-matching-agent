"""Integration tests for singleton audit_chain_state, concurrency, rollback, tamper detection, and DB perms."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.db.models.audit import AuditChainState, AuditEvent
from app.lifecycle.audit_service import (
    GENESIS_HASH,
    AuditChainNotInitializedError,
    append_audit_event,
    initialize_audit_chain_state,
    verify_audit_chain,
)

pytestmark = pytest.mark.integration


def test_audit_chain_append_and_verify(clean_db, seed_users) -> None:
    with clean_db() as db:
        append_audit_event(
            db,
            action="TEST_EVENT_1",
            entity_type="system",
            entity_id="1",
            actor_id=seed_users["admin1"],
            actor_role_snapshot="Admin",
            after_json={"step": 1},
        )
        append_audit_event(
            db,
            action="TEST_EVENT_2",
            entity_type="system",
            entity_id="2",
            actor_id=seed_users["reviewer1"],
            actor_role_snapshot="Reviewer",
            reason="Verified entry",
            after_json={"step": 2},
        )
        db.commit()

        result = verify_audit_chain(db)
        assert result.valid is True
        assert result.checked_events == 2
        assert result.head_sequence_no == 2


def test_concurrent_cold_start_audit_appends_serialize_cleanly(clean_db, seed_users) -> None:
    """Fire 12 parallel workers against empty audit_events and verify linear 1..12 hash chain."""
    uid = seed_users["admin1"]

    def _worker(idx: int) -> int:
        with clean_db() as db:
            ev = append_audit_event(
                db,
                action="CONCURRENT_EVENT",
                entity_type="invoice",
                entity_id=str(idx),
                actor_id=uid,
                actor_role_snapshot="Admin",
                after_json={"worker": idx},
            )
            seq = ev.sequence_no
            db.commit()
            return seq

    with ThreadPoolExecutor(max_workers=8) as pool:
        seqs = list(pool.map(_worker, range(12)))

    assert sorted(seqs) == list(range(1, 13))

    with clean_db() as db:
        result = verify_audit_chain(db)
        assert result.valid is True
        assert result.checked_events == 12
        assert result.head_sequence_no == 12


def test_rollback_reverts_both_event_and_chain_state(clean_db, seed_users) -> None:
    with clean_db() as db:
        append_audit_event(
            db,
            action="ROLLBACK_TEST",
            entity_type="invoice",
            entity_id="99",
            actor_id=seed_users["uploader1"],
            actor_role_snapshot="Uploader",
        )
        db.rollback()

    with clean_db() as db:
        assert db.query(AuditEvent).count() == 0
        state = db.get(AuditChainState, 1)
        assert state is not None
        assert state.current_sequence_no == 0
        assert verify_audit_chain(db).valid is True


def test_missing_singleton_row_raises_explicit_error(clean_db, migrator_engine) -> None:
    with migrator_engine.begin() as conn:
        conn.execute(text("DELETE FROM audit_chain_state WHERE id = 1"))

    with clean_db() as db:
        with pytest.raises(AuditChainNotInitializedError):
            append_audit_event(
                db,
                action="SHOULD_FAIL",
                entity_type="system",
                entity_id="0",
            )


def test_tamper_detection_and_append_only_permissions(clean_db, migrator_engine, seed_users) -> None:
    with clean_db() as db:
        ev = append_audit_event(
            db,
            action="ORIGINAL_ACTION",
            entity_type="invoice",
            entity_id="77",
            actor_id=seed_users["reviewer1"],
            actor_role_snapshot="Reviewer",
        )
        db.commit()
        ev_id = ev.id

        # App user MUST NOT be able to UPDATE or DELETE audit_events
        with pytest.raises(OperationalError):
            db.execute(text("UPDATE audit_events SET action = 'TAMPERED' WHERE id = :id"), {"id": ev_id})
        db.rollback()

        # App user MUST NOT be able to INSERT or DELETE audit_chain_state
        with pytest.raises(OperationalError):
            db.execute(text("DELETE FROM audit_chain_state WHERE id = 1"))
        db.rollback()

    # Simulate privileged tampering via migrator connection -> chain verifier detects it
    with migrator_engine.begin() as conn:
        conn.execute(text("UPDATE audit_events SET action = 'TAMPERED' WHERE id = :id"), {"id": ev_id})

    with clean_db() as db:
        res = verify_audit_chain(db)
        assert res.valid is False
        assert res.error_message is not None
        assert "Hash mismatch" in res.error_message


@pytest.mark.parametrize("bad_id", [0, 2])
def test_audit_chain_state_only_accepts_id_1(migrator_engine, clean_db, bad_id: int) -> None:
    with migrator_engine.begin() as conn:
        with pytest.raises((IntegrityError, OperationalError)):
            conn.execute(
                text(
                    "INSERT INTO audit_chain_state (id, current_sequence_no, current_head_hash, updated_at) "
                    "VALUES (:bad_id, 0, :genesis, UTC_TIMESTAMP(6))"
                ),
                {"bad_id": bad_id, "genesis": GENESIS_HASH},
            )


def test_duplicate_singleton_initialization_is_idempotent_and_preserves_head(
    migrator_engine, clean_db, seed_users
) -> None:
    from sqlalchemy.orm import Session

    with clean_db() as db:
        ev = append_audit_event(
            db,
            action="PRE_INIT_CHECK",
            entity_type="system",
            entity_id="1",
            actor_id=seed_users["admin1"],
            actor_role_snapshot="Admin",
        )
        db.commit()
        expected_hash = ev.event_hash

    with Session(migrator_engine) as mdb:
        initialize_audit_chain_state(mdb)
        initialize_audit_chain_state(mdb)
        mdb.commit()

        rows = mdb.query(AuditChainState).all()
        assert len(rows) == 1
        assert rows[0].id == 1
        assert rows[0].current_sequence_no == 1
        assert rows[0].current_head_hash == expected_hash


def test_concurrent_singleton_initialization_keeps_single_row(migrator_engine, clean_db) -> None:
    from sqlalchemy.orm import Session

    with migrator_engine.begin() as conn:
        conn.execute(text("DELETE FROM audit_chain_state WHERE id = 1"))

    def _init_worker(_idx: int) -> int:
        with Session(migrator_engine) as mdb:
            state = initialize_audit_chain_state(mdb)
            mdb.commit()
            return state.id

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(_init_worker, range(10)))

    assert ids == [1] * 10
    with Session(migrator_engine) as mdb:
        rows = mdb.query(AuditChainState).all()
        assert len(rows) == 1
        assert rows[0].id == 1
        assert rows[0].current_sequence_no == 0
        assert rows[0].current_head_hash == GENESIS_HASH
