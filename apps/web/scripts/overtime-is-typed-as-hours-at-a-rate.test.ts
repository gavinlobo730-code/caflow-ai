/** Overtime is typed as hours at a rate and the browser multiplies nothing (POST-B-148). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readScreen } from "./screenParts.ts";

const page = readScreen("app/payroll/attendance/page.tsx");

test("the hours and the rate are sent and the amount is the server's", () => {
  assert.match(page, /quantity: number, rate_paise: rate,/);
  assert.doesNotMatch(page, /quantity\s*\*|\*\s*rate|rate_paise\s*\*/);
  assert.match(page, /disabled=\{earnLocked \|\| isCounted\(r\)\}/, "an amount beside the hours is a second answer");
});

test("the least rate and how it is worked are the server's, and no rule of it is written here", () => {
  assert.match(page, /api\.payroll\.overtimeRates\(earnClient,/);
  assert.match(page, /\{overtime \? <p [^>]*>\{overtime\.how\}<\/p> : null\}/);
  assert.doesNotMatch(page.replace(/\/\*[\s\S]*?\*\//g, ""), /twice|\b208\b|26 days|section 14/i);
});

test("an empty rate is the server's least rate and never nil", () => {
  assert.match(page, /const rate = r\.rate_rs\.trim\(\) === "" \? \(r\.kind === "overtime" \? overtime\?\.least/);
});

test("somebody whose last payment is removed is named to the server", () => {
  assert.match(page, /cleared_employee_ids: \[\.\.\.hadEarnings\.current\]\.filter/);
});
