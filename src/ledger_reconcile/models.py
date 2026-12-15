"""Domain models and configuration objects for ledger_reconcile."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any

from .money import decimal_str


class Severity(str, Enum):
    """Severity level of an audit or reconciliation finding."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class FindingCode(str, Enum):
    """Machine-readable codes for audit and reconciliation discrepancies."""

    LINE_TOTAL_MISMATCH = "LINE_TOTAL_MISMATCH"
    SUBTOTAL_MISMATCH = "SUBTOTAL_MISMATCH"
    TAX_MISMATCH = "TAX_MISMATCH"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    NEGATIVE_OR_ZERO_AMOUNT = "NEGATIVE_OR_ZERO_AMOUNT"
    DUPLICATE_INVOICE_NUMBER = "DUPLICATE_INVOICE_NUMBER"
    FUZZY_DUPLICATE_BILL = "FUZZY_DUPLICATE_BILL"
    MISSING_PO_REFERENCE = "MISSING_PO_REFERENCE"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    AMOUNT_WITHIN_TOLERANCE = "AMOUNT_WITHIN_TOLERANCE"
    UNMATCHED_INVOICE = "UNMATCHED_INVOICE"
    UNMATCHED_TRANSACTION = "UNMATCHED_TRANSACTION"


class MatchType(str, Enum):
    """Classification of a reconciliation match."""

    EXACT = "exact"
    TOLERANCE = "tolerance"
    SPLIT_PAYMENT = "split_payment"
    BATCH_PAYMENT = "batch_payment"


@dataclass(frozen=True)
class LineItem:
    """Single invoice line item using exact Decimal values."""

    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal | None = None
    tax_amount: Decimal | None = None
    line_total: Decimal | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "quantity": format(self.quantity, "f"),
            "unit_price": decimal_str(self.unit_price),
            "tax_rate": format(self.tax_rate, "f") if self.tax_rate is not None else None,
            "tax_amount": decimal_str(self.tax_amount) if self.tax_amount is not None else None,
            "line_total": decimal_str(self.line_total) if self.line_total is not None else None,
        }


@dataclass(frozen=True)
class Invoice:
    """Normalized vendor invoice record."""

    invoice_id: str
    vendor: str
    issue_date: date
    total: Decimal
    currency: str = "USD"
    due_date: date | None = None
    po_number: str | None = None
    line_items: tuple[LineItem, ...] = ()
    subtotal: Decimal | None = None
    tax_rate: Decimal | None = None
    tax_total: Decimal | None = None
    discount: Decimal = Decimal("0")
    source_row: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "invoice_id": self.invoice_id,
            "vendor": self.vendor,
            "issue_date": self.issue_date.isoformat(),
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "currency": self.currency,
            "po_number": self.po_number,
            "subtotal": decimal_str(self.subtotal) if self.subtotal is not None else None,
            "tax_rate": format(self.tax_rate, "f") if self.tax_rate is not None else None,
            "tax_total": decimal_str(self.tax_total) if self.tax_total is not None else None,
            "discount": decimal_str(self.discount),
            "total": decimal_str(self.total),
            "line_items": [item.to_dict() for item in self.line_items],
            "source_row": self.source_row,
        }


@dataclass(frozen=True)
class BankTransaction:
    """Normalized bank or ledger transaction entry."""

    transaction_id: str
    date: date
    amount: Decimal
    counterparty: str
    reference: str | None = None
    currency: str = "USD"
    memo: str | None = None
    source_row: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_id": self.transaction_id,
            "date": self.date.isoformat(),
            "amount": decimal_str(self.amount),
            "counterparty": self.counterparty,
            "reference": self.reference,
            "currency": self.currency,
            "memo": self.memo,
            "source_row": self.source_row,
        }


@dataclass(frozen=True)
class AuditFinding:
    """Structured finding emitted during invoice auditing or reconciliation."""

    code: FindingCode
    severity: Severity
    message: str
    invoice_id: str | None = None
    related_invoice_ids: tuple[str, ...] = ()
    transaction_id: str | None = None
    expected: Decimal | None = None
    actual: Decimal | None = None
    difference: Decimal | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "severity": self.severity.value,
            "message": self.message,
            "invoice_id": self.invoice_id,
            "related_invoice_ids": list(self.related_invoice_ids),
            "transaction_id": self.transaction_id,
            "expected": decimal_str(self.expected) if self.expected is not None else None,
            "actual": decimal_str(self.actual) if self.actual is not None else None,
            "difference": decimal_str(self.difference) if self.difference is not None else None,
            "details": self.details,
        }


@dataclass(frozen=True)
class ReconciliationMatch:
    """A verified match linking one or more invoices to one or more transactions."""

    match_type: MatchType
    invoice_ids: tuple[str, ...]
    transaction_ids: tuple[str, ...]
    invoice_total: Decimal
    transaction_total: Decimal
    variance: Decimal
    date_delta_days: int
    confidence: Decimal
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "match_type": self.match_type.value,
            "invoice_ids": list(self.invoice_ids),
            "transaction_ids": list(self.transaction_ids),
            "invoice_total": decimal_str(self.invoice_total),
            "transaction_total": decimal_str(self.transaction_total),
            "variance": decimal_str(self.variance),
            "date_delta_days": self.date_delta_days,
            "confidence": decimal_str(self.confidence),
            "notes": self.notes,
        }


@dataclass(frozen=True)
class AuditConfig:
    """Configuration for exact-Decimal invoice auditing."""

    arithmetic_tolerance: Decimal = Decimal("0.00")
    require_po: bool = True
    po_required_threshold: Decimal = Decimal("0.00")
    fuzzy_duplicate_days: int = 7
    fuzzy_vendor_threshold: float = 0.80
    fuzzy_amount_tolerance: Decimal = Decimal("0.00")


@dataclass(frozen=True)
class ReconcileConfig:
    """Configuration for bank/ledger transaction reconciliation."""

    amount_tolerance: Decimal = Decimal("0.00")
    date_window_before_days: int = 3
    date_window_after_days: int = 45
    vendor_similarity_threshold: float = 0.60
    enable_split_payments: bool = True
    enable_batch_payments: bool = True
    max_split_parts: int = 4
    max_split_candidates: int = 24
    debit_sign_mode: str = "auto"


@dataclass(frozen=True)
class ReconciliationReport:
    """Complete output of an invoice audit or full ledger reconciliation."""

    invoices_total_count: int
    transactions_total_count: int
    invoices_total_amount: Decimal
    transactions_total_amount: Decimal
    matched_invoice_amount: Decimal
    matched_transaction_amount: Decimal
    unmatched_invoice_amount: Decimal
    unmatched_transaction_amount: Decimal
    matches: tuple[ReconciliationMatch, ...]
    unmatched_invoices: tuple[Invoice, ...]
    unmatched_transactions: tuple[BankTransaction, ...]
    findings: tuple[AuditFinding, ...]
    audit_only: bool = False
    ignored_inflows_count: int = 0

    def error_count(self) -> int:
        return sum(1 for finding in self.findings if finding.severity is Severity.ERROR)

    def warning_count(self) -> int:
        return sum(1 for finding in self.findings if finding.severity is Severity.WARNING)

    def info_count(self) -> int:
        return sum(1 for finding in self.findings if finding.severity is Severity.INFO)

    def has_errors(self) -> bool:
        return self.error_count() > 0

    def has_discrepancies(self, *, strict: bool = False) -> bool:
        if self.has_errors():
            return True
        if not self.audit_only and (self.unmatched_invoices or self.unmatched_transactions):
            return True
        return bool(strict and self.warning_count() > 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": "audit" if self.audit_only else "reconcile",
            "summary": {
                "invoices_total_count": self.invoices_total_count,
                "transactions_total_count": self.transactions_total_count,
                "ignored_inflows_count": self.ignored_inflows_count,
                "matches_count": len(self.matches),
                "unmatched_invoices_count": len(self.unmatched_invoices),
                "unmatched_transactions_count": len(self.unmatched_transactions),
                "invoices_total_amount": decimal_str(self.invoices_total_amount),
                "transactions_total_amount": decimal_str(self.transactions_total_amount),
                "matched_invoice_amount": decimal_str(self.matched_invoice_amount),
                "matched_transaction_amount": decimal_str(self.matched_transaction_amount),
                "unmatched_invoice_amount": decimal_str(self.unmatched_invoice_amount),
                "unmatched_transaction_amount": decimal_str(self.unmatched_transaction_amount),
                "errors_count": self.error_count(),
                "warnings_count": self.warning_count(),
                "info_count": self.info_count(),
            },
            "matches": [match.to_dict() for match in self.matches],
            "findings": [finding.to_dict() for finding in self.findings],
            "unmatched_invoices": [inv.to_dict() for inv in self.unmatched_invoices],
            "unmatched_transactions": [tx.to_dict() for tx in self.unmatched_transactions],
        }
