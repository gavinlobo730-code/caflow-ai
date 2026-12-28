import assert from "node:assert/strict";
import { test } from "node:test";
import { scheduleRowProblems, scheduleRows } from "./schedule.ts";

const ROW = { instalment_no: "7", due_date: "05/04/2026", instalment: "₹ 32,000.00", principal: "29000", interest: "3,000", balance: "2,71,000" };

test("a lender's row is read as amounts and a day, grouped the way a bank prints them", () => {
  assert.deepEqual(scheduleRows([ROW]), [{ instalment_no: 7, due_on: "2026-04-05", instalment_paise: 3200000, principal_paise: 2900000, interest_paise: 300000, balance_paise: 27100000 }]);
  assert.equal(scheduleRows([{ ...ROW, instalment_no: "" }])[0].instalment_no, null);
});

test("a row that cannot be read is said, and never sent as nil or left out", () => {
  assert.deepEqual(scheduleRowProblems(ROW), []);
  assert.deepEqual(scheduleRowProblems({ ...ROW, interest: "3k", balance: "2,71" }), ["Interest (₹) is not an amount", "Balance after (₹) is not an amount"]);
  assert.throws(() => scheduleRows([{ ...ROW, balance: "" }]), /Row 1/);
  assert.equal(scheduleRowProblems({ ...ROW, due_date: "31/02/2026" }).length, 1);
  assert.equal(scheduleRowProblems({ ...ROW, instalment_no: "7a" })[0], "Instalment no. is not a whole number");
  assert.throws(() => scheduleRows([ROW, { ...ROW, principal: "x" }]), /Row 2/);
});
