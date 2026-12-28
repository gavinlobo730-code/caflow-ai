// A screen file stays under 2,000 lines, and the ones already over it only shrink (POST-A-133).
//
// WHAT WAS WRONG
//   Seven app files had grown past 2,000 lines, the client Sales screen to 5,308, because each new tab of a client workspace was
//   written into the page that hosts it (decision D10, which ended on 19-12-2026, kept new sections as query-parameter tabs of an
//   existing route, which is why those pages grew). Every tab's code then shipped on the page's first load, whichever tab a person opened, and a file of that size
//   is one nobody reads whole before changing it.
//
// WHAT THIS HOLDS
//   * no .tsx under app/ or components/ is over 2,000 lines, except the ones listed below, each at most the size it had when it
//     was listed: a listed file may shrink (and then its entry is lowered here, in the same change) and never grow;
//   * a listed file that has come under 2,000 lines leaves the list, so the list only empties;
//   * the client Sales screen loads every tab but its first two on demand (`next/dynamic`), and their code is not in the page.
//
// Run with: node --experimental-strip-types --test scripts/a-screen-file-stays-under-two-thousand-lines.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { SCREEN_PARTS } from "./screenParts.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const LIMIT = 2000;

/** The files over the limit, and the most lines each may have. EMPTY since 28-12-2026: the seven files over it on 5-12-2026 have each left (client Sales 5,308
 *  lines and Purchases 4,254 that day, the GST workspace 2,500 on 13-12-2026, and the tax computation, payroll and fixed-asset screens, 2,474 to 2,595, last).
 *  A file that passes the limit is split, not listed. */
const OVER: Record<string, number> = {};

function lines(rel: string): number {
  const text = fs.readFileSync(path.join(WEB, rel), "utf8");
  return text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
}

function screenFiles(): string[] {
  const out: string[] = [];
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
      const rel = path.posix.join(dir, entry.name);
      if (entry.isDirectory()) { if (entry.name !== "node_modules") walk(rel); }
      else if (entry.name.endsWith(".tsx")) out.push(rel);
    }
  };
  walk("app");
  walk("components");
  return out;
}

test("no screen file is over 2,000 lines unless it is listed, and a listed one has not grown", () => {
  const files = screenFiles();
  assert.ok(files.length > 300, `only ${files.length} screen files found: the walk has gone blind`);
  const problems: string[] = [];
  for (const rel of files) {
    const n = lines(rel);
    const cap = OVER[rel];
    if (cap === undefined && n > LIMIT) problems.push(`${rel} has ${n} lines: split it (a tab into its own component, loaded on demand)`);
    if (cap !== undefined && n > cap) problems.push(`${rel} has grown to ${n} lines from ${cap}: move code out of it, never into it`);
  }
  assert.deepEqual(problems, []);
});

test("the list only empties: an entry is exact, and a file under the limit leaves it", () => {
  const stale: string[] = [];
  for (const [rel, cap] of Object.entries(OVER)) {
    assert.ok(fs.existsSync(path.join(WEB, rel)), `${rel} is listed and no longer exists: delete its entry`);
    const n = lines(rel);
    if (n <= LIMIT) stale.push(`${rel} is ${n} lines, under the limit: delete its entry`);
    else if (n < cap) stale.push(`${rel} shrank to ${n} lines: lower its entry from ${cap}`);
  }
  assert.deepEqual(stale, []);
});

test("the client Sales screen loads every tab but its first two on demand", () => {
  const page = fs.readFileSync(path.join(WEB, "app/clients/[id]/sales/page.tsx"), "utf8");
  const moved: [string, string][] = [
    // The Statements tab left Sales on 11-12-2026 (IST): customer statements are a report and open in Reports, which
    // loads them on demand the same way (held below).
    ["RecurringInvoices", "components/sales/RecurringInvoices"],
    ["Customers", "components/sales/SalesCustomers"], ["Receipts", "components/sales/SalesReceipts"],
    ["CreditNotes", "components/sales/SalesCreditNotes"], ["SalesDebitNotes", "components/sales/SalesDebitNotesTab"],
  ];
  for (const [name, file] of moved) {
    assert.match(page, new RegExp(`const ${name} = dynamic\\(\\(\\) => import\\("@/${file}"\\)`), `${name} is not loaded on demand`);
    assert.doesNotMatch(page, new RegExp(`^import [^\\n]*from "@/${file}"`, "m"), `${name} is also imported statically`);
    assert.ok(fs.existsSync(path.join(WEB, `${file}.tsx`)), `${file}.tsx is missing`);
  }
  assert.doesNotMatch(page, /function (RecurringInvoices|RecurringEditor|RecurringHistoryDrawer|Statements|Customers|Receipts|ReceiptForm|CreditNotes|SalesDebitNotes)\(/,
    "a moved tab is still defined in the page as well");
});

test("the customer statements, a report since 11-12-2026 (IST), are loaded on demand in Reports and are not a Sales tab", () => {
  const sales = fs.readFileSync(path.join(WEB, "app/clients/[id]/sales/page.tsx"), "utf8");
  assert.doesNotMatch(sales, /SalesStatements/, "the Sales screen still draws the statements");
  const reports = fs.readFileSync(path.join(WEB, "app/clients/[id]/reports/page.tsx"), "utf8");
  assert.match(reports, /const CustomerStatements = dynamic\(\(\) => import\("@\/components\/sales\/SalesStatements"\)/);
  assert.doesNotMatch(reports, /^import [^\n]*from "@\/components\/sales\/SalesStatements"/m, "the statements are also imported statically");
});

test("the payroll and fixed-asset screens load their later tabs on demand, and a part of a split screen is named once", () => {
  const onDemand: [string, string, string[]][] = [
    ["components/payroll/PayrollWorkspace.tsx", "components/payroll", ["RunsTab", "ReleaseTab", "OutputsTab", "StatutoryIdentityTab"]],
    ["components/fixed-assets/FixedAssetsWorkspace.tsx", "components/fixed-assets", ["DepreciationTab", "DisposalTab", "AssetMovementTab"]],
  ];
  for (const [screen, folder, tabs] of onDemand) {
    const src = fs.readFileSync(path.join(WEB, screen), "utf8");
    for (const tab of tabs) {
      assert.match(src, new RegExp(`const ${tab} = dynamic\\(\\(\\) => import\\("@/${folder}/${tab}"\\)`), `${tab} is not loaded on demand`);
      assert.doesNotMatch(src, new RegExp(`^import [^\\n]*from "@/${folder}/${tab}"`, "m"), `${tab} is also imported statically`);
      assert.doesNotMatch(src, new RegExp(`function ${tab}\\(`), `${tab} is still defined in the screen as well`);
    }
  }
  // Reports draws three payroll reports and two asset reports from the tabs' own files, so opening one does not fetch the whole screen.
  const reports = fs.readFileSync(path.join(WEB, "app/clients/[id]/reports/page.tsx"), "utf8");
  assert.doesNotMatch(reports, /PayrollWorkspace/);
  // The parts a rule reads with a split screen (scripts/screenParts.ts) are the screen's: each is reached from it by an import.
  for (const [screen, parts] of Object.entries(SCREEN_PARTS)) {
    const reached = new Set([screen]);
    for (const file of reached) {
      for (const m of fs.readFileSync(path.join(WEB, file), "utf8").matchAll(/"@\/([\w\-/[\]]+)"/g)) {
        for (const ext of [".ts", ".tsx"]) if (parts.includes(m[1] + ext)) reached.add(m[1] + ext);
      }
    }
    assert.deepEqual(parts.filter((p) => !reached.has(p)), [], `${screen} no longer draws these parts`);
  }
});
