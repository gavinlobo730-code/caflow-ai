/** Run: node --experimental-strip-types --test lib/payroll/greaterChennai.test.ts */
import test from "node:test";
import assert from "node:assert/strict";
import { chennaiFields } from "./greaterChennai.ts";

const form = (body: "" | "greater_chennai" | "elsewhere", income = "", year = "2025-26") => ({ body, income, year });
const NONE = { pt_local_body: null, pt_half_yearly_income_paise: null, pt_half_yearly_income_fy: null };

test("an employee outside Tamil Nadu sends nothing, and one who moved away clears what was recorded", () => {
  assert.deepEqual(chennaiFields("MH", form("greater_chennai", "50000")), { fields: {} });
  assert.deepEqual(chennaiFields("MH", form(""), { pt_local_body: "greater_chennai" }), { fields: NONE });
});

test("the place is sent alone where the payslips give the income, and the income goes with its year", () => {
  assert.deepEqual(chennaiFields("TN", form("greater_chennai")), { fields: { ...NONE, pt_local_body: "greater_chennai" } });
  assert.deepEqual(chennaiFields("TN", form("greater_chennai", "1,25,000")),
    { fields: { pt_local_body: "greater_chennai", pt_half_yearly_income_paise: 12_500_000, pt_half_yearly_income_fy: "2025-26" } });
  assert.equal((chennaiFields("TN", form("greater_chennai", "0")) as { fields: { pt_half_yearly_income_paise?: number | null } }).fields.pt_half_yearly_income_paise, 0,
    "a nil income is an answer, not a blank");
});

test("an income typed for somebody elsewhere in Tamil Nadu is not kept, and one that is not an amount stops the save", () => {
  assert.deepEqual(chennaiFields("TN", form("elsewhere", "50000")), { fields: { ...NONE, pt_local_body: "elsewhere" } });
  assert.match((chennaiFields("TN", form("greater_chennai", "12abc")) as { problem: string }).problem, /is not a number/);
});

test("taking the answer back clears it", () => {
  assert.deepEqual(chennaiFields("TN", form(""), { pt_local_body: "elsewhere" }), { fields: NONE });
  assert.deepEqual(chennaiFields("TN", form("")), { fields: {} });
});
