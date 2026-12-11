// Run with: node --experimental-strip-types --test lib/payroll/runsInYear.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runsInFinancialYear } from "./runsInYear.ts";

// The demo company's shape on 7-12-2026: runs from October 2025 to November 2026, fourteen in all.
const months = ["2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03",
  "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"];
const runs = months.map((month) => ({ month }));

test("a run counts in the financial year of its wage month, April to March", () => {
  assert.equal(runsInFinancialYear(runs, "2026-27"), 8);
  assert.equal(runsInFinancialYear(runs, "2025-26"), 6);
  assert.equal(runsInFinancialYear(runs, "2027-28"), 0);
});

test("March is the year's last month and April its first", () => {
  assert.equal(runsInFinancialYear([{ month: "2027-03" }, { month: "2026-04" }], "2026-27"), 2);
  assert.equal(runsInFinancialYear([{ month: "2026-03" }], "2026-27"), 0);
});

test("a run whose month cannot be read is in no year, never in the current one", () => {
  assert.equal(runsInFinancialYear([{ month: "" }, { month: null }, { month: "2026-13" }, { month: "Nov 2026" }, {}], "2026-27"), 0);
});

test("the Payroll page's card counts through it and names the year it counts", () => {
  const page = readFileSync(new URL("../../components/payroll/PayrollWorkspace.tsx", import.meta.url), "utf8");
  assert.match(page, /value=\{runsInFinancialYear\(runs, thisYear\)\}/);
  assert.match(page, /label=\{`Runs in FY \$\{thisYear\}`\}/);
  assert.doesNotMatch(page, /label="Runs This Year"/, "the card is back to counting every run under a label that says this year");
});
