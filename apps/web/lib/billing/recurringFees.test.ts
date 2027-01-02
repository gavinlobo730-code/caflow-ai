import { test } from "node:test";
import assert from "node:assert/strict";
import { recurringFees } from "./recurringFees.ts";

test("every cycle the column can hold counts, as many times as it is charged in a year", () => {
  const fees = recurringFees([
    { billing_cycle: "Monthly", fee_paise: 1_000_00 }, { billing_cycle: "Quarterly", fee_paise: 2_000_00 },
    { billing_cycle: "Half-Yearly", fee_paise: 3_000_00 }, { billing_cycle: "Annually", fee_paise: 10_000_00 },
    { billing_cycle: "One-time", fee_paise: 99_000_00 },
  ]);
  assert.equal(fees.aYearPaise, 12_000_00 + 8_000_00 + 6_000_00 + 10_000_00);
  assert.deepEqual(fees.rows.map((r) => [r.cycle, r.paise, r.count]),
    [["Monthly", 1_000_00, 1], ["Quarterly", 2_000_00, 1], ["Half-Yearly", 3_000_00, 1], ["Annually", 10_000_00, 1]]);
  assert.equal(fees.notRecorded, 0);
});

test("an engagement that does not say how often it is charged is counted apart and is in no figure", () => {
  const fees = recurringFees([{ billing_cycle: null, fee_paise: 5_000_00 }]);
  assert.equal(fees.aYearPaise, 0);
  assert.equal(fees.notRecorded, 1);
});
