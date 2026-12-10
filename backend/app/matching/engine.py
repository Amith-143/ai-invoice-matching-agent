"""Pure-Python deterministic three-way matching orchestrator (zero LLM/DB writes)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Optional

from app.core.decimal_utils import quantize_currency
from app.matching.calculator import (
    compute_price_variance_impact,
    compute_unit_price_tolerance,
    run_five_step_financial_checks,
)
from app.matching.contracts import (
    BuyerContext,
    DeliveryNoteSnapshot,
    DnLineSnapshot,
    ExistingInvoiceSnapshot,
    InvoiceLineInput,
    InvoiceMatchInput,
    LineMatchResult,
    MatchingEvaluationResult,
    MatchingFindingResult,
    PoLineSnapshot,
    PrimaryStatus,
    MatchingResultStatus,
    PurchaseOrderSnapshot,
    ToleranceConfig,
    VendorSnapshot,
)
from app.matching.duplicate_rules import detect_duplicates, safe_normalize_invoice_number
from app.matching.gst_rules import validate_gst_and_hsn
from app.matching.item_identity import (
    match_dn_lines_for_po_line,
    normalize_item_code,
    normalize_item_name,
    resolve_invoice_line_to_po,
)


def _compute_prior_approved_qty_by_po_line(
    *,
    po: PurchaseOrderSnapshot,
    existing_invoices: tuple[ExistingInvoiceSnapshot, ...],
    current_invoice_id: Optional[int],
) -> dict[int, Decimal]:
    """Sum previously billed quantities per PO line ONLY across Approved invoices.

    Rejected, cancelled, reversed, Duplicate, and Extraction Failed invoices are excluded.
    """
    totals: dict[int, Decimal] = defaultdict(lambda: Decimal("0.0000"))
    for ex in existing_invoices:
        if current_invoice_id is not None and ex.id == current_invoice_id:
            continue
        if ex.status != "Approved":
            continue
        if ex.po_id is not None and ex.po_id != po.id:
            continue
        for billed in ex.billed_lines:
            target_id = billed.po_line_id
            if target_id is None:
                # Fallback match within the same PO when historical row lacks explicit FK
                b_code = normalize_item_code(billed.item_code)
                b_name = normalize_item_name(billed.item_name)
                for pl in po.lines:
                    if b_code and normalize_item_code(pl.item_code) == b_code:
                        target_id = pl.id
                        break
                    if b_name and normalize_item_name(pl.item_name) == b_name:
                        target_id = pl.id
                        break
            if target_id is not None:
                totals[target_id] += billed.qty
    return dict(totals)


def _resolve_primary_status(
    *,
    is_preliminary: bool,
    findings: list[MatchingFindingResult],
) -> tuple[PrimaryStatus, MatchingResultStatus]:
    """Apply strict Stage 0/1 status precedence:

    1. Extraction Failed (handled before rules evaluation)
    2. Duplicate
    3. Needs Review
    4. Flagged
    5. Matched
    """
    if any(f.finding_code == "CONFIRMED_DUPLICATE" for f in findings):
        return "Duplicate", "Duplicate"
    if is_preliminary or any(f.requires_needs_review for f in findings):
        return "Needs Review", "Needs Review"
    if any(f.severity == "Blocker" for f in findings):
        return "Flagged", "Flagged"
    return "Matched", "Matched"


def evaluate_invoice_matching(
    *,
    invoice: InvoiceMatchInput,
    vendor: Optional[VendorSnapshot],
    po: Optional[PurchaseOrderSnapshot],
    delivery_notes: tuple[DeliveryNoteSnapshot, ...],
    hsn_rates: tuple,
    existing_invoices: tuple[ExistingInvoiceSnapshot, ...],
    config: ToleranceConfig,
    buyer: BuyerContext = BuyerContext(),
) -> MatchingEvaluationResult:
    """Evaluate all deterministic Stage 3 matching rules and produce findings + status."""
    norm_no = safe_normalize_invoice_number(invoice.invoice_number_raw)

    if not invoice.extraction_succeeded:
        fail_finding = MatchingFindingResult(
            finding_code="EXTRACTION_FAILED",
            severity="Blocker",
            is_overridable=False,
            explanation=invoice.extraction_error or "Structured PDF extraction failed before matching.",
        )
        return MatchingEvaluationResult(
            primary_status="Extraction Failed",
            matching_run_status=None,
            is_preliminary=False,
            normalized_invoice_number=norm_no,
            findings=(fail_finding,),
            line_matches=(),
            financial_summary=None,
            config_snapshot=config,
        )

    findings: list[MatchingFindingResult] = []
    line_matches: list[LineMatchResult] = []
    matched_po_lines: dict[int, Optional[PoLineSnapshot]] = {}
    is_preliminary = bool(invoice.has_ungrounded_critical_fields)

    if is_preliminary:
        ungrounded_fields = sorted(
            k for k, st in invoice.field_grounding_statuses.items() if st in ("Failed", "Missing")
        )
        detail = f" Ungrounded fields: {', '.join(ungrounded_fields)}." if ungrounded_fields else ""
        findings.append(
            MatchingFindingResult(
                finding_code="PRELIMINARY_UNVERIFIED",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                explanation=(
                    "PRELIMINARY / UNVERIFIED: one or more critical extracted fields failed evidence "
                    f"grounding and require human confirmation before approval.{detail}"
                ),
                evidence_refs=tuple(ungrounded_fields),
            )
        )

    # 1. Duplicate checks (SHA-256, confirmed business key, 7-calendar-day possible duplicate)
    _, dup_findings = detect_duplicates(
        invoice=invoice,
        vendor=vendor,
        existing_invoices=existing_invoices,
        config=config,
    )
    findings.extend(dup_findings)

    # 2. Vendor & PO existence checks
    if vendor is None:
        findings.append(
            MatchingFindingResult(
                finding_code="VENDOR_NOT_FOUND",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                actual_value=invoice.supplier_name_raw or invoice.supplier_gstin_raw or "<unknown>",
                explanation="Supplier could not be linked to an active Vendor master record; routed to Needs Review.",
            )
        )
    elif not vendor.is_active:
        findings.append(
            MatchingFindingResult(
                finding_code="SUPPLIER_INACTIVE",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                actual_value=vendor.name,
                explanation=f"Vendor '{vendor.name}' is marked inactive; routed to Needs Review.",
            )
        )

    if po is None:
        findings.append(
            MatchingFindingResult(
                finding_code="MISSING_PO",
                severity="Blocker",
                is_overridable=False,
                expected_value="Valid Purchase Order in system",
                actual_value=invoice.po_ref_raw or "<missing PO reference>",
                explanation=(
                    f"Purchase Order '{invoice.po_ref_raw or '<missing>'}' does not exist in transactional records."
                ),
            )
        )
    else:
        if vendor is not None and po.vendor_id != vendor.id:
            findings.append(
                MatchingFindingResult(
                    finding_code="SUPPLIER_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=f"vendor_id={po.vendor_id}",
                    actual_value=f"vendor_id={vendor.id} ({vendor.name})",
                    explanation=(
                        f"Invoice supplier '{vendor.name}' does not match vendor on Purchase Order {po.po_number}."
                    ),
                )
            )
        if po.status == "cancelled":
            findings.append(
                MatchingFindingResult(
                    finding_code="PO_CANCELLED",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value="open / partially_billed",
                    actual_value="cancelled",
                    explanation=f"Purchase Order {po.po_number} is cancelled and cannot be billed.",
                )
            )
        if not delivery_notes:
            findings.append(
                MatchingFindingResult(
                    finding_code="MISSING_GRN",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=f"Delivery Note / GRN for {po.po_number}",
                    actual_value="<none>",
                    explanation=f"No Goods Receipt / Delivery Note found for Purchase Order {po.po_number}.",
                )
            )

    # 3. 5-step Decimal financial calculations & anti-double-counting
    fin_summary, fin_findings = run_five_step_financial_checks(invoice, config)
    findings.extend(fin_findings)

    # 4. Additional charge & PO/GRN three-way line matching
    all_dn_lines: list[DnLineSnapshot] = [dl for dn in delivery_notes for dl in dn.lines]
    prior_approved_by_po_line = (
        _compute_prior_approved_qty_by_po_line(
            po=po,
            existing_invoices=existing_invoices,
            current_invoice_id=invoice.invoice_id,
        )
        if po is not None
        else {}
    )
    current_billed_by_po_line: dict[int, Decimal] = defaultdict(lambda: Decimal("0.0000"))
    representative_inv_line_for_po: dict[int, InvoiceLineInput] = {}
    po_line_lookup: dict[int, PoLineSnapshot] = {pl.id: pl for pl in po.lines} if po is not None else {}

    authorized_charge_names = (
        {normalize_item_name(c) for c in po.authorized_additional_charges} if po is not None else set()
    )

    for line in invoice.lines:
        if line.line_type == "ADDITIONAL_CHARGE":
            charge_norm = normalize_item_name(line.item_name)
            is_supported = bool(line.is_authorized_charge) or (charge_norm in authorized_charge_names)
            line_matches.append(
                LineMatchResult(
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    matched_po_line_id=None,
                    identity_status="NON_ITEM",
                    match_confidence=None,
                )
            )
            if not is_supported:
                findings.append(
                    MatchingFindingResult(
                        finding_code="UNSUPPORTED_CHARGE",
                        severity="Warning",
                        is_overridable=False,
                        requires_needs_review=True,
                        line_no=line.line_no,
                        invoice_line_id=line.db_line_id,
                        expected_value="Explicitly authorized PO charge term",
                        actual_value=f"{line.item_name} ({line.line_total:.2f})",
                        amount_impact=line.line_total,
                        explanation=(
                            f"Additional charge '{line.item_name}' (Rs. {line.line_total:.2f}) has no "
                            "supporting PO term; routed to Needs Review."
                        ),
                    )
                )
            continue

        if line.line_type == "ROUND_OFF":
            line_matches.append(
                LineMatchResult(
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    matched_po_line_id=None,
                    identity_status="NON_ITEM",
                    match_confidence=None,
                )
            )
            continue

        if po is None:
            line_matches.append(
                LineMatchResult(
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    matched_po_line_id=None,
                    identity_status="NON_ITEM",
                    match_confidence=None,
                )
            )
            continue

        line_res, po_line, id_findings = resolve_invoice_line_to_po(line, po.lines, config)
        line_matches.append(line_res)
        findings.extend(id_findings)
        matched_po_lines[line.line_no] = po_line

        if po_line is None:
            continue

        if not line.qty.is_finite() or line.qty <= 0 or not line.unit_price.is_finite() or line.unit_price < 0:
            # Invalid non-finite / negative decimal already captured in Step 1 financial validation.
            continue

        current_billed_by_po_line[po_line.id] += line.qty
        representative_inv_line_for_po.setdefault(po_line.id, line)

        # Unit price tolerance check: max(1% of PO unit price, Rs. 0.50 floor)
        price_tol = compute_unit_price_tolerance(po_line.unit_price, config)
        unit_diff = line.unit_price - po_line.unit_price
        if abs(unit_diff) > price_tol:
            base_imp, gst_imp, total_imp = compute_price_variance_impact(
                invoice_unit_price=line.unit_price,
                po_unit_price=po_line.unit_price,
                billed_qty=line.qty,
                gst_rate=po_line.gst_rate,
            )
            pct_diff = (
                (unit_diff / po_line.unit_price) * Decimal("100")
                if po_line.unit_price > 0
                else Decimal("0")
            )
            findings.append(
                MatchingFindingResult(
                    finding_code="PRICE_VARIANCE",
                    severity="Blocker",
                    is_overridable=True,  # ONLY Price Variance is conditionally overridable
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    po_line_id=po_line.id,
                    expected_value=f"{po_line.unit_price:.2f}",
                    actual_value=f"{line.unit_price:.2f}",
                    tolerance_value=f"{price_tol:.4f}",
                    amount_impact=total_imp,
                    explanation=(
                        f"Line {line.line_no} ('{po_line.item_name}'): billed unit price "
                        f"{line.unit_price:.2f} vs PO {po_line.unit_price:.2f} ({pct_diff:+.2f}%); "
                        f"tolerance is +/- {price_tol:.2f}. Financial impact: base {base_imp:.2f} + "
                        f"GST {gst_imp:.2f} = {total_imp:.2f}."
                    ),
                )
            )
        elif unit_diff != Decimal("0"):
            findings.append(
                MatchingFindingResult(
                    finding_code="PRICE_WITHIN_TOLERANCE",
                    severity="Info",
                    is_overridable=False,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    po_line_id=po_line.id,
                    expected_value=f"{po_line.unit_price:.2f}",
                    actual_value=f"{line.unit_price:.2f}",
                    tolerance_value=f"{price_tol:.4f}",
                    explanation=(
                        f"Line {line.line_no} unit price difference {unit_diff:+.4f} is within "
                        f"approved tolerance {price_tol:.4f}."
                    ),
                )
            )

    # 5. Per-PO-line cumulative billing vs accepted GRN received & ordered quantities
    if po is not None:
        for po_line_id, curr_qty in current_billed_by_po_line.items():
            po_line = po_line_lookup[po_line_id]
            inv_line = representative_inv_line_for_po[po_line_id]
            prior_qty = prior_approved_by_po_line.get(po_line_id, Decimal("0.0000"))
            cumulative_billed = prior_qty + curr_qty

            if delivery_notes:
                dn_matches = match_dn_lines_for_po_line(po_line, all_dn_lines)
                accepted_qty = sum((d.qty_accepted for d in dn_matches), Decimal("0.0000"))
                first_dn_id = dn_matches[0].id if dn_matches else None

                if cumulative_billed > accepted_qty:
                    excess_qty = cumulative_billed - accepted_qty
                    _, _, total_qty_impact = compute_price_variance_impact(
                        invoice_unit_price=po_line.unit_price,
                        po_unit_price=Decimal("0.0000"),
                        billed_qty=excess_qty,
                        gst_rate=po_line.gst_rate,
                    )
                    base_qty_impact = quantize_currency(excess_qty * po_line.unit_price, allow_negative=False)
                    gst_qty_impact = quantize_currency(total_qty_impact - base_qty_impact, allow_negative=False)
                    findings.append(
                        MatchingFindingResult(
                            finding_code="CUMULATIVE_QTY_EXCEEDED",
                            severity="Blocker",
                            is_overridable=False,
                            line_no=inv_line.line_no,
                            invoice_line_id=inv_line.db_line_id,
                            po_line_id=po_line.id,
                            dn_line_id=first_dn_id,
                            expected_value=f"{accepted_qty:.4f}",
                            actual_value=f"{cumulative_billed:.4f}",
                            amount_impact=total_qty_impact,
                            explanation=(
                                f"Cumulative billed quantity {cumulative_billed} (prior approved {prior_qty} "
                                f"+ current {curr_qty}) for '{po_line.item_name}' exceeds accepted GRN "
                                f"quantity {accepted_qty}. Overbilled {excess_qty} x {po_line.unit_price:.2f} "
                                f"= {base_qty_impact:.2f} + GST {gst_qty_impact:.2f} = {total_qty_impact:.2f}."
                            ),
                        )
                    )
                elif cumulative_billed > po_line.qty_ordered:
                    excess_ord = cumulative_billed - po_line.qty_ordered
                    _, _, total_ord_impact = compute_price_variance_impact(
                        invoice_unit_price=po_line.unit_price,
                        po_unit_price=Decimal("0.0000"),
                        billed_qty=excess_ord,
                        gst_rate=po_line.gst_rate,
                    )
                    findings.append(
                        MatchingFindingResult(
                            finding_code="QTY_EXCEEDS_ORDERED",
                            severity="Blocker",
                            is_overridable=False,
                            line_no=inv_line.line_no,
                            invoice_line_id=inv_line.db_line_id,
                            po_line_id=po_line.id,
                            dn_line_id=first_dn_id,
                            expected_value=f"{po_line.qty_ordered:.4f}",
                            actual_value=f"{cumulative_billed:.4f}",
                            amount_impact=total_ord_impact,
                            explanation=(
                                f"Cumulative billed quantity {cumulative_billed} exceeds PO ordered quantity "
                                f"{po_line.qty_ordered} for '{po_line.item_name}'."
                            ),
                        )
                    )
                elif cumulative_billed < accepted_qty:
                    findings.append(
                        MatchingFindingResult(
                            finding_code="UNDERBILLING",
                            severity="Info",
                            is_overridable=False,
                            line_no=inv_line.line_no,
                            invoice_line_id=inv_line.db_line_id,
                            po_line_id=po_line.id,
                            dn_line_id=first_dn_id,
                            expected_value=f"{accepted_qty:.4f}",
                            actual_value=f"{cumulative_billed:.4f}",
                            explanation=(
                                f"Underbilling on '{po_line.item_name}': cumulative billed {cumulative_billed} "
                                f"is below accepted GRN quantity {accepted_qty} (informational, not a blocker)."
                            ),
                        )
                    )
            elif cumulative_billed > po_line.qty_ordered:
                # Even without a GRN, billing above PO ordered quantity is explicitly flagged.
                excess_qty = cumulative_billed - po_line.qty_ordered
                _, _, total_qty_impact = compute_price_variance_impact(
                    invoice_unit_price=po_line.unit_price,
                    po_unit_price=Decimal("0.0000"),
                    billed_qty=excess_qty,
                    gst_rate=po_line.gst_rate,
                )
                findings.append(
                    MatchingFindingResult(
                        finding_code="CUMULATIVE_QTY_EXCEEDED",
                        severity="Blocker",
                        is_overridable=False,
                        line_no=inv_line.line_no,
                        invoice_line_id=inv_line.db_line_id,
                        po_line_id=po_line.id,
                        expected_value=f"{po_line.qty_ordered:.4f}",
                        actual_value=f"{cumulative_billed:.4f}",
                        amount_impact=total_qty_impact,
                        explanation=(
                            f"Cumulative billed quantity {cumulative_billed} exceeds PO ordered quantity "
                            f"{po_line.qty_ordered} for '{po_line.item_name}'."
                        ),
                    )
                )

    # 6. GSTIN, vendor master, Place-of-Supply, and effective-date HSN rules
    gst_findings = validate_gst_and_hsn(
        invoice=invoice,
        vendor=vendor,
        po=po,
        buyer=buyer,
        hsn_rates=hsn_rates,
        matched_po_lines=matched_po_lines,
    )
    findings.extend(gst_findings)

    primary_status, run_status = _resolve_primary_status(
        is_preliminary=is_preliminary,
        findings=findings,
    )
    return MatchingEvaluationResult(
        primary_status=primary_status,
        matching_run_status=run_status,
        is_preliminary=is_preliminary,
        normalized_invoice_number=norm_no,
        findings=tuple(findings),
        line_matches=tuple(line_matches),
        financial_summary=fin_summary,
        config_snapshot=config,
    )
