import { formatPaise } from "@/lib/services/formatting";
import { type DayBookEntry } from "@/lib/api";

/** Types and helpers the client's books screens share (moved out of the client Accounting page, 11-12-2026, IST). */

// ── Shared types ───────────────────────────────────────────────────────────

export interface Account {
  id: string;
  account_code: string;
  account_name: string;
  account_type: "Asset" | "Liability" | "Equity" | "Revenue" | "Expense";
  account_subtype: string | null;
  is_active: boolean;
  client_id: string | null;
}

export interface JournalEntry {
  id: string;
  entry_date: string;
  reference_no: string | null;
  /** The running number it took when posted; null for a draft, a document with its own number, or an entry posted before the numbers began. */
  voucher_no?: string | null;
  narration: string;
  entry_type: string;
  is_posted: boolean;
  // "manual" = a CA typed this in via New Journal Entry; anything else (or
  // null, for entries posted before this column was consistently set) is a
  // system-generated posting (invoice/bill GL entries, inventory COGS/
  // capitalisation, opening balances, corrections, etc.) — see the "Show
  // system entries" toggle below.
  source_type: string | null;
  lines: { account_id: string; debit_paise: number; credit_paise: number; narration: string | null }[];
  /** A Day Book row carries its own total, summed by the database, and no lines (POST-A-091). The Journal tab's rows
   *  carry their lines and the total is summed from them. */
  debit_paise?: number;
}

/** What an entry's Amount is: the Day Book's own total, or the sum of the debit lines a Journal row carries. */
export function entryAmountPaise(e: JournalEntry): number {
  return e.debit_paise ?? (e.lines ?? []).reduce((sum, l) => sum + l.debit_paise, 0);
}

/** A Day Book entry as the table's row. The Day Book lists POSTED entries only, so the status is not asked of the
 *  server and the Status column is not shown there. */
export function dayBookRow(e: DayBookEntry): JournalEntry {
  return {
    id: e.entry_id, entry_date: e.entry_date, reference_no: e.reference_no, voucher_no: e.voucher_no ?? null,
    narration: e.narration ?? "", entry_type: e.entry_type ?? "", is_posted: true,
    source_type: e.source_type, lines: [], debit_paise: e.debit_paise,
  };
}

// Backend-computed ledger row (running balance comes from the engine, not React).
export interface LedgerLine {
  entry_id: string;
  entry_date: string;
  narration: string | null;
  reference_no: string | null;
  voucher_no?: string | null;
  debit_paise: number;
  credit_paise: number;
  running_balance_paise: number;
  is_debit: boolean;
  /** ACC-22 — the DOCUMENT behind the entry. Both keys are always sent and are
   *  null where the entry carries none, so "no document" and "this build did
   *  not send it" are not the same state. */
  source_type: string | null;
  source_id: string | null;
}
export interface LedgerView {
  account_name: string;
  opening_balance_paise: number;
  opening_is_debit: boolean;
  closing_balance_paise: number;
  closing_is_debit: boolean;
  total_debit_paise: number;
  total_credit_paise: number;
  lines: LedgerLine[];
  /** Lines in the whole WINDOW, not on this page — the opening, closing and
   *  totals above describe the window too, so the footer stays put as the
   *  reader pages. Absent from the unpaged (no-database) fallback. */
  total_lines?: number;
}

// Aggregated balance per account (from journal lines)
export interface AccountBalance {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  account_subtype: string | null;
  // Authoritative Schedule III caption from the backend (domain/reporting/
  // builders.py via schedule_iii.pl_bucket), when the caller supplies one.
  // Optional so non-P&L callers of this type (Trial Balance, Balance Sheet
  // rows) are unaffected.
  schedule_iii_caption?: string | null;
  net_paise: number; // positive = normal balance side
}

// ── Helpers ────────────────────────────────────────────────────────────────

// Shared money formatter (paise → ₹). Preserves the sign so a negative amount
// never renders as positive (audit M15). Ledger Dr/Cr callers pass abs values.
export function fmt(paise: number): string {
  return paise === 0 ? "—" : formatPaise(paise);
}

// Report lines can carry a synthetic id (e.g. "__retained__" for a computed
// Retained Earnings rollup) instead of a real chart-of-accounts id — those
// have no ledger of their own, so drill-down must skip them.
export function isDrillableAccount(id?: string): boolean {
  return !!id && !id.startsWith("__");
}

// Schedule III caption classification (plBucket/bsBucket/PL_REV_ORDER/
// PL_EXP_ORDER) now lives in lib/accounting/scheduleIiiCaptions.ts, imported
// above — pulled out of this file so it's covered by an automated test
// (a page.tsx with JSX can't be imported by the project's plain Node test
// runner).

// ── Utility ────────────────────────────────────────────────────────────────

export function groupBy<T>(arr: T[], key: (item: T) => string): Record<string, T[]> {
  return arr.reduce<Record<string, T[]>>((acc, item) => {
    const k = key(item);
    if (!acc[k]) acc[k] = [];
    acc[k].push(item);
    return acc;
  }, {});
}
