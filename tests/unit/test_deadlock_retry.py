"""Unit tests for MySQL Error 1213 detection, bounded retries, fresh sessions, and 503 mapping."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pymysql
import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.retry import (
    DEFAULT_DEADLOCK_MAX_ATTEMPTS,
    DeadlockRetryExhaustedError,
    is_mysql_deadlock_error,
    run_with_deadlock_retry,
)
from app.lifecycle.state_machine import WorkflowError
from app.main import create_app


def _sa_1213() -> OperationalError:
    return OperationalError(
        "UPDATE audit_chain_state ...",
        {},
        pymysql.err.OperationalError(1213, "Deadlock found when trying to get lock; try restarting transaction"),
    )


def _sa_1205() -> OperationalError:
    return OperationalError(
        "SELECT ... FOR UPDATE",
        {},
        pymysql.err.OperationalError(1205, "Lock wait timeout exceeded; try restarting transaction"),
    )


def _sa_1062() -> IntegrityError:
    return IntegrityError(
        "UPDATE invoices ...",
        {},
        pymysql.err.IntegrityError(1062, "Duplicate entry '1:INV-001' for key 'uq_invoices_canonical_registry_key'"),
    )


def test_is_mysql_deadlock_error_detection():
    assert is_mysql_deadlock_error(pymysql.err.OperationalError(1213, "Deadlock")) is True
    assert is_mysql_deadlock_error(_sa_1213()) is True

    # Nested 1305 SAVEPOINT error raised during __exit__ after inner 1213 auto-rollback
    inner_1213 = _sa_1213()
    outer_1305 = OperationalError(
        "ROLLBACK TO SAVEPOINT sa_savepoint_1",
        {},
        pymysql.err.OperationalError(1305, "SAVEPOINT sa_savepoint_1 does not exist"),
    )
    outer_1305.__context__ = inner_1213
    assert is_mysql_deadlock_error(outer_1305) is True

    # Non-1213 DB/app exceptions must NOT be treated as deadlocks
    assert is_mysql_deadlock_error(_sa_1062()) is False
    assert is_mysql_deadlock_error(_sa_1205()) is False
    assert is_mysql_deadlock_error(WorkflowError(422, "VALIDATION_ERROR", "1213")) is False
    assert is_mysql_deadlock_error(RuntimeError("Error 1213 happened")) is False


def test_deadlock_retry_rolls_back_closes_deadlocked_session_and_uses_fresh_session():
    s1 = MagicMock(spec=Session)
    s2 = MagicMock(spec=Session)
    s3 = MagicMock(spec=Session)
    factory_calls: list[Session] = []

    def _factory():
        sess = s2 if len(factory_calls) == 0 else s3
        factory_calls.append(sess)
        return sess

    seen_sessions: list[Session] = []
    sleeps: list[float] = []

    def _op(tx_db: Session) -> str:
        seen_sessions.append(tx_db)
        if len(seen_sessions) < 3:
            raise _sa_1213()
        tx_db.commit()
        return "ok"

    res = run_with_deadlock_retry(
        s1,
        _op,
        session_factory=_factory,
        backoff_seconds=(0.01, 0.02),
        sleep_fn=sleeps.append,
        operation_name="unit_test_op",
    )

    assert res == "ok"
    assert seen_sessions == [s1, s2, s3]
    assert len({id(s) for s in seen_sessions}) == 3
    s1.rollback.assert_called_once()
    s1.close.assert_called_once()
    s2.rollback.assert_called_once()
    assert s2.close.call_count >= 1
    s3.commit.assert_called_once()
    s3.close.assert_called_once()
    assert len(sleeps) == 2
    assert 0.01 <= sleeps[0] <= 0.0125
    assert 0.02 <= sleeps[1] <= 0.025


def test_deadlock_retry_exhausts_max_three_attempts_and_raises_controlled_503():
    assert DEFAULT_DEADLOCK_MAX_ATTEMPTS == 3
    s1 = MagicMock(spec=Session)
    s2 = MagicMock(spec=Session)
    s3 = MagicMock(spec=Session)
    created = iter([s2, s3])
    attempts = 0
    sleeps: list[float] = []

    def _always_1213(_tx_db: Session) -> None:
        nonlocal attempts
        attempts += 1
        raise _sa_1213()

    with pytest.raises(DeadlockRetryExhaustedError) as exc_info:
        run_with_deadlock_retry(
            s1,
            _always_1213,
            session_factory=lambda: next(created),
            backoff_seconds=(0.01, 0.02),
            sleep_fn=sleeps.append,
            operation_name="approve_invoice",
        )

    assert attempts == 3
    assert len(sleeps) == 2
    assert exc_info.value.status_code == 503
    assert exc_info.value.error_code == "DATABASE_DEADLOCK_RETRY_EXHAUSTED"
    assert exc_info.value.details == {
        "operation": "approve_invoice",
        "attempts": 3,
        "mysql_errno": 1213,
    }
    s1.rollback.assert_called_once()
    s1.close.assert_called_once()
    s2.rollback.assert_called_once()
    s3.rollback.assert_called_once()


@pytest.mark.parametrize(
    "non_retryable_exc",
    [
        _sa_1062(),
        _sa_1205(),
        WorkflowError(422, "VALIDATION_ERROR", "bad field"),
    ],
)
def test_deadlock_retry_never_retries_integrity_1205_or_validation_errors(non_retryable_exc):
    s1 = MagicMock(spec=Session)
    factory_called = False
    attempts = 0

    def _fail(_tx_db: Session) -> None:
        nonlocal attempts
        attempts += 1
        raise non_retryable_exc

    def _factory():
        nonlocal factory_called
        factory_called = True
        return MagicMock(spec=Session)

    with pytest.raises(type(non_retryable_exc)):
        run_with_deadlock_retry(
            s1,
            _fail,
            session_factory=_factory,
            operation_name="non_retryable_op",
        )

    assert attempts == 1
    assert factory_called is False
    s1.rollback.assert_called_once()


def test_fastapi_returns_503_error_envelope_when_deadlock_retries_exhausted():
    fake_factory = lambda: MagicMock(spec=Session)
    cfg = Settings(
        APP_ENV="test",
        CSRF_SECRET="test-unit-csrf-secret-value-at-least-32b",
    )
    app = create_app(settings=cfg, session_factory=fake_factory)

    @app.post("/_test/deadlock")
    def _deadlock_endpoint(request: Request):
        raise DeadlockRetryExhaustedError(operation_name="test_op", attempts=3)

    client = TestClient(app)
    resp = client.post("/_test/deadlock")
    assert resp.status_code == 503
    body = resp.json()
    assert body["error_code"] == "DATABASE_DEADLOCK_RETRY_EXHAUSTED"
    assert body["details"]["attempts"] == 3
    assert body["details"]["mysql_errno"] == 1213
