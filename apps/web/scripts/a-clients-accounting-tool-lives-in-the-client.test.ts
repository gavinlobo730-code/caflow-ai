// A tool that works on one client lives in that client's workspace (POST-A-678, the owner's decision of 7-12-2026, IST).
//
// Budget vs Actuals, Loans & FD and Recurring Journals were firm pages with a client picker. They are tabs of the client's
// Accounting now, each one shared component that the firm page uses too: given a client it shows that client's rows with no
// picker; given none it is the firm's list across clients, which the owner kept firm-wide. Budget has no list across clients,
// so the firm menu no longer offers it and its old address says where it went.
//
// Run with: node --experimental-strip-types --test scripts/a-clients-accounting-tool-lives-in-the-client.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));

const CLIENT_PAGE = "app/clients/[id]/accounting/page.tsx";
// Budget vs Actuals was the third tool here until 11-12-2026 (IST): it is a report, so it left Accounting for the client's
// Reports with the other reports (the owner's decision that a report opens there only), held by the next test.
const TOOLS = [
  { tab: "loans", label: "Loans & FD", file: "components/accounting/LoansAndDeposits.tsx", name: "LoansAndDeposits" },
  { tab: "recurring", label: "Recurring Journals", file: "components/accounting/RecurringJournals.tsx", name: "RecurringJournals" },
];

test("each tool is a tab of the client's Accounting, drawn by its shared component with the client's id", () => {
  const page = read(CLIENT_PAGE);
  for (const t of TOOLS) {
    assert.match(page, new RegExp(`\\{ id: "${t.tab}", label: "${t.label}" \\}`), `${t.tab}: no tab`);
    assert.match(page, new RegExp(`\\| "${t.tab}"`), `${t.tab}: not in the tab type`);
    assert.match(page, new RegExp(`const ${t.name} = dynamic\\(\\(\\) => import\\("@/components/accounting/${t.name}"\\)`), `${t.tab}: not loaded when opened`);
    assert.match(page, new RegExp(`tab === "${t.tab}" && <${t.name} clientId=\\{clientId\\}`), `${t.tab}: not drawn for this client`);
  }
});

test("the budget is a report of the client's Reports, and takes the year every report there shows", () => {
  assert.doesNotMatch(read(CLIENT_PAGE), /BudgetVsActuals/, "Budget vs Actuals is still drawn in Accounting");
  assert.match(read("lib/reports/clientReportDirectory.ts"), /\{ id: "budget", title: "Budget vs Actuals",[\s\S]{0,250}href: "reports\?report=budget"/);
  assert.match(read("app/clients/[id]/reports/page.tsx"),
    /case "budget": body = <BudgetVsActuals clientId=\{clientId\} \{\.\.\.fy\} \/>;/);
  const budget = read("components/accounting/BudgetVsActuals.tsx");
  assert.doesNotMatch(budget, /ClientLookup|getClients/, "the budget still chooses its own client");
});

test("inside a client, Loans & FD shows that client's rows and draws no picker or client column", () => {
  const src = read("components/accounting/LoansAndDeposits.tsx");
  assert.match(src, /export default function LoansAndDeposits\(\{ clientId \}: \{ clientId\?: string \} = \{\}\)/);
  assert.match(src, /clientId \? rows\.filter\(\(r\) => r\.client_id === clientId\) : rows/);
  assert.equal((src.match(/\{!clientId && \(\s*<Field label="Client" required>/g) ?? []).length, 2, "a form still asks for the client");
  assert.equal((src.match(/\{!clientId && <SortTh list=\{(?:loan|fd)List\} by="client" className="text-left px-4 py-2\.5">Client<\/SortTh>\}/g) ?? []).length, 2);
});

test("inside a client, Recurring Journals asks the server for that client's templates and runs that client's due ones", () => {
  const src = read("components/accounting/RecurringJournals.tsx");
  assert.match(src, /api\.recurringJournals\.list\(clientId \? \{ client_id: clientId \} : undefined\)/);
  assert.match(src, /api\.recurringJournals\.runDue\(clientId\)/);
  assert.match(src, /\{!clientId && \(\s*<div>\s*<label className="text-xs font-medium text-ps-body block mb-1">Client<\/label>/);
});

test("a template's account boxes offer its client's accounts and the firm's, never another client's", () => {
  // Migration 360 refuses a journal line whose account is another client's, so a template built on one failed every period.
  const src = read("components/accounting/RecurringJournals.tsx");
  assert.match(src, /const formAccounts = accounts\.filter\(a => !a\.client_id \|\| a\.client_id === form\.client_id\);/);
  assert.equal((src.match(/\{formAccounts\.map\(a =>/g) ?? []).length, 2);
  assert.doesNotMatch(src, /\{accounts\.map\(a => <option/, "a box still offers every account in the firm");
  assert.match(src, /client_id: id, debit_account_id: "", credit_account_id: ""/, "a change of client keeps the other client's accounts");
});

test("the firm's Loans & FD and Recurring Journals are the same components with no client: the lists across clients", () => {
  assert.match(read("app/accounting/loans/page.tsx"), /return <LoansAndDeposits \/>;/);
  assert.match(read("app/accounting/recurring/page.tsx"), /return <RecurringJournals \/>;/);
});

test("the firm no longer offers Budget vs Actuals, and its old address says where it went", () => {
  assert.doesNotMatch(read("components/panels/AccountingPanel.tsx"), /href: "\/accounting\/budget"/);
  assert.doesNotMatch(read("app/accounting/page.tsx"), /href: "\/accounting\/budget"/);
  assert.doesNotMatch(read("lib/navigation/screens.ts"), /firm\("\/accounting\/budget"/);
  // A report in the client's Reports since 11-12-2026 (IST): the words a CA types for it find Reports.
  assert.match(read("lib/navigation/screens.ts"), /client\("reports", "Reports", "Client", \[[^\]]*"budget vs actual"/);
  assert.match(read("app/accounting/budget/page.tsx"),
    /<MovedToClientWorkspace feature="Budget vs Actuals" section="Reports" tab="Analysis, then Budget vs Actuals" \/>/);
});

test("the §43B(h) working is a tab of the client's Purchases, offered only to someone whose computation it is", () => {
  // It reads the client's purchase ledger, so it sits with the bills, not in the firm's Accounting.
  const page = read("app/clients/[id]/purchases/page.tsx");
  assert.match(page, /\{ id: "msme", label: "MSME §43B\(h\)", requires: \["income_tax", "compute"\] \}/);
  assert.match(page, /TABS\.filter\(\(t\) => !t\.requires \|\| !tabsResolved \|\| tabsCan\(t\.requires\[0\], t\.requires\[1\]\)\)/,
    "a person the working's read would refuse is still offered the tab");
  assert.match(page, /<Msme43bh clientId=\{clientId\} financialYear=\{financialYear\} onFinancialYearChange=\{setFinancialYear\} \/>/);
  assert.doesNotMatch(read("components/panels/AccountingPanel.tsx"), /href: "\/accounting\/msme-tracker"/);
  assert.doesNotMatch(read("app/accounting/page.tsx"), /href: "\/accounting\/msme-tracker"/);
  assert.doesNotMatch(read("lib/navigation/screens.ts"), /firm\("\/accounting\/msme-tracker"/);
  assert.match(read("lib/navigation/screens.ts"), /client\("purchases", "Purchases", "Client", \[[^\]]*"43bh"/);
  assert.match(read("app/accounting/msme-tracker/page.tsx"),
    /<MovedToClientWorkspace feature="MSME §43B\(h\)" section="Purchases" tab="MSME §43B\(h\)" \/>/);
});

test("a company's Schedule III statements are a view of its Reports, drawn by the firm page's component for that client", () => {
  const reports = read("app/clients/[id]/reports/page.tsx");
  // A report of Reports since 11-12-2026 (IST), `?report=schedule-iii`; the old `?view=schedule-iii` still opens it.
  assert.match(reports, /case "schedule-iii": body = <ScheduleIIIBody clientId=\{clientId\} \/>;/);
  assert.match(read("lib/reports/clientReportDirectory.ts"), /"schedule-iii": "schedule-iii"/, "the old ?view= no longer opens it");
  assert.match(reports, /if \(usesScheduleIII\(entity\.entityType\)\) return <ScheduleIIIStatements clientId=\{clientId\} \/>;/,
    "the view draws Schedule III for a client it does not bind");
  const src = read("components/accounting/ScheduleIIIStatements.tsx");
  assert.match(src, /export default function ScheduleIIIStatements\(\{ clientId: fixedClientId \}: \{ clientId\?: string \} = \{\}\)/);
  assert.match(src, /useState<string>\(fixedClientId \?\? "all"\)/);
  assert.match(src, /\{!inClient && \(<div>\s*<label className="block text-xs text-ps-label mb-1">Client<\/label>/,
    "inside a client the statements still offer a client picker");
  assert.match(src, /if \(inClient\) return;/, "inside a client the statements still read the firm's client list");
  // The firm page stays for the firm's other clients and its all-clients view.
  assert.match(read("app/accounting/schedule-iii/page.tsx"), /return <ScheduleIIIStatements \/>;/);
});

test("a trial balance is imported from the client's Opening Balances, for that client, by someone who may write the books", () => {
  const tab = read("components/accounting/OpeningBalancesTab.tsx");
  assert.match(tab, /const canImportTb = !permsResolved \|\| can\("accounting", "write"\);/);
  assert.match(tab, /\{showTb && canImportTb && \(\s*<div[^>]*>\s*<TrialBalanceImport clientId=\{clientId\} \/>/);
  const importer = read("components/accounting/TrialBalanceImport.tsx");
  assert.match(importer, /export default function TrialBalanceImport\(\{ clientId: selectedClientId \}: \{ clientId: string \}\)/);
  assert.doesNotMatch(importer, /ClientLookup|useClientPicker/, "the importer still chooses its own client");
  assert.doesNotMatch(read("components/panels/AccountingPanel.tsx"), /href: "\/accounting\/trial-balance-import"/);
  assert.doesNotMatch(read("app/accounting/page.tsx"), /href: "\/accounting\/trial-balance-import"/);
  assert.match(read("app/accounting/trial-balance-import/page.tsx"), /<MovedToClientWorkspace feature="Trial Balance Import" tab="Opening Balances"/);
});

test("the retainers are the practice's own billing, so they are in My practice at the address they had", () => {
  assert.match(read("components/panels/PracticePanel.tsx"), /\{ label: "Retainers",\s+href: "\/accounting\/retainer",/);
  assert.doesNotMatch(read("components/panels/AccountingPanel.tsx"), /href: "\/accounting\/retainer"/);
  assert.doesNotMatch(read("app/accounting/page.tsx"), /href: "\/accounting\/retainer"/);
  assert.match(read("lib/workspace/practiceWorkspace.ts"), /PRACTICE_PREFIXES: readonly string\[\] = \[[^\]]*"\/accounting\/retainer"\]/);
  assert.match(read("lib/workspace/routeOwnership.ts"), /pathname\.startsWith\("\/accounting\/retainer"\)\) return "practice";/);
  assert.match(read("app/accounting/retainer/page.tsx"), /back=\{\{ href: "\/practice", label: "My practice" \}\}/);
});

test("the Supplier Master is merged into the client's Vendors, which keeps what only it had", () => {
  // The firm screen was one client's suppliers behind a picker: a second copy of the Vendors form. What it alone had comes with it.
  const vendors = read("components/purchases/PurchaseVendors.tsx");
  assert.match(vendors, /aria-label="Credit Limit \(₹\)"/, "the Vendors form takes no credit limit");
  assert.match(vendors, /aria-label="Payment Terms \(days\)"/, "the Vendors form takes no payment terms");
  assert.match(vendors, /credit_limit_paise: edited\(creditLimitPaise, was\?\.credit_limit_paise\)/);
  assert.match(vendors, /credit_days: edited\(creditDaysNumber, was\?\.credit_days\)/);
  assert.match(vendors, /computeTdsAmount\(\{/, "the bill calculator does not ask the server's TDS engine");
  assert.match(vendors, /listTdsSections\(\)/, "the section list is not the server's");
  assert.match(vendors, /\.filter\(\(sec\) => sec\.vendor_eligible \?\? true\)/);
  assert.doesNotMatch(read("components/purchases/purchasesShared.tsx"), /export const TDS_SECTIONS = \[/,
    "a fixed list of sections is back beside the server's");
  // …and the firm's address only says where it went.
  const old = read("app/accounting/suppliers/page.tsx");
  assert.match(old, /<MovedToClientWorkspace\s+feature="Supplier Master"\s+section="Purchases"\s+tab="Vendors"/);
  assert.doesNotMatch(old, /api\.vendors|tds_section|useState/, "the firm's supplier address holds a form again");
  assert.doesNotMatch(read("components/panels/AccountingPanel.tsx"), /href: "\/accounting\/suppliers"/);
  assert.doesNotMatch(read("app/accounting/page.tsx"), /href: "\/accounting\/suppliers"/);
  assert.doesNotMatch(read("lib/navigation/screens.ts"), /firm\("\/accounting\/suppliers"/);
});
