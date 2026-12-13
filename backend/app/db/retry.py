"""Bounded transaction-level retry helper for transient MySQL InnoDB deadlocks (Error 1213).

Core safety guarantees:
- Detects only MySQL Error 1213 (even if SQLAlchemy's nested savepoint cleanup subsequently
  raises OperationalError 1305 SAVEPOINT does not exist, preserving 1213 in __context__).
- Intentionally excludes IntegrityError (e.g. 1062 duplicate key), validation errors, and
  Error 1205 (long lock-wait timeout), because retrying 1205 could stack multi-50s stalls.
- Always rolls back the failed transaction and closes the failed Session so it is never reused.
- Opens a fresh Session from session_factory (or Engine bind) for every retry attempt.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Sequence
from typing import Optional, TypeVar

import pymysql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.lifecycle.state_machine import WorkflowError

logger = logging.getLogger(__name__)

T = TypeVar("T")

MYSQL_DEADLOCK_ERRNO = 1213
MYSQL_LOCK_WAIT_TIMEOUT_ERRNO = 1205
DEFAULT_DEADLOCK_MAX_ATTEMPTS = 3
DEFAULT_DEADLOCK_BACKOFF_SECONDS: tuple[float, ...] = (0.02, 0.05)


class DeadlockRetryExhaustedError(WorkflowError):
    """Controlled HTTP 503 error raised after bounded MySQL deadlock retries are exhausted."""

    def __init__(self, *, operation_name: str, attempts: int) -> None:
        super().__init__(
            503,
            "DATABASE_DEADLOCK_RETRY_EXHAUSTED",
            (
                f"Operation '{operation_name}' could not complete after {attempts} attempts "
                "due to concurrent MySQL deadlock contention. Please retry."
            ),
            details={
                "operation": operation_name,
                "attempts": attempts,
                "mysql_errno": MYSQL_DEADLOCK_ERRNO,
            },
        )


def is_mysql_deadlock_error(exc: BaseException) -> bool:
    """Return True if exc or its DBAPI/cause/context chain contains MySQL Error 1213."""
    visited: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        cur = stack.pop()
        obj_id = id(cur)
        if obj_id in visited:
            continue
        visited.add(obj_id)

        if isinstance(cur, (pymysql.err.OperationalError, DBAPIError, pymysql.MySQLError)):
            orig = getattr(cur, "orig", cur)
            args = getattr(orig, "args", ())
            if args and args[0] == MYSQL_DEADLOCK_ERRNO:
                return True

        orig_exc = getattr(cur, "orig", None)
        if isinstance(orig_exc, BaseException):
            stack.append(orig_exc)
        if cur.__cause__ is not None:
            stack.append(cur.__cause__)
        if cur.__context__ is not None:
            stack.append(cur.__context__)
    return False


def _safe_rollback(db: Session) -> None:
    try:
        db.rollback()
    except Exception:
        pass


def _safe_close(db: Session) -> None:
    try:
        db.close()
    except Exception:
        pass


def _resolve_retry_factory(
    db: Session,
    session_factory: Optional[sessionmaker[Session]],
) -> Optional[sessionmaker[Session]]:
    if session_factory is not None:
        return session_factory
    try:
        bind = db.get_bind()
    except Exception:
        return None
    if bind is None:
        return None
    return sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False)


def _compute_backoff(backoff_seconds: Sequence[float], retry_index: int) -> float:
    if not backoff_seconds:
        return 0.0
    base = float(backoff_seconds[min(retry_index, len(backoff_seconds) - 1)])
    if base <= 0.0:
        return 0.0
    jitter = random.uniform(0.0, base * 0.25)
    return min(0.25, base + jitter)


def run_with_deadlock_retry(
    db: Session,
    fn: Callable[[Session], T],
    *,
    session_factory: Optional[sessionmaker[Session]] = None,
    max_attempts: int = DEFAULT_DEADLOCK_MAX_ATTEMPTS,
    backoff_seconds: Sequence[float] = DEFAULT_DEADLOCK_BACKOFF_SECONDS,
    operation_name: str = "database_transaction",
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """Execute transactional unit `fn(session)` with bounded retry on MySQL Error 1213.

    Attempt 1 runs on `db`. If MySQL Error 1213 occurs, `db` is rolled back and closed
    (never reused), and Attempts 2..`max_attempts` each run inside a freshly created
    Session from `session_factory` (or `db.get_bind()`).
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")

    retry_factory = _resolve_retry_factory(db, session_factory)

    for attempt in range(1, max_attempts + 1):
        owns_session = attempt > 1
        if attempt == 1:
            current_db = db
        else:
            if retry_factory is None:
                raise RuntimeError("Cannot create fresh Session for deadlock retry: no session_factory or bind.")
            delay = _compute_backoff(backoff_seconds, attempt - 2)
            if delay > 0.0:
                sleep_fn(delay)
            current_db = retry_factory()

        try:
            return fn(current_db)
        except Exception as exc:
            _safe_rollback(current_db)
            if not is_mysql_deadlock_error(exc):
                raise

            # Never reuse a session whose transaction hit Error 1213.
            _safe_close(current_db)
            logger.warning(
                "MySQL Error 1213 deadlock detected in transactional operation",
                extra={
                    "extra_data": {
                        "operation": operation_name,
                        "attempt": attempt,
                        "max_attempts": max_attempts,
                        "will_retry": attempt < max_attempts,
                    }
                },
            )
            if attempt >= max_attempts:
                raise DeadlockRetryExhaustedError(
                    operation_name=operation_name,
                    attempts=attempt,
                ) from exc
        finally:
            if owns_session:
                _safe_close(current_db)

    raise DeadlockRetryExhaustedError(operation_name=operation_name, attempts=max_attempts)
