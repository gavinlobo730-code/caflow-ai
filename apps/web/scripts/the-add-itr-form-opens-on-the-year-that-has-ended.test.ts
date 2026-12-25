/**
 * The "Add ITR" form opens on the financial year before the current one, from the clock, and every year it offers has dates (POST-A-868).
 *
 * It opened on the literal "2025-26", right until 31 March 2027 and a year stale after it. And the period sent with the entry came from a
 * table of three years, beside a list that offers five: choosing FY 2022-23 or FY 2023-24 read `.start` of undefined, so the entry could
 * not be added at all.
 *
 *   node --test scripts/the-add-itr-form-opens-on-the-year-that-has-ended.test.ts
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { financialYearChoicesAround, fyRangeFor, shiftFY } from "../lib/dates/periods.ts";
import { currentFinancialYearLabel } from "../lib/dateMath.ts";

const code = readFileSync("app/income-tax/page.tsx", "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

test("the form's year comes from the clock, at the start and after an entry is added", () => {
  assert.match(code, /function addFormYear\(\): FY \{\s*return shiftFY\(currentFinancialYearLabel\(\), -1\);\s*\}/);
  assert.equal(code.match(/financial_year: addFormYear\(\)/g)?.length, 2);
  assert.doesNotMatch(code, /"20\d\d-\d\d"/, "a financial year is typed into the page");
});

test("the year it opens on is offered, on any day of the year", () => {
  for (const day of [new Date(2026, 11, 26), new Date(2027, 2, 31), new Date(2027, 3, 1)]) {
    const opens = shiftFY(currentFinancialYearLabel(day), -1);
    assert.ok(financialYearChoicesAround(null, undefined, day).includes(opens), `${opens} on ${day.toDateString()}`);
  }
  assert.equal(shiftFY(currentFinancialYearLabel(new Date(2027, 3, 1)), -1), "2026-27");
});

test("every year offered has the dates that are sent with it", () => {
  assert.match(code, /const period = fyRangeFor\(fy\)/);
  for (const fy of financialYearChoicesAround(null)) {
    const { start, end } = fyRangeFor(fy);
    assert.equal(start, `${fy.slice(0, 4)}-04-01`);
    assert.equal(end, `${Number(fy.slice(0, 4)) + 1}-03-31`);
  }
});
