/** POST-A-998: the statutory bonus of a settlement. A box left blank is sent as "not said", and the server asks. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { bonusBoxesNotRead, bonusPayload, NO_BONUS } from "../lib/payroll/leaverBonus.ts";

test("with no year chosen nothing about a bonus is sent", () => {
  assert.deepEqual(bonusPayload({ ...NO_BONUS, months: "7" }), { bonus_accounting_year: null });
  assert.deepEqual(bonusBoxesNotRead({ ...NO_BONUS, months: "seven" }), []);
});

test("a blank box is null and never 0", () => {
  assert.deepEqual(bonusPayload({ ...NO_BONUS, year: "2026-27" }), {
    bonus_accounting_year: "2026-27", bonus_months_worked: null, bonus_working_days: null, bonus_rate_bps: null, minimum_wage_monthly_paise: null,
  });
  assert.deepEqual(bonusPayload({ year: "2026-27", months: "7", days: "0", rate: "8.33", minimumWage: "13,500" }), {
    bonus_accounting_year: "2026-27", bonus_months_worked: 7, bonus_working_days: 0, bonus_rate_bps: 833, minimum_wage_monthly_paise: 1350000,
  });
});

test("what cannot be read is named and not sent as nothing", () => {
  assert.deepEqual(bonusBoxesNotRead({ year: "2026-27", months: "7.5", days: "many", rate: "8,33", minimumWage: "12,50" }), ["Months paid", "Days worked", "Rate of bonus", "Minimum wage"]);
  assert.deepEqual(bonusBoxesNotRead({ year: "2026-27", months: "7", days: "150", rate: "", minimumWage: "" }), []);
});
