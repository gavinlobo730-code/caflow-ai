// The months a rent bill is for (POST-A-723): the list a person picks from and what is sent.
//
// Run with:
//   node --experimental-strip-types --test lib/purchases/rentMonths.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";

import { monthLabel, monthStart, RENT_MONTH_COUNTS, rentMonthChoices, rentMonthsPayload } from "./rentMonths.ts";

test("a month is named by its first day and read as a month and a year", () => {
  assert.equal(monthStart("2025-06-17"), "2025-06-01");
  assert.equal(monthStart("not a date"), "");
  assert.equal(monthLabel("2025-06-01"), "Jun 2025");
  assert.equal(monthLabel("2026-01-01"), "Jan 2026");
});

test("the choices run from eleven months before the bill's month to eleven after, across a year end", () => {
  const choices = rentMonthChoices("2025-06-17");
  assert.equal(choices.length, 23);
  assert.deepEqual(choices[0], { value: "2024-07-01", label: "Jul 2024" });
  assert.deepEqual(choices[11], { value: "2025-06-01", label: "Jun 2025" });
  assert.deepEqual(choices[22], { value: "2026-05-01", label: "May 2026" });
  const jan = rentMonthChoices("2026-01-05");
  assert.equal(jan[0].value, "2025-02-01");
  assert.equal(jan[22].value, "2026-12-01");
});

test("a month a bill already records stays on the list when the date has moved away from it", () => {
  const choices = rentMonthChoices("2025-06-17", "2023-01-01");
  assert.deepEqual(choices[0], { value: "2023-01-01", label: "Jan 2023" });
  assert.equal(choices.length, 24);
  assert.equal(rentMonthChoices("2025-06-17", "2025-03-01").length, 23);
});

test("a bill covers from one to twelve months", () => {
  assert.deepEqual(RENT_MONTH_COUNTS, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
});

test("nothing is sent where the field is not drawn, or for the bill's own month on a bill that recorded none", () => {
  assert.deepEqual(rentMonthsPayload({ drawn: false, from: "2025-04-01", count: 3, billDate: "2025-06-17", hadMonths: true }), {});
  assert.deepEqual(rentMonthsPayload({ drawn: true, from: "", count: 1, billDate: "2025-06-17", hadMonths: false }), {});
});

test("a chosen first month is sent with its count", () => {
  assert.deepEqual(rentMonthsPayload({ drawn: true, from: "2025-04-01", count: 3, billDate: "2025-06-17", hadMonths: false }),
    { rent_month_from: "2025-04-01", rent_month_count: 3 });
});

test("a bill that recorded months and is put back to its own month sends that month and 1, because a null is not sent", () => {
  assert.deepEqual(rentMonthsPayload({ drawn: true, from: "", count: 4, billDate: "2025-06-17", hadMonths: true }),
    { rent_month_from: "2025-06-01", rent_month_count: 1 });
});
