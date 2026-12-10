"""Deterministic parsing, normalization, and PDF evidence grounding for extracted invoice fields."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from app.core.decimal_utils import (
    INTERMEDIATE_PRECISION,
    MAX_GST_RATE,
    MAX_QUANTITY,
    MAX_UNIT_PRICE,
    MIN_GST_RATE,
    FinancialValueError,
    normalize_invoice_number,
    parse_decimal,
    quantize_currency,
    quantize_qty_or_price,
)
from app.matching.contracts import (
    GroundingState,
    InvoiceLineInput,
    InvoiceMatchInput,
    TaxType,
)
from app.schemas.extraction import (
    EvidenceField,
    FieldGroundingRecord,
    GroundingEvaluation,
    PdfDocumentContent,
    PdfPageContent,
    RawExtractedLine,
    RawInvoiceExtractionPayload,
    ValidatedInvoiceHeader,
    ValidatedLineItem,
)

ValueKind = Literal["text", "code", "date", "money", "signed_money", "qty", "price", "rate"]

CURRENCY_TOKEN_RE = re.compile(r"(?:₹|rs\.?|inr)\s*", re.IGNORECASE)
DIGIT_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
SIGNED_NUMERIC_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s:(₹]))(?P<sign>[-+])\s*(?P<num>(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)"
)
UNSIGNED_NUMERIC_RE = re.compile(
    r"(?<![\dA-Za-z/\-])(?P<num>(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)"
)
WHOLE_TEXT_TOKEN_RE = re.compile(r"[a-z0-9]+|₹")
GSTIN_FORMAT_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
BUYER_CONTEXT_RE = re.compile(
    r"\b(?:bill\s*to|ship\s*to|recipient)\b|\bbuyer\b(?!\s*(?:po|order|ref))"
)
SUPPLIER_CONTEXT_RE = re.compile(
    r"\b(?:vendor|seller|bill\s*from|ship\s*from)\b|\bsupplier\b(?!\s*(?:invoice|inv|bill))"
)

DATE_PATTERNS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\b\d{1,2}-[A-Za-z]{3}-\d{4}\b"), ("%d-%b-%Y",)),
    (re.compile(r"\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}\b"), ("%d %b %Y", "%d %B %Y")),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), ("%Y-%m-%d",)),
    (re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b"), ("%d/%m/%Y",)),
    (re.compile(r"\b\d{1,2}-\d{1,2}-\d{4}\b"), ("%d-%m-%Y",)),
    (re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b"), ("%d.%m.%Y",)),
)


def normalize_ws_lower(text: str) -> str:
    """Normalize whitespace and case for deterministic quote matching."""
    return re.sub(r"\s+", " ", text.strip().lower())


def clean_numeric_string(raw: str) -> str:
    """Strip currency symbols, digit grouping commas, and trailing percent sign cleanly."""
    cleaned = CURRENCY_TOKEN_RE.sub("", raw.strip())
    cleaned = cleaned.rstrip("%").strip()
    cleaned = DIGIT_COMMA_RE.sub("", cleaned)
    return cleaned


def parse_extracted_decimal(
    raw: Optional[str],
    *,
    field_name: str,
    kind: Literal["money", "signed_money", "qty", "price", "rate"],
) -> tuple[Optional[Decimal], Optional[str]]:
    """Deterministically parse raw printed numeric text into bounded Decimal without float."""
    if raw is None or not raw.strip():
        return None, None
    cleaned = clean_numeric_string(raw)
    try:
        if kind == "money":
            dec = parse_decimal(cleaned, field_name=field_name, allow_negative=False)
            return quantize_currency(dec, field_name=field_name, allow_negative=False), None
        if kind == "signed_money":
            dec = parse_decimal(cleaned, field_name=field_name, allow_negative=True)
            return quantize_currency(dec, field_name=field_name, allow_negative=True), None
        if kind == "qty":
            dec = parse_decimal(cleaned, field_name=field_name, allow_negative=False, allow_zero=False)
            return quantize_qty_or_price(dec, field_name=field_name, max_value=MAX_QUANTITY, allow_zero=False), None
        if kind == "price":
            dec = parse_decimal(cleaned, field_name=field_name, allow_negative=False, allow_zero=True)
            return quantize_qty_or_price(dec, field_name=field_name, max_value=MAX_UNIT_PRICE, allow_zero=True), None
        # rate
        dec = parse_decimal(
            cleaned,
            field_name=field_name,
            allow_negative=False,
            min_value=MIN_GST_RATE,
            max_value=MAX_GST_RATE,
        )
        from decimal import ROUND_HALF_UP, localcontext

        with localcontext() as ctx:
            ctx.prec = INTERMEDIATE_PRECISION
            return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), None
    except FinancialValueError as exc:
        return None, str(exc)


def parse_flexible_date(raw: Optional[str]) -> tuple[Optional[date], Optional[str]]:
    """Parse explicit deterministic date formats without ambiguous guessing."""
    if raw is None or not raw.strip():
        return None, None
    text = re.sub(r"\s+", " ", raw.strip())
    for fmt in (
        "%Y-%m-%d",
        "%d-%b-%Y",
        "%d-%B-%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
    ):
        try:
            return datetime.strptime(text, fmt).date(), None
        except ValueError:
            continue
    return None, f"Unrecognized date format: {raw!r}."


def normalize_currency_code(raw: Optional[str]) -> Optional[str]:
    if raw is None or not raw.strip():
        return None
    token = raw.strip().upper()
    if token in {"INR", "RS", "RS.", "₹", "RUPEES", "INDIAN RUPEE"}:
        return "INR"
    return token


def _resolve_tax_type(
    raw_tax_type: Optional[str],
    cgst: Optional[Decimal],
    sgst: Optional[Decimal],
    igst: Optional[Decimal],
) -> TaxType:
    has_cgst_sgst = (cgst is not None and cgst > Decimal("0.00")) or (
        sgst is not None and sgst > Decimal("0.00")
    )
    has_igst = igst is not None and igst > Decimal("0.00")
    if has_cgst_sgst and has_igst:
        return "MIXED"
    if has_cgst_sgst:
        return "CGST+SGST"
    if has_igst:
        return "IGST"
    if raw_tax_type:
        upper = re.sub(r"\s+", "", raw_tax_type.upper())
        if upper in {"CGST+SGST", "CGST/SGST", "CGSTSGST"}:
            return "CGST+SGST"
        if upper == "IGST":
            return "IGST"
        if upper == "MIXED":
            return "MIXED"
    return "UNKNOWN"


def validate_and_normalize_extraction(
    payload: RawInvoiceExtractionPayload,
) -> tuple[ValidatedInvoiceHeader, tuple[ValidatedLineItem, ...]]:
    """Convert raw LLM strings into validated Decimal/date domain structures without float."""
    header_errors: list[str] = []

    inv_no_raw = payload.invoice_number.value.strip() if payload.invoice_number.value else None
    norm_inv_no: Optional[str] = None
    if inv_no_raw:
        try:
            norm_inv_no = normalize_invoice_number(inv_no_raw)
        except ValueError as exc:
            header_errors.append(f"invoice_number: {exc}")

    inv_date, inv_date_err = parse_flexible_date(payload.invoice_date.value)
    if inv_date_err:
        header_errors.append(f"invoice_date: {inv_date_err}")

    sup_date, sup_date_err = parse_flexible_date(payload.supply_date.value)
    if sup_date_err:
        header_errors.append(f"supply_date: {sup_date_err}")

    supplier_gstin = (
        re.sub(r"\s+", "", payload.supplier_gstin.value.strip().upper())
        if payload.supplier_gstin.value
        else None
    )
    if supplier_gstin and not GSTIN_FORMAT_RE.match(supplier_gstin):
        header_errors.append(f"supplier_gstin format invalid: {supplier_gstin!r}.")

    buyer_gstin = (
        re.sub(r"\s+", "", payload.buyer_gstin.value.strip().upper())
        if payload.buyer_gstin.value
        else None
    )
    if buyer_gstin and not GSTIN_FORMAT_RE.match(buyer_gstin):
        header_errors.append(f"buyer_gstin format invalid: {buyer_gstin!r}.")

    subtotal, err = parse_extracted_decimal(payload.subtotal.value, field_name="subtotal", kind="money")
    if err:
        header_errors.append(err)
    taxable_value, err = parse_extracted_decimal(
        payload.taxable_value.value, field_name="taxable_value", kind="money"
    )
    if err:
        header_errors.append(err)
    cgst_amount, err = parse_extracted_decimal(payload.cgst_amount.value, field_name="cgst_amount", kind="money")
    if err:
        header_errors.append(err)
    sgst_amount, err = parse_extracted_decimal(payload.sgst_amount.value, field_name="sgst_amount", kind="money")
    if err:
        header_errors.append(err)
    igst_amount, err = parse_extracted_decimal(payload.igst_amount.value, field_name="igst_amount", kind="money")
    if err:
        header_errors.append(err)
    round_off_amount, err = parse_extracted_decimal(
        payload.round_off_amount.value, field_name="round_off_amount", kind="signed_money"
    )
    if err:
        header_errors.append(err)
    grand_total, err = parse_extracted_decimal(payload.grand_total.value, field_name="grand_total", kind="money")
    if err:
        header_errors.append(err)

    currency_raw = payload.currency.value.strip() if payload.currency.value else None
    currency_norm = normalize_currency_code(currency_raw)
    if currency_norm and currency_norm != "INR":
        header_errors.append(f"Unsupported non-INR currency extracted: {currency_norm!r}.")

    validated_header = ValidatedInvoiceHeader(
        supplier_name_raw=payload.supplier_name.value.strip() if payload.supplier_name.value else None,
        supplier_gstin_raw=supplier_gstin,
        buyer_name_raw=payload.buyer_name.value.strip() if payload.buyer_name.value else None,
        buyer_gstin_raw=buyer_gstin,
        invoice_number_raw=inv_no_raw,
        normalized_invoice_number=norm_inv_no,
        invoice_date=inv_date,
        invoice_date_raw=payload.invoice_date.value.strip() if payload.invoice_date.value else None,
        supply_date=sup_date,
        po_ref_raw=payload.po_reference.value.strip() if payload.po_reference.value else None,
        place_of_supply=payload.place_of_supply.value.strip() if payload.place_of_supply.value else None,
        currency_raw=currency_raw,
        currency_normalized=currency_norm,
        tax_type=_resolve_tax_type(payload.tax_type.value, cgst_amount, sgst_amount, igst_amount),
        subtotal=subtotal,
        taxable_value=taxable_value,
        cgst_amount=cgst_amount,
        sgst_amount=sgst_amount,
        igst_amount=igst_amount,
        round_off_amount=round_off_amount,
        grand_total=grand_total,
        parse_errors=tuple(header_errors),
    )

    validated_lines: list[ValidatedLineItem] = []
    for ln in payload.lines:
        ln_errors: list[str] = []
        qty_kind: Literal["qty", "signed_money"] = "qty"
        qty, err = (
            (Decimal("1.0000"), None)
            if ln.line_type == "ROUND_OFF" and not (ln.quantity.value and ln.quantity.value.strip())
            else parse_extracted_decimal(ln.quantity.value, field_name=f"line[{ln.line_no}].qty", kind=qty_kind)
        )
        if err:
            ln_errors.append(err)

        price_kind: Literal["price", "signed_money"] = "signed_money" if ln.line_type == "ROUND_OFF" else "price"
        unit_price, err = parse_extracted_decimal(
            ln.unit_price.value, field_name=f"line[{ln.line_no}].unit_price", kind=price_kind
        )
        if err:
            ln_errors.append(err)

        discount_amount, err = parse_extracted_decimal(
            ln.discount_amount.value, field_name=f"line[{ln.line_no}].discount_amount", kind="money"
        )
        if err:
            ln_errors.append(err)

        tax_kind: Literal["money", "signed_money"] = "signed_money" if ln.line_type == "ROUND_OFF" else "money"
        taxable_amt, err = parse_extracted_decimal(
            ln.taxable_amount.value, field_name=f"line[{ln.line_no}].taxable_amount", kind=tax_kind
        )
        if err:
            ln_errors.append(err)

        gst_rate, err = parse_extracted_decimal(
            ln.gst_rate.value, field_name=f"line[{ln.line_no}].gst_rate", kind="rate"
        )
        if err:
            ln_errors.append(err)

        cgst_ln, err = parse_extracted_decimal(ln.cgst_amount.value, field_name=f"line[{ln.line_no}].cgst", kind="money")
        if err:
            ln_errors.append(err)
        sgst_ln, err = parse_extracted_decimal(ln.sgst_amount.value, field_name=f"line[{ln.line_no}].sgst", kind="money")
        if err:
            ln_errors.append(err)
        igst_ln, err = parse_extracted_decimal(ln.igst_amount.value, field_name=f"line[{ln.line_no}].igst", kind="money")
        if err:
            ln_errors.append(err)

        tax_amt, err = parse_extracted_decimal(
            ln.tax_amount.value, field_name=f"line[{ln.line_no}].tax_amount", kind="money"
        )
        if err:
            ln_errors.append(err)
        if tax_amt is None and any(x is not None for x in (cgst_ln, sgst_ln, igst_ln)):
            tax_amt = (cgst_ln or Decimal("0.00")) + (sgst_ln or Decimal("0.00")) + (igst_ln or Decimal("0.00"))

        line_total, err = parse_extracted_decimal(
            ln.line_total.value, field_name=f"line[{ln.line_no}].line_total", kind=tax_kind
        )
        if err:
            ln_errors.append(err)

        validated_lines.append(
            ValidatedLineItem(
                line_no=ln.line_no,
                line_type=ln.line_type,
                item_code=ln.item_code.value.strip() if ln.item_code.value else None,
                item_name=(ln.description.value.strip() if ln.description.value else ""),
                hsn_code=re.sub(r"\s+", "", ln.hsn_code.value.strip()) if ln.hsn_code.value else None,
                qty=qty,
                unit_price=unit_price,
                discount_amount=discount_amount,
                gst_rate=gst_rate,
                taxable_amount=taxable_amt,
                cgst_amount=cgst_ln,
                sgst_amount=sgst_ln,
                igst_amount=igst_ln,
                tax_amount=tax_amt,
                line_total=line_total,
                is_explicit_round_off_label=ln.is_explicit_round_off_label,
                parse_errors=tuple(ln_errors),
            )
        )

    return validated_header, tuple(validated_lines)


@dataclass(frozen=True)
class _QuoteLocation:
    """Precise location of a matched supporting quote on a PDF page."""

    matched_text: str
    preceding_lines: tuple[str, ...]
    following_lines: tuple[str, ...]
    line_span: Optional[tuple[int, int]] = None
    table_pos: Optional[tuple[int, int]] = None


def _line_span_for_tokens(norm_lines: list[str], quote_text: str) -> Optional[tuple[int, int]]:
    """Find tight contiguous line span covering tokens of a matched table cell."""
    tokens = WHOLE_TEXT_TOKEN_RE.findall(normalize_ws_lower(quote_text))
    if not tokens:
        return None
    for idx in range(len(norm_lines)):
        for width in (1, 2, 3):
            end = min(len(norm_lines) - 1, idx + width - 1)
            chunk_tokens = WHOLE_TEXT_TOKEN_RE.findall(" ".join(norm_lines[idx : end + 1]))
            pos = 0
            found_all = True
            for tok in tokens:
                try:
                    pos = chunk_tokens.index(tok, pos) + 1
                except ValueError:
                    found_all = False
                    break
            if found_all:
                return (idx, end)
    return None


def _locate_quote_on_page(
    page: PdfPageContent,
    quote: str,
    *,
    lookback_lines: int = 1,
    allow_table_match: bool = True,
) -> Optional[_QuoteLocation]:
    """Locate quote on the page strictly via single line, 2-line wrap, or extracted table row."""
    norm_quote = normalize_ws_lower(quote)
    if not norm_quote:
        return None

    lines = page.normalized_text.splitlines()
    norm_lines = [normalize_ws_lower(ln) for ln in lines]

    for idx, nln in enumerate(norm_lines):
        if norm_quote in nln:
            start = max(0, idx - lookback_lines)
            return _QuoteLocation(
                matched_text=nln,
                preceding_lines=tuple(norm_lines[start:idx]),
                following_lines=tuple(norm_lines[idx + 1 : idx + 2]),
                line_span=(idx, idx),
            )

    # Strict 2-line or 3-line exact contiguous wrap tolerance (no arbitrary word skipping)
    for width in (2, 3):
        for idx in range(len(norm_lines) - width + 1):
            joined = " ".join(norm_lines[idx : idx + width])
            if norm_quote in joined:
                start = max(0, idx - lookback_lines)
                return _QuoteLocation(
                    matched_text=joined,
                    preceding_lines=tuple(norm_lines[start:idx]),
                    following_lines=tuple(norm_lines[idx + width : idx + width + 1]),
                    line_span=(idx, idx + width - 1),
                )

    # Extracted table match (handles wrapped multi-line cells cleanly without stitching arbitrary rows)
    if allow_table_match:
        for t_idx, table in enumerate(page.tables):
            for r_idx, row in enumerate(table):
                prev_row = tuple(
                    normalize_ws_lower(" ".join(table[p]))
                    for p in range(max(0, r_idx - lookback_lines), r_idx)
                )
                for cell in row:
                    norm_cell = normalize_ws_lower(cell)
                    if norm_quote in norm_cell:
                        inferred_span = _line_span_for_tokens(norm_lines, cell)
                        return _QuoteLocation(
                            matched_text=norm_cell,
                            preceding_lines=prev_row,
                            following_lines=(),
                            line_span=inferred_span,
                            table_pos=(t_idx, r_idx),
                        )
                row_joined = normalize_ws_lower(" ".join(row))
                if norm_quote in row_joined:
                    inferred_span = _line_span_for_tokens(norm_lines, row_joined)
                    return _QuoteLocation(
                        matched_text=row_joined,
                        preceding_lines=prev_row,
                        following_lines=(),
                        line_span=inferred_span,
                        table_pos=(t_idx, r_idx),
                    )

    return None


def _extract_decimals_from_text(text: str) -> list[Decimal]:
    """Extract numeric amounts without turning hyphenated dates/codes into negative numbers."""
    # Ignore explicit date substrings when scanning for signed/unsigned numeric tokens
    masked = text
    for pattern, _ in DATE_PATTERNS:
        masked = pattern.sub(lambda m: " " * len(m.group(0)), masked)

    decimals: list[Decimal] = []
    consumed_spans: list[tuple[int, int]] = []

    for match in SIGNED_NUMERIC_RE.finditer(masked):
        sign = match.group("sign")
        num = match.group("num").replace(",", "")
        try:
            decimals.append(Decimal(f"{sign}{num}"))
            consumed_spans.append(match.span())
        except Exception:
            continue

    for match in UNSIGNED_NUMERIC_RE.finditer(masked):
        start, end = match.span()
        if any(cs <= start and end <= ce for cs, ce in consumed_spans):
            continue
        num = match.group("num").replace(",", "")
        try:
            decimals.append(Decimal(num))
        except Exception:
            continue

    return decimals


def _extract_dates_from_text(text: str) -> list[date]:
    found: list[date] = []
    for pattern, fmts in DATE_PATTERNS:
        for m in pattern.finditer(text):
            raw_part = re.sub(r"\s+", " ", m.group(0))
            for fmt in fmts:
                try:
                    found.append(datetime.strptime(raw_part, fmt).date())
                    break
                except ValueError:
                    continue
    return found


def _value_supported_by_quote(value: str, quote: str, kind: ValueKind) -> bool:
    """Confirm that the extracted value actually matches what the supporting quote says."""
    norm_quote = normalize_ws_lower(quote)
    if kind in {"money", "signed_money", "qty", "price", "rate"}:
        dec_kind: Literal["money", "signed_money", "qty", "price", "rate"] = kind
        target_dec, err = parse_extracted_decimal(value, field_name="value", kind=dec_kind)
        if err or target_dec is None:
            return False
        quote_decimals = _extract_decimals_from_text(norm_quote)
        return any(qd == target_dec for qd in quote_decimals)

    if kind == "date":
        parsed_val, err = parse_flexible_date(value)
        if not err and parsed_val is not None:
            quote_dates = _extract_dates_from_text(quote)
            if any(qd == parsed_val for qd in quote_dates):
                return True
        return normalize_ws_lower(value) in norm_quote

    if kind == "code":
        # Boundary-aware exact code match: reject partial invoice numbers / partial HSN inside longer IDs
        norm_val = re.sub(r"\s+", "", value.strip().lower())
        if not norm_val:
            return False
        # Build regex matching exact identifier allowing optional spaces around '/' or '-'
        parts = [re.escape(part) for part in re.split(r"([/\-])", norm_val) if part]
        escaped_pattern = r"\s*".join(parts)
        boundary_re = re.compile(rf"(?<![a-z0-9/\-]){escaped_pattern}(?![a-z0-9/\-])")
        return boundary_re.search(norm_quote) is not None

    # text: normalized whole-token ordered match (rejects substring hits inside unrelated words)
    val_tokens = WHOLE_TEXT_TOKEN_RE.findall(normalize_ws_lower(value))
    quote_tokens = WHOLE_TEXT_TOKEN_RE.findall(norm_quote)
    if not val_tokens or not quote_tokens:
        return False
    pos = 0
    for tok in val_tokens:
        try:
            pos = quote_tokens.index(tok, pos) + 1
        except ValueError:
            return False
    return True


def _resolve_gstin_entity_role(
    location: _QuoteLocation,
    quote: str,
    *,
    supplier_name: str,
    buyer_name: str,
) -> Literal["supplier", "buyer", "ambiguous", "none"]:
    """Determine which party block owns a quoted GSTIN by scanning preceding lines top-to-bottom."""
    last_role: Literal["supplier", "buyer", "ambiguous", "none"] = "none"
    q_lower = normalize_ws_lower(quote)
    lines_to_scan = [*location.preceding_lines, location.matched_text, q_lower]

    for ln in lines_to_scan:
        if not ln:
            continue
        has_buyer = bool(BUYER_CONTEXT_RE.search(ln)) or (bool(buyer_name) and buyer_name in ln)
        has_supplier = bool(SUPPLIER_CONTEXT_RE.search(ln)) or (bool(supplier_name) and supplier_name in ln)
        if has_buyer and has_supplier:
            last_role = "ambiguous"
        elif has_buyer:
            last_role = "buyer"
        elif has_supplier:
            last_role = "supplier"

    return last_role


def _check_label_proximity(
    field_path: str,
    quote: str,
    location: _QuoteLocation,
    page: PdfPageContent,
    *,
    payload: RawInvoiceExtractionPayload,
) -> tuple[bool, Optional[str]]:
    """Enforce strict quote-level label & preceding-entity attribution checks."""
    q_lower = normalize_ws_lower(quote)
    preceding_lower = " | ".join(location.preceding_lines)

    if field_path == "header.invoice_number":
        has_inv_label = any(
            lbl in q_lower
            for lbl in ("invoice no", "inv no", "invoice #", "inv #", "bill no", "invoice number")
        )
        only_po_or_dn = (
            ("po no" in q_lower or "buyer po" in q_lower or "dn no" in q_lower or "delivery note" in q_lower)
            and "invoice" not in q_lower
        )
        if only_po_or_dn or not has_inv_label:
            return False, "Invoice number supporting_quote itself lacks an invoice-number label or points to a PO/DN reference."
        inv_matches = re.findall(
            r"(?:supplier\s+)?(?:invoice|inv|bill)\s*(?:no|number|#)\s*[:\-]?\s*([a-z0-9/\-]+)",
            page.normalized_text,
            re.I,
        )
        distinct_norm = {re.sub(r"\s+", "", m.upper()) for m in inv_matches}
        if len(distinct_norm) > 1:
            return False, f"Multiple conflicting invoice numbers found on page: {sorted(distinct_norm)}."
        return True, None

    if field_path == "header.invoice_date":
        if "due date" in q_lower and "invoice date" not in q_lower:
            return False, "Quote references due date rather than invoice date."
        if ("po date" in q_lower or "delivery date" in q_lower) and "invoice date" not in q_lower:
            return False, "Quote references PO/delivery date rather than invoice date."
        has_date_label = any(
            lbl in q_lower
            for lbl in ("invoice date", "inv date", "bill date", "dated", "date:")
        )
        if not has_date_label:
            return False, "Invoice date supporting_quote lacks an explicit invoice-date label."
        return True, None

    if field_path == "header.supply_date":
        if ("due date" in q_lower or "po date" in q_lower) and "supply" not in q_lower:
            return False, "Supply date quote points to due date or PO date."
        has_supply_lbl = any(
            lbl in q_lower
            for lbl in ("supply date", "date of supply", "dispatch date", "challan date", "invoice date", "dated")
        )
        if not has_supply_lbl:
            return False, "Supply date supporting_quote lacks an explicit supply/invoice date label."
        return True, None

    if field_path in {"header.supplier_gstin", "header.buyer_gstin"}:
        role_label = "Supplier" if field_path == "header.supplier_gstin" else "Buyer"
        if "gstin" not in q_lower:
            return False, f"{role_label} GSTIN supporting_quote lacks GSTIN label."
        if (
            payload.supplier_gstin.value
            and payload.buyer_gstin.value
            and re.sub(r"\s+", "", payload.supplier_gstin.value.upper())
            == re.sub(r"\s+", "", payload.buyer_gstin.value.upper())
        ):
            return False, "Supplier GSTIN and Buyer GSTIN are identical (ambiguous attribution)."

        supplier_name = normalize_ws_lower(payload.supplier_name.value or "")
        buyer_name = normalize_ws_lower(payload.buyer_name.value or "")
        inferred_role = _resolve_gstin_entity_role(
            location,
            quote,
            supplier_name=supplier_name,
            buyer_name=buyer_name,
        )
        expected_role = "supplier" if field_path == "header.supplier_gstin" else "buyer"
        if inferred_role != expected_role:
            return (
                False,
                f"{role_label} GSTIN attribution failed (detected block role: {inferred_role!r}).",
            )
        return True, None

    if field_path == "header.grand_total":
        has_total_cue = any(
            lbl in q_lower for lbl in ("grand total", "invoice total", "net payable", "amount payable", "total (inr)", "total payable")
        )
        if not has_total_cue or "taxable" in q_lower or "sub total" in q_lower or "subtotal" in q_lower:
            return False, "Grand total supporting_quote does not unambiguously reference Grand Total / Payable amount."
        return True, None

    if field_path == "header.taxable_value":
        if "grand total" in q_lower:
            return False, "Taxable value quote points to Grand Total."
        if not any(lbl in q_lower for lbl in ("taxable value", "total taxable", "sub total", "subtotal", "assessable value", "total before tax")):
            return False, "Taxable value supporting_quote itself lacks an explicit taxable-value/subtotal summary label."
        return True, None

    if field_path == "header.subtotal":
        if "grand total" in q_lower:
            return False, "Subtotal quote points to Grand Total."
        if not any(lbl in q_lower for lbl in ("sub total", "subtotal", "taxable value", "total before tax")):
            return False, "Subtotal supporting_quote lacks an explicit subtotal label."
        return True, None

    if field_path == "header.cgst_amount":
        ok = "cgst" in q_lower
        return ok, None if ok else "CGST supporting_quote itself lacks CGST label."

    if field_path == "header.sgst_amount":
        ok = "sgst" in q_lower
        return ok, None if ok else "SGST supporting_quote itself lacks SGST label."

    if field_path == "header.igst_amount":
        ok = "igst" in q_lower
        return ok, None if ok else "IGST supporting_quote itself lacks IGST label."

    if field_path == "header.round_off_amount":
        ok = "round" in q_lower
        return ok, None if ok else "Round-off supporting_quote itself lacks rounding label."

    if field_path == "header.po_reference":
        ok = any(lbl in q_lower for lbl in ("po no", "po ref", "purchase order", "buyer po", "po:"))
        return ok, None if ok else "PO reference supporting_quote itself lacks PO label."

    return True, None


def _ground_single_field(
    *,
    field_path: str,
    field: EvidenceField,
    kind: ValueKind,
    is_critical: bool,
    document: PdfDocumentContent,
    payload: RawInvoiceExtractionPayload,
    fallback_page: Optional[int] = None,
    fallback_quote: Optional[str] = None,
    allow_table_match: bool = True,
) -> tuple[FieldGroundingRecord, Optional[_QuoteLocation]]:
    raw_val = field.value.strip() if field.value is not None else ""
    conf = Decimal(str(round(field.confidence, 4))) if field.confidence is not None else None

    if not raw_val:
        return (
            FieldGroundingRecord(
                field_path=field_path,
                extracted_value=None,
                page_number=field.page_number,
                supporting_quote=field.supporting_quote,
                grounding_status="Missing",
                label_proximity_passed=None,
                confidence_score=conf,
                failure_reason="Field missing in extraction output." if is_critical else None,
                is_critical=is_critical,
            ),
            None,
        )

    page_no = field.page_number or fallback_page
    quote = (field.supporting_quote or "").strip() or (fallback_quote or "").strip()

    if page_no is None or page_no < 1 or page_no > document.page_count:
        return (
            FieldGroundingRecord(
                field_path=field_path,
                extracted_value=raw_val,
                page_number=page_no,
                supporting_quote=quote or None,
                grounding_status="Failed",
                label_proximity_passed=False,
                confidence_score=conf,
                failure_reason="Missing or out-of-range page_number for extracted field.",
                is_critical=is_critical,
            ),
            None,
        )

    if not quote:
        return (
            FieldGroundingRecord(
                field_path=field_path,
                extracted_value=raw_val,
                page_number=page_no,
                supporting_quote=None,
                grounding_status="Failed",
                label_proximity_passed=False,
                confidence_score=conf,
                failure_reason="Missing supporting_quote for extracted field.",
                is_critical=is_critical,
            ),
            None,
        )

    page = document.pages[page_no - 1]
    lookback = 4 if field_path in {"header.buyer_gstin", "header.supplier_gstin"} else 1
    location = _locate_quote_on_page(
        page,
        quote,
        lookback_lines=lookback,
        allow_table_match=allow_table_match,
    )
    if location is None:
        return (
            FieldGroundingRecord(
                field_path=field_path,
                extracted_value=raw_val,
                page_number=page_no,
                supporting_quote=quote,
                grounding_status="Failed",
                label_proximity_passed=False,
                confidence_score=conf,
                failure_reason=f"Supporting quote not found on PDF page {page_no}.",
                is_critical=is_critical,
            ),
            None,
        )

    if not _value_supported_by_quote(raw_val, quote, kind):
        return (
            FieldGroundingRecord(
                field_path=field_path,
                extracted_value=raw_val,
                page_number=page_no,
                supporting_quote=quote,
                grounding_status="Failed",
                label_proximity_passed=False,
                confidence_score=conf,
                failure_reason="Extracted value is not supported by its quoted text.",
                is_critical=is_critical,
            ),
            location,
        )

    proximity_ok, prox_reason = _check_label_proximity(
        field_path, quote, location, page, payload=payload
    )
    if not proximity_ok:
        return (
            FieldGroundingRecord(
                field_path=field_path,
                extracted_value=raw_val,
                page_number=page_no,
                supporting_quote=quote,
                grounding_status="Failed",
                label_proximity_passed=False,
                confidence_score=conf,
                failure_reason=prox_reason,
                is_critical=is_critical,
            ),
            location,
        )

    return (
        FieldGroundingRecord(
            field_path=field_path,
            extracted_value=raw_val,
            page_number=page_no,
            supporting_quote=quote,
            grounding_status="Verified",
            label_proximity_passed=True,
            confidence_score=conf,
            failure_reason=None,
            is_critical=is_critical,
        ),
        location,
    )


def verify_extraction_grounding(
    document: PdfDocumentContent,
    payload: RawInvoiceExtractionPayload,
    header: ValidatedInvoiceHeader,
) -> GroundingEvaluation:
    """Deterministically verify page numbers, verbatim quotes, value alignment, and label proximity."""
    records: list[FieldGroundingRecord] = []

    has_cgst_sgst = header.tax_type in {"CGST+SGST", "MIXED"}
    has_igst = header.tax_type in {"IGST", "MIXED"}

    header_specs: list[tuple[str, EvidenceField, ValueKind, bool]] = [
        ("header.supplier_name", payload.supplier_name, "text", True),
        ("header.supplier_gstin", payload.supplier_gstin, "code", True),
        ("header.buyer_name", payload.buyer_name, "text", False),
        ("header.buyer_gstin", payload.buyer_gstin, "code", False),
        ("header.invoice_number", payload.invoice_number, "code", True),
        ("header.invoice_date", payload.invoice_date, "date", True),
        ("header.supply_date", payload.supply_date, "date", bool(payload.supply_date.value)),
        ("header.po_reference", payload.po_reference, "code", False),
        ("header.place_of_supply", payload.place_of_supply, "text", False),
        ("header.currency", payload.currency, "text", False),
        ("header.subtotal", payload.subtotal, "money", bool(payload.subtotal.value)),
        ("header.taxable_value", payload.taxable_value, "money", True),
        ("header.cgst_amount", payload.cgst_amount, "money", has_cgst_sgst or bool(payload.cgst_amount.value)),
        ("header.sgst_amount", payload.sgst_amount, "money", has_cgst_sgst or bool(payload.sgst_amount.value)),
        ("header.igst_amount", payload.igst_amount, "money", has_igst or bool(payload.igst_amount.value)),
        ("header.round_off_amount", payload.round_off_amount, "signed_money", bool(payload.round_off_amount.value)),
        ("header.grand_total", payload.grand_total, "money", True),
    ]

    for fpath, ef, kind, required_critical in header_specs:
        # Any populated field (even optional) whose evidence fails is critical -> Needs Review
        is_crit = required_critical or bool(ef.value and ef.value.strip())
        # Keep non-line header checks strictly against line text / own block without unrelated table stitching
        allow_tbl = fpath in {"header.supplier_gstin", "header.buyer_gstin", "header.supplier_name", "header.buyer_name"}
        rec, _loc = _ground_single_field(
            field_path=fpath,
            field=ef,
            kind=kind,
            is_critical=is_crit,
            document=document,
            payload=payload,
            allow_table_match=allow_tbl,
        )
        records.append(rec)

    if not payload.lines:
        records.append(
            FieldGroundingRecord(
                field_path="lines",
                extracted_value=None,
                grounding_status="Missing",
                failure_reason="No invoice lines were extracted.",
                is_critical=True,
            )
        )
    else:
        for ln in payload.lines:
            _verify_line_grounding(ln, document=document, payload=payload, out_records=records)

    field_statuses = {r.field_path: r.grounding_status for r in records}
    reasons: list[str] = []
    for r in records:
        if r.is_critical and r.grounding_status in {"Failed", "Missing"}:
            reasons.append(f"{r.field_path} ({r.grounding_status}): {r.failure_reason or 'unverified'}")

    verified_count = sum(1 for r in records if r.grounding_status == "Verified")
    failed_count = sum(1 for r in records if r.grounding_status == "Failed")
    missing_count = sum(1 for r in records if r.grounding_status == "Missing")

    return GroundingEvaluation(
        records=tuple(records),
        field_statuses=field_statuses,
        has_ungrounded_critical_fields=len(reasons) > 0,
        needs_review_reasons=tuple(reasons),
        verified_count=verified_count,
        failed_count=failed_count,
        missing_count=missing_count,
    )


def _spans_overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def _verify_line_grounding(
    ln: RawExtractedLine,
    *,
    document: PdfDocumentContent,
    payload: RawInvoiceExtractionPayload,
    out_records: list[FieldGroundingRecord],
) -> None:
    prefix = f"lines[{ln.line_no}]"
    is_round_off = ln.line_type == "ROUND_OFF"
    has_split_taxes = any(
        bool(f.value and f.value.strip())
        for f in (ln.cgst_amount, ln.sgst_amount, ln.igst_amount)
    )
    tax_amt_critical = (ln.line_type == "ITEM" and not has_split_taxes) or bool(
        ln.tax_amount.value and ln.tax_amount.value.strip()
    )

    line_specs: list[tuple[str, EvidenceField, ValueKind, bool]] = [
        (f"{prefix}.description", ln.description, "text", True),
        (f"{prefix}.item_code", ln.item_code, "code", bool(ln.item_code.value)),
        (f"{prefix}.hsn_code", ln.hsn_code, "code", bool(ln.hsn_code.value)),
        (f"{prefix}.qty", ln.quantity, "qty", (not is_round_off) or bool(ln.quantity.value)),
        (
            f"{prefix}.unit_price",
            ln.unit_price,
            "signed_money" if is_round_off else "price",
            (not is_round_off) or bool(ln.unit_price.value),
        ),
        (f"{prefix}.discount_amount", ln.discount_amount, "money", bool(ln.discount_amount.value)),
        (
            f"{prefix}.taxable_amount",
            ln.taxable_amount,
            "signed_money" if is_round_off else "money",
            (not is_round_off) or bool(ln.taxable_amount.value),
        ),
        (f"{prefix}.gst_rate", ln.gst_rate, "rate", (ln.line_type == "ITEM") or bool(ln.gst_rate.value)),
        (f"{prefix}.cgst_amount", ln.cgst_amount, "money", bool(ln.cgst_amount.value)),
        (f"{prefix}.sgst_amount", ln.sgst_amount, "money", bool(ln.sgst_amount.value)),
        (f"{prefix}.igst_amount", ln.igst_amount, "money", bool(ln.igst_amount.value)),
        (f"{prefix}.tax_amount", ln.tax_amount, "money", tax_amt_critical),
        (
            f"{prefix}.line_total",
            ln.line_total,
            "signed_money" if is_round_off else "money",
            True,
        ),
    ]

    kind_by_path = {fpath: kind for fpath, _, kind, _ in line_specs}
    line_records: list[FieldGroundingRecord] = []
    locations: list[Optional[_QuoteLocation]] = []

    for fpath, ef, kind, crit in line_specs:
        if fpath.endswith((".cgst_amount", ".sgst_amount", ".igst_amount", ".discount_amount", ".item_code")) and not (
            ef.value and ef.value.strip()
        ):
            continue
        rec, loc = _ground_single_field(
            field_path=fpath,
            field=ef,
            kind=kind,
            is_critical=crit,
            document=document,
            payload=payload,
            fallback_page=ln.row_page_number,
            fallback_quote=ln.row_quote,
            allow_table_match=True,
        )
        line_records.append(rec)
        locations.append(loc)

    # Row coherence check 1: critical populated fields must reside on the same page
    row_pages = {r.page_number for r in line_records if r.page_number is not None and r.extracted_value}
    if len(row_pages) > 1:
        for idx, rec in enumerate(line_records):
            if rec.is_critical and rec.grounding_status == "Verified":
                line_records[idx] = rec.model_copy(
                    update={
                        "grounding_status": "Failed",
                        "label_proximity_passed": False,
                        "failure_reason": "Line fields span inconsistent PDF page numbers.",
                    }
                )

    # Row coherence check 2: if row_quote is given, verify it exists on row_page_number
    # and contains the critical numeric/text values extracted for this line.
    if ln.row_quote and ln.row_page_number and 1 <= ln.row_page_number <= document.page_count:
        row_page = document.pages[ln.row_page_number - 1]
        row_loc = _locate_quote_on_page(row_page, ln.row_quote, allow_table_match=True)
        for idx, rec in enumerate(line_records):
            if rec.grounding_status == "Verified" and rec.extracted_value:
                kind = kind_by_path[rec.field_path]
                if (row_loc is None) or (not _value_supported_by_quote(rec.extracted_value, ln.row_quote, kind)):
                    line_records[idx] = rec.model_copy(
                        update={
                            "grounding_status": "Failed",
                            "label_proximity_passed": False,
                            "failure_reason": "Line field does not co-occur within the line's row_quote.",
                        }
                    )

    # Row coherence check 3 (ALWAYS enforced, even when row_quote is omitted):
    # All verified fields on this line must map to the same table row or overlapping page line span.
    verified_indices = [i for i, r in enumerate(line_records) if r.grounding_status == "Verified"]
    verified_table_positions = {
        locations[i].table_pos
        for i in verified_indices
        if locations[i] is not None and locations[i].table_pos is not None  # type: ignore[union-attr]
    }
    verified_spans = [
        locations[i].line_span  # type: ignore[union-attr]
        for i in verified_indices
        if locations[i] is not None and locations[i].line_span is not None  # type: ignore[union-attr]
    ]

    row_incoherent = False
    if len(verified_table_positions) > 1:
        row_incoherent = True
    elif verified_spans:
        # Check pairwise overlap: every verified field's line span must overlap all other verified fields
        for s_idx, span_a in enumerate(verified_spans):
            if any(not _spans_overlap(span_a, span_b) for span_b in verified_spans[s_idx + 1 :]):
                row_incoherent = True
                break

    if row_incoherent:
        for idx in verified_indices:
            rec = line_records[idx]
            line_records[idx] = rec.model_copy(
                update={
                    "grounding_status": "Failed",
                    "label_proximity_passed": False,
                    "failure_reason": "Line fields match different rows on the PDF page.",
                }
            )

    out_records.extend(line_records)


def build_invoice_match_input(
    *,
    invoice_id: Optional[int],
    file_sha256: str,
    header: ValidatedInvoiceHeader,
    lines: tuple[ValidatedLineItem, ...],
    grounding: GroundingEvaluation,
    has_validation_review: bool = False,
) -> InvoiceMatchInput:
    """Bridge validated and grounded Stage 4 extraction output into Stage 3 InvoiceMatchInput."""
    match_lines: list[InvoiceLineInput] = []
    has_unsupported_discount = False
    for ln in lines:
        if ln.discount_amount is not None and ln.discount_amount > Decimal("0.00"):
            has_unsupported_discount = True
        match_lines.append(
            InvoiceLineInput(
                line_no=ln.line_no,
                line_type=ln.line_type,
                item_code=ln.item_code,
                item_name=ln.item_name,
                hsn_code=ln.hsn_code,
                qty=ln.qty if ln.qty is not None else Decimal("0"),
                unit_price=ln.unit_price if ln.unit_price is not None else Decimal("0"),
                gst_rate=ln.gst_rate if ln.gst_rate is not None else Decimal("0"),
                taxable_amount=ln.taxable_amount if ln.taxable_amount is not None else Decimal("0.00"),
                tax_amount=ln.tax_amount if ln.tax_amount is not None else Decimal("0.00"),
                line_total=ln.line_total if ln.line_total is not None else Decimal("0.00"),
                is_explicit_round_off_label=ln.is_explicit_round_off_label,
            )
        )

    parse_problem = bool(header.parse_errors) or any(bool(ln.parse_errors) for ln in lines)
    needs_review_flag = (
        grounding.has_ungrounded_critical_fields
        or has_validation_review
        or parse_problem
        or has_unsupported_discount
    )

    return InvoiceMatchInput(
        invoice_id=invoice_id,
        file_sha256=file_sha256,
        invoice_number_raw=header.invoice_number_raw,
        invoice_date=header.invoice_date,
        supply_date=header.supply_date,
        payment_date=None,
        po_ref_raw=header.po_ref_raw,
        supplier_name_raw=header.supplier_name_raw,
        supplier_gstin_raw=header.supplier_gstin_raw,
        buyer_gstin_raw=header.buyer_gstin_raw,
        place_of_supply=header.place_of_supply,
        tax_type=header.tax_type,
        taxable_value=header.taxable_value,
        cgst_amount=header.cgst_amount,
        sgst_amount=header.sgst_amount,
        igst_amount=header.igst_amount,
        round_off_amount=header.round_off_amount,
        grand_total=header.grand_total,
        lines=tuple(match_lines),
        extraction_succeeded=True,
        extraction_error=None,
        has_ungrounded_critical_fields=needs_review_flag,
        field_grounding_statuses=dict(grounding.field_statuses),
    )
