import { processItem } from "./core.js";

export interface Invoice {
  vendor: string;
  invoiceNumber: string;
  date: string;
  dueDate?: string;
  currency: string;
  total: number;
  lineItems: { description: string; amount: number }[];
}

export async function extract(text: string): Promise<Invoice> {
  const result = await processItem(text);
  return result.result as Invoice;
}

export async function run(args: any): Promise<any> {
  const result = await processItem(args.text || args.input || "");
  return { configured: true, ...result };
}
