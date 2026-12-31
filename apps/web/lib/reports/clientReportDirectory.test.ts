/**
 * The client's Reports page is the one place a client's reports are listed (POST-A-680). These tests hold the list to
 * three things: it finds a report by the words a CA uses, a star keeps a report at the top in a stable order, and every
 * entry opens a screen and a tab that exist today, so nothing on the page is a link to something planned.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  REPORT_GROUPS, groupsFor, searchGroups, favouriteReports, toggleFavourite, readFavourites, favouritesKey,
  opensElsewhere, reportAt, findReport, ACCOUNTING_TAB_REPORTS,
} from "./clientReportDirectory.ts";

const WEB = path.join(import.meta.dirname, "..", "..");
const CLIENT_APP = path.join(WEB, "app", "clients", "[id]");
const ids = (gs: { reports: { id: string }[] }[]) => gs.flatMap((g) => g.reports.map((r) => r.id));

test("the groups carry the owner's ten headings, in his order, with the two the old page also needed", () => {
  const titles = REPORT_GROUPS.map((g) => g.title);
  const owners = ["Financial statements", "Who owes you", "What you owe", "GST", "TDS", "Payroll", "Inventory",
    "Fixed assets", "Analysis", "Export and share"];
  assert.deepEqual(titles.filter((t) => owners.includes(t)), owners);
  assert.deepEqual(titles.filter((t) => !owners.includes(t)), ["Books and ledgers", "Income tax"]);
});

test("every report has its own id", () => {
  const all = ids(REPORT_GROUPS);
  assert.equal(new Set(all).size, all.length);
});

test("an empty search is every group, and a search keeps only the reports with every word", () => {
  assert.deepEqual(searchGroups(REPORT_GROUPS, "   "), REPORT_GROUPS);
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "gstr-3b")), ["gstr3b"]);
  // A description counts as well as a name: the analysis and the export both work from the balance sheet.
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "BALANCE sheet")), ["bs", "schedule-iii", "consolidated", "statement-analysis", "export-share"]);
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "debtors")), ["ar-ageing", "customer-statements"]);
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "pdc")), ["pdc-received", "pdc-issued"]);
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "ageing payables")), ["ap-ageing"]);
  assert.deepEqual(searchGroups(REPORT_GROUPS, "nothing is called this"), []);
});

test("a group's heading finds its reports, and a statute finds the report it governs", () => {
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "who owes")), ["ar-ageing", "customer-statements", "overdue-interest", "pdc-received"]);
  assert.deepEqual(ids(searchGroups(REPORT_GROUPS, "§44")), ["gstr9"]);
});

test("the foreign-currency report is listed only for a client with those books switched on", () => {
  assert.ok(!ids(groupsFor(REPORT_GROUPS, { multiCurrency: false })).includes("fx"));
  assert.ok(ids(groupsFor(REPORT_GROUPS, { multiCurrency: true })).includes("fx"));
  // A company is shown everything but the foreign-currency report and the firm's or proprietor's final accounts.
  assert.equal(ids(groupsFor(REPORT_GROUPS, { multiCurrency: false, company: true })).length, ids(REPORT_GROUPS).length - 2);
});

test("the Schedule III statements are listed only for a Companies Act company, and not before that is known", () => {
  // Schedule III binds companies (Companies Act 2013 §129(1)); offering it as a firm's or a proprietor's format would
  // claim a layout that does not bind them, the claim the year-end screens already gate.
  assert.ok(!ids(groupsFor(REPORT_GROUPS, { multiCurrency: false })).includes("schedule-iii"));
  assert.ok(!ids(groupsFor(REPORT_GROUPS, { multiCurrency: false, company: false })).includes("schedule-iii"));
  assert.ok(ids(groupsFor(REPORT_GROUPS, { multiCurrency: false, company: true })).includes("schedule-iii"));
  // Neither a company nor a firm (the entity type not yet known): Schedule III and the final accounts are both held back.
  assert.equal(ids(groupsFor(REPORT_GROUPS, { multiCurrency: true, company: false })).length, ids(REPORT_GROUPS).length - 2);
});

test("a firm's, an LLP's or a proprietor's final accounts are listed only for one, and never beside Schedule III", () => {
  // POST-B-173: the practice layout is for the entity types the server lays out (domain/reporting/non_corporate.KIND_OF_ENTITY);
  // a company keeps Schedule III, and until the type is known neither is offered.
  assert.ok(!ids(groupsFor(REPORT_GROUPS, { multiCurrency: false })).includes("final-accounts"));
  assert.ok(!ids(groupsFor(REPORT_GROUPS, { multiCurrency: false, company: true })).includes("final-accounts"));
  const firm = ids(groupsFor(REPORT_GROUPS, { multiCurrency: false, firmLayout: true }));
  assert.ok(firm.includes("final-accounts") && !firm.includes("schedule-iii"));
});

test("the starred reports come back in the directory's order, and a star toggles", () => {
  assert.deepEqual(favouriteReports(REPORT_GROUPS, ["gstr3b", "pl", "gone-report"]).map((r) => r.id), ["pl", "gstr3b"]);
  assert.deepEqual(toggleFavourite(["pl"], "gstr3b"), ["pl", "gstr3b"]);
  assert.deepEqual(toggleFavourite(["pl", "gstr3b"], "pl"), ["gstr3b"]);
});

test("what the browser stored is read back as a list of ids or nothing", () => {
  assert.deepEqual(readFavourites(null), []);
  assert.deepEqual(readFavourites("not json"), []);
  assert.deepEqual(readFavourites('{"pl":true}'), []);
  assert.deepEqual(readFavourites('["pl", 3, "pl", "bs"]'), ["pl", "bs"]);
  assert.equal(favouritesKey("u1"), "practicesync.reportFavourites.u1");
  assert.notEqual(favouritesKey("u1"), favouritesKey("u2"));
});

/** The page a client-relative address opens, and the tab or view it names. */
function target(href: string): { page: string; key: "tab" | "view" | "report" | null; value: string | null } {
  const [p, q] = href.split("?");
  const params = new URLSearchParams(q ?? "");
  const key = params.has("tab") ? "tab" : params.has("view") ? "view" : params.has("report") ? "report" : null;
  return { page: path.join(CLIENT_APP, p, "page.tsx"), key, value: key ? params.get(key) : null };
}

test("every entry opens a screen that exists, and a tab or view that screen has", () => {
  for (const g of REPORT_GROUPS) {
    for (const r of g.reports) {
      assert.ok(!r.href.startsWith("/"), `${r.id}: an address relative to the client`);
      const t = target(r.href);
      assert.ok(fs.existsSync(t.page), `${r.id}: ${r.href} names no page`);
      if (t.key === "tab") {
        const src = fs.readFileSync(t.page, "utf8");
        assert.match(src, new RegExp(`id: "${t.value}"`), `${r.id}: ${path.relative(WEB, t.page)} has no "${t.value}" tab`);
      }
      if (t.key === "view") {
        const src = fs.readFileSync(t.page, "utf8");
        assert.match(src, new RegExp(`view === "${t.value}"`), `${r.id}: the Reports page has no "${t.value}" view`);
      }
      if (t.key === "report") {
        const src = fs.readFileSync(t.page, "utf8");
        // Another entry may open the same report in a way of its own (the group summary is the trial balance by group), and then its address says which.
        const params = new URLSearchParams(r.href.split("?")[1]);
        assert.ok(t.value === r.id || [...params.keys()].some((k) => k !== "report"), `${r.id}: opens another report's address`);
        assert.match(src, new RegExp(`case "${t.value}":`), `${r.id}: the Reports page draws no "${t.value}" report`);
      }
    }
  }
});

test("the Accounting tab has no Reports tab of its own and sends its old address to the Reports page", () => {
  const src = fs.readFileSync(path.join(CLIENT_APP, "accounting", "page.tsx"), "utf8");
  assert.doesNotMatch(src, /id: "reports"/);
  assert.doesNotMatch(src, /function (FinancialReports|FXReports)\b/);
  assert.match(src, /const report = urlTab === "reports" \? "export-share" : ACCOUNTING_TAB_REPORTS\[urlTab\];/);
  assert.match(src, /tabRouter\.replace\(`\/clients\/\$\{clientId\}\/reports\?report=\$\{report\}/);
});

// ── A report opens in Reports (the owner's decision of 11-12-2026, IST) ───────────────────────────────────────────

/** The reports this batch draws inside Reports. A later batch adds to it; an entry on it never goes back to a link out. */
const OPENS_IN_REPORTS = [
  "pl", "bs", "schedule-iii", "cf", "tb", "day-book", "journal", "bank-book", "verify", "ar-ageing", "ap-ageing",
  "statement-analysis", "ratios", "budget", "trend", "fx", "export-share",
  // Who owes you, what you owe and the bank (the second batch, 11-12-2026, IST).
  "customer-statements", "overdue-interest", "pdc-received", "supplier-statements", "pdc-issued", "bank-rec",
  // How old the stock is (11-12-2026, IST): as at today here, and as at any day in Inventory.
  "stock-ageing",
  // The ITC register and the GST amendments, worked on the GST screen and drawn here too.
  "itc", "gst-amendments",
  // The GST returns, read only (the owner's rule of 11-12-2026, IST): approved, filed and worked on the GST screen.
  "gstr1", "gstr3b", "gstr2b", "gstr9", "gst-history",
  // Two the product worked out for the firm only, listed for one client (11-12-2026, IST).
  "rule37", "missing-irn",
  // TDS and income tax, read only (11-12-2026, IST).
  "tds-workspace", "computation", "26as",
];

test("the statements, the books, ageing and the analysis open inside Reports", () => {
  const all = REPORT_GROUPS.flatMap((g) => g.reports);
  for (const id of OPENS_IN_REPORTS) {
    const r = all.find((x) => x.id === id);
    assert.ok(r, `${id} is not listed`);
    assert.equal(opensElsewhere(r!), null, `${id} still opens in ${opensElsewhere(r!)}`);
    assert.match(r!.href, /^reports[/?]/, `${id} opens outside Reports`);
  }
});

test("an entry that still opens in its section says which, in the client menu's words", () => {
  assert.equal(opensElsewhere({ href: "compliance/gst?tab=gstr1" }), "Compliance");
  assert.equal(opensElsewhere({ href: "year-end" }), "Year End");
  assert.equal(opensElsewhere({ href: "fixed-assets?tab=register" }), "Fixed Assets");
  assert.equal(opensElsewhere({ href: "reports?report=pl" }), null);
  assert.equal(opensElsewhere({ href: "reports/ageing?tab=payables" }), null);
});

test("a Reports address names its report: ?report=, an old ?view=, or one of the four report pages", () => {
  const q = (query: string) => new URLSearchParams(query);
  assert.equal(reportAt("/clients/c/reports/", q("")), null);
  assert.equal(reportAt("/clients/c/reports", q("report=tb")), "tb");
  assert.equal(reportAt("/clients/c/reports/", q("view=export")), "export-share");
  assert.equal(reportAt("/clients/c/reports/", q("view=analysis")), "statement-analysis");
  assert.equal(reportAt("/clients/c/reports/", q("view=schedule-iii")), "schedule-iii");
  assert.equal(reportAt("/clients/c/reports/", q("view=nothing")), null);
  assert.equal(reportAt("/clients/c/reports/ageing/", q("tab=payables")), "ap-ageing");
  assert.equal(reportAt("/clients/c/reports/ageing/", q("tab=note")), "ar-ageing");
  assert.equal(reportAt("/clients/c/reports/bank-book/", q("")), "bank-book");
  assert.equal(reportAt("/clients/c/reports/ratios/", q("")), "ratios");
  assert.equal(reportAt("/clients/c/reports/trend/", q("")), "trend");
  assert.equal(findReport(REPORT_GROUPS, "tb")?.group.id, "financial");
  assert.equal(findReport(REPORT_GROUPS, "nothing"), null);
});

test("the Accounting tabs that were reports are gone from Accounting, and each old tab names a report Reports draws", () => {
  const accounting = fs.readFileSync(path.join(CLIENT_APP, "accounting", "page.tsx"), "utf8");
  const reports = fs.readFileSync(path.join(CLIENT_APP, "reports", "page.tsx"), "utf8");
  const tabs = accounting.slice(accounting.indexOf("const TABS"), accounting.indexOf("];", accounting.indexOf("const TABS")));
  for (const [tab, report] of Object.entries(ACCOUNTING_TAB_REPORTS)) {
    assert.doesNotMatch(tabs, new RegExp(`id: "${tab}"`), `Accounting still offers its "${tab}" tab`);
    assert.ok(OPENS_IN_REPORTS.includes(report), `the old "${tab}" tab names ${report}, which does not open in Reports`);
    assert.match(reports, new RegExp(`case "${report}":`), `Reports draws no "${report}"`);
  }
  for (const name of ["TrialBalance", "ProfitAndLoss", "BalanceSheet", "CashFlow", "VerifyBooks", "BudgetVsActuals"]) {
    assert.doesNotMatch(accounting, new RegExp(`<${name}\\b`), `Accounting still draws ${name}`);
  }
});

test("a report whose own read asks a permission is not offered to someone without it, and is offered while that is unknown", () => {
  const all = (gs: ReturnType<typeof groupsFor>) => gs.flatMap((g) => g.reports.map((r) => r.id));
  assert.ok(all(groupsFor(REPORT_GROUPS, { multiCurrency: false, may: () => false })).every((id) => id !== "verify"));
  assert.ok(all(groupsFor(REPORT_GROUPS, { multiCurrency: false, may: () => true })).includes("verify"));
  assert.ok(all(groupsFor(REPORT_GROUPS, { multiCurrency: false })).includes("verify"));
});

test("a GST return read in Reports is the GST screen's own tab, read only, with one link to where it is worked", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const web = path.join(import.meta.dirname, "..", "..");
  const view = fs.readFileSync(path.join(web, "components/gst/GstReturnReport.tsx"), "utf8");
  assert.match(view, /<GstReadOnly\.Provider value=\{true\}>/, "the tabs are not drawn read only");
  for (const tab of ["GSTR1Tab", "GSTR3BTab", "GSTR9Tab", "FilingHistoryTab"]) assert.match(view, new RegExp(`<${tab} clientId=\\{clientId\\} />`));
  assert.match(view, /href=\{`\/clients\/\$\{clientId\}\/compliance\/gst\?tab=\$\{worked\.tab\}`\}/, "no link to where it is worked");
  // The GST screen is five files since POST-A-133 (its GSTR-9 tab among the three it loads when opened); the rule reads all five.
  const { gstWorkspaceSource } = await import("../../scripts/gstWorkspaceFiles.ts");
  const ws = gstWorkspaceSource(web);
  // Read only means every may-do answer is no, and the "not shown to you" sentences are not said.
  assert.equal((ws.match(/const canDo = \(resource: string, action: string\) => !readOnly && canPermission\(resource, action\);/g) ?? []).length, 3);
  assert.equal((ws.match(/const permissionsRead = permissionsResolved && !readOnly;/g) ?? []).length, 3);
  assert.equal((ws.match(/!readOnly && demoFlows\.includes\("/g) ?? []).length, 3, "a demo filing is offered in Reports");
  assert.equal((ws.match(/action=\{readOnly \? undefined : \(/g) ?? []).length, 2, "an empty list offers a write in Reports");
});
