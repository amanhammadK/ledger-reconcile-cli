"""Exact-Decimal arithmetic helpers for financial auditing and reconciliation."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_CURRENCY_PREFIX_RE = re.compile(r"^[A-Za-z]{3}\s+")
_CURRENCY_SYMBOLS = "$€£¥₹"
_THOUSANDS_SPACE_RE = re.compile(r"(?<=\d)\s+(?=\d)")


def parse_decimal(value: object, *, field_name: str = "amount") -> Decimal:
    """Parse an exact Decimal from str, int, or Decimal.

    Binary float inputs are explicitly rejected to prevent IEEE-754 rounding bugs.
    Supports currency symbols, comma separators, and accounting parentheses such as
    ``(1,234.50)`` for negative values.
    """
    if isinstance(value, bool):
        raise ValueError(f"Invalid {field_name}: boolean values are not numeric")
    if isinstance(value, float):
        raise TypeError(
            f"Invalid {field_name}: float values are not permitted; pass str, int, or Decimal"
        )
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Invalid {field_name}: non-finite Decimal ({value})")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if value is None:
        raise ValueError(f"Missing required numeric field: {field_name}")
    if not isinstance(value, str):
        raise ValueError(f"Invalid {field_name}: unsupported type {type(value).__name__}")

    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Invalid {field_name}: empty string")

    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()

    cleaned = _CURRENCY_PREFIX_RE.sub("", cleaned)
    if cleaned.startswith(("+", "-")):
        if cleaned.startswith("-"):
            negative = not negative
        cleaned = cleaned[1:].strip()

    cleaned = cleaned.lstrip(_CURRENCY_SYMBOLS).strip()
    cleaned = cleaned.replace(",", "")
    cleaned = _THOUSANDS_SPACE_RE.sub("", cleaned)

    if cleaned.startswith(("+", "-")):
        if cleaned.startswith("-"):
            negative = not negative
        cleaned = cleaned[1:].strip()

    try:
        parsed = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid {field_name}: {value!r}") from exc

    if not parsed.is_finite():
        raise ValueError(f"Invalid {field_name}: non-finite value {value!r}")

    return -parsed if negative else parsed


def parse_tax_rate(value: object, *, field_name: str = "tax_rate") -> Decimal:
    """Parse a tax rate into a fractional Decimal (e.g. '8.25%' -> Decimal('0.0825')).

    Values given without a percent sign are treated as fractions when <= 1 (e.g. '0.0825'),
    and rejected if negative or greater than 1 without '%'.
    """
    if isinstance(value, str) and value.strip().endswith("%"):
        raw = value.strip()[:-1].strip()
        rate = parse_decimal(raw, field_name=field_name) / Decimal("100")
    else:
        rate = parse_decimal(value, field_name=field_name)

    if rate < Decimal("0") or rate > Decimal("1"):
        raise ValueError(
            f"Invalid {field_name}: expected fraction in [0, 1] or percentage string, got {value!r}"
        )
    return rate


def quantize_money(amount: Decimal, places: int = 2) -> Decimal:
    """Round an exact Decimal currency amount using ROUND_HALF_UP."""
    if places < 0:
        raise ValueError("places must be non-negative")
    quantum = Decimal("1").scaleb(-places)
    return amount.quantize(quantum, rounding=ROUND_HALF_UP)


def decimal_str(amount: Decimal, places: int = 2) -> str:
    """Serialize a Decimal cleanly without scientific notation."""
    quantized = quantize_money(amount, places=places)
    return format(quantized, "f")


def format_money(amount: Decimal, currency: str = "", places: int = 2) -> str:
    """Format a currency amount with thousands separators and fixed decimals."""
    quantized = quantize_money(amount, places=places)
    formatted = f"{quantized:,.{places}f}"
    return f"{currency} {formatted}".strip() if currency else formatted
