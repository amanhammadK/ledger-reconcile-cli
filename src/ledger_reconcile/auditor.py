"""Exact-Decimal invoice auditing engine.

Detects:
- Line-item quantity * unit_price arithmetic mismatches
- Subtotal mismatches against line-item sums
- Line-level and invoice-level tax calculation errors
- Grand total mismatches (subtotal - discount + tax != total)
- Non-positive invoice totals
- Missing purchase order (PO) references
- Exact duplicate invoice numbers
- Fuzzy-duplicate vendor + amount + date bills
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from .matching import normalize_identifier, vendor_similarity
from .models import AuditConfig, AuditFinding, FindingCode, Invoice, Severity
from .money import decimal_str, quantize_money


def audit_invoices(
    invoices: Sequence[Invoice],
    config: AuditConfig | None = None,
) -> list[AuditFinding]:
    """Run all exact-Decimal invoice integrity and duplicate checks."""
    cfg = config or AuditConfig()
    findings: list[AuditFinding] = []

    for invoice in invoices:
        findings.extend(_audit_single_invoice(invoice, cfg))

    findings.extend(_detect_exact_duplicate_numbers(invoices))
    findings.extend(_detect_fuzzy_duplicate_bills(invoices, cfg))
    return findings


def _audit_single_invoice(invoice: Invoice, cfg: AuditConfig) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    tol = cfg.arithmetic_tolerance

    if invoice.total <= Decimal("0"):
        findings.append(
            AuditFinding(
                code=FindingCode.NEGATIVE_OR_ZERO_AMOUNT,
                severity=Severity.WARNING,
                invoice_id=invoice.invoice_id,
                actual=invoice.total,
                message=(
                    f"Invoice {invoice.invoice_id} ({invoice.vendor}) has non-positive "
                    f"total {decimal_str(invoice.total)} {invoice.currency}"
                ),
            )
        )

    if (
        cfg.require_po
        and invoice.total >= cfg.po_required_threshold
        and (invoice.po_number is None or not invoice.po_number.strip())
    ):
        findings.append(
            AuditFinding(
                code=FindingCode.MISSING_PO_REFERENCE,
                severity=Severity.WARNING,
                invoice_id=invoice.invoice_id,
                actual=invoice.total,
                message=(
                    f"Invoice {invoice.invoice_id} ({invoice.vendor}, "
                    f"{decimal_str(invoice.total)} {invoice.currency}) "
                    "is missing a PO reference"
                ),
            )
        )

    computed_subtotal: Decimal | None = None
    computed_line_tax_sum = Decimal("0")
    has_line_tax = False

    if invoice.line_items:
        running_subtotal = Decimal("0")
        for idx, item in enumerate(invoice.line_items, start=1):
            expected_line = quantize_money(item.quantity * item.unit_price)
            running_subtotal += expected_line

            if item.line_total is not None:
                diff = item.line_total - expected_line
                if abs(diff) > tol:
                    findings.append(
                        AuditFinding(
                            code=FindingCode.LINE_TOTAL_MISMATCH,
                            severity=Severity.ERROR,
                            invoice_id=invoice.invoice_id,
                            expected=expected_line,
                            actual=item.line_total,
                            difference=diff,
                            message=(
                                f"Invoice {invoice.invoice_id} line {idx} ({item.description!r}): "
                                f"expected {decimal_str(expected_line)} "
                                f"({item.quantity} * {decimal_str(item.unit_price)}), "
                                f"got {decimal_str(item.line_total)} "
                                f"(diff {decimal_str(diff)})"
                            ),
                            details={"line_index": idx, "description": item.description},
                        )
                    )

            if item.tax_rate is not None and item.tax_amount is not None:
                expected_line_tax = quantize_money(expected_line * item.tax_rate)
                tax_diff = item.tax_amount - expected_line_tax
                if abs(tax_diff) > tol:
                    findings.append(
                        AuditFinding(
                            code=FindingCode.TAX_MISMATCH,
                            severity=Severity.ERROR,
                            invoice_id=invoice.invoice_id,
                            expected=expected_line_tax,
                            actual=item.tax_amount,
                            difference=tax_diff,
                            message=(
                                f"Invoice {invoice.invoice_id} line {idx} ({item.description!r}) "
                                f"tax mismatch: expected {decimal_str(expected_line_tax)} at "
                                f"{item.tax_rate * Decimal('100')}%, "
                                f"got {decimal_str(item.tax_amount)}"
                            ),
                            details={"line_index": idx, "description": item.description},
                        )
                    )
                computed_line_tax_sum += expected_line_tax
                has_line_tax = True
            elif item.tax_amount is not None:
                computed_line_tax_sum += item.tax_amount
                has_line_tax = True
            elif item.tax_rate is not None:
                computed_line_tax_sum += quantize_money(expected_line * item.tax_rate)
                has_line_tax = True

        computed_subtotal = quantize_money(running_subtotal)

        if invoice.subtotal is not None:
            sub_diff = invoice.subtotal - computed_subtotal
            if abs(sub_diff) > tol:
                findings.append(
                    AuditFinding(
                        code=FindingCode.SUBTOTAL_MISMATCH,
                        severity=Severity.ERROR,
                        invoice_id=invoice.invoice_id,
                        expected=computed_subtotal,
                        actual=invoice.subtotal,
                        difference=sub_diff,
                        message=(
                            f"Invoice {invoice.invoice_id} subtotal mismatch: line items sum to "
                            f"{decimal_str(computed_subtotal)}, stated subtotal is "
                            f"{decimal_str(invoice.subtotal)} (diff {decimal_str(sub_diff)})"
                        ),
                    )
                )

    effective_subtotal = computed_subtotal if computed_subtotal is not None else invoice.subtotal

    expected_tax: Decimal | None = None
    if invoice.tax_rate is not None and effective_subtotal is not None:
        taxable_base = effective_subtotal - invoice.discount
        expected_tax = quantize_money(taxable_base * invoice.tax_rate)
        if invoice.tax_total is not None:
            tax_diff = invoice.tax_total - expected_tax
            if abs(tax_diff) > tol:
                findings.append(
                    AuditFinding(
                        code=FindingCode.TAX_MISMATCH,
                        severity=Severity.ERROR,
                        invoice_id=invoice.invoice_id,
                        expected=expected_tax,
                        actual=invoice.tax_total,
                        difference=tax_diff,
                        message=(
                            f"Invoice {invoice.invoice_id} tax mismatch: expected "
                            f"{decimal_str(expected_tax)} ({invoice.tax_rate * Decimal('100')}% "
                            f"of {decimal_str(taxable_base)}), got "
                            f"{decimal_str(invoice.tax_total)} (diff {decimal_str(tax_diff)})"
                        ),
                    )
                )
    elif has_line_tax:
        expected_tax = quantize_money(computed_line_tax_sum)
        if invoice.tax_total is not None:
            tax_diff = invoice.tax_total - expected_tax
            if abs(tax_diff) > tol:
                findings.append(
                    AuditFinding(
                        code=FindingCode.TAX_MISMATCH,
                        severity=Severity.ERROR,
                        invoice_id=invoice.invoice_id,
                        expected=expected_tax,
                        actual=invoice.tax_total,
                        difference=tax_diff,
                        message=(
                            f"Invoice {invoice.invoice_id} tax_total mismatch: line taxes sum to "
                            f"{decimal_str(expected_tax)}, stated tax_total is "
                            f"{decimal_str(invoice.tax_total)} (diff {decimal_str(tax_diff)})"
                        ),
                    )
                )

    if effective_subtotal is not None:
        effective_tax = (
            expected_tax
            if expected_tax is not None
            else (invoice.tax_total if invoice.tax_total is not None else Decimal("0"))
        )
        expected_total = quantize_money(effective_subtotal - invoice.discount + effective_tax)
        total_diff = invoice.total - expected_total
        if abs(total_diff) > tol:
            findings.append(
                AuditFinding(
                    code=FindingCode.TOTAL_MISMATCH,
                    severity=Severity.ERROR,
                    invoice_id=invoice.invoice_id,
                    expected=expected_total,
                    actual=invoice.total,
                    difference=total_diff,
                    message=(
                        f"Invoice {invoice.invoice_id} total mismatch: expected "
                        f"{decimal_str(expected_total)} "
                        f"(subtotal {decimal_str(effective_subtotal)} - discount "
                        f"{decimal_str(invoice.discount)} + tax {decimal_str(effective_tax)}), "
                        f"got {decimal_str(invoice.total)} (diff {decimal_str(total_diff)})"
                    ),
                )
            )

    return findings


def _detect_exact_duplicate_numbers(invoices: Sequence[Invoice]) -> list[AuditFinding]:
    by_number: dict[str, list[Invoice]] = defaultdict(list)
    for inv in invoices:
        by_number[normalize_identifier(inv.invoice_id)].append(inv)

    findings: list[AuditFinding] = []
    for norm_id, group in sorted(by_number.items()):
        if len(group) < 2:
            continue
        rows = [inv.source_row for inv in group if inv.source_row is not None]
        vendors = sorted({inv.vendor for inv in group})
        amounts = [decimal_str(inv.total) for inv in group]
        findings.append(
            AuditFinding(
                code=FindingCode.DUPLICATE_INVOICE_NUMBER,
                severity=Severity.ERROR,
                invoice_id=group[0].invoice_id,
                related_invoice_ids=tuple(inv.invoice_id for inv in group),
                actual=sum((inv.total for inv in group), Decimal("0")),
                message=(
                    f"Duplicate invoice number {norm_id!r} appears {len(group)} times "
                    f"(vendors: {', '.join(vendors)}; amounts: {', '.join(amounts)})"
                ),
                details={"occurrences": len(group), "source_rows": rows},
            )
        )
    return findings


def _detect_fuzzy_duplicate_bills(
    invoices: Sequence[Invoice],
    cfg: AuditConfig,
) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    seen_pairs: set[tuple[int, int]] = set()

    for i in range(len(invoices)):
        inv_a = invoices[i]
        norm_a = normalize_identifier(inv_a.invoice_id)
        for j in range(i + 1, len(invoices)):
            inv_b = invoices[j]
            norm_b = normalize_identifier(inv_b.invoice_id)
            if norm_a == norm_b:
                continue
            if inv_a.currency != inv_b.currency:
                continue

            amount_diff = abs(inv_a.total - inv_b.total)
            if amount_diff > cfg.fuzzy_amount_tolerance:
                continue

            day_delta = abs((inv_a.issue_date - inv_b.issue_date).days)
            if day_delta > cfg.fuzzy_duplicate_days:
                continue

            sim = vendor_similarity(inv_a.vendor, inv_b.vendor)
            if sim < cfg.fuzzy_vendor_threshold:
                continue

            if (i, j) in seen_pairs:
                continue
            seen_pairs.add((i, j))

            findings.append(
                AuditFinding(
                    code=FindingCode.FUZZY_DUPLICATE_BILL,
                    severity=Severity.WARNING,
                    invoice_id=inv_a.invoice_id,
                    related_invoice_ids=(inv_a.invoice_id, inv_b.invoice_id),
                    expected=inv_a.total,
                    actual=inv_b.total,
                    difference=inv_b.total - inv_a.total,
                    message=(
                        f"Possible duplicate bill: {inv_a.invoice_id} ({inv_a.vendor}, "
                        f"{inv_a.issue_date.isoformat()}, {decimal_str(inv_a.total)}) and "
                        f"{inv_b.invoice_id} ({inv_b.vendor}, {inv_b.issue_date.isoformat()}, "
                        f"{decimal_str(inv_b.total)}) [vendor similarity {sim:.2f}, "
                        f"{day_delta}d apart]"
                    ),
                    details={
                        "vendor_similarity": sim,
                        "date_delta_days": day_delta,
                    },
                )
            )
    return findings
