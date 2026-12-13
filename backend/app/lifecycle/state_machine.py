"""Central 9-state invoice lifecycle transition guard and structured workflow exceptions."""

from __future__ import annotations

from typing import Any, Optional

TERMINAL_STATUSES = frozenset({"Approved", "Rejected", "Duplicate"})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "Uploaded": frozenset({"Extracting", "Extraction Failed", "Duplicate"}),
    "Extracting": frozenset({"Extraction Failed", "Duplicate", "Needs Review", "Flagged", "Matched"}),
    "Extraction Failed": frozenset({"Extracting"}),
    "Needs Review": frozenset({"Extracting", "Needs Review", "Flagged", "Matched", "Duplicate", "Rejected"}),
    "Flagged": frozenset({"Extracting", "Needs Review", "Flagged", "Matched", "Duplicate", "Rejected"}),
    "Matched": frozenset({"Extracting", "Needs Review", "Flagged", "Matched", "Duplicate", "Approved", "Rejected"}),
    "Duplicate": frozenset(),
    "Approved": frozenset(),
    "Rejected": frozenset(),
}


class WorkflowError(Exception):
    """Structured domain/HTTP workflow error mapped to standard ErrorEnvelope."""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details


def validate_transition(current_status: str, target_status: str) -> None:
    """Enforce central 9-state lifecycle transition constraints."""
    if current_status in TERMINAL_STATUSES:
        raise WorkflowError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Invoice is in terminal status '{current_status}' and cannot transition to '{target_status}'.",
            details={"current_status": current_status, "target_status": target_status, "terminal": True},
        )
    allowed = ALLOWED_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise WorkflowError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Invalid invoice status transition from '{current_status}' to '{target_status}'.",
            details={"current_status": current_status, "target_status": target_status},
        )


def ensure_not_terminal(current_status: str, *, action: str) -> None:
    """Reject ordinary mutating operations on terminal invoices (Approved, Rejected, Duplicate)."""
    if current_status in TERMINAL_STATUSES:
        raise WorkflowError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Cannot {action} invoice in terminal status '{current_status}'.",
            details={"current_status": current_status, "terminal": True},
        )
