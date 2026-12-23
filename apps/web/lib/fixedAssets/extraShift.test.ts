import assert from "node:assert/strict";
import { test } from "node:test";
import { readDays, readExtraShift, shiftWords } from "./extraShift.ts";

test("a number of days is whole and at most a month's, and a blank is none", () => {
  assert.deepEqual(["", " 8 ", "0", "31"].map(readDays), [0, 8, 0, 31]);
  assert.deepEqual(["32", "-1", "1.5", "ten", "1e1", "٣"].map(readDays), [null, null, null, null, null, null]);
});

test("an answer without its lists is not read as nothing recorded", () => {
  assert.equal(readExtraShift(null), null);
  assert.equal(readExtraShift({ classes: [], months_open: [] }), null);
  assert.deepEqual(readExtraShift({ classes: [], months_open: ["2026-10"], recorded: [], extra_shift_class: "general", note: "n" }),
    { classes: [], months_open: ["2026-10"], recorded: [], extra_shift_class: "general", note: "n" });
});

test("a month names each shift it had", () => {
  assert.equal(shiftWords({ double_days: 8, triple_days: 1 }), "8 days on double shift, 1 day on triple shift");
  assert.equal(shiftWords({ double_days: 0, triple_days: 2 }), "2 days on triple shift");
});
