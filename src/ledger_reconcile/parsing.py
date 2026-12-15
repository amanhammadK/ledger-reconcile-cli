"""JSON and CSV parsers for invoices and bank/ledger transactions.

All numeric values are parsed strictly into exact decimal.Decimal instances
using json.loads(..., parse_float=Decimal) and exact string parsing.
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from .models import BankTransaction, Invoice, LineItem
from .money import parse_decimal, parse_tax_rate


class ParseError(ValueError):
    """Raised when an input invoice or transaction file is malformed."""


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%m/%d/%Y",
    "%d-%m-%Y",
)


def parse_date(value: object, *, field_name: str = "date") -> date:
    """Parse a date from ISO-8601 or common accounting date strings."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ParseError(f"Invalid {field_name}: expected date string, got {value!r}")

    text = value.strip()
    if "T" in text:
        text = text.split("T", 1)[0]

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ParseError(f"Invalid {field_name}: unrecognized date format {value!r}")


def _first_present(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            val = mapping[key]
            if isinstance(val, str) and not val.strip():
                continue
            return val
    return None


def _normalize_row(row: dict[str | None, str | None]) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for key, value in row.items():
        if key is None:
            continue
        clean_key = key.strip().lower().replace(" ", "_").replace("-", "_")
        normalized[clean_key] = (value or "").strip()
    return normalized


def _detect_format(path: Path, explicit_format: str | None = None) -> str:
    if explicit_format:
        fmt = explicit_format.lower().strip()
        if fmt not in {"json", "csv"}:
            raise ParseError(f"Unsupported input format {explicit_format!r}; expected json or csv")
        return fmt
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix == ".csv":
        return "csv"
    raise ParseError(
        f"Cannot infer format for {path.name!r}; use a .json/.csv extension or specify format"
    )


def load_invoices(path: str | Path, *, fmt: str | None = None) -> list[Invoice]:
    """Load invoices from a JSON or CSV file using exact Decimal arithmetic."""
    file_path = Path(path)
    if not file_path.exists():
        raise ParseError(f"Invoice file not found: {file_path}")
    resolved_fmt = _detect_format(file_path, fmt)
    text = file_path.read_text(encoding="utf-8-sig")
    if resolved_fmt == "json":
        return parse_invoices_json(text, source=str(file_path))
    return parse_invoices_csv(text, source=str(file_path))


def load_transactions(path: str | Path, *, fmt: str | None = None) -> list[BankTransaction]:
    """Load bank or ledger transactions from a JSON or CSV file."""
    file_path = Path(path)
    if not file_path.exists():
        raise ParseError(f"Transaction file not found: {file_path}")
    resolved_fmt = _detect_format(file_path, fmt)
    text = file_path.read_text(encoding="utf-8-sig")
    if resolved_fmt == "json":
        return parse_transactions_json(text, source=str(file_path))
    return parse_transactions_csv(text, source=str(file_path))


def _parse_line_item_dict(
    raw: dict[str, Any], *, context: str, from_flat_row: bool = False
) -> LineItem:
    if not isinstance(raw, dict):
        raise ParseError(f"{context}: line item must be an object")

    description = str(_first_present(raw, "description", "item", "name") or "").strip()
    qty_raw = _first_present(raw, "quantity", "qty")
    unit_price_raw = _first_present(raw, "unit_price", "price", "rate")

    if qty_raw is None or unit_price_raw is None:
        raise ParseError(f"{context}: line item requires quantity and unit_price")

    try:
        quantity = parse_decimal(qty_raw, field_name="quantity")
        unit_price = parse_decimal(unit_price_raw, field_name="unit_price")
        if from_flat_row:
            tax_rate_raw = _first_present(raw, "line_tax_rate")
            tax_amount_raw = _first_present(raw, "line_tax", "line_tax_amount")
            line_total_raw = _first_present(raw, "line_total", "line_amount")
        else:
            tax_rate_raw = _first_present(raw, "tax_rate", "line_tax_rate")
            tax_amount_raw = _first_present(raw, "tax_amount", "tax", "line_tax")
            line_total_raw = _first_present(raw, "line_total", "amount", "total")

        tax_rate = (
            parse_tax_rate(tax_rate_raw, field_name="line_tax_rate")
            if tax_rate_raw is not None
            else None
        )
        tax_amount = (
            parse_decimal(tax_amount_raw, field_name="line_tax")
            if tax_amount_raw is not None
            else None
        )
        line_total = (
            parse_decimal(line_total_raw, field_name="line_total")
            if line_total_raw is not None
            else None
        )
    except (ValueError, TypeError) as exc:
        raise ParseError(f"{context}: {exc}") from exc

    return LineItem(
        description=description or "Item",
        quantity=quantity,
        unit_price=unit_price,
        tax_rate=tax_rate,
        tax_amount=tax_amount,
        line_total=line_total,
    )


def _parse_invoice_dict(raw: dict[str, Any], *, index: int, source: str) -> Invoice:
    context = f"{source} [record {index}]"
    if not isinstance(raw, dict):
        raise ParseError(f"{context}: invoice entry must be an object")

    invoice_id_raw = _first_present(raw, "invoice_id", "invoice_number", "id", "number")
    vendor_raw = _first_present(raw, "vendor", "vendor_name", "supplier", "merchant")
    issue_date_raw = _first_present(raw, "issue_date", "invoice_date", "date")
    total_raw = _first_present(raw, "total", "grand_total", "amount", "invoice_total")

    if invoice_id_raw is None:
        raise ParseError(f"{context}: missing invoice_id")
    if vendor_raw is None:
        raise ParseError(f"{context}: missing vendor")
    if issue_date_raw is None:
        raise ParseError(f"{context}: missing issue_date")
    if total_raw is None:
        raise ParseError(f"{context}: missing total")

    due_date_raw = _first_present(raw, "due_date")
    po_raw = _first_present(raw, "po_number", "po_ref", "purchase_order", "po")
    currency_raw = _first_present(raw, "currency") or "USD"

    subtotal_raw = _first_present(raw, "subtotal", "sub_total")
    tax_rate_raw = _first_present(raw, "tax_rate")
    tax_total_raw = _first_present(raw, "tax_total", "tax", "tax_amount")
    discount_raw = _first_present(raw, "discount")

    raw_items = _first_present(raw, "line_items", "items", "lines")
    line_items: list[LineItem] = []
    if raw_items is not None:
        if not isinstance(raw_items, list):
            raise ParseError(f"{context}: line_items must be a list")
        for li_idx, item in enumerate(raw_items, start=1):
            line_items.append(_parse_line_item_dict(item, context=f"{context} line {li_idx}"))

    try:
        issue_date = parse_date(issue_date_raw, field_name="issue_date")
        due_date = parse_date(due_date_raw, field_name="due_date") if due_date_raw else None
        total = parse_decimal(total_raw, field_name="total")
        subtotal = (
            parse_decimal(subtotal_raw, field_name="subtotal") if subtotal_raw is not None else None
        )
        tax_rate = (
            parse_tax_rate(tax_rate_raw, field_name="tax_rate")
            if tax_rate_raw is not None
            else None
        )
        tax_total = (
            parse_decimal(tax_total_raw, field_name="tax_total")
            if tax_total_raw is not None
            else None
        )
        discount = (
            parse_decimal(discount_raw, field_name="discount")
            if discount_raw is not None
            else Decimal("0")
        )
    except (ValueError, TypeError) as exc:
        raise ParseError(f"{context}: {exc}") from exc

    return Invoice(
        invoice_id=str(invoice_id_raw).strip(),
        vendor=str(vendor_raw).strip(),
        issue_date=issue_date,
        due_date=due_date,
        currency=str(currency_raw).strip().upper(),
        po_number=str(po_raw).strip() if po_raw is not None else None,
        line_items=tuple(line_items),
        subtotal=subtotal,
        tax_rate=tax_rate,
        tax_total=tax_total,
        discount=discount,
        total=total,
        source_row=index,
    )


def parse_invoices_json(text: str, *, source: str = "<json>") -> list[Invoice]:
    """Parse invoices from a JSON string without using binary floats."""
    try:
        payload = json.loads(text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ParseError(f"{source}: invalid JSON ({exc})") from exc

    if isinstance(payload, dict):
        if "invoices" in payload and isinstance(payload["invoices"], list):
            records = payload["invoices"]
        else:
            records = [payload]
    elif isinstance(payload, list):
        records = payload
    else:
        raise ParseError(f"{source}: expected JSON array or object with 'invoices' key")

    return [
        _parse_invoice_dict(record, index=idx, source=source)
        for idx, record in enumerate(records, start=1)
    ]


def parse_invoices_csv(text: str, *, source: str = "<csv>") -> list[Invoice]:
    """Parse flat or line-item CSV invoices using exact Decimal parsing.

    Supports two CSV layouts:
    1. One row per invoice (no line-item columns).
    2. Multiple consecutive or grouped rows per invoice_id with line-item columns
       (quantity, unit_price, optional description/line_total/line_tax_rate/line_tax).
       Note: distinct rows that represent duplicate invoice numbers with no line-item
       columns are preserved as separate Invoice objects so duplicate detection catches them.
    """
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        raise ParseError(f"{source}: CSV file is empty or missing header row")

    normalized_headers = {
        h.strip().lower().replace(" ", "_").replace("-", "_") for h in reader.fieldnames if h
    }
    has_line_columns = bool(
        normalized_headers & {"quantity", "qty"} and normalized_headers & {"unit_price", "price"}
    )

    if not has_line_columns:
        invoices: list[Invoice] = []
        for row_num, raw_row in enumerate(reader, start=2):
            row = _normalize_row(raw_row)
            if not any(row.values()):
                continue
            invoices.append(_parse_invoice_dict(row, index=row_num, source=source))
        return invoices

    grouped: dict[tuple[str, str, str, str], tuple[int, dict[str, str], list[LineItem]]] = {}
    order: list[tuple[str, str, str, str]] = []

    for row_num, raw_row in enumerate(reader, start=2):
        row = _normalize_row(raw_row)
        if not any(row.values()):
            continue
        inv_id = str(_first_present(row, "invoice_id", "invoice_number", "id", "number") or "")
        vendor = str(_first_present(row, "vendor", "vendor_name", "supplier", "merchant") or "")
        issue_dt = str(_first_present(row, "issue_date", "invoice_date", "date") or "")
        total_s = str(_first_present(row, "total", "grand_total", "amount", "invoice_total") or "")
        if not inv_id:
            raise ParseError(f"{source} [row {row_num}]: missing invoice_id")

        group_key = (inv_id, vendor, issue_dt, total_s)
        line_item = _parse_line_item_dict(
            row, context=f"{source} [row {row_num}]", from_flat_row=True
        )

        if group_key not in grouped:
            grouped[group_key] = (row_num, row, [line_item])
            order.append(group_key)
        else:
            grouped[group_key][2].append(line_item)

    result: list[Invoice] = []
    for key in order:
        first_row_num, header_row, items = grouped[key]
        inv = _parse_invoice_dict(header_row, index=first_row_num, source=source)
        result.append(
            Invoice(
                invoice_id=inv.invoice_id,
                vendor=inv.vendor,
                issue_date=inv.issue_date,
                due_date=inv.due_date,
                currency=inv.currency,
                po_number=inv.po_number,
                line_items=tuple(items),
                subtotal=inv.subtotal,
                tax_rate=inv.tax_rate,
                tax_total=inv.tax_total,
                discount=inv.discount,
                total=inv.total,
                source_row=inv.source_row,
            )
        )
    return result


def _parse_transaction_dict(raw: dict[str, Any], *, index: int, source: str) -> BankTransaction:
    context = f"{source} [record {index}]"
    if not isinstance(raw, dict):
        raise ParseError(f"{context}: transaction entry must be an object")

    tx_id_raw = _first_present(raw, "transaction_id", "tx_id", "id", "entry_id")
    date_raw = _first_present(raw, "date", "posted_date", "transaction_date", "value_date")
    counterparty_raw = _first_present(
        raw, "counterparty", "vendor", "payee", "merchant", "description", "name"
    )
    amount_raw = _first_present(raw, "amount", "value")
    debit_raw = _first_present(raw, "debit", "withdrawal", "outflow")
    credit_raw = _first_present(raw, "credit", "deposit", "inflow")

    if tx_id_raw is None:
        raise ParseError(f"{context}: missing transaction_id")
    if date_raw is None:
        raise ParseError(f"{context}: missing date")
    if counterparty_raw is None:
        raise ParseError(f"{context}: missing counterparty/description")

    try:
        tx_date = parse_date(date_raw, field_name="date")
        if amount_raw is not None:
            amount = parse_decimal(amount_raw, field_name="amount")
        elif debit_raw is not None or credit_raw is not None:
            debit = parse_decimal(debit_raw, field_name="debit") if debit_raw else Decimal("0")
            credit = parse_decimal(credit_raw, field_name="credit") if credit_raw else Decimal("0")
            amount = credit - debit
        else:
            raise ParseError(f"{context}: missing amount (or debit/credit columns)")
    except (ValueError, TypeError) as exc:
        raise ParseError(f"{context}: {exc}") from exc

    reference_raw = _first_present(raw, "reference", "ref", "invoice_ref", "check_number")
    memo_raw = _first_present(raw, "memo", "notes", "narrative")
    currency_raw = _first_present(raw, "currency") or "USD"

    return BankTransaction(
        transaction_id=str(tx_id_raw).strip(),
        date=tx_date,
        amount=amount,
        counterparty=str(counterparty_raw).strip(),
        reference=str(reference_raw).strip() if reference_raw is not None else None,
        currency=str(currency_raw).strip().upper(),
        memo=str(memo_raw).strip() if memo_raw is not None else None,
        source_row=index,
    )


def parse_transactions_json(text: str, *, source: str = "<json>") -> list[BankTransaction]:
    """Parse bank or ledger transactions from a JSON string using exact Decimal values."""
    try:
        payload = json.loads(text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ParseError(f"{source}: invalid JSON ({exc})") from exc

    if isinstance(payload, dict):
        if "transactions" in payload and isinstance(payload["transactions"], list):
            records = payload["transactions"]
        elif "entries" in payload and isinstance(payload["entries"], list):
            records = payload["entries"]
        else:
            records = [payload]
    elif isinstance(payload, list):
        records = payload
    else:
        raise ParseError(f"{source}: expected JSON array or object with 'transactions' key")

    return [
        _parse_transaction_dict(record, index=idx, source=source)
        for idx, record in enumerate(records, start=1)
    ]


def parse_transactions_csv(text: str, *, source: str = "<csv>") -> list[BankTransaction]:
    """Parse bank or ledger transactions from CSV."""
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        raise ParseError(f"{source}: CSV file is empty or missing header row")

    transactions: list[BankTransaction] = []
    for row_num, raw_row in enumerate(reader, start=2):
        row = _normalize_row(raw_row)
        if not any(row.values()):
            continue
        transactions.append(_parse_transaction_dict(row, index=row_num, source=source))
    return transactions
