"""Exact-Decimal invoice auditing and bank-statement reconciliation toolkit."""

from .auditor import audit_invoices
from .models import (
    AuditConfig,
    AuditFinding,
    BankTransaction,
    FindingCode,
    Invoice,
    LineItem,
    MatchType,
    ReconcileConfig,
    ReconciliationMatch,
    ReconciliationReport,
    Severity,
)
from .money import format_money, parse_decimal, parse_tax_rate, quantize_money
from .parsing import (
    ParseError,
    load_invoices,
    load_transactions,
    parse_invoices_csv,
    parse_invoices_json,
    parse_transactions_csv,
    parse_transactions_json,
)
from .reconciler import build_audit_report, reconcile
from .reporter import format_csv_report, format_json_report, format_text_report

__version__ = "0.1.0"

__all__ = [
    "AuditConfig",
    "AuditFinding",
    "BankTransaction",
    "FindingCode",
    "Invoice",
    "LineItem",
    "MatchType",
    "ParseError",
    "ReconcileConfig",
    "ReconciliationMatch",
    "ReconciliationReport",
    "Severity",
    "__version__",
    "audit_invoices",
    "build_audit_report",
    "format_csv_report",
    "format_json_report",
    "format_money",
    "format_text_report",
    "load_invoices",
    "load_transactions",
    "parse_decimal",
    "parse_invoices_csv",
    "parse_invoices_json",
    "parse_tax_rate",
    "parse_transactions_csv",
    "parse_transactions_json",
    "quantize_money",
    "reconcile",
]
