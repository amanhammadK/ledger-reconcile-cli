"""End-to-end CLI tests covering exit codes, JSON/CSV/text outputs, and error handling."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ledger_reconcile.cli import main


def test_cli_audit_clean_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    inv_file = tmp_path / "invoices.json"
    inv_file.write_text(
        json.dumps(
            [
                {
                    "invoice_id": "INV-1",
                    "vendor": "Clean Vendor LLC",
                    "issue_date": "2026-06-01",
                    "po_number": "PO-100",
                    "subtotal": "200.00",
                    "tax_rate": "5%",
                    "tax_total": "10.00",
                    "total": "210.00",
                }
            ]
        ),
        encoding="utf-8",
    )
    exit_code = main(["audit", str(inv_file)])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "INVOICE AUDIT REPORT" in out
    assert "No discrepancies detected." in out


def test_cli_audit_errors_and_strict_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    inv_file = tmp_path / "invoices.json"
    inv_file.write_text(
        json.dumps(
            [
                {
                    "invoice_id": "INV-NO-PO",
                    "vendor": "Missing PO Co",
                    "issue_date": "2026-06-01",
                    "total": "95.00",
                }
            ]
        ),
        encoding="utf-8",
    )
    # Warning only -> exit 0 without --strict, exit 1 with --strict
    assert main(["audit", str(inv_file), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["warnings_count"] == 1
    assert payload["findings"][0]["code"] == "MISSING_PO_REFERENCE"

    assert main(["audit", str(inv_file), "--strict"]) == 1
    capsys.readouterr()


def test_cli_reconcile_csv_to_json_and_csv_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    inv_csv = tmp_path / "invoices.csv"
    inv_csv.write_text(
        "invoice_id,vendor,issue_date,po_number,subtotal,tax_rate,tax_total,total\n"
        "INV-10,Acme Cloud Inc,2026-07-01,PO-10,500.00,10%,50.00,550.00\n"
        "INV-11,Beta Design LLC,2026-07-02,,300.00,0%,0.00,300.00\n",
        encoding="utf-8",
    )
    tx_csv = tmp_path / "bank.csv"
    tx_csv.write_text(
        "transaction_id,date,counterparty,amount,reference\n"
        "TX-10,2026-07-05,ACH DEBIT ACME CLOUD,-550.00,INV-10\n"
        "TX-11A,2026-07-06,WIRE BETA DESIGN,-100.00,INV-11\n"
        "TX-11B,2026-07-09,WIRE BETA DESIGN,-200.00,INV-11\n",
        encoding="utf-8",
    )

    json_out = tmp_path / "report.json"
    code = main(["reconcile", str(inv_csv), str(tx_csv), "--format", "json", "-o", str(json_out)])
    assert code == 0
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["summary"]["matches_count"] == 2
    assert data["summary"]["unmatched_invoices_count"] == 0
    assert data["summary"]["matched_invoice_amount"] == "850.00"

    csv_out = tmp_path / "findings.csv"
    code_csv = main(["reconcile", str(inv_csv), str(tx_csv), "--format", "csv", "-o", str(csv_out)])
    assert code_csv == 0
    csv_text = csv_out.read_text(encoding="utf-8")
    assert "MISSING_PO_REFERENCE" in csv_text
    capsys.readouterr()


def test_cli_returns_exit_2_on_missing_or_malformed_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "does_not_exist.json"
    assert main(["audit", str(missing)]) == 2
    err = capsys.readouterr().err
    assert "not found" in err.lower()

    bad = tmp_path / "bad.json"
    bad.write_text("{broken", encoding="utf-8")
    assert main(["audit", str(bad)]) == 2
    assert "invalid json" in capsys.readouterr().err.lower()
