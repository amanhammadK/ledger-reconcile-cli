import { chat, extractJSON, isConfigured } from "./llm.js";

interface LineItem {
  description: string;
  quantity: number;
  unit_price: number;
  line_total: number;
}

interface ValidationRule {
  field: string;
  valid: boolean;
  message: string;
}

interface Anomaly {
  field: string;
  severity: "info" | "warning" | "error";
  message: string;
}

interface InvoiceResult {
  extracted_fields: {
    invoice_number: string | null;
    date: string | null;
    due_date: string | null;
    subtotal: number | null;
    tax: number | null;
    total: number | null;
    vendor: string | null;
    currency: string;
    purchase_order: string | null;
    payment_terms: string | null;
  };
  line_items: LineItem[];
  validation_results: ValidationRule[];
  anomalies: Anomaly[];
}

function validateInput(input: string): void {
  if (!input || typeof input !== "string") {
    throw new Error("Input must be a non-empty string containing invoice text");
  }
  if (input.trim().length < 10) {
    throw new Error("Invoice content is too short to process");
  }
}

function detectCurrency(text: string): string {
  const symbols: Record<string, string> = { "$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "C$": "CAD", "A$": "AUD" };
  for (const [sym, code] of Object.entries(symbols)) {
    if (text.includes(sym)) return code;
  }
  const codes = ["USD", "EUR", "GBP", "JPY", "INR", "CAD", "AUD", "CHF", "CNY"];
  for (const c of codes) {
    if (new RegExp(`\\b${c}\\b`).test(text)) return c;
  }
  return "USD";
}

function extractInvoiceNumber(text: string): string | null {
  const patterns = [
    /(?:invoice|inv|bill|receipt)\s*(?:#|no\.?|number|num\.?|num)\s*[:\s]*([A-Z0-9][\w-]*)/i,
    /\b(INV-?\d{4,}[-\w]*)\b/i,
    /\b(INV\d{6,})\b/i,
    /\b(#\d{4,}[-\w]*)\b/,
    /\b(?:invoice|inv)\s*[:\s#]*(\d{3,}[-\w]*)/i,
  ];
  for (const p of patterns) {
    const m = text.match(p);
    if (m) return m[1].trim();
  }
  return null;
}

function extractDates(text: string): { date: string | null; dueDate: string | null } {
  const datePatterns = [
    /(?:invoice\s+)?date\s*[:]\s*(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})/i,
    /(?:invoice\s+)?date\s*[:]\s*(\d{4}-\d{2}-\d{2})/i,
    /(?:invoice\s+)?date\s*[:]\s*(\w+\s+\d{1,2},?\s*\d{4})/i,
    /(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})/,
    /(\d{4}-\d{2}-\d{2})/,
  ];
  const duePatterns = [
    /(?:due\s+date|payment\s+due|pay\s+by|due\s+by)\s*[:]\s*(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})/i,
    /(?:due\s+date|payment\s+due)\s*[:]\s*(\d{4}-\d{2}-\d{2})/i,
    /(?:due\s+date|payment\s+due)\s*[:]\s*(\w+\s+\d{1,2},?\s*\d{4})/i,
  ];

  let date: string | null = null;
  let dueDate: string | null = null;

  for (const p of datePatterns) {
    const m = text.match(p);
    if (m) { date = m[1].trim(); break; }
  }
  for (const p of duePatterns) {
    const m = text.match(p);
    if (m) { dueDate = m[1].trim(); break; }
  }
  return { date, dueDate };
}

function parseAmount(value: string): number {
  let cleaned = value.replace(/[^\d.,\-]/g, "");
  const hasCommaThousands = /\d{1,3}(,\d{3})+/.test(cleaned);
  if (hasCommaThousands) {
    cleaned = cleaned.replace(/,/g, "");
  } else {
    cleaned = cleaned.replace(/,/g, ".");
  }
  const num = parseFloat(cleaned);
  return isNaN(num) ? 0 : num;
}

function extractAmount(text: string, labels: string[]): number | null {
  for (const label of labels) {
    const pattern = new RegExp(
      `${label}\\s*[:\\s]*[$€£¥₹]?\\s*([\\d,]+\\.?\\d*)`,
      "i"
    );
    const m = text.match(pattern);
    if (m) return parseAmount(m[1]);
  }
  return null;
}

function extractVendor(text: string): string | null {
  const patterns = [
    /(?:from|vendor|supplier|billed by|sold by|company)\s*[:]\s*(.+?)(?:\n|$)/i,
    /(?:^|\n)([A-Z][\w\s&.,'-]+(?:Inc|LLC|Ltd|Corp|Co|Limited|GmbH|SA|AG|Pty))\b/im,
    /(?:^|\n)([A-Z][\w\s&.,'-]{3,50})\s*\n(?:地址|Address|Tel|Phone|Email)/im,
  ];
  for (const p of patterns) {
    const m = text.match(p);
    if (m) return m[1].trim().slice(0, 100);
  }
  return null;
}

function extractPurchaseOrder(text: string): string | null {
  const patterns = [
    /(?:purchase\s+order|PO|P\.O\.)\s*(?:#|no\.?|number)?\s*[:\s]*([A-Z0-9][\w-]*)/i,
    /\b(PO-?\d{4,}[-\w]*)\b/i,
  ];
  for (const p of patterns) {
    const m = text.match(p);
    if (m) return m[1].trim();
  }
  return null;
}

function extractPaymentTerms(text: string): string | null {
  const patterns = [
    /(?:payment\s+terms?|terms?)\s*[:]\s*(.+?)(?:\n|$)/i,
    /\b(net\s+\d{1,3})\b/i,
    /\b(due\s+on\s+receipt)\b/i,
    /\b(paid)\b/i,
  ];
  for (const p of patterns) {
    const m = text.match(p);
    if (m) return m[1].trim().slice(0, 50);
  }
  return null;
}

function extractLineItems(text: string): LineItem[] {
  const items: LineItem[] = [];

  const linePatterns = [
    /^(.+?)\s+(\d+(?:\.\d+)?)\s+[@x×]\s*[$€£¥₹]?\s*([\d,]+\.?\d*)\s+[$€£¥₹]?\s*([\d,]+\.?\d*)/gm,
    /^(.+?)\s+(\d+(?:\.\d+)?)\s+[$€£¥₹]\s*([\d,]+\.?\d*)\s+[$€£¥₹]\s*([\d,]+\.?\d*)/gm,
    /(.+?)\s{2,}(\d+(?:\.\d+)?)\s{2,}[$€£¥₹]?\s*([\d,]+\.?\d*)\s{2,}[$€£¥₹]?\s*([\d,]+\.?\d*)/gm,
  ];

  for (const pattern of linePatterns) {
    let m;
    while ((m = pattern.exec(text)) !== null) {
      const desc = m[1].trim();
      if (desc.length < 2 || /^(subtotal|total|tax|amount|sum|balance)/i.test(desc)) continue;
      const qty = parseFloat(m[2]);
      const unitPrice = parseAmount(m[3]);
      const lineTotal = parseAmount(m[4]);
      if (qty > 0 && unitPrice >= 0) {
        items.push({
          description: desc,
          quantity: qty,
          unit_price: unitPrice,
          line_total: lineTotal > 0 ? lineTotal : Math.round(qty * unitPrice * 100) / 100,
        });
      }
    }
    if (items.length > 0) break;
  }

  if (items.length === 0) {
    const simplePattern = /(\d+)\s+(.+?)\s+[$€£¥₹]?\s*([\d,]+\.?\d*)/g;
    let m;
    while ((m = simplePattern.exec(text)) !== null) {
      const qty = parseInt(m[1]);
      const desc = m[2].trim();
      const amount = parseAmount(m[3]);
      if (qty > 0 && desc.length > 2 && amount > 0 && !/^(total|tax|subtotal)/i.test(desc)) {
        items.push({
          description: desc,
          quantity: qty,
          unit_price: Math.round(amount / qty * 100) / 100,
          line_total: amount,
        });
      }
    }
  }

  return items.slice(0, 50);
}

function validateDates(dateStr: string | null, dueDateStr: string | null): ValidationRule[] {
  const rules: ValidationRule[] = [];
  const dateRegex = /^\d{4}-\d{2}-\d{2}$/;
  const usDateRegex = /^\d{1,2}\/\d{1,2}\/\d{2,4}$/;

  if (dateStr) {
    const isValid = dateRegex.test(dateStr) || usDateRegex.test(dateStr);
    rules.push({ field: "date", valid: isValid, message: isValid ? "Valid date format" : "Date format not recognized (expected YYYY-MM-DD or MM/DD/YYYY)" });
  } else {
    rules.push({ field: "date", valid: false, message: "Invoice date is missing" });
  }

  if (dueDateStr) {
    const isValid = dateRegex.test(dueDateStr) || usDateRegex.test(dueDateStr);
    rules.push({ field: "due_date", valid: isValid, message: isValid ? "Valid due date format" : "Due date format not recognized" });
  } else {
    rules.push({ field: "due_date", valid: true, message: "Due date not provided (optional)" });
  }

  return rules;
}

function validateAmounts(
  subtotal: number | null,
  tax: number | null,
  total: number | null,
  lineItems: LineItem[]
): ValidationRule[] {
  const rules: ValidationRule[] = [];

  if (total !== null && total <= 0) {
    rules.push({ field: "total", valid: false, message: "Total amount must be positive" });
  } else if (total !== null) {
    rules.push({ field: "total", valid: true, message: "Total amount is valid" });
  }

  if (lineItems.length > 0) {
    const calculatedSubtotal = lineItems.reduce((sum, item) => sum + item.line_total, 0);
    const roundedCalc = Math.round(calculatedSubtotal * 100) / 100;

    if (subtotal !== null) {
      const diff = Math.abs(subtotal - roundedCalc);
      const valid = diff < 0.02 * Math.max(subtotal, 1);
      rules.push({
        field: "subtotal",
        valid,
        message: valid
          ? `Subtotal matches line items (calculated: ${roundedCalc})`
          : `Subtotal mismatch: stated ${subtotal} vs calculated ${roundedCalc} (diff: ${diff.toFixed(2)})`,
      });
    }

    if (total !== null && subtotal !== null && tax !== null) {
      const expectedTotal = Math.round((subtotal + tax) * 100) / 100;
      const diff = Math.abs(total - expectedTotal);
      const valid = diff < 0.02 * Math.max(total, 1);
      rules.push({
        field: "total_calculation",
        valid,
        message: valid
          ? `Total matches subtotal + tax: ${subtotal} + ${tax} = ${expectedTotal}`
          : `Calculation mismatch: ${subtotal} + ${tax} = ${expectedTotal}, but total is ${total}`,
      });
    } else if (total !== null && subtotal !== null) {
      const expectedTax = Math.round((total - subtotal) * 100) / 100;
      if (expectedTax >= 0) {
        rules.push({
          field: "implied_tax",
          valid: true,
          message: `Implied tax from total - subtotal: ${expectedTax.toFixed(2)}`,
        });
      }
    }
  }

  if (subtotal !== null && subtotal < 0) {
    rules.push({ field: "subtotal", valid: false, message: "Subtotal is negative" });
  }
  if (tax !== null && tax < 0) {
    rules.push({ field: "tax", valid: false, message: "Tax amount is negative" });
  }

  return rules;
}

function detectAnomalies(
  fields: InvoiceResult["extracted_fields"],
  lineItems: LineItem[],
  validationRules: ValidationRule[]
): Anomaly[] {
  const anomalies: Anomaly[] = [];

  if (!fields.invoice_number) {
    anomalies.push({ field: "invoice_number", severity: "warning", message: "Invoice number could not be extracted" });
  }
  if (!fields.vendor) {
    anomalies.push({ field: "vendor", severity: "warning", message: "Vendor/supplier could not be identified" });
  }
  if (!fields.date) {
    anomalies.push({ field: "date", severity: "error", message: "Invoice date is required but missing" });
  }
  if (!fields.total || fields.total <= 0) {
    anomalies.push({ field: "total", severity: "error", message: "Invoice total is missing or zero" });
  }
  if (lineItems.length === 0) {
    anomalies.push({ field: "line_items", severity: "warning", message: "No line items could be parsed" });
  }

  const failedValidations = validationRules.filter(r => !r.valid);
  for (const v of failedValidations) {
    anomalies.push({
      field: v.field,
      severity: v.field === "total_calculation" || v.field === "total" ? "error" : "warning",
      message: v.message,
    });
  }

  if (fields.total !== null && fields.total > 100000) {
    anomalies.push({ field: "total", severity: "info", message: `Unusually large amount: ${fields.total}` });
  }
  if (fields.total !== null && fields.total < 1) {
    anomalies.push({ field: "total", severity: "info", message: `Unusually small amount: ${fields.total}` });
  }

  if (lineItems.length > 0) {
    const totals = lineItems.map(i => i.line_total);
    const max = Math.max(...totals);
    const min = Math.min(...totals);
    if (max > 0 && min > 0 && max / min > 100) {
      anomalies.push({ field: "line_items", severity: "info", message: `Wide range in line item amounts (${min} to ${max})` });
    }
  }

  if (fields.date && fields.due_date) {
    const tryParse = (d: string): Date | null => {
      const parsed = new Date(d);
      return isNaN(parsed.getTime()) ? null : parsed;
    };
    const invoiceDate = tryParse(fields.date);
    const dueDate = tryParse(fields.due_date);
    if (invoiceDate && dueDate && dueDate < invoiceDate) {
      anomalies.push({ field: "due_date", severity: "warning", message: "Due date is before invoice date" });
    }
  }

  return anomalies;
}

function deterministicExtract(text: string): InvoiceResult {
  const currency = detectCurrency(text);
  const invoiceNumber = extractInvoiceNumber(text);
  const { date, dueDate } = extractDates(text);
  const vendor = extractVendor(text);
  const purchaseOrder = extractPurchaseOrder(text);
  const paymentTerms = extractPaymentTerms(text);

  const total = extractAmount(text, ["total", "amount due", "balance due", "grand total"]);
  const subtotal = extractAmount(text, ["subtotal", "sub-total", "sub total", "net amount"]);
  const tax = extractAmount(text, ["tax", "vat", "gst", "sales tax", "tax amount"]);

  const lineItems = extractLineItems(text);

  const calculatedSubtotal = lineItems.length > 0
    ? Math.round(lineItems.reduce((s, i) => s + i.line_total, 0) * 100) / 100
    : null;

  const fields: InvoiceResult["extracted_fields"] = {
    invoice_number: invoiceNumber,
    date,
    due_date: dueDate,
    subtotal: subtotal ?? calculatedSubtotal,
    tax,
    total,
    vendor,
    currency,
    purchase_order: purchaseOrder,
    payment_terms: paymentTerms,
  };

  const validationRules: ValidationRule[] = [
    ...validateDates(date, dueDate),
    ...validateAmounts(fields.subtotal, tax, total, lineItems),
  ];

  if (invoiceNumber) {
    validationRules.push({ field: "invoice_number", valid: true, message: "Invoice number extracted" });
  } else {
    validationRules.push({ field: "invoice_number", valid: false, message: "Invoice number not found" });
  }

  const anomalies = detectAnomalies(fields, lineItems, validationRules);

  return { extracted_fields: fields, line_items: lineItems, validation_results: validationRules, anomalies };
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  validateInput(input);
  if (!isConfigured()) {
    const result = deterministicExtract(input);
    return { status: "completed", input, result, method: "deterministic", timestamp: new Date().toISOString() };
  }
  const system = `You are an expert invoice processor. Extract all invoice fields from the text. Return JSON with: extracted_fields (invoice_number, date, due_date, subtotal, tax, total, vendor, currency, purchase_order, payment_terms), line_items (array of {description, quantity, unit_price, line_total}), validation_results (array of {field, valid, message}), anomalies (array of {field, severity, message}).`;
  const user = `Invoice:\n${input}\n\nExtract all invoice data, validate amounts, parse line items, and flag any anomalies.`;
  const result = await extractJSON<InvoiceResult>(system, user);
  return { status: "completed", input, result, method: "llm", timestamp: new Date().toISOString() };
}
