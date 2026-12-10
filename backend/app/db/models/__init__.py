"""Expose all 22 ORM models so Alembic autogenerate and metadata.create_all see the full schema."""

from app.db.models.audit import AuditChainState, AuditEvent
from app.db.models.auth import Role, SystemConfig, User, UserRole, UserSession
from app.db.models.invoices import (
    BlockerOverride,
    ExtractionAttempt,
    ExtractionFieldEvidence,
    FieldCorrection,
    Invoice,
    InvoiceLine,
    MatchingFinding,
    MatchingRun,
    UploadedDocument,
)
from app.db.models.masters import (
    DeliveryNote,
    DnLine,
    HsnRate,
    PoLine,
    PurchaseOrder,
    Vendor,
)

__all__ = [
    "AuditChainState",
    "AuditEvent",
    "BlockerOverride",
    "DeliveryNote",
    "DnLine",
    "ExtractionAttempt",
    "ExtractionFieldEvidence",
    "FieldCorrection",
    "HsnRate",
    "Invoice",
    "InvoiceLine",
    "MatchingFinding",
    "MatchingRun",
    "PoLine",
    "PurchaseOrder",
    "Role",
    "SystemConfig",
    "UploadedDocument",
    "User",
    "UserRole",
    "UserSession",
    "Vendor",
]
