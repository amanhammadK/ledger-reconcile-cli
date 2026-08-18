# Invoice Processing Agent

<p align="center">
  <img src="https://img.shields.io/badge/version-1.0.0-blue.svg" alt="Version">
  <img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License">
  <img src="https://img.shields.io/badge/node-20.x-brightgreen.svg" alt="Node.js">
  <img src="https://img.shields.io/badge/typescript-strict-yellow.svg" alt="TypeScript">
  <img src="https://img.shields.io/badge/MCP-Server-orange.svg" alt="MCP">
  <img src="https://img.shields.io/badge/LLM-OpenAI-purple.svg" alt="LLM">
</p>

<p align="center">
  <b>Automated Invoice Data Extraction and Validation</b><br>
  <i>Extract structured fields from invoice documents, validate amounts, parse line items, and flag anomalies — with or without an LLM.</i>
</p>

---

## What It Does

Invoice Processing Agent is an MCP server that extracts structured data from raw invoice text. It pulls out vendor information, line items, dates, amounts, and payment terms, then validates the extracted data for consistency and flags anomalies.

When no LLM API key is configured, the agent falls back to a deterministic regex-based extraction engine that handles common invoice formats without any external API calls.

### Core Capabilities

| Capability | Description |
|-----------|-------------|
| Field Extraction | Invoice number, dates, vendor, currency, subtotal, tax, total, PO number, payment terms |
| Line Item Parsing | Description, quantity, unit price, and line total for each item |
| Amount Validation | Verifies subtotal matches line items, total equals subtotal + tax |
| Date Validation | Checks date formats, detects due dates before invoice dates |
| Anomaly Detection | Flags missing fields, unusual amounts, calculation mismatches, and wide item ranges |
| Currency Detection | Identifies USD, EUR, GBP, JPY, INR, CAD, AUD from symbols and codes |
| Dual Mode | Deterministic regex engine + LLM-powered extraction (when configured) |
| MCP Protocol | Exposed as a typed MCP tool for integration with any MCP host |

---

## Architecture

```
┌──────────────────────────────────────────────────┐
│              MCP Client / Host                    │
└─────────────────────┬────────────────────────────┘
                      │ MCP Protocol
┌─────────────────────▼────────────────────────────┐
│          Invoice Processing Agent                 │
│                                                   │
│  ┌─────────────┐                                  │
│  │  extract_   │                                  │
│  │  invoice    │                                  │
│  └──────┬──────┘                                  │
│         │                                         │
│    ┌────▼────────────────────────────┐            │
│    │  LLM Configured?               │            │
│    │  YES -> LLM extraction         │            │
│    │  NO  -> Deterministic regex     │            │
│    └─────────────────────────────────┘            │
│         │                                         │
│  ┌──────▼──────────────────────────┐             │
│  │  Validation + Anomaly Detection │             │
│  └──────────────────────────────────┘             │
└──────────────────────────────────────────────────┘
```

---

## Quick Start

### Prerequisites

- Node.js 18+
- npm

### Installation

```bash
git clone https://github.com/your-org/invoice-processing-agent.git
cd invoice-processing-agent
npm install
cp .env.example .env
```

### Run the Server

```bash
npm run build
npm start
```

SSE endpoint: `http://localhost:8080/sse`

---

## MCP Tool

### `extract_invoice`

Extract structured fields from an invoice document.

**Input:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `text` | string | Yes | Raw invoice text (from OCR or copy-paste) |

**Output:**

```json
{
  "status": "completed",
  "method": "deterministic",
  "result": {
    "extracted_fields": {
      "invoice_number": "INV-2024-00142",
      "date": "2026-08-10",
      "due_date": "2026-09-10",
      "subtotal": 1250.00,
      "tax": 100.00,
      "total": 1350.00,
      "vendor": "Acme Corp Inc",
      "currency": "USD",
      "purchase_order": "PO-2024-0891",
      "payment_terms": "Net 30"
    },
    "line_items": [
      {
        "description": "Cloud Hosting (August 2026)",
        "quantity": 1,
        "unit_price": 850.00,
        "line_total": 850.00
      },
      {
        "description": "SSL Certificate Renewal",
        "quantity": 2,
        "unit_price": 200.00,
        "line_total": 400.00
      }
    ],
    "validation_results": [
      { "field": "date", "valid": true, "message": "Valid date format" },
      { "field": "subtotal", "valid": true, "message": "Subtotal matches line items" },
      { "field": "total_calculation", "valid": true, "message": "Total matches subtotal + tax" }
    ],
    "anomalies": []
  },
  "timestamp": "2026-08-15T10:30:00Z"
}
```

### Deterministic Extraction

Without an LLM key, the agent uses pattern matching to extract:

- Invoice numbers via regex (INV-#, #NNNN, Invoice No.)
- Dates in YYYY-MM-DD, MM/DD/YYYY, and written formats
- Amounts with currency symbol detection
- Line items from tabular patterns (qty x price = total)
- Vendor names from header patterns

### LLM Extraction

When `OPENAI_API_KEY` is set, the agent sends the invoice text to an LLM with a structured extraction prompt and parses the JSON response.

---

## Validation Rules

| Rule | Description |
|------|-------------|
| Date format | Must be YYYY-MM-DD or MM/DD/YYYY |
| Total positive | Invoice total must be greater than zero |
| Subtotal match | Calculated subtotal must match stated subtotal (within 2%) |
| Total calculation | Total must equal subtotal + tax (within 2%) |
| Negative amounts | Flags negative subtotal or tax as invalid |
| Missing fields | Warns when invoice number or vendor cannot be extracted |

### Anomaly Detection

- Missing invoice number or vendor (warning)
- Missing invoice date or total (error)
- Unusually large amounts (>100,000)
- Unusually small amounts (<1)
- Wide range in line item amounts (max/min > 100x)
- Due date before invoice date

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | -- | OpenAI API key (enables LLM mode) |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | LLM API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name |
| `PORT` | `8080` | Server port |

---

## Testing

```bash
npm test
```

---

## Development

| Command | Description |
|---------|-------------|
| `npm run dev` | Start with watch mode (tsx) |
| `npm run build` | Compile TypeScript |
| `npm start` | Run compiled output |
| `npm test` | Run test suite |

---

## License

MIT
