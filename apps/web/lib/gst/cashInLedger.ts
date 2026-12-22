/**
 * What the CA types for the cash that stayed in the electronic cash ledger from the due date until the return was filed (POST-A-599).
 *
 * Rule 88B(1)'s proviso leaves that cash out of the interest on a late GSTR-3B, and the ledger is on the portal, so the figure is the CA's.
 * This turns four typed boxes into what the server takes, and nothing else: which part of it reduces the interest is the server's.
 */
import { paiseFromRupeeInput, unreadableBoxesSentence } from "../money/rupeeInput.ts";

export const CASH_HEADS = [["igst", "IGST"], ["cgst", "CGST"], ["sgst", "SGST / UTGST"], ["cess", "Cess"]] as const;
export type CashHead = (typeof CASH_HEADS)[number][0];
export type CashInLedgerText = Record<CashHead, string>;

export const NO_CASH_TYPED: CashInLedgerText = { igst: "", cgst: "", sgst: "", cess: "" };

/** `refused` where a typed box cannot be read; otherwise `body`, null when all four are blank ("not given", which the server says). */
export function cashInLedgerBody(typed: CashInLedgerText): { refused: string | null; body: Record<CashHead, number> | null } {
  const refused = unreadableBoxesSentence(CASH_HEADS.map(([head, label]) => [`${label} in the cash ledger`, typed[head]]));
  if (refused) return { refused, body: null };
  if (CASH_HEADS.every(([head]) => typed[head].trim() === "")) return { refused: null, body: null };
  const typedIn = (head: CashHead) => (typed[head].trim() === "" ? 0 : paiseFromRupeeInput(typed[head]) ?? 0);
  return { refused: null, body: { igst: typedIn("igst"), cgst: typedIn("cgst"), sgst: typedIn("sgst"), cess: typedIn("cess") } };
}
