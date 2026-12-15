"""Tests for exact-Decimal money parsing and rounding helpers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ledger_reconcile.money import (
    decimal_str,
    format_money,
    parse_decimal,
    parse_tax_rate,
    quantize_money,
)


def test_parse_decimal_formats() -> None:
    assert parse_decimal("1,234.56") == Decimal("1234.56")
    assert parse_decimal("$99.95") == Decimal("99.95")
    assert parse_decimal("USD 2,500.00") == Decimal("2500.00")
    assert parse_decimal("(450.25)") == Decimal("-450.25")
    assert parse_decimal("-$1,000.10") == Decimal("-1000.10")
    assert parse_decimal(42) == Decimal("42")
    assert parse_decimal(Decimal("0.30")) == Decimal("0.30")


def test_parse_decimal_rejects_floats_and_invalid_values() -> None:
    with pytest.raises(TypeError, match="float"):
        parse_decimal(19.99)
    with pytest.raises(ValueError, match="boolean"):
        parse_decimal(True)
    with pytest.raises(ValueError):
        parse_decimal("")
    with pytest.raises(ValueError):
        parse_decimal("NaN")
    with pytest.raises(ValueError):
        parse_decimal(Decimal("Infinity"))


def test_parse_tax_rate_percent_and_fraction() -> None:
    assert parse_tax_rate("8.25%") == Decimal("0.0825")
    assert parse_tax_rate("0.075") == Decimal("0.075")
    assert parse_tax_rate("0%") == Decimal("0")
    with pytest.raises(ValueError):
        parse_tax_rate("1.5")
    with pytest.raises(ValueError):
        parse_tax_rate("-0.05")


def test_quantize_money_avoids_float_rounding_bugs() -> None:
    # In binary float, round(2.675, 2) == 2.67 and 100.10 + 200.20 == 300.29999999999995
    assert quantize_money(Decimal("2.675")) == Decimal("2.68")
    assert quantize_money(Decimal("100.10") + Decimal("200.20")) == Decimal("300.30")
    assert decimal_str(Decimal("1234.5")) == "1234.50"
    assert format_money(Decimal("1234.5"), currency="USD") == "USD 1,234.50"
