/**
 * Cash-flow arithmetic for the multi-period view.
 *
 * The Cash Flow tab can show one period or twelve. Rendering is the easy half;
 * the half worth testing is what happens to the NUMBERS when a single statement
 * becomes a row of them, because both mistakes available here are silent:
 *
 *   1. An account present in one column and absent from another is a ZERO in
 *      that column, not a missing row. Dropping it would make each column's
 *      account list differ from its neighbours', which destroys the comparison
 *      the split exists for.
 *   2. Flows add across contiguous periods; BALANCES DO NOT. Opening cash is
 *      the first column's opening and closing is the last column's closing.
 *      Summing those would count the cash on hand once per column — twelve
 *      times over a monthly year, and wrong by an amount that looks plausible.
 *
 * Everything here is presentation arithmetic over figures the backend already
 * computed (CLAUDE.md — no business logic in the frontend). Nothing is
 * classified, derived or re-stated: the AS-3 engine decided what is operating,
 * investing and financing, and these functions only line its answers up.
 */

export interface CFLine { account_id: string; account_name: string; amount_paise: number }
export interface CFSection { label: string; lines: CFLine[]; total_paise: number }
export interface CFRecon {
  net_profit_paise: number;
  non_operating_adjust_paise: number;
  depreciation_addback_paise: number;
  working_capital_change_paise: number;
  /** A fixed asset, a loan or interest that moved without cash. Absent from an API older than migration 881. */
  other_items_paise?: number;
  net_cash_operating_paise: number;
  ties_out: boolean;
}
export interface CFData {
  start_date: string;
  end_date: string;
  operating: CFSection;
  investing: CFSection;
  financing: CFSection;
  /** What a foreign-currency bank balance gained or lost by the rate: in the net change, and in none of the three activities. */
  exchange_effect_paise?: number;
  /** Inside the operating figure: income tax paid, less refunds. Negative when paid. */
  income_tax_paid_paise?: number;
  /** The server's own sentences on how it sorts cash. */
  how_sorted?: string[];
  net_change_paise: number;
  opening_cash_paise: number;
  closing_cash_paise: number;
  reconciles: boolean;
  non_cash_excluded_count: number;
  operating_reconciliation: CFRecon;
}

/** One displayed period. `data` is null when that column's fetch failed — the
 *  other columns still render, so one slow month cannot blank the year. */
export interface CFColumn { label: string; start: string; end: string; data: CFData | null; error: boolean }

export type CFPick = (d: CFData) => CFSection;

/**
 * Accounts appearing in one section across every column, in first-seen order.
 *
 * Keyed on account_id, falling back to the name for a backend row that omits
 * it — two different accounts sharing a display name would otherwise collapse
 * into one row and silently add together.
 */
export function cfUnion(columns: CFColumn[], pick: CFPick): { id: string; name: string }[] {
  const seen = new Map<string, string>();
  for (const c of columns) {
    if (!c.data) continue;
    for (const l of pick(c.data).lines) {
      const id = l.account_id || l.account_name;
      if (!seen.has(id)) seen.set(id, l.account_name);
    }
  }
  return Array.from(seen, ([id, name]) => ({ id, name }));
}

/** One account's amount in one column — zero when the account did not move in
 *  that period, or when the column failed to load. */
export function cfAmount(data: CFData | null, pick: CFPick, id: string): number {
  if (!data) return 0;
  return pick(data).lines.find((l) => (l.account_id || l.account_name) === id)?.amount_paise ?? 0;
}

export interface CFAggregate {
  operating: number;
  investing: number;
  financing: number;
  netChange: number;
  /** Σ of the exchange effect; what makes operating + investing + financing differ from the net change. */
  exchange: number;
  opening: number;
  closing: number;
  reconciles: boolean;
  /** True when every column loaded. False means the totals cover only part of
   *  the window, so opening + netChange will not tie to closing and the UI must
   *  say so rather than show a figure quietly missing a period. */
  complete: boolean;
  /**
   * True only when the INDIRECT operating reconciliation itself ties out
   * (`operating_reconciliation.ties_out`) in every loaded column — a
   * DIFFERENT check from `reconciles`, which also folds in the opening/closing
   * cash-balance tie-out. Kept apart so a banner can say which one actually
   * failed (apex-accounting-reports-03): a mismatch here means net profit,
   * depreciation and working-capital movements do not add up to the operating
   * cash the backend actually classified — the old single banner blamed
   * "change in cash balances" for this, which is the wrong diagnosis, since
   * that tie-out was perfectly fine.
   */
  opReconciles: boolean;
  /**
   * Σ over loaded columns of (actual operating cash − what the indirect
   * reconciliation computes from net profit, depreciation, non-operating
   * adjustments and working-capital movements). Zero whenever opReconciles is
   * true. A flow quantity — like netChange, it adds across contiguous
   * periods — so it is meaningful summed, unlike opening/closing balances.
   */
  opReconciliationDiffPaise: number;
}

/** actual operating cash minus the indirect reconciliation's own total — the
 *  same subtraction `ties_out` is a boolean of. Exported so the one place that
 *  computes it (here) is also the one place a caller reads it from. */
export function opReconciliationDiff(r: CFRecon): number {
  return r.net_cash_operating_paise - (
    r.net_profit_paise + r.non_operating_adjust_paise
    + r.depreciation_addback_paise + r.working_capital_change_paise
    + (r.other_items_paise ?? 0)
  );
}

/**
 * The summary strip for the whole window, however it was split.
 *
 * splitPeriodColumns emits contiguous, non-overlapping columns covering the
 * range, which is what makes `opening + Σ netChange = closing` hold — see
 * cashFlowTiesOut() for the check itself. Returns null when nothing loaded.
 */
export function aggregateCashFlow(columns: CFColumn[]): CFAggregate | null {
  const withData = columns.filter((c): c is CFColumn & { data: CFData } => c.data !== null);
  if (!withData.length) return null;
  const sum = (f: (d: CFData) => number) => withData.reduce((s, c) => s + f(c.data), 0);
  return {
    operating: sum((d) => d.operating.total_paise),
    investing: sum((d) => d.investing.total_paise),
    financing: sum((d) => d.financing.total_paise),
    netChange: sum((d) => d.net_change_paise),
    exchange: sum((d) => d.exchange_effect_paise ?? 0),
    // NOT summed. See the header note.
    opening: withData[0].data.opening_cash_paise,
    closing: withData[withData.length - 1].data.closing_cash_paise,
    reconciles: withData.every((c) => c.data.reconciles),
    complete: withData.length === columns.length,
    opReconciles: withData.every((c) => c.data.operating_reconciliation.ties_out),
    opReconciliationDiffPaise: sum((d) => opReconciliationDiff(d.operating_reconciliation)),
  };
}

/**
 * Whether the aggregate is internally consistent: opening + net change =
 * closing. Integer paise throughout, so this is an exact equality and not a
 * tolerance — a cash flow statement that is off by one paise is off.
 */
export function cashFlowTiesOut(agg: CFAggregate | null): boolean {
  if (!agg) return true;
  return agg.opening + agg.netChange === agg.closing;
}


/**
 * Run `fn` over `items` with at most `limit` in flight, preserving input order.
 *
 * The matrix needs this because /api/accounting/cash-flow is the slowest
 * endpoint in the product — lib/api's request() carries a note that it took
 * 53-57s for a 12,836-entry ledger, against a 45s abort budget that is
 * deliberately NOT retried on timeout. Promise.all over twelve monthly columns
 * puts twelve copies of that query on one free-tier instance simultaneously,
 * which is the fastest way to make all twelve miss the budget together.
 *
 * The same lesson is already written down one file over, on the journal bulk
 * action: "Sequential, not Promise.all — firing a dozen at once at a cold
 * free-tier instance is how a half-applied batch happens."
 *
 * Bounded rather than sequential: twelve columns one at a time would be minutes
 * of staring at a skeleton, and a small window keeps the instance responsive
 * without idling it.
 */
export async function mapWithLimit<T, R>(
  items: T[],
  limit: number,
  fn: (item: T, index: number) => Promise<R>,
): Promise<R[]> {
  const out = new Array<R>(items.length);
  let next = 0;
  const worker = async () => {
    for (;;) {
      const i = next++;
      if (i >= items.length) return;
      out[i] = await fn(items[i], i);
    }
  };
  await Promise.all(Array.from({ length: Math.min(Math.max(1, limit), items.length) }, worker));
  return out;
}
