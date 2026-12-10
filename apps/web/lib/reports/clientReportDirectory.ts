/**
 * The one place a client's reports are listed (POST-A-680, the owner's decision of 7-12-2026).
 *
 * A DIRECTORY, NOT A SECOND COPY OF ANYTHING. Every entry opens the screen that already computes that report, so a
 * report that is listed here keeps what it reads and computes; only where it is reached from changes. An entry names a
 * screen that exists today: nothing here is a link to something planned.
 *
 * The groups follow the owner's list (the way QuickBooks groups them): Financial statements, Who owes you, What you owe,
 * GST, TDS, Payroll, Inventory, Fixed assets, Analysis, Export and share. Two more carry what that list has no heading
 * for and the old page listed: Books and ledgers, and Income tax.
 *
 * Pure: the page draws it, the search and the favourites are functions over it, and a test reads it.
 */

export interface ReportEntry {
  id: string;
  title: string;
  desc: string;
  /** Relative to `/clients/{id}/`. A tab or a view is a query parameter, never a new route (decision D10). */
  href: string;
  statute?: string;
  /** Other words a person might search for it by. */
  keywords?: string;
  /** Listed only for a client whose foreign-currency books are switched on, or only for a Companies Act company (Schedule
   *  III binds companies, lib/entityObligations.usesScheduleIII, so it is not offered as a firm's or a proprietor's format). */
  onlyWhen?: "multiCurrency" | "company";
}

export interface ReportGroup {
  id: string;
  title: string;
  desc: string;
  reports: ReportEntry[];
}

export const REPORT_GROUPS: ReportGroup[] = [
  {
    id: "financial",
    title: "Financial statements",
    desc: "Schedule III statements for the year, and the trial balance under them",
    reports: [
      { id: "pl", title: "Profit & Loss", desc: "Statement of profit and loss for the year",
        href: "accounting?tab=pl", statute: "Schedule III Part II", keywords: "p&l pnl income statement" },
      { id: "bs", title: "Balance Sheet", desc: "Balance sheet as at the year end",
        href: "accounting?tab=balance-sheet", statute: "Schedule III Part I" },
      { id: "schedule-iii", title: "Schedule III statements",
        desc: "Balance Sheet and Profit & Loss in the Schedule III layout, with the preceding year beside them",
        href: "reports?view=schedule-iii", statute: "Companies Act §129 with Schedule III", keywords: "schedule 3 financial statements comparatives",
        onlyWhen: "company" },
      { id: "cf", title: "Cash Flow", desc: "Indirect-method cash flow statement",
        href: "accounting?tab=cashflow", statute: "AS-3" },
      { id: "tb", title: "Trial Balance", desc: "Every account's debit and credit for the period",
        href: "accounting?tab=trial", keywords: "tb" },
      { id: "year-end", title: "Year-end close", desc: "Each year's close: its adjustments, review and approval",
        href: "year-end", keywords: "year end finalisation" },
    ],
  },
  {
    id: "books",
    title: "Books and ledgers",
    desc: "The account-level detail behind the statements",
    reports: [
      { id: "day-book", title: "Day Book", desc: "Every posted entry, day by day", href: "accounting?tab=day-book",
        keywords: "daybook vouchers" },
      { id: "journal", title: "Journal", desc: "Entries written by hand; entries the product posts are on the Day Book",
        href: "accounting?tab=journal", keywords: "journal entries jv" },
      { id: "coa", title: "Chart of Accounts", desc: "Every account, its type and subtype (the balances are on the Trial Balance)",
        href: "accounting?tab=coa", keywords: "ledgers accounts" },
      { id: "bank-book", title: "Cash & Bank Book",
        desc: "The bank ledger: running balance, cleared status, and the check against the statement's own balance",
        href: "reports/bank-book", keywords: "cash book bank book" },
      { id: "bank-rec", title: "Bank reconciliation", desc: "Each bank account's statement lines matched against the books",
        href: "bank?tab=reconcile", keywords: "brs" },
      { id: "verify", title: "Verify Books", desc: "Integrity checks across the ledger", href: "accounting?tab=verify-books" },
    ],
  },
  {
    id: "receivables",
    title: "Who owes you",
    desc: "What this client's customers still owe it",
    reports: [
      { id: "ar-ageing", title: "Receivables ageing",
        desc: "Trade receivables by age from the due date, with the open invoices behind each bucket",
        href: "reports/ageing", statute: "Schedule III (2021 amendment)", keywords: "debtors ageing aging outstanding" },
      { id: "customer-statements", title: "Customer statements", desc: "Each customer's account, ready to send",
        href: "sales?tab=statements", keywords: "debtors statement of account" },
      { id: "overdue-interest", title: "Overdue interest", desc: "Interest on late payment, worked out and prepared as a draft",
        href: "sales?tab=interest", keywords: "late payment interest" },
      { id: "pdc-received", title: "Post-dated cheques received", desc: "Cheques held from customers and when each falls due",
        href: "sales?tab=post-dated-cheques", keywords: "pdc" },
    ],
  },
  {
    id: "payables",
    title: "What you owe",
    desc: "What this client still owes its suppliers",
    reports: [
      { id: "ap-ageing", title: "Payables ageing",
        desc: "Trade payables by age, micro and small enterprises apart, with the open bills behind each bucket",
        href: "reports/ageing", statute: "Schedule III (2021 amendment)", keywords: "creditors ageing aging msme" },
      { id: "supplier-statements", title: "Supplier statements", desc: "Each supplier's account as these books record it",
        href: "purchases?tab=statements", keywords: "creditors vendor statement" },
      { id: "pdc-issued", title: "Post-dated cheques issued", desc: "Cheques given to suppliers and when each falls due",
        href: "purchases?tab=post-dated-cheques", keywords: "pdc" },
    ],
  },
  {
    id: "gst",
    title: "GST",
    desc: "Returns computed from the books, and the reconciliations behind them",
    reports: [
      { id: "gstr1", title: "GSTR-1", desc: "Outward supplies for the period, built from the books",
        href: "compliance/gst?tab=gstr1", statute: "CGST Act §37" },
      { id: "gstr3b", title: "GSTR-3B", desc: "The monthly summary return and its set-off",
        href: "compliance/gst?tab=gstr3b", statute: "CGST Act §39" },
      { id: "gstr2b", title: "GSTR-2B reconciliation", desc: "Purchase bills matched against what suppliers filed",
        href: "compliance/gst?tab=gstr2b", statute: "CGST Act §16(2)(aa)", keywords: "2b itc match" },
      { id: "itc", title: "ITC register", desc: "Input tax credit claimed, held back and reversed",
        href: "compliance/gst?tab=itc", keywords: "input tax credit reversal" },
      { id: "gstr9", title: "GSTR-9", desc: "The annual return, from the year's own returns",
        href: "compliance/gst?tab=gstr9", statute: "CGST Act §44", keywords: "annual return" },
      { id: "gst-amendments", title: "Amendments", desc: "Corrections owed to returns already filed",
        href: "compliance/gst?tab=amendments", statute: "CGST Act §37(3)" },
      { id: "gst-history", title: "GST filing history", desc: "The returns recorded as filed",
        href: "compliance/gst?tab=history", keywords: "arn filed returns" },
    ],
  },
  {
    id: "tds",
    title: "TDS",
    desc: "Tax this client deducts and deposits",
    reports: [
      { id: "tds-workspace", title: "TDS workspace",
        desc: "Deductions, challans, quarterly returns, the 26AS reconciliation and certificates",
        href: "compliance/tds", keywords: "24q 26q 27q challan certificates form 16a" },
    ],
  },
  {
    id: "income-tax",
    title: "Income tax",
    desc: "This client's own computation and the tax credited to it",
    reports: [
      { id: "computation", title: "Tax computation", desc: "Income, disallowances, deductions and losses",
        href: "tax/computation", keywords: "itr computation of income" },
      { id: "26as", title: "26AS reconciliation", desc: "TDS credits matched against the books",
        href: "tax/26as", statute: "IT Act §285BB", keywords: "form 26as ais" },
    ],
  },
  {
    id: "payroll",
    title: "Payroll",
    desc: "What each pay run paid and withheld",
    reports: [
      { id: "salary-register", title: "Salary register", desc: "Each run's pay, deductions and net pay by employee",
        href: "payroll?tab=register", keywords: "payslips wages" },
      { id: "payroll-outputs", title: "Payroll outputs", desc: "The files each pay run produces for the statutory filings",
        href: "payroll?tab=outputs", keywords: "ecr pf esi pt tds 24q" },
    ],
  },
  {
    id: "inventory",
    title: "Inventory",
    desc: "Stock held and what it is worth",
    reports: [
      { id: "stock", title: "Stock register", desc: "Movement and valuation by item", href: "inventory",
        keywords: "stock ledger closing stock valuation" },
    ],
  },
  {
    id: "fixed-assets",
    title: "Fixed assets",
    desc: "What the client owns and how it is written down",
    reports: [
      { id: "asset-register", title: "Fixed asset register", desc: "Every asset with its cost and written-down value",
        href: "fixed-assets?tab=register", statute: "Schedule II" },
      { id: "depreciation", title: "Depreciation", desc: "Each month's charge and each asset's remaining life",
        href: "fixed-assets?tab=depreciation" },
      { id: "asset-movement", title: "Fixed asset movement", desc: "The year's additions, disposals and depreciation by class",
        href: "fixed-assets?tab=reports", keywords: "gross block net block" },
      { id: "asset-verification", title: "Physical verification", desc: "Dated counts of the assets held, asset by asset",
        href: "fixed-assets?tab=verification" },
    ],
  },
  {
    id: "analysis",
    title: "Analysis",
    desc: "Views across the statements; none of them is a statement",
    reports: [
      { id: "statement-analysis", title: "Statement analysis",
        desc: "A short narrative over the year's P&L and Balance Sheet, with the ratios it is written from",
        href: "reports?view=analysis", keywords: "ai narrative summary" },
      { id: "ratios", title: "Ratio analysis",
        desc: "The eleven prescribed ratios, both years, with the numerator and denominator disclosed and 25% movements flagged",
        href: "reports/ratios", statute: "Schedule III clause (Q)" },
      { id: "trend", title: "Multi-year trend",
        desc: "Three to ten years of Schedule III captions and the clause (Q) ratios side by side, with the movement between them",
        href: "reports/trend", keywords: "comparison years" },
      { id: "fx", title: "Foreign currency", desc: "Exposure, realised and unrealised gain or loss, open items and the rate audit",
        href: "reports?view=fx", keywords: "fx forex exchange", onlyWhen: "multiCurrency" },
    ],
  },
  {
    id: "export",
    title: "Export and share",
    desc: "The statements as Excel workbooks or on this client's portal",
    reports: [
      { id: "export-share", title: "Export and share the statements",
        desc: "Profit & Loss, Balance Sheet and Trial Balance to Excel or to the client's portal, and what has been shared",
        href: "reports?view=export", keywords: "xlsx excel download portal share" },
    ],
  },
];

/** The groups as this client sees them: an entry kept for multi-currency clients, or for companies, is left out for any
 *  other. Until the client's entity type is known `company` is false, so the entry is not offered and then withdrawn. */
export function groupsFor(groups: ReportGroup[], opts: { multiCurrency: boolean; company?: boolean }): ReportGroup[] {
  const shown = (r: ReportEntry) =>
    !r.onlyWhen || (r.onlyWhen === "multiCurrency" && opts.multiCurrency) || (r.onlyWhen === "company" && !!opts.company);
  return groups
    .map((g) => ({ ...g, reports: g.reports.filter(shown) }))
    .filter((g) => g.reports.length > 0);
}

function normalise(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9§()&]+/g, " ").trim();
}

/**
 * The groups holding a report whose name, description, statute, other words or group heading contain every word typed,
 * in any order. An empty search is every group.
 */
export function searchGroups(groups: ReportGroup[], query: string): ReportGroup[] {
  const words = normalise(query).split(" ").filter(Boolean);
  if (words.length === 0) return groups;
  return groups
    .map((g) => ({
      ...g,
      reports: g.reports.filter((r) => {
        const hay = normalise([r.title, r.desc, r.statute ?? "", r.keywords ?? "", g.title].join(" "));
        return words.every((w) => hay.includes(w));
      }),
    }))
    .filter((g) => g.reports.length > 0);
}

/** The starred reports, in the directory's own order, so the favourites card does not reshuffle as stars change. */
export function favouriteReports(groups: ReportGroup[], ids: readonly string[]): ReportEntry[] {
  const want = new Set(ids);
  return groups.flatMap((g) => g.reports.filter((r) => want.has(r.id)));
}

export function toggleFavourite(ids: readonly string[], id: string): string[] {
  return ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id];
}

/** What was stored, read back: a list of report ids, or nothing. Anything else in the store is ignored, never trusted. */
export function readFavourites(raw: string | null): string[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? [...new Set(parsed.filter((x): x is string => typeof x === "string"))] : [];
  } catch {
    return [];
  }
}

/** Where a person's stars are kept in this browser: one list per signed-in person, shared across their clients. */
export function favouritesKey(personId: string | null | undefined): string {
  return `practicesync.reportFavourites.${personId || "signed-out"}`;
}
