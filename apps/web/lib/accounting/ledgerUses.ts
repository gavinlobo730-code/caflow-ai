import type { LedgerUse } from "@/lib/api";

/** What the screen says about one use: the server's problem, the ledger, or where it goes instead. No choice is made here. */
export function whereItGoes(use: LedgerUse): string {
  if (use.problem) return use.problem;
  if (use.account) return `${use.account.account_code} ${use.account.account_name}`;
  return use.goes_to ? `None of its own: it goes to the ledger for ${use.goes_to}.` : "No ledger yet. Posting it is refused until there is one.";
}

/** The uses somebody has to settle: two ledgers could be it, or there is none and nothing takes its place. */
export function unsettled(uses: LedgerUse[]): LedgerUse[] {
  return uses.filter((u) => u.problem !== null || (u.account === null && u.goes_to === null));
}

/** The ledgers that may be offered for a use: its own type, and income and expense for each other, as the server allows. */
export function offered<T extends { account_type: string }>(use: LedgerUse, ledgers: T[]): T[] {
  const both = ["Revenue", "Expense"];
  return ledgers.filter((l) => l.account_type === use.account_type || (both.includes(use.account_type) && both.includes(l.account_type)));
}
