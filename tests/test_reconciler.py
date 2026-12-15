"""Tests for bank/ledger reconciliation, tolerance windows, and subset-sum matching."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_reconcile.models import (
    AuditConfig,
    BankTransaction,
    FindingCode,
    Invoice,
    MatchType,
    ReconcileConfig,
)
from ledger_reconcile.reconciler import reconcile


def test_exact_reference_and_vendor_reconciliation() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-101",
            vendor="CloudScale Inc.",
            issue_date=date(2026, 1, 10),
            po_number="PO-1",
            total=Decimal("1250.00"),
        ),
        Invoice(
            invoice_id="INV-102",
            vendor="Linearity Design Studio",
            issue_date=date(2026, 1, 12),
            po_number="PO-2",
            total=Decimal("840.50"),
        ),
    ]
    txs = [
        BankTransaction(
            transaction_id="TX-01",
            date=date(2026, 1, 15),
            amount=Decimal("-1250.00"),
            counterparty="ACH DEBIT CLOUDSCALE #992",
            reference="INV-101",
        ),
        BankTransaction(
            transaction_id="TX-02",
            date=date(2026, 1, 20),
            amount=Decimal("-840.50"),
            counterparty="WIRE LINEARITY DESIGN STUDIO",
        ),
        # Positive inflow should be ignored in auto debit mode
        BankTransaction(
            transaction_id="TX-CR-1",
            date=date(2026, 1, 18),
            amount=Decimal("5000.00"),
            counterparty="CUSTOMER PAYMENT",
        ),
    ]
    report = reconcile(invoices, txs)
    assert len(report.matches) == 2
    assert all(m.match_type is MatchType.EXACT for m in report.matches)
    assert report.unmatched_invoices == ()
    assert report.unmatched_transactions == ()
    assert report.ignored_inflows_count == 1
    assert not report.has_discrepancies()


def test_tolerance_window_matching() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-201",
            vendor="Global Freight Ltd",
            issue_date=date(2026, 2, 1),
            po_number="PO-20",
            total=Decimal("500.00"),
        )
    ]
    txs = [
        BankTransaction(
            transaction_id="TX-201",
            date=date(2026, 2, 5),
            amount=Decimal("-500.35"),
            counterparty="WIRE GLOBAL FREIGHT",
            reference="INV-201",
        )
    ]
    strict_report = reconcile(
        invoices, txs, reconcile_config=ReconcileConfig(amount_tolerance=Decimal("0.00"))
    )
    assert len(strict_report.matches) == 0
    assert len(strict_report.unmatched_invoices) == 1

    tol_report = reconcile(
        invoices, txs, reconcile_config=ReconcileConfig(amount_tolerance=Decimal("0.50"))
    )
    assert len(tol_report.matches) == 1
    assert tol_report.matches[0].match_type is MatchType.TOLERANCE
    assert tol_report.matches[0].variance == Decimal("0.35")
    assert any(f.code is FindingCode.AMOUNT_WITHIN_TOLERANCE for f in tol_report.findings)


def test_split_payment_subset_sum_matching() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-301",
            vendor="Atlas Engineering Corp",
            issue_date=date(2026, 3, 1),
            po_number="PO-30",
            total=Decimal("1000.30"),
        )
    ]
    txs = [
        BankTransaction(
            transaction_id="TX-A",
            date=date(2026, 3, 5),
            amount=Decimal("-400.10"),
            counterparty="ACH ATLAS ENGINEERING",
            memo="Part 1 INV-301",
        ),
        BankTransaction(
            transaction_id="TX-DECOY",
            date=date(2026, 3, 6),
            amount=Decimal("-123.45"),
            counterparty="ACH ATLAS ENGINEERING",
        ),
        BankTransaction(
            transaction_id="TX-B",
            date=date(2026, 3, 10),
            amount=Decimal("-350.00"),
            counterparty="ACH ATLAS ENGINEERING",
            memo="Part 2 INV-301",
        ),
        BankTransaction(
            transaction_id="TX-C",
            date=date(2026, 3, 14),
            amount=Decimal("-250.20"),
            counterparty="ACH ATLAS ENGINEERING",
            memo="Final INV-301",
        ),
    ]
    report = reconcile(invoices, txs)
    assert len(report.matches) == 1
    match = report.matches[0]
    assert match.match_type is MatchType.SPLIT_PAYMENT
    assert match.invoice_ids == ("INV-301",)
    assert match.transaction_ids == ("TX-A", "TX-B", "TX-C")
    assert match.variance == Decimal("0.00")
    assert len(report.unmatched_transactions) == 1
    assert report.unmatched_transactions[0].transaction_id == "TX-DECOY"


def test_batch_payment_multiple_invoices_single_wire() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-401",
            vendor="Summit Legal LLP",
            issue_date=date(2026, 4, 1),
            po_number="PO-41",
            total=Decimal("320.10"),
        ),
        Invoice(
            invoice_id="INV-402",
            vendor="Summit Legal LLP",
            issue_date=date(2026, 4, 3),
            po_number="PO-42",
            total=Decimal("679.90"),
        ),
    ]
    txs = [
        BankTransaction(
            transaction_id="TX-WIRE-1",
            date=date(2026, 4, 10),
            amount=Decimal("-1000.00"),
            counterparty="WIRE SUMMIT LEGAL",
            memo="Consolidated April bills",
        )
    ]
    report = reconcile(invoices, txs)
    assert len(report.matches) == 1
    match = report.matches[0]
    assert match.match_type is MatchType.BATCH_PAYMENT
    assert match.invoice_ids == ("INV-401", "INV-402")
    assert match.transaction_ids == ("TX-WIRE-1",)
    assert match.variance == Decimal("0.00")


def test_unmatched_items_date_window_and_currency_mismatch() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-CUR-1",
            vendor="EuroTools GmbH",
            issue_date=date(2026, 5, 1),
            po_number="PO-50",
            currency="EUR",
            total=Decimal("250.00"),
        ),
        Invoice(
            invoice_id="INV-LATE-1",
            vendor="Old Vendor Inc",
            issue_date=date(2026, 1, 1),
            po_number="PO-51",
            currency="USD",
            total=Decimal("100.00"),
        ),
    ]
    txs = [
        BankTransaction(
            transaction_id="TX-USD-1",
            date=date(2026, 5, 3),
            amount=Decimal("-250.00"),
            counterparty="EUROTOOLS",
            currency="USD",
        ),
        BankTransaction(
            transaction_id="TX-LATE-1",
            date=date(2026, 5, 15),
            amount=Decimal("-100.00"),
            counterparty="OLD VENDOR",
            currency="USD",
        ),
    ]
    report = reconcile(
        invoices,
        txs,
        audit_config=AuditConfig(require_po=True),
        reconcile_config=ReconcileConfig(date_window_after_days=30),
    )
    assert len(report.matches) == 0
    codes = {f.code for f in report.findings}
    assert FindingCode.CURRENCY_MISMATCH in codes
    assert FindingCode.UNMATCHED_INVOICE in codes
    assert FindingCode.UNMATCHED_TRANSACTION in codes


def test_positive_only_bank_statement_and_disabled_split_matching() -> None:
    invoices = [
        Invoice(
            invoice_id="INV-701",
            vendor="Metro Fiber Co",
            issue_date=date(2026, 6, 1),
            po_number="PO-71",
            total=Decimal("300.00"),
        )
    ]
    txs = [
        BankTransaction(
            transaction_id="TX-P1",
            date=date(2026, 6, 4),
            amount=Decimal("120.00"),
            counterparty="METRO FIBER",
        ),
        BankTransaction(
            transaction_id="TX-P2",
            date=date(2026, 6, 6),
            amount=Decimal("180.00"),
            counterparty="METRO FIBER",
        ),
    ]
    report_enabled = reconcile(invoices, txs)
    assert len(report_enabled.matches) == 1
    assert report_enabled.matches[0].match_type is MatchType.SPLIT_PAYMENT

    report_disabled = reconcile(
        invoices,
        txs,
        reconcile_config=ReconcileConfig(enable_split_payments=False),
    )
    assert len(report_disabled.matches) == 0
    assert len(report_disabled.unmatched_invoices) == 1
    assert len(report_disabled.unmatched_transactions) == 2
