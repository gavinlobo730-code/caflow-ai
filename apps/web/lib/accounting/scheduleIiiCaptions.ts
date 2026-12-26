/**
 * Schedule III (Companies Act 2013, Parts I & II) presentation caption
 * classification, mirroring the authoritative Python implementation in
 * domain/reporting/schedule_iii.py (pl_bucket / bs_bucket).
 *
 * The backend attaches its own computed caption to every P&L line AND every
 * Balance Sheet line (builders.py's schedule_iii_caption field) — these
 * functions are used ONLY as a fallback for the brief window where the
 * frontend has redeployed ahead of the backend. Pulled into their own module
 * (instead of living inline in accounting/page.tsx) so they're importable from
 * a plain test file — that file has JSX, which the project's Node test runner
 * can't parse, and untestable classification logic is exactly what let two
 * caption-string mismatches (one live, one latent) ship unnoticed on
 * 2026-07-25.
 *
 * WHAT A FALLBACK CAN AND CANNOT DO, because it is the whole reason the
 * Balance Sheet had to stop using this one as its primary source.
 *
 * These functions see a type and a subtype. They do NOT see the account's
 * `schedule_iii_mapping` — the CA's explicit choice on the mapping screen —
 * because that column is not on the line. So a mapped account classified here
 * is classified as if nobody had ever mapped it. Measured against production
 * on 11-09-2026, with the Balance Sheet grouping by bsBucket: 13 of the 26
 * mapped balance-sheet accounts were presented under a different caption than
 * the year-end statements gave them, including a Long-term Investment shown as
 * Other Current Assets.
 *
 * That is tolerable for ONE deploy's worth of skew and unacceptable as a
 * steady state, which is the difference between a fallback and a second
 * implementation.
 *
 * THE STRINGS BELOW ARE THE ENGINE'S, EXACTLY. They were not, until
 * 11-09-2026: this module said Tangible Assets / Intangible Assets /
 * Non-Current Investments where domain/reporting/schedule_iii.py says Tangible
 * Fixed Assets / Intangible Fixed Assets / Long-term Investments, and it had a
 * "Tax Liabilities" the engine has never had. A fallback that returns a
 * caption the engine does not know is not a fallback — it is the drift it was
 * meant to cover for. scheduleIiiCaptions.test.ts pins every one of them to
 * the list the API serves.
 */

// Schedule III P&L bucket — Companies Act 2013, Schedule III, Part II
export function plBucket(type: string, subtype: string | null): string {
  const s = (subtype ?? "").toLowerCase();
  if ((type === "Revenue" || type === "Expense") && s.includes("exceptional")) return "Exceptional items";
  if (type === "Revenue") {
    if (s.includes("other income") || s.includes("non-operating")) return "Other income";
    return "Revenue from operations";
  }
  if (type === "Expense") {
    // Precise phrases only — mirrors domain/reporting/schedule_iii.py::pl_bucket
    // exactly. A bare s.includes("cost") here previously also matched "Finance
    // Costs" (and would match "Employee Cost"), misfiling it as "Cost of
    // Materials Consumed" before the finance-specific check below ever ran —
    // caught alongside the "Cost of Materials" vs "Cost of materials consumed"
    // mismatch on 2026-07-25, though this one was still latent (only reachable
    // via this fallback, which the live backend caption currently bypasses).
    if (s.includes("material") || s.includes("cost of goods") || s.includes("cogs") || s.includes("purchase"))
      return "Cost of materials consumed";
    if (s.includes("employee") || s.includes("salary") || s.includes("payroll") || s.includes("wages") || s.includes("staff"))
      return "Employee benefits expense";
    if (s.includes("depreciation") || s.includes("amortisation") || s.includes("amortization"))
      return "Depreciation and amortisation expense";
    if (s.includes("finance") || s.includes("interest") || s.includes("bank charge") || s.includes("borrowing cost"))
      return "Finance costs";
    if (s.includes("tax")) return "Tax expense";
    return "Other expenses";
  }
  return "Other";
}

// Schedule III Balance Sheet bucket — Companies Act 2013, Schedule III, Part I
export function bsBucket(type: string, subtype: string | null): string {
  const s = (subtype ?? "").toLowerCase();
  if (type === "Asset") {
    if (s.includes("intangible") && (s.includes("under development") || s.includes("in progress")))
      return "Intangible assets under development";
    if (s.includes("intangible") || s.includes("goodwill") || s.includes("patent") || s.includes("trademark"))
      return "Intangible assets";
    // BEFORE the tangible test, whose keywords a subtype like "Capital Work in
    // Progress - Plant" would otherwise match first — presenting an asset
    // under construction as one in use. Same order as the engine's.
    if (s.includes("work in progress") || s.includes("work-in-progress") ||
        s.includes("cwip") || s.includes("capital work") || s.includes("under construction"))
      return "Capital work-in-progress";
    if (s.includes("fixed") || s.includes("plant") || s.includes("machinery") || s.includes("building") ||
        s.includes("furniture") || s.includes("vehicle") || s.includes("tangible") || s.includes("equipment"))
      return "Property, Plant and Equipment";
    if (s.includes("investment")) return "Non-current investments";
    if (s.includes("receivable") || s.includes("debtor")) return "Trade receivables";
    if (s.includes("cash") || s.includes("bank")) return "Cash and cash equivalents";
    if (s.includes("inventor") || s.includes("stock")) return "Inventories";
    if (s.includes("prepaid") || s.includes("advance")) return "Short-term loans and advances";
    return "Other current assets";
  }
  if (type === "Liability") {
    if (s.includes("payable") || s.includes("creditor")) return "Trade payables";
    // Short-term FIRST: the seeded subtype "Short Term Loan" contains "term
    // loan", so testing long-term first presented every working-capital loan
    // as a non-current borrowing (same fix as domain/reporting/schedule_iii.py).
    if (s.includes("short term") || s.includes("overdraft") || s.includes("cc limit") || s.includes("cash credit"))
      return "Short-term borrowings";
    if (s.includes("long term") || s.includes("term loan") || s.includes("debenture") || s.includes("mortgage"))
      return "Long-term borrowings";
    // NOT "Tax Liabilities". That caption exists nowhere in Schedule III and
    // nowhere in the engine; it was this module's own invention, and five tax
    // accounts in production that the CA had mapped to Other Current
    // Liabilities were displayed under it. Schedule III Part I puts statutory
    // dues in Other Current Liabilities, which is also what
    // domain/reporting/schedule_iii.py returns.
    if (s.includes("tax") || s.includes("gst") || s.includes("tds") || s.includes("duty"))
      return "Other current liabilities";
    return "Other current liabilities";
  }
  if (type === "Equity") {
    if (s.includes("share warrant")) return "Money received against share warrants";
    if (s.includes("share application") || s.includes("application money")) return "Share application money pending allotment";
    if (s.includes("capital") || s.includes("share")) return "Share capital";
    return "Reserves and surplus";
  }
  return "Other";
}

// The ORDER a statement presents its captions in. Kept in the engine's own
// order (domain/reporting/schedule_iii.py's PROFIT_LOSS_CAPTIONS /
// BALANCE_SHEET_CAPTIONS) and pinned to it by scheduleIiiCaptions.test.ts.
//
// A caption missing from one of these lists is not lost — the screens render
// anything uncovered in an "extra" group — but it appears out of order and
// outside the statement's shape.
//
// "Tax expense" is missing from PL_EXP_ORDER ON PURPOSE and stays missing.
// Schedule III Part II presents tax BELOW profit before tax, and this tab has
// no below-the-line row; listing it among the operating expenses would fold it
// into total expenses, which is a worse presentation than the extra-bucket
// fallback that renders it separately. scheduleIiiCaptions.test.ts pins the
// exception so it cannot be "tidied" back in — which is what nearly happened
// on 11-09-2026 while the captions were being aligned to the engine.
// "Exceptional items" is missing for the same reason (Part II, VI).
export const PL_REV_ORDER = ["Revenue from operations", "Other income"];
export const PL_EXP_ORDER = [
  // Purchases of Stock-in-Trade and Changes in inventories follow materials consumed, in Part II's own order (POST-A-595).
  "Cost of materials consumed", "Purchases of Stock-in-Trade",
  "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade",
  "Employee benefits expense", "Finance costs",
  "Depreciation and amortisation expense", "Other expenses",
];

// In Division I's own order, non-current before current (POST-A-595 added the deferred tax asset, the long-term loans and
// advances, the other non-current assets and the current investments).
export const BS_ASSET_ORDER = [
  "Property, Plant and Equipment", "Intangible assets", "Capital work-in-progress", "Intangible assets under development",
  "Non-current investments", "Deferred tax assets (net)", "Long-term loans and advances", "Other non-current assets",
  "Current investments", "Inventories",
  "Trade receivables", "Short-term loans and advances", "Cash and cash equivalents", "Other current assets",
];
export const BS_LIAB_ORDER = [
  // "Deferred tax liabilities (Net)" is the engine's and was absent here, so a client
  // carrying one saw it in the uncovered group rather than among the
  // non-current liabilities where Schedule III puts it. "Tax Liabilities" is
  // gone: see bsBucket. The other long-term liabilities and both provisions are POST-A-595's.
  "Long-term borrowings", "Deferred tax liabilities (Net)", "Other Long-term liabilities", "Long-term provisions",
  "Short-term borrowings", "Trade payables", "Other current liabilities", "Short-term provisions",
];
// Money received against share warrants is in the shareholders' funds, and share application money is the heading after them.
export const BS_EQ_ORDER = [
  "Share capital", "Reserves and surplus", "Money received against share warrants", "Share application money pending allotment",
];
