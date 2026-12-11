// "Shape this report" on the financial statements and the ledger (POST-A-707). A statement's period, its columns and the year
// before set beside it are held in its address, so a shaped statement can be linked, opened in a new tab and saved under
// "My reports"; the year before is one more window asked of the server, never a figure worked out here.
// Run with: node --experimental-strip-types --test scripts/a-statement-keeps-its-shape-in-its-address.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const STATEMENTS = ["components/accounting/books/ProfitAndLoss.tsx", "components/accounting/books/BalanceSheet.tsx"];

for (const file of STATEMENTS) {
  const src = read(file);
  test(`${file} reads its period and columns from its address, not from a state the address cannot hold`, () => {
    assert.match(src, /readStatementShape\(searchParams\)/);
    assert.match(src, /writeStatementShape\(/);
    assert.doesNotMatch(src, /useState<PeriodMode>|useState<Granularity>/);
  });
  test(`${file} offers the shaping panel and asks the server for the year before as one more window`, () => {
    assert.match(src, /<StatementShapePanel\b/);
    assert.match(src, /<StatementShapeButton\b/);
    assert.match(src, /yearBeforeColumn\(/);
    // The year before is a column of its own fetched like every other; nothing subtracts one year from another here.
    assert.match(src, /\[\.\.\.chosen, yearBefore\]/);
  });
}

test("the cash flow keeps its period and columns in its address and is never offered a year beside it", () => {
  const src = read("components/accounting/books/CashFlow.tsx");
  assert.match(src, /readStatementShape\(searchParams\)/);
  assert.doesNotMatch(src, /useState<PeriodMode>|useState<Granularity>/);
  // Its columns are one window added up as one, so a year beside them would be added in.
  assert.match(src, /<StatementShapePanel\b[^>]*canCompare=\{false\}/);
  assert.match(src, /compare: false/);
  assert.doesNotMatch(src, /yearBeforeColumn/);
});

for (const file of ["components/accounting/books/TrialBalance.tsx", "components/accounting/books/JournalList.tsx"]) {
  test(`${file} keeps its period in its address`, () => {
    const src = read(file);
    assert.match(src, /readStatementShape\(searchParams\)/);
    assert.doesNotMatch(src, /useState<PeriodMode>/);
  });
}

test("the ledger of any account keeps the account chosen in its address", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  const ledger = page.slice(page.indexOf("function AccountLedger"), page.indexOf("function DrillDown"));
  assert.match(ledger, /params\.get\("account"\)/);
  assert.match(ledger, /onAccountChange=\{keepAccount\}/);
  assert.match(read("components/accounting/books/LedgerDrillDown.tsx"), /onAccountChange\?\.\(id\)/);
});

test("a saved report keeps the statement's shape, because the shape is not one of the keys it drops", () => {
  const myReports = read("lib/reports/myReports.ts");
  const kept = myReports.slice(myReports.indexOf("export function shapeQuery"), myReports.indexOf("/** Why a name"));
  for (const key of ["period", "by", "compare", "account", "from", "to"]) assert.doesNotMatch(kept, new RegExp(`"${key}"`));
});

test("the day book's kind of document is in its address and asked of the server, never a filter over one loaded window", () => {
  const src = read("components/accounting/books/JournalList.tsx");
  assert.match(src, /searchParams\.get\("source"\)/);
  assert.match(src, /source: kind \|\| undefined/);
  assert.doesNotMatch(src, /key: "source_type", label: "Source", type: "select"/);
  assert.match(read("lib/api/index.ts"), /if \(opts\.source\) q\.set\("source", opts\.source\)/);
});
