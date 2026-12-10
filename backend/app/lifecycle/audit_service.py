"""Tamper-evident hash-chained audit service using singleton audit_chain_state row locking."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.security import sha256_hex
from app.db.base import utc_now
from app.db.models.audit import AuditChainState, AuditEvent

GENESIS_HASH = sha256_hex("GENESIS")


class AuditChainNotInitializedError(RuntimeError):
    """Raised when the mandatory singleton row (id=1) in audit_chain_state is missing."""


@dataclass(frozen=True)
class AuditVerificationResult:
    valid: bool
    checked_events: int
    head_sequence_no: int
    head_hash: str
    error_message: Optional[str] = None


def canonical_audit_payload(
    *,
    sequence_no: int,
    prev_hash: str,
    invoice_id: Optional[int],
    actor_id: Optional[int],
    actor_role_snapshot: str,
    action: str,
    entity_type: str,
    entity_id: str,
    reason: Optional[str],
    before_json: Optional[dict[str, Any]],
    after_json: Optional[dict[str, Any]],
    created_at: datetime,
) -> str:
    """Build deterministic canonical JSON string for SHA-256 hash chaining."""
    payload = {
        "sequence_no": sequence_no,
        "prev_hash": prev_hash,
        "invoice_id": invoice_id,
        "actor_id": actor_id,
        "actor_role_snapshot": actor_role_snapshot,
        "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "reason": reason,
        "before_json": before_json,
        "after_json": after_json,
        "created_at": created_at.strftime("%Y-%m-%dT%H:%M:%S.%f"),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def compute_event_hash(
    *,
    sequence_no: int,
    prev_hash: str,
    invoice_id: Optional[int],
    actor_id: Optional[int],
    actor_role_snapshot: str,
    action: str,
    entity_type: str,
    entity_id: str,
    reason: Optional[str],
    before_json: Optional[dict[str, Any]],
    after_json: Optional[dict[str, Any]],
    created_at: datetime,
) -> str:
    """Compute SHA-256(prev_hash || canonical_payload)."""
    canonical = canonical_audit_payload(
        sequence_no=sequence_no,
        prev_hash=prev_hash,
        invoice_id=invoice_id,
        actor_id=actor_id,
        actor_role_snapshot=actor_role_snapshot,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        reason=reason,
        before_json=before_json,
        after_json=after_json,
        created_at=created_at,
    )
    return sha256_hex(f"{prev_hash}|{canonical}")


def initialize_audit_chain_state(db: Session) -> AuditChainState:
    """Safely and idempotently ensure the singleton row (id=1) exists in audit_chain_state.

    Intended strictly for explicit setup/migration/administrative initialization.
    Never called automatically inside append_audit_event(), so missing singleton state
    always fails loudly rather than silently starting a forked chain.
    """
    now = utc_now()
    db.execute(
        text(
            "INSERT INTO audit_chain_state (id, current_sequence_no, current_head_hash, updated_at) "
            "VALUES (1, 0, :genesis_hash, :updated_at) "
            "ON DUPLICATE KEY UPDATE id = id"
        ),
        {"genesis_hash": GENESIS_HASH, "updated_at": now},
    )
    db.flush()
    state = db.get(AuditChainState, 1)
    assert state is not None
    return state


def append_audit_event(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    actor_id: Optional[int] = None,
    actor_role_snapshot: str = "SYSTEM",
    invoice_id: Optional[int] = None,
    reason: Optional[str] = None,
    before_json: Optional[dict[str, Any]] = None,
    after_json: Optional[dict[str, Any]] = None,
) -> AuditEvent:
    """Append an audit event within the caller's active transaction using singleton row locking.

    Executes steps 2-6 of the Stage 1 singleton sequence:
    - Lock audit_chain_state WHERE id = 1 FOR UPDATE
    - Read current_sequence_no and current_head_hash
    - Compute next_sequence_no and event_hash
    - Insert AuditEvent and update AuditChainState in the same transaction
    Caller controls commit/rollback so both operations commit or roll back atomically.
    """
    state = db.execute(
        select(AuditChainState).where(AuditChainState.id == 1).with_for_update()
    ).scalar_one_or_none()
    if state is None:
        raise AuditChainNotInitializedError(
            "audit_chain_state singleton row (id=1) is missing; run database migrations/initialization first."
        )

    prev_hash = state.current_head_hash
    next_seq = state.current_sequence_no + 1
    now = utc_now()

    event_hash = compute_event_hash(
        sequence_no=next_seq,
        prev_hash=prev_hash,
        invoice_id=invoice_id,
        actor_id=actor_id,
        actor_role_snapshot=actor_role_snapshot,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        reason=reason,
        before_json=before_json,
        after_json=after_json,
        created_at=now,
    )

    event = AuditEvent(
        sequence_no=next_seq,
        invoice_id=invoice_id,
        actor_id=actor_id,
        actor_role_snapshot=actor_role_snapshot,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        reason=reason,
        before_json=before_json,
        after_json=after_json,
        prev_hash=prev_hash,
        event_hash=event_hash,
        created_at=now,
    )
    db.add(event)
    db.flush()

    state.current_sequence_no = next_seq
    state.current_head_hash = event_hash
    state.updated_at = now
    db.flush()

    return event


def verify_audit_chain(db: Session) -> AuditVerificationResult:
    """Verify full linear integrity of audit_events against audit_chain_state."""
    state = db.execute(select(AuditChainState).where(AuditChainState.id == 1)).scalar_one_or_none()
    if state is None:
        return AuditVerificationResult(
            valid=False,
            checked_events=0,
            head_sequence_no=0,
            head_hash="",
            error_message="Missing audit_chain_state singleton row (id=1).",
        )

    events = db.execute(select(AuditEvent).order_by(AuditEvent.sequence_no.asc())).scalars().all()
    expected_prev = GENESIS_HASH
    expected_seq = 1

    for ev in events:
        if ev.sequence_no != expected_seq:
            return AuditVerificationResult(
                valid=False,
                checked_events=expected_seq - 1,
                head_sequence_no=state.current_sequence_no,
                head_hash=state.current_head_hash,
                error_message=f"Sequence gap or mismatch: expected {expected_seq}, got {ev.sequence_no}.",
            )
        if ev.prev_hash != expected_prev:
            return AuditVerificationResult(
                valid=False,
                checked_events=expected_seq - 1,
                head_sequence_no=state.current_sequence_no,
                head_hash=state.current_head_hash,
                error_message=f"Broken prev_hash at sequence {ev.sequence_no}.",
            )
        recomputed = compute_event_hash(
            sequence_no=ev.sequence_no,
            prev_hash=ev.prev_hash,
            invoice_id=ev.invoice_id,
            actor_id=ev.actor_id,
            actor_role_snapshot=ev.actor_role_snapshot,
            action=ev.action,
            entity_type=ev.entity_type,
            entity_id=ev.entity_id,
            reason=ev.reason,
            before_json=ev.before_json,
            after_json=ev.after_json,
            created_at=ev.created_at,
        )
        if ev.event_hash != recomputed:
            return AuditVerificationResult(
                valid=False,
                checked_events=expected_seq - 1,
                head_sequence_no=state.current_sequence_no,
                head_hash=state.current_head_hash,
                error_message=f"Hash mismatch at sequence {ev.sequence_no}.",
            )
        expected_prev = ev.event_hash
        expected_seq += 1

    actual_count = len(events)
    if state.current_sequence_no != actual_count or state.current_head_hash != expected_prev:
        return AuditVerificationResult(
            valid=False,
            checked_events=actual_count,
            head_sequence_no=state.current_sequence_no,
            head_hash=state.current_head_hash,
            error_message="audit_chain_state head does not match audit_events tail.",
        )

    return AuditVerificationResult(
        valid=True,
        checked_events=actual_count,
        head_sequence_no=state.current_sequence_no,
        head_hash=state.current_head_hash,
    )
