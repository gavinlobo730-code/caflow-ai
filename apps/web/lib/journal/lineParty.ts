/**
 * Which lines of a manual journal can name somebody, and what they can settle (POST-B-180, POST-B-186). Pure: the accounts, the parties and the open documents are
 * the server's answers, and the server asks all of it again when the entry is saved.
 */

export type PartyKind = "customer" | "vendor";

/** The client's Trade Receivables and Trade Payables, as the server resolves them. `null` where the client has no such account yet. */
export interface PartyAccounts { customer: string | null; vendor: string | null }

export interface OpenDocument { id: string; number: string | null; date: string; outstanding_paise: number }

/** What a line's names are sent as. */
export interface LineNames {
  customer_id?: string; vendor_id?: string; settles_invoice_id?: string; settles_bill_id?: string;
}

/** Whom a line on this account is for: a customer on Trade Receivables, a supplier on Trade Payables, nobody anywhere else. */
export function partyKindOf(accountId: string, accounts: PartyAccounts | null): PartyKind | null {
  if (!accountId || !accounts) return null;
  if (accountId === accounts.customer) return "customer";
  return accountId === accounts.vendor ? "vendor" : null;
}

/** The side a document is settled on: a credit lowers what a customer owes, a debit what a supplier is owed. */
export function settlingSide(kind: PartyKind): "debit" | "credit" {
  return kind === "customer" ? "credit" : "debit";
}

/** Whether to offer the documents: the amount is on the settling side, there is no amount yet, or one is chosen already and has to be clearable. */
export function offersDocuments(kind: PartyKind, line: { debit: string; credit: string; settles_id: string }): boolean {
  const other = settlingSide(kind) === "credit" ? line.debit : line.credit;
  return line.settles_id !== "" || other.trim() === "";
}

export function namesToSend(kind: PartyKind | null, partyId: string, settlesId: string): LineNames {
  if (!kind || !partyId) return {};
  return kind === "customer"
    ? { customer_id: partyId, ...(settlesId ? { settles_invoice_id: settlesId } : {}) }
    : { vendor_id: partyId, ...(settlesId ? { settles_bill_id: settlesId } : {}) };
}

/** The line's own document first where the list no longer holds it: an entry on the books has already settled it, so it may have nothing left. */
export function withTheLinesOwn(documents: OpenDocument[], settlesId: string, settlesNo: string | null | undefined): { id: string; number: string; left: number | null }[] {
  const open = documents.map((d) => ({ id: d.id, number: d.number ?? "No number", left: d.outstanding_paise as number | null }));
  if (!settlesId || open.some((d) => d.id === settlesId)) return open;
  return [{ id: settlesId, number: settlesNo || "The document this line settles", left: null }, ...open];
}
