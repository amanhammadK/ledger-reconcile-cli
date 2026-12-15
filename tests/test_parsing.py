"""Tests for JSON and CSV invoice and transaction parsers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from ledger_reconcile.parsing import (
    ParseError,
    parse_invoices_csv,
    parse_invoices_json,
    parse_transactions_csv,
    parse_transactions_json,
)


def test_parse_invoices_json_exact_decimals() -> None:
    raw = """
    {
      "invoices": [
        {
          "invoice_id": "INV-1001",
          "vendor": "Acme Cloud Inc.",
          "issue_date": "2026-01-15",
          "po_number": "PO-900",
          "subtotal": 100.10,
          "tax_rate": "8.25%",
          "tax_total": 8.26,
          "total": 108.36,
          "line_items": [
            {"description": "Compute", "quantity": 1, "unit_price": 100.10, "line_total": 100.10}
          ]
        }
      ]
    }
    """
    invoices = parse_invoices_json(raw)
    assert len(invoices) == 1
    inv = invoices[0]
    assert inv.invoice_id == "INV-1001"
    assert inv.issue_date == date(2026, 1, 15)
    assert inv.subtotal == Decimal("100.10")
    assert inv.tax_rate == Decimal("0.0825")
    assert inv.total == Decimal("108.36")
    assert len(inv.line_items) == 1
    assert inv.line_items[0].unit_price == Decimal("100.10")


def test_parse_invoices_csv_grouped_line_items() -> None:
    raw = (
        "invoice_id,vendor,issue_date,po_number,description,quantity,unit_price,"
        "line_total,subtotal,tax_rate,tax_total,total\n"
        "INV-200,Northstar Labs,2026-02-01,PO-12,API tier,2,150.00,300.00,400.00,10%,40.00,440.00\n"
        "INV-200,Northstar Labs,2026-02-01,PO-12,Support,1,100.00,100.00,400.00,10%,40.00,440.00\n"
    )
    invoices = parse_invoices_csv(raw)
    assert len(invoices) == 1
    inv = invoices[0]
    assert len(inv.line_items) == 2
    assert inv.subtotal == Decimal("400.00")
    assert inv.tax_total == Decimal("40.00")
    assert inv.total == Decimal("440.00")
    assert inv.line_items[0].line_total == Decimal("300.00")
    assert inv.line_items[1].line_total == Decimal("100.00")


def test_parse_invoices_csv_flat_preserves_duplicates() -> None:
    raw = (
        "invoice_id,vendor,issue_date,po_number,subtotal,tax_total,total\n"
        "INV-300,Vendor A,2026-03-01,PO-1,500.00,0.00,500.00\n"
        "INV-300,Vendor A,2026-03-01,PO-1,500.00,0.00,500.00\n"
    )
    invoices = parse_invoices_csv(raw)
    assert len(invoices) == 2


def test_parse_transactions_csv_debit_credit_columns() -> None:
    raw = (
        "transaction_id,date,counterparty,debit,credit,reference\n"
        "TX-1,2026-02-10,ACH DEBIT NORTHSTAR LABS,440.00,,INV-200\n"
        "TX-2,2026-02-11,CUSTOMER RECEIPT,,1200.00,DEP-1\n"
    )
    txs = parse_transactions_csv(raw)
    assert len(txs) == 2
    assert txs[0].amount == Decimal("-440.00")
    assert txs[1].amount == Decimal("1200.00")


def test_parse_errors_on_malformed_inputs() -> None:
    with pytest.raises(ParseError, match="invalid JSON"):
        parse_invoices_json("{bad json")
    with pytest.raises(ParseError, match="missing invoice_id"):
        parse_invoices_json('[{"vendor": "X", "issue_date": "2026-01-01", "total": "10.00"}]')
    with pytest.raises(ParseError, match="unrecognized date format"):
        parse_transactions_json(
            '[{"transaction_id": "T1", "date": "not-a-date", "counterparty": "X", "amount": "-10"}]'
        )
    with pytest.raises(ParseError, match="empty"):
        parse_transactions_csv("")
