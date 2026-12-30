import { AI_NAME } from "../brand.ts";
/**
 * Every screen in this product, named the way a CA would look for it.
 *
 * WHY A HAND-WRITTEN INVENTORY AND NOT THE ROUTE TABLE. The route is the worst
 * possible name. The §43B(h) working was `/accounting/msme-tracker` and nobody
 * typed "tracker"; `/settings/statutory-values` is where the PT slabs live and
 * nobody types "values". A CA types the FORM NUMBER, the SECTION, or the word
 * their firm has always used — "gstr1", "24Q", "43bh", "26AS", "form 16",
 * "BRS", "pass book". Almost none of that appears in a path.
 *
 * So `synonyms` is where the statutory vocabulary lives, and it is the half
 * that makes the palette worth opening. A name alone would only find the
 * screens somebody could already see in a menu.
 *
 * SCREENS ARE LOCAL; ENTITIES ARE NOT. This list ships in the bundle, so it
 * matches on the first keystroke with no round trip. `/api/search` finds
 * RECORDS and has to stay on the server, because it enforces client assignment
 * there (M2) — a browser-side entity search would be a second, weaker answer
 * to "may this person see this client".
 *
 * ⚠️ THE PLAN SAID ENTITY SEARCH WOULD MOVE BEHIND A PREFIX AND IT DOES NOT.
 * The commonest use of ⌘K here is typing a client's name; putting that behind
 * `@sharma` makes the common case worse to tidy the rare one. The real
 * difference between the two is COST, not priority — so both run, screens
 * first because they are instant, and `>` restricts to screens for anyone who
 * wants only those. Nothing was removed and nothing got slower.
 *
 * A CLIENT SCREEN NEEDS A CLIENT, which is a third state rather than an
 * absence. 33 of these live under `/clients/:id/` and there is no id at firm
 * level. Offering them anyway would mean inventing a "pick a client first"
 * flow, which is a feature and not a palette — so they are offered only inside
 * a workspace, and outside one the palette SAYS they exist and that a client
 * must be open. A hub tile that names why it has no figure, applied to
 * navigation.
 *
 * WHAT IS DELIBERATELY ABSENT is in `UNLISTED`, with a reason each, and
 * `scripts/every-screen-has-a-name.test.ts` holds the two halves together: a
 * route on disk that is in neither list fails, and a named route that is not
 * on disk fails too. The second direction matters — 2.2b's href guard found
 * four typed paths that did not exist.
 */

export type ScreenScope = "firm" | "client";

export interface Screen {
  /** Firm: the absolute path. Client: the FIRST SEGMENT under `/clients/:id/`,
   *  because that is the one segment `lib/workspace/clientPath` carries and
   *  every one of them has its own landing page. */
  href: string;
  name: string;
  /** What a CA types. The form number, the section, the old name. */
  synonyms: string[];
  section: string;
  scope: ScreenScope;
}

const firm = (href: string, name: string, section: string, synonyms: string[] = []): Screen =>
  ({ href, name, section, synonyms, scope: "firm" });
const client = (href: string, name: string, section: string, synonyms: string[] = []): Screen =>
  ({ href, name, section, synonyms, scope: "client" });

export const SCREENS: Screen[] = [
  // ── Home and cross-cutting ────────────────────────────────────────────────
  firm("/", "Home", "General", ["dashboard", "hub", "start"]),
  firm("/deadlines", "Compliance calendar", "General", ["due dates", "deadlines", "whats due", "calendar"]),
  firm("/deadlines/returns", "Prepare returns", "General", ["bulk gstr-1", "bulk gstr-3b", "all clients returns", "paste arn", "tds statements of every client", "company forms"]),
  firm("/calendar", "Calendar", "General", ["schedule", "diary"]),
  firm("/tasks", "Tasks", "General", ["to do", "work items"]),
  firm("/tasks/recurring", "Recurring tasks", "General", ["repeating tasks", "task schedule", "every month"]),
  firm("/tasks/templates", "Task templates", "General", ["checklist template"]),
  firm("/work", "My work", "General", ["assigned to me", "my queue"]),
  firm("/approvals", "Approvals", "General", ["sign off", "review queue"]),
  firm("/workflows", "Workflows", "General", ["automation", "process"]),
  firm("/workflows/approvals", "Workflow approvals", "General", ["approval chain"]),
  firm("/notifications", "Notifications", "General", ["alerts"]),
  firm("/notifications/whatsapp", "WhatsApp notifications", "General", ["whatsapp", "wa"]),
  firm("/search", "Search", "General", ["find"]),
  firm("/documents", "Documents", "General", ["files", "attachments", "dms"]),
  firm("/knowledge", "Knowledge base", "General", ["help", "articles", "notes"]),
  firm("/risks", "Risk register", "General", ["risks", "exposure"]),
  firm("/time", "Timesheets", "General", ["time", "hours", "utilisation"]),

  // ── Clients and relationships ─────────────────────────────────────────────
  firm("/clients", "Clients", "Clients", ["client list", "all clients"]),
  // Moved from /onboarding/checklist (sweep-auth-and-public-05) — it tracks a
  // CLIENT's own onboarding and shared no relation with the firm signup
  // wizard at /onboarding beyond a path prefix. See ClientsPanel.tsx.
  firm("/clients/onboarding", "Client onboarding", "Clients",
       ["onboarding checklist", "10-step checklist", "go live"]),
  firm("/clients/documents", "Client documents", "Clients", ["client files"]),
  firm("/pipeline", "Pipeline", "Clients", ["leads", "prospects", "sales pipeline"]),
  firm("/relationships", "Relationships", "Clients", ["group", "related parties"]),
  firm("/relationships/cross-client", "Cross-client exposure", "Clients", ["inter company", "common parties"]),
  firm("/relationships/explorer", "Relationship explorer", "Clients", ["graph", "network"]),
  firm("/relationships/intelligence", "Relationship intelligence", "Clients", ["insights"]),
  firm("/relationships/ownership-map", "Ownership map", "Clients", ["shareholding", "structure", "group chart"]),
  firm("/engagements", "Engagements", "Clients", ["engagement letter", "loe", "appointment"]),
  firm("/client-portal", "Client portal", "Clients", ["portal access", "sharing"]),

  // ── Accounting ────────────────────────────────────────────────────────────
  firm("/accounting", "Accounting", "Accounting", ["books", "ledger", "gl", "general ledger"]),
  firm("/accounting/account-groups", "Account groups", "Accounting", ["groups", "chart grouping"]),
  firm("/accounting/coa-export", "Export chart of accounts", "Accounting", ["coa export", "download coa"]),
  firm("/accounting/coa-import", "Import chart of accounts", "Accounting", ["coa import", "upload coa"]),
  firm("/accounting/loans", "Loans", "Accounting", ["borrowings", "related party loans"]),
  firm("/accounting/lock-year", "Lock financial year", "Accounting", ["close year", "freeze", "year end lock"]),
  // The PRACTICE's own fee receivables — what clients owe the CA firm, read
  // off `fee_invoices`. NOT "Receivables" with "debtors" and "ar" beside it:
  // that name sent the Sales hub tile here for a client's CUSTOMER
  // receivables, and a client owed ₹19.9 crore showed ₹0 (accounting-hub-2-05).
  // A CA typing "debtors" wants the Sales worklist below.
  firm("/accounting/receivables", "Earlier fee receivables", "Practice",
    ["unpaid fees", "fee invoices", "fee receivables", "owed to the firm", "fee ageing"]),
  // The firm-level WORKLISTS (D22, G3) — which clients need work in a module
  // whose register lives only in the client workspace. Named with the words a
  // CA would type for the QUESTION, not for the module: somebody looking for
  // "which clients" is not looking for the register.
  firm("/accounting/banking", "Banking worklist", "Accounting",
    ["bank lines", "unpassed", "which clients", "reconcile", "statement queue"]),
  // `/accounting/invoices` was the Sales TOMBSTONE and is the Sales worklist
  // now (migration 432) — what each client's customers still owe it.
  firm("/accounting/invoices", "Sales worklist", "Accounting",
    ["debtors", "ar", "receivables", "owed by customers", "which clients"]),
  firm("/accounting/purchases", "Purchases worklist", "Accounting",
    ["creditors", "ap", "overdue to suppliers", "which clients", "payables"]),
  firm("/accounting/fixed-assets", "Fixed assets worklist", "Accounting",
    ["depreciation due", "which clients", "schedule ii", "wdv", "asset register"]),
  firm("/accounting/suppliers-compared", "Suppliers compared across clients", "Accounting",
    ["same supplier different treatment", "tds withheld differently", "coded differently", "cross client supplier", "gstin compare"]),
  firm("/accounting/year-end", "Year-end worklist", "Accounting",
    ["finalisation", "which clients", "closing", "statements", "schedule iii"]),
  firm("/accounting/recurring", "Recurring journals", "Accounting", ["repeating entry", "standing journal"]),
  firm("/accounting/retainer", "Retainers", "Practice", ["retainer billing", "fixed fee"]),
  // NOT "Schedule III captions" — that was wrong, and wrong in the way this
  // list exists to prevent. This route renders the STATEMENTS (its own header:
  // "Formats Balance Sheet and P&L as per Companies Act 2013, Schedule III");
  // the caption mapping is `/accounting/schedule-iii-mapping` on the next line.
  // So a CA typing "balance sheet" found nothing and one typing "captions"
  // landed on the statements.
  firm("/accounting/schedule-iii", "Schedule III statements", "Accounting",
    ["schedule 3", "balance sheet", "profit and loss", "p&l", "section 129", "statements"]),
  firm("/accounting/schedule-iii-mapping", "Schedule III account mapping", "Accounting", ["map accounts", "schedule 3 mapping"]),

  // ── GST ───────────────────────────────────────────────────────────────────
  firm("/gst", "GST", "GST", ["goods and services tax"]),
  firm("/gst/gstr1", "GSTR-1", "GST", ["gstr1", "outward supplies", "sales return"]),
  firm("/gst/gstr3b", "GSTR-3B", "GST", ["gstr3b", "3b", "summary return", "monthly return"]),
  firm("/gst/suppliers", "Suppliers putting credit at risk", "GST", ["supplier reliability", "itc at risk", "2b", "37a", "not filed"]),
  firm("/einvoice", "e-Invoice", "GST", ["irn", "irp", "e invoice", "einvoice"]),

  // ── Income tax and TDS ────────────────────────────────────────────────────
  firm("/income-tax", "Income tax", "Income tax", ["it", "itr"]),
  firm("/income-tax/advance-tax", "Advance tax", "Income tax", ["234b", "234c", "instalments"]),
  firm("/income-tax/season", "Filing season", "Income tax", ["itr season", "returns by stage", "bulk compute"]),
  firm("/income-tax/ais", "AIS", "Income tax", ["annual information statement", "tis"]),
  firm("/income-tax/book-to-tax", "Book to tax", "Income tax", ["reconciliation", "bridge"]),
  firm("/income-tax/capital-gains", "Capital gains", "Income tax", ["54", "54f", "112a", "111a", "ltcg", "stcg"]),
  firm("/income-tax/deductions", "Chapter VI-A deductions", "Income tax", ["80c", "80d", "80g", "deductions"]),
  firm("/income-tax/notices", "Notices", "Income tax", ["143(1)", "139(9)", "intimation", "scrutiny"]),
  firm("/income-tax/section-32", "Depreciation (section 32)", "Income tax", ["32", "additional depreciation", "block"]),
  firm("/income-tax/section-80jjaa", "Additional employee cost (section 80JJAA)", "Income tax", ["80jjaa", "146", "additional employee", "new employees"]),
  firm("/income-tax/tax-audit", "Tax audit", "Income tax", ["44ab", "3cd", "3ca", "3cb", "audit report"]),
  firm("/income-tax/tax-audit/form-3cd", "Form 3CD", "Income tax", ["44ab", "statement of particulars", "clause register"]),
  firm("/tds", "TDS", "TDS", ["withholding", "deduction"]),
  firm("/tds/returns", "TDS returns", "TDS", ["24q", "26q", "27q", "27eq", "quarterly statement", "fvu"]),

  // ── Payroll ───────────────────────────────────────────────────────────────
  firm("/payroll", "Payroll", "Payroll", ["salary", "wages"]),
  firm("/payroll/attendance", "Attendance", "Payroll", ["lop", "leave", "days present"]),
  firm("/payroll/declarations", "Investment declarations", "Payroll", ["12bb", "proofs", "80c declaration"]),
  firm("/payroll/people", "Employees", "Payroll", ["staff", "people", "employee master"]),
  firm("/payroll/reports", "Payroll reports", "Payroll", ["variance", "department cost", "bank advice"]),
  firm("/payroll/statutory", "Payroll statutory", "Payroll", ["pf", "esi", "pt", "ecr", "challan"]),

  // ── MCA ───────────────────────────────────────────────────────────────────
  firm("/mca", "MCA / ROC", "MCA", ["roc", "aoc-4", "mgt-7", "adt-1", "company filings"]),

  // ── Practice ──────────────────────────────────────────────────────────────
  firm("/practice", "My practice", "Practice", ["firm", "own books", "our books", "my firm", "practice home"]),
  firm("/practice/ar", "Practice receivables", "Practice", ["fee outstanding", "our debtors"]),
  firm("/practice/billing", "Practice billing", "Practice", ["fee bills", "invoicing"]),
  firm("/practice/collections", "Collections", "Practice", ["chasing", "reminders", "dunning"]),
  firm("/practice/compliance", "Practice compliance", "Practice", ["our own compliance"]),
  firm("/practice/instructions", "Standing instructions", "Practice", ["instructions"]),
  firm("/practice/revenue", "Revenue", "Practice", ["fee income", "realisation"]),
  // "realization" as well as "realisation" — the endpoint behind this
  // screen spells it the American way (`realization_rate`) and a CA
  // searching ⌘K will type whichever they habitually write.
  firm("/insights", "Insights", "Home",
       ["what needs attention", "compliance risk", "recommendations",
        "clients at risk"]),
  firm("/practice/profitability", "Profitability", "Practice",
       ["margin", "realization", "realisation", "cost to serve",
        "which clients make money"]),
  firm("/practice/benchmark", "Client benchmark", "Practice",
       ["effective tax rate", "ITC to purchases", "GST to turnover",
        "compare clients", "where does this client sit", "peer", "ratios"]),
  firm("/billing", "Earlier fee bills", "Practice", ["fee billing", "old fee bills", "fees"]),
  firm("/team", "Team", "Practice", ["staff", "users", "permissions"]),
  firm("/team/assignments", "Client assignments", "Practice", ["who handles which client"]),
  firm("/team/teams", "Teams", "Practice", ["groups of staff", "team lead", "clients of a team", "delegate"]),
  firm("/team/login-history", "Login history", "Practice", ["sign ins", "access log"]),
  firm("/team/performance", "Team performance", "Practice", ["performance", "on time", "late tasks", "appraisal", "turnaround"]),
  // Work allocation is merged into this screen (practice_management-24); its URL
  // is a redirect, so it is not a screen of its own to search for.
  firm("/team/workload", "Workload", "Practice",
       ["capacity", "utilisation", "allocate", "assign work", "unassigned", "reassign"]),

  // ── Intelligence and reporting ────────────────────────────────────────────
  firm("/health", "Client health", "Insights", ["score", "health"]),
  firm("/health/alerts", "Health alerts", "Insights", ["alerts"]),
  firm("/health/at-risk", "At-risk clients", "Insights", ["churn", "at risk"]),
  firm("/health/critical", "Critical clients", "Insights", ["critical"]),
  firm("/health/overrides", "Health overrides", "Insights", ["override score"]),
  firm("/executive-dashboard", "Executive dashboard", "Insights", ["partner view", "mis"]),
  firm("/reports", "Reports", "Insights", ["statements", "mis"]),
  firm("/reports/cash-flow", "Cash flow", "Insights", ["as-3", "cash flow statement"]),
  firm("/copilot", AI_NAME, "Insights", ["ai", "assistant", "copilot", "ask", "chat", "my tasks"]),
  firm("/memory", "Practice memory", "Insights", ["what it remembers", "ai memory", "signals"]),

  // ── Settings ──────────────────────────────────────────────────────────────
  firm("/settings", "Settings", "Settings", ["configuration", "preferences"]),
  firm("/settings/audit-log", "Audit log", "Settings", ["who changed what", "edit log", "rule 3(1)"]),
  firm("/settings/data-protection", "Data protection", "Settings", ["dpdp", "data request", "erasure request", "breach register", "record of processing"]),
  firm("/settings/branding", "Branding", "Settings", ["logo", "letterhead"]),
  firm("/settings/dsc-tracker", "DSC tracker", "Settings", ["digital signature", "dsc expiry", "token"]),
  firm("/settings/email-templates", "Email templates", "Settings", ["mail wording"]),
  firm("/settings/ai", `${AI_NAME} status`, "Settings", ["ai", "assistant", "groq", "gemini", "probe", "model"]),
  firm("/settings/firm-hsn-library", "HSN library", "Settings", ["hsn", "sac", "rate master"]),
  firm("/settings/invoice-settings", "Invoice numbering", "Settings", ["series", "prefix", "rule 46(b)"]),
  firm("/settings/invoice-templates", "Invoice templates", "Settings", ["layout", "pdf design"]),
  firm("/settings/journal-approval", "Journal approval", "Settings", ["manual journal", "maker checker", "approve journals"]),
  firm("/settings/multi-currency", "Multi-currency", "Settings", ["fx", "foreign currency", "as-11"]),
  firm("/settings/obligation-stages", "Obligation stages", "Settings", ["return checklist", "work steps", "make the task by itself", "compliance stages"]),
  firm("/settings/scheduled-reports", "Scheduled reports", "Settings", ["email reports", "subscriptions"]),
  firm("/settings/client-reminders", "Client reminders", "Settings", ["document reminders", "chase documents", "automatic emails"]),
  firm("/settings/data-export", "Data export", "Settings", ["export the firm", "take my data", "download everything"]),
  firm("/settings/security", "Security", "Settings", ["2fa", "sessions", "password policy"]),
  firm("/settings/statutory-values", "Statutory values", "Settings", ["rates", "limits", "pt slabs"]),
  firm("/settings/treaty-rates", "DTAA treaty rates", "Settings", ["dtaa", "treaty", "90(2)", "trc"]),

  // ── Onboarding and migration ──────────────────────────────────────────────
  // The client-onboarding checklist itself is filed under Clients now — see
  // "/clients/onboarding" above. This is only the firm SIGNUP wizard.
  firm("/onboarding", "Onboarding", "Setup", ["setup", "get started"]),
  firm("/migration", "Tally migration", "Setup", ["import from tally", "migrate"]),

  // ── Client workspace ──────────────────────────────────────────────────────
  client("overview", "Overview", "Client", ["summary", "home"]),
  client("accounting", "Accounting", "Client", ["ledger", "journal", "gl", "books", "import trial balance", "tb import", "opening tb"]),
  client("bank", "Bank", "Client", ["statement", "reconciliation", "brs", "pass book"]),
  client("sales", "Sales", "Client", ["invoices", "customers", "receipts"]),
  // The MSME §43B(h) working is a tab here since POST-A-678, so the words a CA types for it find the client's Purchases.
  client("purchases", "Purchases", "Client", ["bills", "vendors", "payments", "43b(h)", "43bh", "msme", "micro small", "msmed", "section 43b",
    "suppliers", "supplier master", "creditors", "credit limit", "payment terms"]),
  client("inventory", "Inventory", "Client", ["stock", "godown", "batch", "reorder"]),
  client("fixed-assets", "Fixed assets", "Client", ["depreciation", "schedule ii", "wdv", "block"]),
  client("payroll", "Payroll", "Client", ["salary", "pf", "esi", "payslip"]),
  client("compliance", "Compliance", "Client", ["returns", "filings"]),
  client("documents", "Documents", "Client", ["files", "attachments"]),
  client("tasks", "Tasks", "Client", ["to do", "checklist"]),
  client("instructions", "Instructions", "Client", ["standing instructions", "notes"]),
  client("health", "Health", "Client", ["score", "risk"]),
  client("ai-insights", "AI", "Client", ["ai", "ask the ai", "assistant", "chat", "profit", "insights", "rule-based"]),
  client("knowledge", "Knowledge", "Client", ["notes", "articles"]),
  client("lifecycle", "Lifecycle", "Client", ["stage", "onboarding status"]),
  client("portal", "Portal", "Client", ["client portal", "sharing"]),
  client("relationships", "Relationships", "Client", ["group", "related parties"]),
  client("tax", "Income tax", "Client", ["itr", "computation"]),
  client("year-end", "Year end", "Client", ["finalisation", "closing", "statements"]),
  // Every report opens in Reports since 11-12-2026 (IST), so the words a CA types for the statements and for Budget vs
  // Actuals, which left Accounting that day, find the client's Reports.
  client("reports", "Reports", "Client", ["statements", "registers", "schedule iii", "schedule 3", "profit and loss", "p&l", "balance sheet",
    "trial balance", "cash flow", "day book", "verify books", "budget vs actual", "variance", "customer statement",
    "statement of account", "supplier statement", "vendor statement", "overdue interest"]),
];

/**
 * Sub-screens under a client section. Kept apart from `SCREENS` because they
 * are NOT what `lib/workspace/clientPath` carries — that rule moves ONE
 * segment, deliberately, so a switch cannot land on another client's document.
 * These are reachable and nameable; they are simply deeper.
 */
export const CLIENT_SUBSCREENS: Screen[] = [
  client("compliance/gst", "GST compliance", "Client", ["gstr-1", "3b", "2b", "gstr-9", "e-way"]),
  client("compliance/tds", "TDS compliance", "Client", ["24q", "26q", "27q", "challan", "26as"]),
  client("compliance/mca", "MCA compliance", "Client", ["roc", "aoc-4", "mgt-7"]),
  client("tax/computation", "Tax computation", "Client", ["compute", "slabs", "115bac", "regime"]),
  client("tax/filing", "ITR filing", "Client", ["itr-1", "itr-4", "acknowledgement", "139"]),
  client("tax/26as", "Form 26AS", "Client", ["26as", "tax credit", "tds credit"]),
  client("year-end/xbrl", "XBRL", "Client", ["xbrl", "taxonomy", "mca filing"]),
  client("reports/ageing", "Ageing", "Client", ["debtors ageing", "creditors", "schedule iii ageing"]),
  client("reports/bank-book", "Bank book", "Client", ["cash book", "bank register"]),
  client("reports/ratios", "Ratios", "Client", ["ratio note", "g.s.r. 207(e)", "current ratio"]),
  client("reports/trend", "Trend", "Client", ["year on year", "comparative"]),
];

export const ALL_SCREENS: Screen[] = [...SCREENS, ...CLIENT_SUBSCREENS];

/**
 * Routes on disk that are deliberately NOT in the palette, each with why.
 * A route in neither list fails the guard, so silence is never the reason.
 */
export const UNLISTED: Record<string, string> = {
  // `/accounting/fixed-assets` LEFT THIS LIST ON 24-09 (D22) and
  // `/accounting/invoices` on 27-09 (migration 432). Both were
  // `MovedToClientWorkspace` tombstones and both are WORKLISTS now, named
  // above. The reason this list gave for leaving `/accounting/invoices`
  // without one — that `/accounting/receivables` already answered the Sales
  // tile — was false: that screen is the practice's own FEE receivables.
  "/login": "signed-out — a palette is for somebody already inside the product",
  "/login/forgot-password": "signed-out",
  "/signup": "signed-out",
  "/signup/continue": "signed-out — reached from a sign-up link (POST-A-485)",
  "/join": "signed-out — reached from an invitation link",
  "/sign": "signed-out — a client signs an engagement letter from an emailed link",
  "/proposal": "signed-out — a client accepts or declines a fee proposal from a link (POST-A-201)",
  "/accept": "signed-out — a client accepts or declines a stored document from a link (POST-A-202)",
  "/auth/reset-password": "signed-out",
  "/auth/account-closed": "signed-out — reached when the server says the account is closed (POST-A-482)",
  "/portal/login": "signed-out, client portal",
  "/portal/activate": "reached from an invitation link",
  "/portal/dashboard": "the client's own screen, not staff navigation",
  "/portal/employee": "the EMPLOYEE portal — a different principal entirely",
  "/portal/employee/activate": "reached from an invitation link",
  "/clients/[id]":
    "the client workspace's front door (its module grid), reached by opening a client — " +
    "it needs a client, and every screen it leads to is named under its own section",
  "/health/[client_id]": "a RECORD, which is what entity search already finds",
  "/relationships/[entity_id]": "a RECORD",
  "/clients/[id]/accounting/journal/[entryId]/edit": "a RECORD — no such screen without a document id",
  "/clients/[id]/sales/invoices/[invoiceId]/edit": "a RECORD",
  "/clients/[id]/sales/credit-notes/[cnId]/edit": "a RECORD",
  "/clients/[id]/sales/debit-notes/[sdnId]/edit": "a RECORD",
  "/clients/[id]/purchases/bills/[billId]/edit": "a RECORD",
  "/clients/[id]/purchases/credit-notes/[pcnId]/edit": "a RECORD",
  "/clients/[id]/purchases/debit-notes/[dnId]/edit": "a RECORD",
  "/clients/[id]/year-end/[engagementId]": "a RECORD",
  "/accounting/budget":
    "it only says where Budget vs Actuals went (a report in the client's Reports since 11-12-2026), for an old link; " +
    "the words a CA types for it are on the client's Reports above",
  "/accounting/trial-balance-import":
    "it only says where Trial Balance Import went (a button on the client's Opening Balances since POST-A-678), for an old link; " +
    "the words a CA types for it are on the client's Accounting above",
  "/accounting/msme-tracker":
    "it only says where MSME §43B(h) went (a tab of the client's Purchases since POST-A-678), for an old link; " +
    "the words a CA types for it are on the client's Purchases above",
  "/accounting/suppliers":
    "it only says where the Supplier Master went (the Vendors of the client's Purchases since POST-A-678), for an old link; " +
    "the words a CA types for it are on the client's Purchases above",
};

/** Where a screen goes. A client screen needs an open client; without one the
 *  caller is told, rather than sent to a path with no id in it. */
export function screenHref(s: Screen, clientId: string | null): string | null {
  if (s.scope === "firm") return s.href;
  return clientId ? `/clients/${clientId}/${s.href}/` : null;
}

/** Ranked matches. Local and synchronous — that is the whole point of it. */
export function matchScreens(query: string, clientId: string | null, limit = 8): Screen[] {
  const q = query.trim().toLowerCase().replace(/^>\s*/, "");
  if (!q) return [];
  const scored: { s: Screen; score: number }[] = [];
  for (const s of ALL_SCREENS) {
    if (s.scope === "client" && !clientId) continue;
    const name = s.name.toLowerCase();
    let score = 0;
    if (name === q) score = 100;
    else if (name.startsWith(q)) score = 80;
    else if (name.includes(q)) score = 60;
    else if (s.synonyms.some((x) => x === q)) score = 70;
    else if (s.synonyms.some((x) => x.startsWith(q))) score = 50;
    else if (s.synonyms.some((x) => x.includes(q))) score = 30;
    else if (s.section.toLowerCase().startsWith(q)) score = 20;
    if (score) scored.push({ s, score });
  }
  scored.sort((a, b) => b.score - a.score || a.s.name.localeCompare(b.s.name));
  return scored.slice(0, limit).map((x) => x.s);
}

/** `>` restricts the palette to screens. */
export const SCREENS_ONLY_PREFIX = ">";
export const isScreensOnly = (q: string) => q.trimStart().startsWith(SCREENS_ONLY_PREFIX);
