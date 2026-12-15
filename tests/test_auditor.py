"""Tests for exact-Decimal invoice auditing rules."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_reconcile.auditor import audit_invoices
from ledger_reconcile.models import AuditConfig, FindingCode, Invoice, LineItem, Severity


def test_clean_invoice_has_zero_findings() -> None:
    inv = Invoice(
        invoice_id="INV-100",
        vendor="Horizon Data LLC",
        issue_date=date(2026, 3, 1),
        po_number="PO-441",
        line_items=(
            LineItem("Seat license", Decimal("3"), Decimal("19.99"), line_total=Decimal("59.97")),
            LineItem("Storage GB", Decimal("10"), Decimal("0.10"), line_total=Decimal("1.00")),
        ),
        subtotal=Decimal("60.97"),
        tax_rate=Decimal("0.0825"),
        tax_total=Decimal("5.03"),
        total=Decimal("66.00"),
    )
    findings = audit_invoices([inv])
    assert findings == []


def test_detects_line_item_subtotal_tax_and_total_errors() -> None:
    inv = Invoice(
        invoice_id="INV-ERR-1",
        vendor="Broken Math Corp",
        issue_date=date(2026, 3, 5),
        po_number="PO-22",
        line_items=(
            LineItem("Widgets", Decimal("4"), Decimal("25.00"), line_total=Decimal("105.00")),
        ),
        subtotal=Decimal("105.00"),
        tax_rate=Decimal("0.10"),
        tax_total=Decimal("12.00"),
        total=Decimal("120.00"),
    )
    findings = audit_invoices([inv])
    codes = {f.code for f in findings}
    assert FindingCode.LINE_TOTAL_MISMATCH in codes
    assert FindingCode.SUBTOTAL_MISMATCH in codes
    assert FindingCode.TAX_MISMATCH in codes
    assert FindingCode.TOTAL_MISMATCH in codes
    assert all(f.severity is Severity.ERROR for f in findings)


def test_exact_decimal_tax_catches_one_cent_rounding_error() -> None:
    # 1000.00 * 0.0115 = 11.50 exactly in Decimal; charging 11.49 must be caught
    inv = Invoice(
        invoice_id="INV-TAX-1",
        vendor="Precision SaaS Inc.",
        issue_date=date(2026, 4, 1),
        po_number="PO-77",
        subtotal=Decimal("1000.00"),
        tax_rate=Decimal("0.0115"),
        tax_total=Decimal("11.49"),
        total=Decimal("1011.49"),
    )
    findings = audit_invoices([inv])
    tax_findings = [f for f in findings if f.code is FindingCode.TAX_MISMATCH]
    assert len(tax_findings) == 1
    assert tax_findings[0].expected == Decimal("11.50")
    assert tax_findings[0].actual == Decimal("11.49")
    assert tax_findings[0].difference == Decimal("-0.01")


def test_missing_po_and_threshold_controls() -> None:
    small_inv = Invoice(
        invoice_id="INV-S",
        vendor="Office Supply Co",
        issue_date=date(2026, 4, 2),
        po_number=None,
        total=Decimal("45.00"),
    )
    large_inv = Invoice(
        invoice_id="INV-L",
        vendor="Cloud Infra Inc",
        issue_date=date(2026, 4, 2),
        po_number="   ",
        total=Decimal("1500.00"),
    )
    default_findings = audit_invoices([small_inv, large_inv])
    po_ids = {f.invoice_id for f in default_findings if f.code is FindingCode.MISSING_PO_REFERENCE}
    assert po_ids == {"INV-S", "INV-L"}

    threshold_cfg = AuditConfig(require_po=True, po_required_threshold=Decimal("500.00"))
    threshold_findings = audit_invoices([small_inv, large_inv], config=threshold_cfg)
    po_ids_thresh = {
        f.invoice_id for f in threshold_findings if f.code is FindingCode.MISSING_PO_REFERENCE
    }
    assert po_ids_thresh == {"INV-L"}

    disabled_cfg = AuditConfig(require_po=False)
    assert audit_invoices([small_inv, large_inv], config=disabled_cfg) == []


def test_exact_and_fuzzy_duplicate_bill_detection() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-500",
            vendor="Apex Hosting LLC",
            issue_date=date(2026, 5, 1),
            po_number="PO-10",
            total=Decimal("750.00"),
        ),
        Invoice(
            invoice_id="inv-500",
            vendor="Apex Hosting LLC",
            issue_date=date(2026, 5, 2),
            po_number="PO-10",
            total=Decimal("750.00"),
        ),
        Invoice(
            invoice_id="INV-501",
            vendor="Apex Hosting Inc.",
            issue_date=date(2026, 5, 4),
            po_number="PO-11",
            total=Decimal("750.00"),
        ),
        # Same vendor & amount, but 30 days later (recurring monthly bill, NOT duplicate)
        Invoice(
            invoice_id="INV-601",
            vendor="Apex Hosting LLC",
            issue_date=date(2026, 6, 1),
            po_number="PO-12",
            total=Decimal("750.00"),
        ),
    ]
    findings = audit_invoices(invoices, config=AuditConfig(fuzzy_duplicate_days=7))
    exact_dups = [f for f in findings if f.code is FindingCode.DUPLICATE_INVOICE_NUMBER]
    fuzzy_dups = [f for f in findings if f.code is FindingCode.FUZZY_DUPLICATE_BILL]

    assert len(exact_dups) == 1
    assert exact_dups[0].severity is Severity.ERROR
    assert len(fuzzy_dups) >= 1
    assert all("INV-601" not in f.related_invoice_ids for f in fuzzy_dups)


def test_line_level_tax_discount_and_non_positive_total() -> None:
    inv_bad_line_tax = Invoice(
        invoice_id="INV-LTAX",
        vendor="TaxLine Corp",
        issue_date=date(2026, 5, 10),
        po_number="PO-99",
        line_items=(
            LineItem(
                "Hardware",
                Decimal("2"),
                Decimal("100.00"),
                tax_rate=Decimal("0.08"),
                tax_amount=Decimal("15.00"),
                line_total=Decimal("200.00"),
            ),
        ),
        subtotal=Decimal("200.00"),
        discount=Decimal("20.00"),
        tax_total=Decimal("16.00"),
        total=Decimal("196.00"),
    )
    findings = audit_invoices([inv_bad_line_tax])
    assert any(f.code is FindingCode.TAX_MISMATCH for f in findings)
    assert not any(f.code is FindingCode.TOTAL_MISMATCH for f in findings)

    credit_memo = Invoice(
        invoice_id="CM-1",
        vendor="Refund Vendor",
        issue_date=date(2026, 5, 11),
        po_number="PO-100",
        total=Decimal("-50.00"),
    )
    cm_findings = audit_invoices([credit_memo])
    assert any(f.code is FindingCode.NEGATIVE_OR_ZERO_AMOUNT for f in cm_findings)
