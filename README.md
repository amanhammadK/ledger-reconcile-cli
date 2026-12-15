# ledger-reconcile-cli

Exact-Decimal invoice auditing and bank-statement reconciliation CLI written in pure Python 3.10+ (stdlib only, zero third-party runtime dependencies).

All monetary parsing, tax rounding (`ROUND_HALF_UP`), variance tracking, and subset-sum matching run strictly on `decimal.Decimal` so binary IEEE-754 floating-point drift never hides one-cent errors or corrupts ledger totals.

## Features

- **Exact-Decimal Ingestion**: Parses JSON (`json.loads(..., parse_float=Decimal)`) and flat or line-item CSV files, including currency prefixes, thousands separators, and accounting parentheses `(450.25)`. Binary `float` inputs are rejected at the API boundary.
- **Line-Item and Tax Auditing**: Verifies `quantity * unit_price == line_total`, checks line-item sums against stated subtotals, validates line-level and invoice-level tax calculations, and verifies `subtotal - discount + tax == total`.
- **Duplicate Bill Detection**: Catches exact duplicate invoice numbers (case-insensitive) and fuzzy-duplicate vendor + amount + date bills using normalized vendor matching within a configurable day window.
- **PO Governance**: Flags invoices missing a purchase order reference, with an optional minimum dollar threshold.
- **Multi-Pass Bank Reconciliation**:
  - Pass 1-2: Exact 1-to-1 matching by invoice reference or normalized vendor + exact amount within a configurable date window.
  - Pass 3: 1-to-1 tolerance-window matching for minor wire fees or FX rounding, recording exact `Decimal` variances.
  - Pass 4: Split-payment subset-sum matching (1 invoice paid across 2..K bank transactions).
  - Pass 5: Consolidated batch-payment subset-sum matching (2..K invoices paid in 1 bank wire).
  - Pass 6: Unmatched invoice/transaction reporting and cross-currency mismatch hints.
- **Structured Outputs and CI Exit Codes**: Emits aligned text summaries, exact-Decimal JSON reports, or CSV finding exports with deterministic exit codes (`0` clean, `1` discrepancies, `2` malformed input).

## Architecture

```text
  invoices.(json|csv)            bank_transactions.(json|csv)
          |                                   |
          v                                   v
  +------------------+               +------------------+
  |  parsing.py      |               |  parsing.py      |
  |  (Decimal-only)  |               |  (Decimal-only)  |
  +--------+---------+               +--------+---------+
           |                                  |
           v                                  |
  +------------------+                        |
  |  auditor.py      |                        |
  |  - line/tax math |                        |
  |  - exact/fuzzy   |                        |
  |    duplicates    |                        |
  |  - missing POs   |                        |
  +--------+---------+                        |
           |                                  |
           +----------------+-----------------+
                            v
                 +--------------------+
                 |   reconciler.py    |
                 |  1. Exact 1:1      |
                 |  2. Tolerance 1:1  |
                 |  3. Split subset   |
                 |  4. Batch subset   |
                 |  5. Unmatched diff |
                 +---------+----------+
                           |
                           v
                 +--------------------+
                 |    reporter.py     |
                 |  text | json | csv |
                 +--------------------+
```

## Installation

Install directly from GitHub:

```bash
pip install git+https://github.com/amanhammadK/ledger-reconcile-cli.git
```

Or run from a local checkout:

```bash
git clone https://github.com/amanhammadK/ledger-reconcile-cli.git
cd ledger-reconcile-cli
pip install -e .
```

## Usage Examples

### Audit Invoices (JSON or CSV)

```bash
ledger-reconcile audit invoices.json
```

Sample output:

```text
INVOICE AUDIT REPORT
====================

Summary
-------
Invoices analyzed      : 4 (total 2,761.49)
Findings               : 2 errors, 2 warnings, 0 info

Findings
--------
[ERROR  ] DUPLICATE_INVOICE_NUMBER: Duplicate invoice number 'INV-500' appears 2 times (vendors: Apex Hosting LLC; amounts: 750.00, 750.00)
[ERROR  ] TAX_MISMATCH: Invoice INV-TAX-1 tax mismatch: expected 11.50 (1.15% of 1000.00), got 11.49 (diff -0.01)
[WARNING] FUZZY_DUPLICATE_BILL: Possible duplicate bill: INV-500 (Apex Hosting LLC, 2026-05-01, 750.00) and INV-501 (Apex Hosting Inc., 2026-05-04, 750.00) [vendor similarity 1.00, 3d apart]
[WARNING] MISSING_PO_REFERENCE: Invoice INV-204 (Office Supply Co, 250.00 USD) is missing a PO reference
```

### Reconcile Invoices Against Bank Transactions

```bash
ledger-reconcile reconcile invoices.csv bank_statement.csv --amount-tolerance 0.50
```

Sample output:

```text
LEDGER RECONCILIATION REPORT
============================

Summary
-------
Invoices analyzed      : 3 (total 1,850.30)
Payments analyzed      : 5 (total 1,974.10)
Ignored credit inflows : 1
Matched                : 3 matches (invoices 1,850.30, payments 1,850.65)
Unmatched invoices     : 0 (total 0.00)
Unmatched payments     : 1 (total 123.45)
Findings               : 0 errors, 1 warnings, 1 info

Matches
-------
[EXACT        ] INV(INV-101) <-> TX(TX-01) | inv=350.00 paid=350.00 var=0.00 delta=4d conf=1.00
[TOLERANCE    ] INV(INV-201) <-> TX(TX-201) | inv=500.00 paid=500.35 var=0.35 delta=4d conf=0.80
[SPLIT_PAYMENT] INV(INV-301) <-> TX(TX-A, TX-B, TX-C) | inv=1,000.30 paid=1,000.30 var=0.00 delta=13d conf=0.90

Findings
--------
[WARNING] UNMATCHED_TRANSACTION: Unmatched transaction TX-DECOY (ACH ATLAS ENGINEERING, 2026-03-06, 123.45 USD)
[INFO   ] AMOUNT_WITHIN_TOLERANCE: Invoice INV-201 matched to transaction TX-201 within tolerance: invoice 500.00, paid 500.35 (variance 0.35)
```

### Export Machine-Readable JSON or CSV

```bash
ledger-reconcile reconcile invoices.json bank.csv --format json -o report.json
ledger-reconcile audit invoices.csv --format csv -o findings.csv --strict
```

## CLI Reference

### Subcommands

| Command | Description |
| --- | --- |
| `ledger-reconcile audit <invoices>` | Run exact-Decimal arithmetic, tax, PO, and duplicate bill checks on JSON or CSV invoices. |
| `ledger-reconcile reconcile <invoices> <transactions>` | Run invoice audits and reconcile invoices against bank or ledger transactions. |

### Flags

| Flag | Applies To | Default | Description |
| --- | --- | --- | --- |
| `--format {text,json,csv}` | `audit`, `reconcile` | `text` | Report output format. JSON serializes all monetary fields as exact decimal strings. |
| `-o, --output <path>` | `audit`, `reconcile` | stdout | Write the rendered report to a file path. |
| `--invoice-format {json,csv}` | `audit`, `reconcile` | inferred | Override invoice file format detection. |
| `--transaction-format {json,csv}` | `reconcile` | inferred | Override bank/ledger transaction format detection. |
| `--arithmetic-tolerance <dec>` | `audit`, `reconcile` | `0.00` | Maximum allowed Decimal variance for line, tax, and total checks. |
| `--no-require-po` | `audit`, `reconcile` | off | Disable missing PO reference warnings. |
| `--po-threshold <dec>` | `audit`, `reconcile` | `0.00` | Only require a PO reference for invoices at or above this amount. |
| `--fuzzy-days <int>` | `audit`, `reconcile` | `7` | Max day difference for fuzzy-duplicate vendor + amount + date detection. |
| `--fuzzy-vendor-threshold <float>` | `audit`, `reconcile` | `0.80` | Vendor similarity score `[0..1]` for fuzzy-duplicate detection. |
| `--fuzzy-amount-tolerance <dec>` | `audit`, `reconcile` | `0.00` | Amount difference tolerance for fuzzy-duplicate detection. |
| `--amount-tolerance <dec>` | `reconcile` | `0.00` | Amount tolerance window for bank payment matching. |
| `--date-window-before <int>` | `reconcile` | `3` | Days before invoice issue date allowed for prepayments. |
| `--date-window-after <int>` | `reconcile` | `45` | Days after invoice issue date allowed for settlement payments. |
| `--vendor-threshold <float>` | `reconcile` | `0.60` | Minimum normalized vendor similarity score for matching without an explicit invoice reference. |
| `--no-split-payments` | `reconcile` | off | Disable 1-invoice to multi-transaction subset-sum matching. |
| `--no-batch-payments` | `reconcile` | off | Disable multi-invoice to 1-transaction consolidated payment matching. |
| `--max-split-parts <int>` | `reconcile` | `4` | Maximum parts considered in subset-sum split or batch matches. |
| `--debit-sign {auto,negative,positive,any}` | `reconcile` | `auto` | Controls how outgoing payments are identified in bank statements. |
| `--strict` | `audit`, `reconcile` | off | Exit with status code `1` on warnings in addition to errors and unmatched items. |

### Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | No audit errors and all items reconciled (or no warnings in `--strict` mode). |
| `1` | Audit errors, unmatched items, or warnings under `--strict`. |
| `2` | Invalid arguments, missing file, or malformed JSON/CSV input. |

## Development

```bash
pip install -e ".[dev]"
ruff format --check src tests
ruff check src tests
pytest -q
python -m ledger_reconcile --help
```

## License

MIT License. See [LICENSE](LICENSE).
