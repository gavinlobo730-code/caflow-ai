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
const TOOLS = [
  { tab: "budget", label: "Budget vs Actuals", file: "components/accounting/BudgetVsActuals.tsx", name: "BudgetVsActuals" },
  { tab: "loans", label: "Loans & FD", file: "components/accounting/LoansAndDeposits.tsx", name: "LoansAndDeposits" },
  { tab: "recurring", label: "Recurring Journals", file: "components/accounting/RecurringJournals.tsx", name: "RecurringJournals" },
];

test("each tool is a tab of the client's Accounting, drawn by its shared component with the client's id", () => {
  const page = read(CLIENT_PAGE);
  for (const t of TOOLS) {
    assert.match(page, new RegExp(`\\{ id: "${t.tab}", label: "${t.label}" \\}`), `${t.tab}: no tab`);
    assert.match(page, new RegExp(`\\| "${t.tab}"`), `${t.tab}: not in the tab type`);
    assert.match(page, new RegExp(`import ${t.name} from "@/components/accounting/${t.name}"`), `${t.tab}: not imported`);
    assert.match(page, new RegExp(`tab === "${t.tab}" && <${t.name} clientId=\\{clientId\\}`), `${t.tab}: not drawn for this client`);
  }
});

test("the budget takes the year the rest of the client's Accounting shows", () => {
  assert.match(read(CLIENT_PAGE),
    /<BudgetVsActuals clientId=\{clientId\} financialYear=\{financialYear\} onFinancialYearChange=\{setFinancialYear\} \/>/);
  const budget = read("components/accounting/BudgetVsActuals.tsx");
  assert.doesNotMatch(budget, /ClientLookup|getClients/, "the budget still chooses its own client");
});

test("inside a client, Loans & FD shows that client's rows and draws no picker or client column", () => {
  const src = read("components/accounting/LoansAndDeposits.tsx");
  assert.match(src, /export default function LoansAndDeposits\(\{ clientId \}: \{ clientId\?: string \} = \{\}\)/);
  assert.match(src, /clientId \? rows\.filter\(\(r\) => r\.client_id === clientId\) : rows/);
  assert.equal((src.match(/\{!clientId && \(\s*<Field label="Client" required>/g) ?? []).length, 2, "a form still asks for the client");
  assert.equal((src.match(/\{!clientId && <th className="text-left px-4 py-2\.5">Client<\/th>\}/g) ?? []).length, 2);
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
  assert.match(read("lib/navigation/screens.ts"), /client\("accounting", "Accounting", "Client", \[[^\]]*"budget vs actual"/);
  assert.match(read("app/accounting/budget/page.tsx"),
    /<MovedToClientWorkspace feature="Budget vs Actuals" tab="Budget vs Actuals" \/>/);
});
