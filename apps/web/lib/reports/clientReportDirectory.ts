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
  onlyWhen?: "multiCurrency" | "company" | "firmLayout";
  /** The permission the report's own first read asks, so nobody is offered a report that refuses them on arrival
   *  (POST-A-454): Verify Books runs the reconciliation checks, which ask `accounting` `approve`. */
  requires?: readonly [string, string];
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
        href: "reports?report=pl", statute: "Schedule III Part II", keywords: "p&l pnl income statement" },
      { id: "bs", title: "Balance Sheet", desc: "Balance sheet as at the year end",
        href: "reports?report=bs", statute: "Schedule III Part I" },
      { id: "schedule-iii", title: "Schedule III statements",
        desc: "Balance Sheet and Profit & Loss in the Schedule III layout, with the preceding year beside them",
        href: "reports?report=schedule-iii", statute: "Companies Act §129 with Schedule III", keywords: "schedule 3 financial statements comparatives",
        onlyWhen: "company" },
      { id: "final-accounts", title: "Final accounts",
        desc: "Trading and profit and loss account, the appropriation account and the partners' or proprietor's accounts, in the practice layout",
        href: "reports?report=final-accounts", statute: "Practice layout; Partnership Act 1932 s.13",
        keywords: "trading account partners capital current account appropriation drawings proprietor firm llp",
        onlyWhen: "firmLayout" },
      { id: "cf", title: "Cash Flow", desc: "Indirect-method cash flow statement",
        href: "reports?report=cf", statute: "AS-3" },
      { id: "tb", title: "Trial Balance", desc: "Every account's debit and credit for the period",
        href: "reports?report=tb", keywords: "tb" },
      { id: "consolidated", title: "Consolidated accounts", desc: "One balance sheet and profit and loss for the client and the companies it controls, with a column for each",
        href: "reports?report=consolidated", statute: "Companies Act §129(3), AS 21", keywords: "group accounts consolidation subsidiary branch holding company minority interest goodwill foreign" },
      { id: "year-end", title: "Year-end close", desc: "Each year's close: its adjustments, review and approval",
        href: "reports?report=year-end", keywords: "year end finalisation" },
      { id: "related-parties", title: "Related party transactions", desc: "The AS 18 disclosure: each related party, what was sold to and bought from it, and what is open",
        href: "reports?report=related-parties", statute: "AS 18, Companies Act §188", keywords: "related party disclosure directors relatives" },
      { id: "section-185", title: "Loans under section 185", desc: "Loans to directors and the parties section 185 reaches, as recorded and flagged",
        href: "reports?report=section-185", statute: "Companies Act §185", keywords: "loans to directors related party loan" },
    ],
  },
  {
    id: "books",
    title: "Books and ledgers",
    desc: "The account-level detail behind the statements",
    reports: [
      { id: "group-summary", title: "Group summary", desc: "Each of the client's own groups of accounts with what it opened at, what moved and what it closes at, opening down to the accounts and their ledgers",
        href: "reports?report=tb&grouped=1", keywords: "account groups sub-groups tally hierarchy trial balance by group" },
      { id: "day-book", title: "Day Book", desc: "Every posted entry, day by day", href: "reports?report=day-book",
        keywords: "daybook vouchers" },
      { id: "sales-register", title: "Sales register", desc: "The year's invoices by month and by customer, with the tax on each",
        href: "reports?report=sales-register", keywords: "sales book outward supplies month wise party wise customer wise" },
      { id: "purchase-register", title: "Purchase register", desc: "The year's bills by month and by supplier, with the tax on each",
        href: "reports?report=purchase-register", keywords: "purchase book inward supplies month wise party wise supplier wise vendor" },
      { id: "cost-centres", title: "Profit and loss by cost centre", desc: "Each cost centre's income and expenses for the year, from the lines that name it",
        href: "reports?report=cost-centres", keywords: "departmental result cost center profit centre division branch" },
      { id: "ledger", title: "Ledger of an account", desc: "Every entry to one account over a range of dates, with its running balance",
        href: "reports?report=ledger", keywords: "general ledger account statement gl ledger account" },
      { id: "journal", title: "Journal", desc: "Entries written by hand; entries the product posts are on the Day Book",
        href: "reports?report=journal", keywords: "journal entries jv" },
      { id: "bank-book", title: "Cash & Bank Book",
        desc: "The bank ledger: running balance, cleared status, and the check against the statement's own balance",
        href: "reports/bank-book", keywords: "cash book bank book" },
      { id: "bank-rec", title: "Bank reconciliation", desc: "Each bank account's statement lines matched against the books",
        href: "reports?report=bank-rec", keywords: "brs" },
      { id: "verify", title: "Verify Books", desc: "Integrity checks across the ledger", href: "reports?report=verify",
        requires: ["accounting", "approve"] },
    ],
  },
  {
    id: "receivables",
    title: "Who owes you",
    desc: "What this client's customers still owe it",
    reports: [
      { id: "ar-ageing", title: "Receivables ageing",
        desc: "Trade receivables by age from the due date, with the open invoices behind each bucket",
        href: "reports/ageing?tab=receivables", statute: "Schedule III (2021 amendment)", keywords: "debtors ageing aging outstanding" },
      { id: "customer-statements", title: "Customer statements", desc: "Each customer's account, ready to send",
        href: "reports?report=customer-statements", keywords: "debtors statement of account" },
      { id: "overdue-interest", title: "Overdue interest", desc: "Interest on late payment, worked out and prepared as a draft",
        href: "reports?report=overdue-interest", keywords: "late payment interest" },
      { id: "pdc-received", title: "Post-dated cheques received", desc: "Cheques held from customers and when each falls due",
        href: "reports?report=pdc-received", keywords: "pdc" },
    ],
  },
  {
    id: "payables",
    title: "What you owe",
    desc: "What this client still owes its suppliers",
    reports: [
      { id: "ap-ageing", title: "Payables ageing",
        desc: "Trade payables by age, micro and small enterprises apart, with the open bills behind each bucket",
        href: "reports/ageing?tab=payables", statute: "Schedule III (2021 amendment)", keywords: "creditors ageing aging msme" },
      { id: "supplier-statements", title: "Supplier statements", desc: "Each supplier's account as these books record it",
        href: "reports?report=supplier-statements", keywords: "creditors vendor statement" },
      { id: "pdc-issued", title: "Post-dated cheques issued", desc: "Cheques given to suppliers and when each falls due",
        href: "reports?report=pdc-issued", keywords: "pdc" },
    ],
  },
  {
    id: "gst",
    title: "GST",
    desc: "Returns computed from the books, and the reconciliations behind them",
    reports: [
      { id: "gstr1", title: "GSTR-1", desc: "Outward supplies for the period, built from the books",
        href: "reports?report=gstr1", statute: "CGST Act §37" },
      { id: "gstr3b", title: "GSTR-3B", desc: "The monthly summary return and its set-off",
        href: "reports?report=gstr3b", statute: "CGST Act §39" },
      { id: "gstr2b", title: "GSTR-2B reconciliation", desc: "Purchase bills matched against what suppliers filed",
        href: "reports?report=gstr2b", statute: "CGST Act §16(2)(aa)", keywords: "2b itc match" },
      { id: "itc", title: "ITC register", desc: "Input tax credit claimed, held back and reversed",
        href: "reports?report=itc", keywords: "input tax credit reversal" },
      { id: "gstr9", title: "GSTR-9", desc: "The annual return, from the year's own returns",
        href: "reports?report=gstr9", statute: "CGST Act §44", keywords: "annual return" },
      { id: "gst-amendments", title: "Amendments", desc: "Corrections owed to returns already filed",
        href: "reports?report=gst-amendments", statute: "CGST Act §37(3)" },
      { id: "gst-history", title: "GST filing history", desc: "The returns recorded as filed",
        href: "reports?report=gst-history", keywords: "arn filed returns" },
      // Two the product already worked out for the firm as a whole and no list named for one client (11-12-2026, IST).
      { id: "rule37", title: "ITC to reverse after 180 days", desc: "Purchase bills unpaid 180 days after their date, and the credit taken back",
        href: "reports?report=rule37", statute: "CGST Rule 37", keywords: "180 days unpaid supplier reversal interest" },
      { id: "paid-without-credit", title: "Paid, and no GST credit yet", desc: "Suppliers paid in the year whose bills are not in GSTR-2B, or whose credit the portal does not give",
        href: "reports?report=paid-without-credit", statute: "CGST Act §16(2)(aa)", keywords: "supplier payment itc missing 2b vendor not filed hold payment", requires: ["accounting", "read"] },
      { id: "missing-irn", title: "Invoices that owe an IRN", desc: "Issued invoices that need an e-invoice number and have none",
        href: "reports?report=missing-irn", statute: "CGST Rule 48(4)", keywords: "e-invoice irn einvoice" },
      { id: "eway-bills", title: "E-way bill register", desc: "Each e-way bill prepared or recorded: its invoice, vehicle, distance and validity",
        href: "reports?report=eway-bills", statute: "CGST Rule 138", keywords: "ewb eway e way bill transport vehicle validity" },
    ],
  },
  {
    id: "tds",
    title: "TDS",
    desc: "Tax this client deducts and deposits",
    reports: [
      { id: "tds-workspace", title: "TDS workspace",
        desc: "Deductions, challans, quarterly returns, the 26AS reconciliation and certificates",
        href: "reports?report=tds-workspace", keywords: "24q 26q 27q challan certificates form 16a" },
    ],
  },
  {
    id: "income-tax",
    title: "Income tax",
    desc: "This client's computation, the tax credited to it and the workings behind the return",
    reports: [
      { id: "computation", title: "Tax computation", desc: "The computations saved for the year, each with its figures and review",
        href: "reports?report=computation", keywords: "itr computation of income" },
      { id: "26as", title: "26AS reconciliation", desc: "TDS credits matched against the books",
        href: "reports?report=26as", statute: "IT Act §285BB", keywords: "form 26as ais" },
      { id: "ais", title: "AIS reconciliation", desc: "The Annual Information Statement against the books, line by line",
        href: "reports?report=ais", statute: "IT Act §285BB", keywords: "annual information statement tis" },
      { id: "section-32", title: "Depreciation under section 32", desc: "Each block of assets at its rate, as the return claims it",
        href: "reports?report=section-32", statute: "IT Act §32", keywords: "block wdv additional depreciation tax depreciation" },
      { id: "book-to-tax", title: "Book-to-tax bridge", desc: "Profit per the accounts down to taxable income, one adjustment at a time",
        href: "reports?report=book-to-tax", keywords: "reconciliation book profit taxable income" },
      { id: "msme-43bh", title: "Late payments to MSMEs", desc: "What section 43B(h) disallows for bills to micro and small suppliers paid late",
        href: "reports?report=msme-43bh", statute: "IT Act §43B(h)", keywords: "msme 43bh 45 days disallowance" },
    ],
  },
  {
    id: "payroll",
    title: "Payroll",
    desc: "What each pay run paid and withheld",
    reports: [
      { id: "salary-register", title: "Salary register", desc: "A month's pay, deductions and net pay by employee, and the full register as a file",
        href: "reports?report=salary-register", keywords: "payslips wages" },
      { id: "payroll-statutory", title: "Statutory summary", desc: "A month's PF, ESI, professional tax and TDS on salary",
        href: "reports?report=payroll-statutory", keywords: "pf esi pt tds epf contribution" },
      { id: "payroll-review", title: "Month on month and cost by department", desc: "What changed against the month before, the cost of each department and the bank advice",
        href: "reports?report=payroll-review", keywords: "variance department cost bank advice joiners leavers" },
      { id: "bonus-register", title: "Bonus register", desc: "The year's statutory bonus, employee by employee",
        href: "reports?report=bonus-register", keywords: "payment of bonus act code on wages" },
      { id: "payroll-outputs", title: "Payroll outputs", desc: "The files each pay run produces for the statutory filings",
        href: "reports?report=payroll-outputs", keywords: "ecr pf esi pt tds 24q annexure form 16" },
    ],
  },
  {
    id: "inventory",
    title: "Inventory",
    desc: "Stock held and what it is worth",
    reports: [
      { id: "stock-ageing", title: "Stock ageing",
        desc: "How long the units on hand have been held, in bands, item by item, as at today",
        href: "reports?report=stock-ageing", keywords: "ageing slow moving old stock" },
      { id: "stock", title: "Stock register", desc: "Each item's quantity and value as at a date, from the stock ledger", href: "reports?report=stock",
        keywords: "stock ledger closing stock valuation" },
    ],
  },
  {
    id: "fixed-assets",
    title: "Fixed assets",
    desc: "What the client owns and how it is written down",
    reports: [
      { id: "asset-register", title: "Fixed asset register", desc: "Every asset with its cost and written-down value",
        href: "reports?report=asset-register", statute: "Schedule II" },
      { id: "depreciation", title: "Depreciation", desc: "Each month's charge and each asset's remaining life",
        href: "reports?report=depreciation" },
      { id: "asset-movement", title: "Fixed asset movement", desc: "The year's additions, disposals and depreciation by class",
        href: "reports?report=asset-movement", keywords: "gross block net block" },
      { id: "asset-verification", title: "Physical verification", desc: "Dated counts of the assets held, asset by asset",
        href: "reports?report=asset-verification" },
    ],
  },
  {
    id: "analysis",
    title: "Analysis",
    desc: "Views across the statements; none of them is a statement",
    reports: [
      { id: "statement-analysis", title: "Statement analysis",
        desc: "A short narrative over the year's P&L and Balance Sheet, with the ratios it is written from",
        href: "reports?report=statement-analysis", keywords: "ai narrative summary" },
      { id: "ratios", title: "Ratio analysis",
        desc: "The eleven prescribed ratios, both years, with the numerator and denominator disclosed and 25% movements flagged",
        href: "reports/ratios", statute: "Schedule III, Additional Regulatory Information (xii)" },
      { id: "budget", title: "Budget vs Actuals",
        desc: "The year's budget for each income and expense account against what was posted, and where the budget is set",
        href: "reports?report=budget", keywords: "budget variance forecast plan" },
      { id: "trend", title: "Multi-year trend",
        desc: "Three to ten years of Schedule III captions and the eleven prescribed ratios side by side, with the movement between them",
        href: "reports/trend", keywords: "comparison years" },
      { id: "fx", title: "Foreign currency", desc: "Exposure, realised and unrealised gain or loss, open items and the rate audit",
        href: "reports?report=fx", keywords: "fx forex exchange", onlyWhen: "multiCurrency" },
    ],
  },
  {
    id: "export",
    title: "Export and share",
    desc: "The statements as Excel workbooks or on this client's portal",
    reports: [
      { id: "export-share", title: "Export and share the statements",
        desc: "Profit & Loss, Balance Sheet and Trial Balance to Excel or to the client's portal, and what has been shared",
        href: "reports?report=export-share", keywords: "xlsx excel download portal share" },
      { id: "month-on-one-page", title: "The month on one page",
        desc: "For the client: what was filed and deposited, the largest expenses, what customers owe and what needs doing. You check it and send it",
        href: "reports?report=month-on-one-page", keywords: "monthly summary mis client letter email send", requires: ["accounting", "read"] },
    ],
  },
];

/** The groups as this client sees them: an entry kept for multi-currency clients, or for companies, is left out for any
 *  other. Until the client's entity type is known `company` is false, so the entry is not offered and then withdrawn. */
export function groupsFor(
  groups: ReportGroup[],
  opts: { multiCurrency: boolean; company?: boolean; firmLayout?: boolean; may?: (resource: string, action: string) => boolean },
): ReportGroup[] {
  // `may` is the person's permissions once they are known; until then (or where no answer is given) nothing is withheld
  // for them, and a report that needs one says so when it is opened.
  const shown = (r: ReportEntry) =>
    (!r.requires || !opts.may || opts.may(r.requires[0], r.requires[1])) &&
    (!r.onlyWhen || (r.onlyWhen === "multiCurrency" && opts.multiCurrency) || (r.onlyWhen === "company" && !!opts.company)
      || (r.onlyWhen === "firmLayout" && !!opts.firmLayout));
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

// ── Where a report opens (the owner's decision of 11-12-2026, IST: a report opens inside Reports) ─────────────────────

/** The section an entry still opens in, in the words of the client menu, or null for one that opens inside Reports. An
 *  entry is moved inside Reports by pointing its `href` at `reports?report=` and drawing it on the Reports page; until then
 *  the list says where it goes, so a click that leaves Reports is never a surprise. */
const SECTION_NAMES: Record<string, string> = {
  "year-end": "Year End", bank: "Bank", sales: "Sales", purchases: "Purchases", compliance: "Compliance", tax: "Tax",
  payroll: "Payroll", inventory: "Inventory", "fixed-assets": "Fixed Assets", accounting: "Accounting",
};

export function opensElsewhere(entry: Pick<ReportEntry, "href">): string | null {
  const first = entry.href.split(/[/?]/)[0];
  if (first === "reports") return null;
  return SECTION_NAMES[first] ?? first;
}

/** The old `?view=` names of the Reports page's four views, kept so a saved link still opens its report. */
const LEGACY_VIEWS: Record<string, string> = {
  export: "export-share", analysis: "statement-analysis", fx: "fx", "schedule-iii": "schedule-iii",
};

/** The Accounting tabs that were reports and now open in Reports, by the report each became. An old link or bookmark to
 *  one of these tabs is sent to its report. */
export const ACCOUNTING_TAB_REPORTS: Readonly<Record<string, string>> = {
  "day-book": "day-book", trial: "tb", pl: "pl", "balance-sheet": "bs", cashflow: "cf", "verify-books": "verify", budget: "budget",
};

/** The report a Reports address shows: `reports?report=`, an old `reports?view=`, or one of the four report pages under
 *  `reports/`. Null is the Reports home. `path` is the address's path after `/clients/{id}`. */
export function reportAt(path: string, params: { get(name: string): string | null }): string | null {
  const tail = path.replace(/\/+$/, "").split("/reports")[1] ?? "";
  if (tail === "/ageing") return params.get("tab") === "payables" ? "ap-ageing" : "ar-ageing";
  if (tail === "/bank-book") return "bank-book";
  if (tail === "/ratios") return "ratios";
  if (tail === "/trend") return "trend";
  if (tail !== "") return null;
  const report = params.get("report");
  if (report) return report;
  const view = params.get("view");
  return view ? (LEGACY_VIEWS[view] ?? null) : null;
}

/** The entry and its group for a report id, in the groups this client sees. */
export function findReport(groups: ReportGroup[], id: string | null): { group: ReportGroup; entry: ReportEntry } | null {
  if (!id) return null;
  for (const group of groups) {
    const entry = group.reports.find((r) => r.id === id);
    if (entry) return { group, entry };
  }
  return null;
}
