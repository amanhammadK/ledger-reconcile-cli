"""Command-line interface for ledger-reconcile."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from . import __version__
from .models import AuditConfig, ReconcileConfig
from .money import parse_decimal
from .parsing import ParseError, load_invoices, load_transactions
from .reconciler import build_audit_report, reconcile
from .reporter import format_csv_report, format_json_report, format_text_report


def _decimal_arg(raw: str) -> Decimal:
    try:
        value = parse_decimal(raw, field_name="option")
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    if value < Decimal("0"):
        raise argparse.ArgumentTypeError("value must be non-negative")
    return value


def _add_shared_audit_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        choices=("text", "json", "csv"),
        default="text",
        help="Output report format (default: text)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Write report to file path instead of stdout",
    )
    parser.add_argument(
        "--invoice-format",
        choices=("json", "csv"),
        default=None,
        help="Explicitly override invoice input format",
    )
    parser.add_argument(
        "--arithmetic-tolerance",
        type=_decimal_arg,
        default=Decimal("0.00"),
        help="Maximum allowed Decimal variance for line/tax/total checks (default: 0.00)",
    )
    parser.add_argument(
        "--no-require-po",
        action="store_true",
        help="Disable missing PO reference warnings",
    )
    parser.add_argument(
        "--po-threshold",
        type=_decimal_arg,
        default=Decimal("0.00"),
        help="Minimum invoice total requiring a PO number (default: 0.00)",
    )
    parser.add_argument(
        "--fuzzy-days",
        type=int,
        default=7,
        help="Max day gap for fuzzy-duplicate vendor+amount+date detection (default: 7)",
    )
    parser.add_argument(
        "--fuzzy-vendor-threshold",
        type=float,
        default=0.80,
        help="Vendor similarity threshold [0..1] for fuzzy duplicates (default: 0.80)",
    )
    parser.add_argument(
        "--fuzzy-amount-tolerance",
        type=_decimal_arg,
        default=Decimal("0.00"),
        help="Amount tolerance for fuzzy-duplicate bill detection (default: 0.00)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return exit code 1 on warnings in addition to errors and unmatched items",
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="ledger-reconcile",
        description=(
            "Exact-Decimal invoice auditing and bank-statement reconciliation CLI. "
            "Detects arithmetic mismatches, tax errors, duplicate bills, missing PO "
            "references, split-payment subset-sum matches, and unmatched items."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"ledger-reconcile {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    audit_parser = subparsers.add_parser(
        "audit",
        help="Audit invoices (JSON/CSV) for arithmetic, tax, PO, and duplicate errors",
    )
    audit_parser.add_argument("invoices", type=Path, help="Path to invoices file (.json or .csv)")
    _add_shared_audit_flags(audit_parser)

    rec_parser = subparsers.add_parser(
        "reconcile",
        help="Audit invoices and reconcile them against bank/ledger transactions",
    )
    rec_parser.add_argument("invoices", type=Path, help="Path to invoices file (.json or .csv)")
    rec_parser.add_argument(
        "transactions", type=Path, help="Path to bank/ledger transactions file (.json or .csv)"
    )
    _add_shared_audit_flags(rec_parser)
    rec_parser.add_argument(
        "--transaction-format",
        choices=("json", "csv"),
        default=None,
        help="Explicitly override transaction input format",
    )
    rec_parser.add_argument(
        "--amount-tolerance",
        type=_decimal_arg,
        default=Decimal("0.00"),
        help="Tolerance window for payment vs invoice amount matching (default: 0.00)",
    )
    rec_parser.add_argument(
        "--date-window-before",
        type=int,
        default=3,
        help="Allow payments up to N days before invoice issue date (default: 3)",
    )
    rec_parser.add_argument(
        "--date-window-after",
        type=int,
        default=45,
        help="Allow payments up to N days after invoice issue date (default: 45)",
    )
    rec_parser.add_argument(
        "--vendor-threshold",
        type=float,
        default=0.60,
        help="Vendor similarity threshold [0..1] for reconciliation matching (default: 0.60)",
    )
    rec_parser.add_argument(
        "--no-split-payments",
        action="store_true",
        help="Disable 1-invoice to multi-transaction subset-sum split-payment matching",
    )
    rec_parser.add_argument(
        "--no-batch-payments",
        action="store_true",
        help="Disable multi-invoice to 1-transaction consolidated payment matching",
    )
    rec_parser.add_argument(
        "--max-split-parts",
        type=int,
        default=4,
        help="Maximum items in a split or batch payment subset-sum match (default: 4)",
    )
    rec_parser.add_argument(
        "--debit-sign",
        choices=("auto", "negative", "positive", "any"),
        default="auto",
        help="How outgoing bank payments are signed (default: auto)",
    )

    return parser


def _render_report(report, fmt: str) -> str:
    if fmt == "json":
        return format_json_report(report)
    if fmt == "csv":
        return format_csv_report(report)
    return format_text_report(report)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit code (0=clean, 1=discrepancies, 2=input error)."""
    parser = build_parser()
    args = parser.parse_args(argv)

    audit_cfg = AuditConfig(
        arithmetic_tolerance=args.arithmetic_tolerance,
        require_po=not args.no_require_po,
        po_required_threshold=args.po_threshold,
        fuzzy_duplicate_days=args.fuzzy_days,
        fuzzy_vendor_threshold=args.fuzzy_vendor_threshold,
        fuzzy_amount_tolerance=args.fuzzy_amount_tolerance,
    )

    try:
        invoices = load_invoices(args.invoices, fmt=args.invoice_format)
        if args.command == "audit":
            report = build_audit_report(invoices, audit_config=audit_cfg)
        else:
            transactions = load_transactions(args.transactions, fmt=args.transaction_format)
            rec_cfg = ReconcileConfig(
                amount_tolerance=args.amount_tolerance,
                date_window_before_days=args.date_window_before,
                date_window_after_days=args.date_window_after,
                vendor_similarity_threshold=args.vendor_threshold,
                enable_split_payments=not args.no_split_payments,
                enable_batch_payments=not args.no_batch_payments,
                max_split_parts=args.max_split_parts,
                debit_sign_mode=args.debit_sign,
            )
            report = reconcile(
                invoices,
                transactions,
                audit_config=audit_cfg,
                reconcile_config=rec_cfg,
            )
    except (ParseError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    rendered = _render_report(report, args.format)
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    return 1 if report.has_discrepancies(strict=args.strict) else 0


if __name__ == "__main__":
    raise SystemExit(main())
