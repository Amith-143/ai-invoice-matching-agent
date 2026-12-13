"""Deterministic PO/GRN item identity resolution with candidate-only fuzzy suggestions."""

from __future__ import annotations

from decimal import Decimal
from difflib import SequenceMatcher
import re
from typing import Optional

from app.matching.contracts import (
    CandidateMatch,
    DnLineSnapshot,
    InvoiceLineInput,
    LineMatchResult,
    MatchingFindingResult,
    PoLineSnapshot,
    ToleranceConfig,
)

try:  # Optional enhancement if installed; pure-Python fallback produces identical deterministic gating.
    from rapidfuzz import fuzz as _rapidfuzz_fuzz  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - verified dynamically based on environment
    _rapidfuzz_fuzz = None


def normalize_item_code(code: Optional[str]) -> Optional[str]:
    if not code:
        return None
    cleaned = re.sub(r"\s+", "", code.strip().upper())
    return cleaned or None


def normalize_item_name(name: Optional[str]) -> str:
    if not name:
        return ""
    return re.sub(r"\s+", " ", name.strip().lower())


def compute_name_similarity_score(left: str, right: str) -> int:
    """Compute token-sorted similarity score in [0, 100] using RapidFuzz if available, else difflib."""
    norm_left = normalize_item_name(left)
    norm_right = normalize_item_name(right)
    if not norm_left or not norm_right:
        return 0
    if _rapidfuzz_fuzz is not None:
        return int(round(float(_rapidfuzz_fuzz.token_sort_ratio(norm_left, norm_right))))
    tokens_left = " ".join(sorted(norm_left.split()))
    tokens_right = " ".join(sorted(norm_right.split()))
    return int(round(SequenceMatcher(None, tokens_left, tokens_right).ratio() * 100))


def resolve_invoice_line_to_po(
    inv_line: InvoiceLineInput,
    po_lines: tuple[PoLineSnapshot, ...],
    config: ToleranceConfig,
) -> tuple[LineMatchResult, Optional[PoLineSnapshot], list[MatchingFindingResult]]:
    """Resolve an invoice ITEM line to a PO line using strict confirmation rules.

    Confirmation hierarchy:
    1. Exact normalized item_code match (single PO line).
    2. When item_code is unavailable on invoice/PO, exact normalized item_name match (single PO line).
    3. Ambiguous or fuzzy candidate matches route to Needs Review; fuzzy similarity NEVER confirms identity.
    4. No exact match and no candidate >= threshold => ITEM_ABSENT_FROM_PO (non-overridable Blocker).
    """
    findings: list[MatchingFindingResult] = []
    if inv_line.line_type != "ITEM":
        return (
            LineMatchResult(
                line_no=inv_line.line_no,
                invoice_line_id=inv_line.db_line_id,
                matched_po_line_id=None,
                identity_status="NON_ITEM",
                match_confidence=None,
            ),
            None,
            findings,
        )

    inv_code = normalize_item_code(inv_line.item_code)
    inv_name_norm = normalize_item_name(inv_line.item_name)

    # 0. Human-confirmed PO line binding (set strictly by explicit Reviewer confirmation, never LLM)
    if inv_line.confirmed_po_line_id is not None:
        confirmed = next((p for p in po_lines if p.id == inv_line.confirmed_po_line_id), None)
        if confirmed is not None:
            po_code = normalize_item_code(confirmed.item_code)
            sku_conflict = bool(inv_code and po_code and inv_code != po_code)
            if not sku_conflict:
                inv_hsn = (inv_line.hsn_code or "").strip()
                hsn_mismatch = bool(inv_hsn and inv_hsn != confirmed.hsn_code.strip())
                name_sim = compute_name_similarity_score(inv_line.item_name, confirmed.item_name)
                desc_mismatch = name_sim < 60
                if hsn_mismatch:
                    findings.append(
                        MatchingFindingResult(
                            finding_code="ITEM_HSN_PO_MISMATCH",
                            severity="Warning",
                            is_overridable=False,
                            requires_needs_review=True,
                            line_no=inv_line.line_no,
                            invoice_line_id=inv_line.db_line_id,
                            po_line_id=confirmed.id,
                            expected_value=confirmed.hsn_code,
                            actual_value=inv_hsn,
                            explanation=(
                                f"Line {inv_line.line_no} confirmed against PO line {confirmed.line_no}, "
                                f"but invoice HSN '{inv_hsn}' differs from PO HSN '{confirmed.hsn_code}'."
                            ),
                        )
                    )
                if desc_mismatch:
                    findings.append(
                        MatchingFindingResult(
                            finding_code="ITEM_DESCRIPTION_MISMATCH",
                            severity="Warning",
                            is_overridable=False,
                            requires_needs_review=True,
                            line_no=inv_line.line_no,
                            invoice_line_id=inv_line.db_line_id,
                            po_line_id=confirmed.id,
                            expected_value=confirmed.item_name,
                            actual_value=inv_line.item_name,
                            explanation=(
                                f"Line {inv_line.line_no} confirmation against PO line {confirmed.line_no} "
                                f"has low description similarity ({name_sim}%) vs '{confirmed.item_name}'."
                            ),
                        )
                    )
                if hsn_mismatch or desc_mismatch:
                    return (
                        LineMatchResult(
                            line_no=inv_line.line_no,
                            invoice_line_id=inv_line.db_line_id,
                            matched_po_line_id=None,
                            identity_status="FUZZY_CANDIDATE",
                            match_confidence=Decimal(f"{name_sim:.2f}"),
                            candidates=(
                                CandidateMatch(
                                    po_line_id=confirmed.id,
                                    item_code=confirmed.item_code,
                                    item_name=confirmed.item_name,
                                    hsn_code=confirmed.hsn_code,
                                    similarity_score=name_sim,
                                ),
                            ),
                        ),
                        None,
                        findings,
                    )
                confirmed_status = "EXACT_CODE" if (inv_code and po_code and inv_code == po_code) else "EXACT_NAME"
                return (
                    LineMatchResult(
                        line_no=inv_line.line_no,
                        invoice_line_id=inv_line.db_line_id,
                        matched_po_line_id=confirmed.id,
                        identity_status=confirmed_status,
                        match_confidence=Decimal("100.00"),
                    ),
                    confirmed,
                    findings,
                )

    # 1. Exact SKU / item_code match when provided
    if inv_code:
        code_matches = [p for p in po_lines if normalize_item_code(p.item_code) == inv_code]
        if len(code_matches) == 1:
            po_line = code_matches[0]
            name_sim = compute_name_similarity_score(inv_line.item_name, po_line.item_name)
            inv_hsn = (inv_line.hsn_code or "").strip()
            if inv_hsn and inv_hsn != po_line.hsn_code.strip():
                findings.append(
                    MatchingFindingResult(
                        finding_code="ITEM_HSN_PO_MISMATCH",
                        severity="Warning",
                        is_overridable=False,
                        requires_needs_review=True,
                        line_no=inv_line.line_no,
                        invoice_line_id=inv_line.db_line_id,
                        po_line_id=po_line.id,
                        expected_value=po_line.hsn_code,
                        actual_value=inv_hsn,
                        explanation=(
                            f"Line {inv_line.line_no} SKU '{inv_line.item_code}' matched PO line "
                            f"{po_line.line_no}, but invoice HSN '{inv_hsn}' differs from PO HSN "
                            f"'{po_line.hsn_code}'."
                        ),
                    )
                )
            elif name_sim < 60:
                findings.append(
                    MatchingFindingResult(
                        finding_code="ITEM_DESCRIPTION_MISMATCH",
                        severity="Warning",
                        is_overridable=False,
                        requires_needs_review=True,
                        line_no=inv_line.line_no,
                        invoice_line_id=inv_line.db_line_id,
                        po_line_id=po_line.id,
                        expected_value=po_line.item_name,
                        actual_value=inv_line.item_name,
                        explanation=(
                            f"Line {inv_line.line_no} matched SKU '{inv_line.item_code}', but description "
                            f"similarity ({name_sim}%) vs PO description '{po_line.item_name}' requires review."
                        ),
                    )
                )
            return (
                LineMatchResult(
                    line_no=inv_line.line_no,
                    invoice_line_id=inv_line.db_line_id,
                    matched_po_line_id=po_line.id,
                    identity_status="EXACT_CODE",
                    match_confidence=Decimal("100.00"),
                ),
                po_line,
                findings,
            )
        if len(code_matches) > 1:
            cands = tuple(
                CandidateMatch(
                    po_line_id=p.id,
                    item_code=p.item_code,
                    item_name=p.item_name,
                    hsn_code=p.hsn_code,
                    similarity_score=100,
                )
                for p in code_matches
            )
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_ITEM_MATCH",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    line_no=inv_line.line_no,
                    invoice_line_id=inv_line.db_line_id,
                    actual_value=inv_line.item_code,
                    explanation=(
                        f"Multiple PO lines share SKU '{inv_line.item_code}'; Reviewer must disambiguate."
                    ),
                )
            )
            return (
                LineMatchResult(
                    line_no=inv_line.line_no,
                    invoice_line_id=inv_line.db_line_id,
                    matched_po_line_id=None,
                    identity_status="AMBIGUOUS",
                    match_confidence=Decimal("100.00"),
                    candidates=cands,
                ),
                None,
                findings,
            )

    # 2. Exact normalized item_name match when item_code is absent on invoice or PO line
    if inv_name_norm:
        name_matches = [
            p
            for p in po_lines
            if normalize_item_name(p.item_name) == inv_name_norm
            and (not inv_code or normalize_item_code(p.item_code) in (None, inv_code))
        ]
        if len(name_matches) == 1:
            po_line = name_matches[0]
            inv_hsn = (inv_line.hsn_code or "").strip()
            if inv_hsn and inv_hsn != po_line.hsn_code.strip():
                findings.append(
                    MatchingFindingResult(
                        finding_code="ITEM_HSN_PO_MISMATCH",
                        severity="Warning",
                        is_overridable=False,
                        requires_needs_review=True,
                        line_no=inv_line.line_no,
                        invoice_line_id=inv_line.db_line_id,
                        po_line_id=po_line.id,
                        expected_value=po_line.hsn_code,
                        actual_value=inv_hsn,
                        explanation=(
                            f"Line {inv_line.line_no} matched '{po_line.item_name}' cleanly, but "
                            f"invoice HSN '{inv_hsn}' differs from PO HSN '{po_line.hsn_code}'."
                        ),
                    )
                )
            return (
                LineMatchResult(
                    line_no=inv_line.line_no,
                    invoice_line_id=inv_line.db_line_id,
                    matched_po_line_id=po_line.id,
                    identity_status="EXACT_NAME",
                    match_confidence=Decimal("100.00"),
                ),
                po_line,
                findings,
            )
        if len(name_matches) > 1:
            cands = tuple(
                CandidateMatch(
                    po_line_id=p.id,
                    item_code=p.item_code,
                    item_name=p.item_name,
                    hsn_code=p.hsn_code,
                    similarity_score=100,
                )
                for p in name_matches
            )
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_ITEM_MATCH",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    line_no=inv_line.line_no,
                    invoice_line_id=inv_line.db_line_id,
                    actual_value=inv_line.item_name,
                    explanation=(
                        f"Multiple PO lines match item name '{inv_line.item_name}'; Reviewer selection required."
                    ),
                )
            )
            return (
                LineMatchResult(
                    line_no=inv_line.line_no,
                    invoice_line_id=inv_line.db_line_id,
                    matched_po_line_id=None,
                    identity_status="AMBIGUOUS",
                    match_confidence=Decimal("100.00"),
                    candidates=cands,
                ),
                None,
                findings,
            )

    # 3. Fuzzy candidate suggestion only (NEVER confirms identity!)
    scored_candidates: list[CandidateMatch] = []
    for p in po_lines:
        po_code = normalize_item_code(p.item_code)
        if inv_code and po_code and inv_code != po_code:
            # Explicit SKU mismatch: never use fuzzy similarity to cross-suggest a different SKU.
            continue
        score = compute_name_similarity_score(inv_line.item_name, p.item_name)
        if score >= config.rapidfuzz_candidate_threshold:
            scored_candidates.append(
                CandidateMatch(
                    po_line_id=p.id,
                    item_code=p.item_code,
                    item_name=p.item_name,
                    hsn_code=p.hsn_code,
                    similarity_score=score,
                )
            )
    scored_candidates.sort(key=lambda c: c.similarity_score, reverse=True)

    if scored_candidates:
        top = scored_candidates[0]
        findings.append(
            MatchingFindingResult(
                finding_code="FUZZY_ITEM_CANDIDATE",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                line_no=inv_line.line_no,
                invoice_line_id=inv_line.db_line_id,
                po_line_id=top.po_line_id,
                expected_value=top.item_name,
                actual_value=inv_line.item_name,
                tolerance_value=f">= {config.rapidfuzz_candidate_threshold}%",
                explanation=(
                    f"Line {inv_line.line_no} '{inv_line.item_name}' has no exact SKU/name match; "
                    f"top candidate '{top.item_name}' ({top.similarity_score}% similarity) suggested for Reviewer confirmation."
                ),
            )
        )
        return (
            LineMatchResult(
                line_no=inv_line.line_no,
                invoice_line_id=inv_line.db_line_id,
                matched_po_line_id=None,
                identity_status="FUZZY_CANDIDATE",
                match_confidence=Decimal(f"{top.similarity_score:.2f}"),
                candidates=tuple(scored_candidates),
            ),
            None,
            findings,
        )

    # 4. Absent from PO -> non-overridable Blocker
    findings.append(
        MatchingFindingResult(
            finding_code="ITEM_ABSENT_FROM_PO",
            severity="Blocker",
            is_overridable=False,
            line_no=inv_line.line_no,
            invoice_line_id=inv_line.db_line_id,
            expected_value="Existing PO line item",
            actual_value=inv_line.item_name or inv_line.item_code or "<unknown item>",
            amount_impact=inv_line.line_total,
            explanation=(
                f"Invoice line {inv_line.line_no} ('{inv_line.item_name}') is absent from the Purchase Order."
            ),
        )
    )
    return (
        LineMatchResult(
            line_no=inv_line.line_no,
            invoice_line_id=inv_line.db_line_id,
            matched_po_line_id=None,
            identity_status="ABSENT",
            match_confidence=Decimal("0.00"),
        ),
        None,
        findings,
    )


def match_dn_lines_for_po_line(
    po_line: PoLineSnapshot,
    dn_lines: list[DnLineSnapshot],
) -> list[DnLineSnapshot]:
    """Find GRN/DN lines corresponding to a confirmed PO line."""
    by_fk = [d for d in dn_lines if d.po_line_id == po_line.id]
    if by_fk:
        return by_fk
    po_code = normalize_item_code(po_line.item_code)
    if po_code:
        by_code = [d for d in dn_lines if normalize_item_code(d.item_code) == po_code]
        if by_code:
            return by_code
    po_name = normalize_item_name(po_line.item_name)
    return [d for d in dn_lines if normalize_item_name(d.item_name) == po_name]
