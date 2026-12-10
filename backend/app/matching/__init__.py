"""Deterministic three-way invoice matching package."""

from app.matching.contracts import (
    BuyerContext,
    DeliveryNoteSnapshot,
    DnLineSnapshot,
    ExistingInvoiceSnapshot,
    FinancialSummaryResult,
    HsnRateSnapshot,
    InvoiceLineInput,
    InvoiceMatchInput,
    LineMatchResult,
    MatchingEvaluationResult,
    MatchingFindingResult,
    PoLineSnapshot,
    PriorBilledLineSnapshot,
    PurchaseOrderSnapshot,
    ToleranceConfig,
    VendorSnapshot,
)
from app.matching.engine import evaluate_invoice_matching

__all__ = [
    "BuyerContext",
    "DeliveryNoteSnapshot",
    "DnLineSnapshot",
    "ExistingInvoiceSnapshot",
    "FinancialSummaryResult",
    "HsnRateSnapshot",
    "InvoiceLineInput",
    "InvoiceMatchInput",
    "LineMatchResult",
    "MatchingEvaluationResult",
    "MatchingFindingResult",
    "PoLineSnapshot",
    "PriorBilledLineSnapshot",
    "PurchaseOrderSnapshot",
    "ToleranceConfig",
    "VendorSnapshot",
    "evaluate_invoice_matching",
]
