// The tables POST-B-014 moved behind the server are named by no file in the browser. Run with:
//   node --experimental-strip-types --test scripts/a-table-the-server-now-writes-is-named-by-no-screen.test.ts
//
// WHAT WAS WRONG
//     The Tax Audit tracker, the Loans and Fixed Deposits screen and the Section 80 planner read and wrote `tax_audits`, `loans`,
//     `fixed_deposits` and `tax_planning_records` straight over PostgREST, under row security alone: rbac() never ran, a Partner's
//     per-person grid was never asked, and an audit recorded as filed left the calendar's Tax Audit obligation open. The owner
//     decided on 1-12-2026 that each gets a server door (POST-B-014); `apps/api/routers/tax_audits.py`,
//     `routers/loans_and_deposits.py` and `routers/tax_planning.py` are those doors, and the screens call them through `lib/api`.
//
// THE RULE
//     No file under app/, components/ or lib/ names one of these tables in a `.from(...)` call, read or write: a read beside the
//     door is a second path that skips the person's grid, and the next change to it is a write. A table leaves this list only when
//     its door is removed, which is a change of design and is said there.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const WEB = join(import.meta.dirname, "..");

/** table -> the server door that reads and writes it. */
const BEHIND_THE_SERVER: Record<string, string> = {
  tax_audits: "/api/income-tax/tax-audits",
  loans: "/api/accounting/loans",
  fixed_deposits: "/api/accounting/fixed-deposits",
  tax_planning_records: "/api/income-tax/tax-planning",
};

function sourceFiles(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...sourceFiles(p));
    else if (/\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name)) out.push(p);
  }
  return out;
}

/** Comments stripped: a note may quote the call it replaced. */
function code(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
}

export function tablesNamed(src: string): string[] {
  const found: string[] = [];
  for (const table of Object.keys(BEHIND_THE_SERVER)) {
    if (new RegExp(`\\.from\\(\\s*["'\`]${table}["'\`]\\s*\\)`).test(code(src))) found.push(table);
  }
  return found;
}

// The snippets are BUILT, not written out: the Python guards that read apps/web (the direct-write scan, the RLS matrix's table list)
// read every from-call with a quoted name, test strings included, and a write written out here would be counted as a screen's.
const from = (table: string, quote = '"') => `.from(${quote}${table}${quote})`;

test("the reader finds a read and a write of each table, and not a comment that quotes one", () => {
  assert.deepEqual(tablesNamed(`await sb${from("loans")}.select("*")`), ["loans"]);
  assert.deepEqual(tablesNamed(`sb${from("tax_audits", "'")}.update(x)`), ["tax_audits"]);
  assert.deepEqual(tablesNamed(`// was sb${from("fixed_deposits")}.insert(row)\nawait api.loansAndDeposits.deposits()`), []);
  assert.deepEqual(tablesNamed(`api.taxPlanning.save(r)`), []);
});

test("no file in the browser names a table the server now reads and writes", () => {
  const naming: string[] = [];
  let read = 0;
  for (const dir of ["app", "components", "lib"]) {
    for (const file of sourceFiles(join(WEB, dir))) {
      read += 1;
      for (const table of tablesNamed(readFileSync(file, "utf8"))) {
        naming.push(`${relative(WEB, file)}: ${table} (use ${BEHIND_THE_SERVER[table]})`);
      }
    }
  }
  assert.ok(read > 300, `only ${read} files were read: the walk is broken`);
  assert.deepEqual(naming, []);
});

test("each door is called by the screen that used the table", () => {
  const api = readFileSync(join(WEB, "lib/api/index.ts"), "utf8");
  for (const door of Object.values(BEHIND_THE_SERVER)) assert.ok(api.includes(door), `lib/api does not call ${door}`);
  const audit = readFileSync(join(WEB, "components/tax/TaxAuditTracker.tsx"), "utf8");
  assert.match(audit, /api\.taxAudits\.list\(/);
  const loans = readFileSync(join(WEB, "components/accounting/LoansAndDeposits.tsx"), "utf8");
  assert.match(loans, /api\.loansAndDeposits\.recordLoan\(/);
  assert.match(loans, /api\.loansAndDeposits\.recordDeposit\(/);
  const planner = readFileSync(join(WEB, "lib/data/income-tax.ts"), "utf8");
  assert.match(planner, /api\.taxPlanning\.save\(/);
});
