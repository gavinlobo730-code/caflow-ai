/**
 * The shapes of the three statements as the reporting API sends them, and the year range the statements ask for,
 * shared by the Accounting tab that shows them and the Reports page's export that writes them to a file (POST-A-680).
 * Moved here, unchanged, so the two read one definition rather than two that can drift.
 */

export interface TrialRow {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  total_debit_paise: number;
  total_credit_paise: number;
  /** ACC-08 — present only on a PERIOD trial balance (one sent with a
   *  start_date). The closing columns above keep their meaning either way. */
  opening_debit_paise?: number;
  opening_credit_paise?: number;
  period_debit_paise?: number;
  period_credit_paise?: number;
}

// Backend trial-balance payload (authoritative totals computed server-side).
export interface TBApiData {
  lines: TrialRow[];
  total_debit_paise: number;
  total_credit_paise: number;
  is_balanced: boolean;
  /** Echoed back when the request was for a period; absent on the
   *  inception-to-date form, which is what makes it the flag to render on. */
  start_date?: string;
  /** Why a period could not be honoured — cash basis. The backend's sentence;
   *  never derived here. */
  period_gap?: string;
}

export function fyDateRange(fy: string): { start: string; end: string } {
  const [startYear] = fy.split("-");
  const y = parseInt(startYear, 10);
  return { start: `${y}-04-01`, end: `${y + 1}-03-31` };
}

// Account-level line returned by the backend P&L (accrual & cash).
export interface PLApiLine {
  account_id: string;
  account_name: string;
  account_code?: string;
  account_subtype?: string | null;
  // Authoritative Schedule III caption computed server-side (domain/
  // reporting/builders.py, via the same pl_bucket() the /schedule-iii
  // endpoint uses). Optional only so a not-yet-redeployed backend degrades
  // gracefully to the local plBucket() fallback below, never a blank/broken
  // grouping — Cloudflare Pages and Render deploy independently here.
  schedule_iii_caption?: string | null;
  amount_paise: number;
}
export interface PLApiData {
  revenue: { lines: PLApiLine[]; total_paise: number };
  // Cost of Goods Sold — kept in its OWN section by the backend (domain/
  // reporting/builders.py::profit_loss), separate from operating_expenses, so
  // Gross Profit can be computed there. A Schedule III P&L has one "Cost of
  // Materials Consumed" caption that this section's lines bucket into
  // alongside operating_expenses' "Purchases" line (see plBucket below) —
  // omitting this section here silently dropped COGS from every on-screen
  // and exported P&L (same defect class as the backend fix in
  // domain/reporting/schedule_iii.py, task 2026-07-25).
  cost_of_sales: { lines: PLApiLine[]; total_paise: number };
  operating_expenses: { lines: PLApiLine[]; total_paise: number };
  net_profit_paise: number;
}

// Account-level shapes returned by the backend balance sheet (accrual & cash).
export interface BSApiLine {
  account_id?: string;
  account_name: string;
  account_code?: string;
  account_subtype?: string | null;
  // The AUTHORITATIVE Schedule III caption, from domain/reporting/builders.py
  // via schedule_iii.classify — which reads the account's own
  // schedule_iii_mapping, the CA's explicit choice on the mapping screen.
  // builders.balance_sheet has always sent it; this interface did not declare
  // it and fromSection below dropped it. See the comment there.
  schedule_iii_caption?: string | null;
  balance_paise: number;
}
export interface BSApiSection { label: string; lines: BSApiLine[]; total_paise: number }
export interface BSApiData {
  assets: BSApiSection[];
  liabilities: BSApiSection[];
  equity: BSApiSection[];
  total_assets_paise: number;
  total_liabilities_equity_paise: number;
  is_balanced: boolean;
  /** The placements that are a reading rather than the text's words or the CA's mapping (POST-A-726 point (11)): the server's
   *  sentence and the accounts it reaches. Absent from an older server. */
  readings?: { caption: string; accounts: string[]; sentence: string }[];
}
