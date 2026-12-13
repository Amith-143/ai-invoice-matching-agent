"""Pure-Python contracts for deterministic three-way matching (zero ORM/LLM dependencies)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from app.core.config import Settings

GroundingState = Literal["Verified", "Failed", "Missing", "HumanConfirmed"]
LineType = Literal["ITEM", "ROUND_OFF", "ADDITIONAL_CHARGE"]
TaxType = Literal["CGST+SGST", "IGST", "MIXED", "UNKNOWN"]
FindingSeverity = Literal["Blocker", "Warning", "Info"]
MatchingResultStatus = Literal["Duplicate", "Needs Review", "Flagged", "Matched"]
PrimaryStatus = Literal[
    "Extraction Failed",
    "Duplicate",
    "Needs Review",
    "Flagged",
    "Matched",
]

RULES_VERSION = "stage3-rules-v1.0"

BUYER_DEFAULT_NAME = "Deccan Retail Pvt Ltd"
BUYER_DEFAULT_STATE_NAME = "Telangana"
BUYER_DEFAULT_STATE_CODE = "36"
BUYER_DEFAULT_GSTIN = "36AADCD4821K1ZN"


@dataclass(frozen=True)
class ToleranceConfig:
    """Admin-configurable financial and matching tolerances."""

    price_tolerance_pct: Decimal = Decimal("0.01")
    price_tolerance_floor: Decimal = Decimal("0.50")
    line_arithmetic_tolerance: Decimal = Decimal("0.05")
    invoice_total_tolerance: Decimal = Decimal("1.00")
    max_round_off_abs: Decimal = Decimal("1.00")
    possible_duplicate_days: int = 7
    rapidfuzz_candidate_threshold: int = 75

    @classmethod
    def from_settings(cls, settings: Settings) -> "ToleranceConfig":
        return cls(
            price_tolerance_pct=Decimal(settings.DEFAULT_PRICE_TOLERANCE_PCT),
            price_tolerance_floor=Decimal(settings.DEFAULT_PRICE_TOLERANCE_FLOOR),
            line_arithmetic_tolerance=Decimal(settings.DEFAULT_LINE_ARITHMETIC_TOLERANCE),
            invoice_total_tolerance=Decimal(settings.DEFAULT_INVOICE_TOTAL_TOLERANCE),
            max_round_off_abs=Decimal(settings.DEFAULT_MAX_ROUND_OFF_ABS),
            possible_duplicate_days=int(settings.DEFAULT_POSSIBLE_DUPLICATE_DAYS),
            rapidfuzz_candidate_threshold=int(settings.DEFAULT_RAPIDFUZZ_THRESHOLD),
        )

    @classmethod
    def from_config_map(
        cls,
        config_map: dict[str, str],
        settings: Optional[Settings] = None,
    ) -> "ToleranceConfig":
        base = cls.from_settings(settings) if settings else cls()
        return cls(
            price_tolerance_pct=Decimal(
                config_map.get("price_tolerance_pct", str(base.price_tolerance_pct))
            ),
            price_tolerance_floor=Decimal(
                config_map.get("price_tolerance_floor", str(base.price_tolerance_floor))
            ),
            line_arithmetic_tolerance=Decimal(
                config_map.get("line_arithmetic_tolerance", str(base.line_arithmetic_tolerance))
            ),
            invoice_total_tolerance=Decimal(
                config_map.get("invoice_total_tolerance", str(base.invoice_total_tolerance))
            ),
            max_round_off_abs=Decimal(
                config_map.get("max_round_off_abs", str(base.max_round_off_abs))
            ),
            possible_duplicate_days=int(
                config_map.get("possible_duplicate_days", str(base.possible_duplicate_days))
            ),
            rapidfuzz_candidate_threshold=int(
                config_map.get(
                    "rapidfuzz_candidate_threshold",
                    str(base.rapidfuzz_candidate_threshold),
                )
            ),
        )

    def to_snapshot_dict(self) -> dict[str, str | int]:
        return {
            "price_tolerance_pct": str(self.price_tolerance_pct),
            "price_tolerance_floor": str(self.price_tolerance_floor),
            "line_arithmetic_tolerance": str(self.line_arithmetic_tolerance),
            "invoice_total_tolerance": str(self.invoice_total_tolerance),
            "max_round_off_abs": str(self.max_round_off_abs),
            "possible_duplicate_days": self.possible_duplicate_days,
            "rapidfuzz_candidate_threshold": self.rapidfuzz_candidate_threshold,
        }


@dataclass(frozen=True)
class BuyerContext:
    name: str = BUYER_DEFAULT_NAME
    gstin: Optional[str] = BUYER_DEFAULT_GSTIN
    state_name: str = BUYER_DEFAULT_STATE_NAME
    state_code: str = BUYER_DEFAULT_STATE_CODE


@dataclass(frozen=True)
class VendorSnapshot:
    id: int
    name: str
    gstin: str
    state_name: str
    state_code: str
    is_active: bool = True


@dataclass(frozen=True)
class HsnRateSnapshot:
    hsn_code: str
    description: str
    gst_rate: Decimal
    effective_from: date
    effective_to: Optional[date] = None


@dataclass(frozen=True)
class PoLineSnapshot:
    id: int
    line_no: int
    item_code: Optional[str]
    item_name: str
    hsn_code: str
    qty_ordered: Decimal
    unit_price: Decimal
    gst_rate: Decimal


@dataclass(frozen=True)
class PurchaseOrderSnapshot:
    id: int
    po_number: str
    vendor_id: int
    po_date: date
    total_before_gst: Decimal
    bill_to_state_code: str
    ship_to_state_code: str
    status: str
    lines: tuple[PoLineSnapshot, ...] = ()
    authorized_additional_charges: tuple[str, ...] = ()


@dataclass(frozen=True)
class DnLineSnapshot:
    id: int
    po_line_id: Optional[int]
    item_code: Optional[str]
    item_name: str
    qty_received: Decimal
    qty_accepted: Decimal
    remarks: Optional[str] = None


@dataclass(frozen=True)
class DeliveryNoteSnapshot:
    id: int
    po_id: int
    dn_number: str
    received_date: date
    lines: tuple[DnLineSnapshot, ...] = ()


@dataclass(frozen=True)
class PriorBilledLineSnapshot:
    """Billed line quantity on a historical invoice for cumulative tracking."""

    po_line_id: Optional[int]
    item_code: Optional[str]
    item_name: str
    qty: Decimal


@dataclass(frozen=True)
class ExistingInvoiceSnapshot:
    """Historical invoice metadata used for pure-Python duplicate & cumulative checks."""

    id: int
    file_sha256: Optional[str]
    vendor_id: Optional[int]
    invoice_number_raw: Optional[str]
    normalized_invoice_number: Optional[str]
    invoice_date: Optional[date]
    grand_total: Optional[Decimal]
    status: str
    po_id: Optional[int] = None
    billed_lines: tuple[PriorBilledLineSnapshot, ...] = ()


@dataclass(frozen=True)
class InvoiceLineInput:
    line_no: int
    line_type: LineType = "ITEM"
    item_code: Optional[str] = None
    item_name: str = ""
    hsn_code: Optional[str] = None
    qty: Decimal = Decimal("0")
    unit_price: Decimal = Decimal("0")
    gst_rate: Decimal = Decimal("0")
    taxable_amount: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    line_total: Decimal = Decimal("0.00")
    is_explicit_round_off_label: bool = True
    is_authorized_charge: Optional[bool] = None
    db_line_id: Optional[int] = None
    confirmed_po_line_id: Optional[int] = None


@dataclass(frozen=True)
class InvoiceMatchInput:
    invoice_id: Optional[int] = None
    file_sha256: Optional[str] = None
    invoice_number_raw: Optional[str] = None
    invoice_date: Optional[date] = None
    supply_date: Optional[date] = None
    payment_date: Optional[date] = None
    po_ref_raw: Optional[str] = None
    supplier_name_raw: Optional[str] = None
    supplier_gstin_raw: Optional[str] = None
    buyer_gstin_raw: Optional[str] = None
    place_of_supply: Optional[str] = None
    tax_type: Optional[TaxType] = None
    taxable_value: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None
    round_off_amount: Optional[Decimal] = None
    grand_total: Optional[Decimal] = None
    lines: tuple[InvoiceLineInput, ...] = ()
    extraction_succeeded: bool = True
    extraction_error: Optional[str] = None
    has_ungrounded_critical_fields: bool = False
    field_grounding_statuses: dict[str, GroundingState] = field(default_factory=dict)


@dataclass(frozen=True)
class CandidateMatch:
    po_line_id: int
    item_code: Optional[str]
    item_name: str
    hsn_code: str
    similarity_score: int


@dataclass(frozen=True)
class LineMatchResult:
    line_no: int
    invoice_line_id: Optional[int]
    matched_po_line_id: Optional[int]
    identity_status: Literal["EXACT_CODE", "EXACT_NAME", "FUZZY_CANDIDATE", "AMBIGUOUS", "ABSENT", "NON_ITEM"]
    match_confidence: Optional[Decimal]
    candidates: tuple[CandidateMatch, ...] = ()


@dataclass(frozen=True)
class MatchingFindingResult:
    finding_code: str
    severity: FindingSeverity
    is_overridable: bool
    explanation: str
    requires_needs_review: bool = False
    line_no: Optional[int] = None
    invoice_line_id: Optional[int] = None
    po_line_id: Optional[int] = None
    dn_line_id: Optional[int] = None
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    tolerance_value: Optional[str] = None
    amount_impact: Optional[Decimal] = None
    related_invoice_id: Optional[int] = None
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class FinancialSummaryResult:
    calculated_taxable_total: Decimal
    calculated_tax_total: Decimal
    calculated_cgst: Decimal
    calculated_sgst: Decimal
    calculated_igst: Decimal
    valid_round_off_applied: Decimal
    calculated_payable_total: Decimal
    extracted_grand_total: Optional[Decimal]
    grand_total_variance: Optional[Decimal]
    round_off_line_count: int


@dataclass(frozen=True)
class MatchingEvaluationResult:
    primary_status: PrimaryStatus
    matching_run_status: Optional[MatchingResultStatus]
    is_preliminary: bool
    normalized_invoice_number: Optional[str]
    findings: tuple[MatchingFindingResult, ...]
    line_matches: tuple[LineMatchResult, ...]
    financial_summary: Optional[FinancialSummaryResult]
    config_snapshot: ToleranceConfig
    rules_version: str = RULES_VERSION
