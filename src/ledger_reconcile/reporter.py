"""Structured text, JSON, and CSV report formatters."""

from __future__ import annotations

import csv
import io
import json

from .models import ReconciliationReport, Severity
from .money import decimal_str, format_money


def format_json_report(report: ReconciliationReport) -> str:
    """Serialize a ReconciliationReport to deterministic JSON with exact Decimal strings."""
    return json.dumps(report.to_dict(), indent=2) + "\n"


def format_csv_report(report: ReconciliationReport) -> str:
    """Export reconciliation findings to CSV for spreadsheet review."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "severity",
            "code",
            "invoice_id",
            "related_invoice_ids",
            "transaction_id",
            "expected",
            "actual",
            "difference",
            "message",
        ]
    )
    for finding in report.findings:
        writer.writerow(
            [
                finding.severity.value,
                finding.code.value,
                finding.invoice_id or "",
                ";".join(finding.related_invoice_ids),
                finding.transaction_id or "",
                decimal_str(finding.expected) if finding.expected is not None else "",
                decimal_str(finding.actual) if finding.actual is not None else "",
                decimal_str(finding.difference) if finding.difference is not None else "",
                finding.message,
            ]
        )
    return buf.getvalue()


def format_text_report(report: ReconciliationReport) -> str:
    """Render a clean human-readable CLI report."""
    lines: list[str] = []
    title = "INVOICE AUDIT REPORT" if report.audit_only else "LEDGER RECONCILIATION REPORT"
    lines.append(title)
    lines.append("=" * len(title))
    lines.append("")

    lines.append("Summary")
    lines.append("-------")
    lines.append(
        f"Invoices analyzed      : {report.invoices_total_count} "
        f"(total {format_money(report.invoices_total_amount)})"
    )
    if not report.audit_only:
        lines.append(
            f"Payments analyzed      : {report.transactions_total_count} "
            f"(total {format_money(report.transactions_total_amount)})"
        )
        if report.ignored_inflows_count:
            lines.append(f"Ignored credit inflows : {report.ignored_inflows_count}")
        lines.append(
            f"Matched                : {len(report.matches)} matches "
            f"(invoices {format_money(report.matched_invoice_amount)}, "
            f"payments {format_money(report.matched_transaction_amount)})"
        )
        lines.append(
            f"Unmatched invoices     : {len(report.unmatched_invoices)} "
            f"(total {format_money(report.unmatched_invoice_amount)})"
        )
        lines.append(
            f"Unmatched payments     : {len(report.unmatched_transactions)} "
            f"(total {format_money(report.unmatched_transaction_amount)})"
        )
    lines.append(
        f"Findings               : {report.error_count()} errors, "
        f"{report.warning_count()} warnings, {report.info_count()} info"
    )

    if not report.audit_only and report.matches:
        lines.append("")
        lines.append("Matches")
        lines.append("-------")
        for match in report.matches:
            inv_part = ", ".join(match.invoice_ids)
            tx_part = ", ".join(match.transaction_ids)
            var_str = decimal_str(match.variance)
            lines.append(
                f"[{match.match_type.value.upper():13s}] "
                f"INV({inv_part}) <-> TX({tx_part}) | "
                f"inv={format_money(match.invoice_total)} "
                f"paid={format_money(match.transaction_total)} "
                f"var={var_str} delta={match.date_delta_days}d "
                f"conf={decimal_str(match.confidence)}"
            )

    if report.findings:
        lines.append("")
        lines.append("Findings")
        lines.append("--------")
        severity_order = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
        ordered_findings = sorted(
            report.findings, key=lambda f: (severity_order[f.severity], f.code.value)
        )
        for finding in ordered_findings:
            lines.append(
                f"[{finding.severity.value.upper():7s}] {finding.code.value}: {finding.message}"
            )
    else:
        lines.append("")
        lines.append("No discrepancies detected.")

    return "\n".join(lines) + "\n"
