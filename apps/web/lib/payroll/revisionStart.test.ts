import { test } from "node:test";
import assert from "node:assert/strict";
import { NO_BOXES, revisionQuestion, revisionStart } from "./revisionStart.ts";

test("a revision starts from the pay on file, so an allowance nobody touched is kept", () => {
  const b = revisionStart({ basic_paise: 40_000_00, hra_percent: 50, da_percent: 0, lta_paise: 0, medical_paise: null, special_allowance_paise: 7_500_50, other_allowances_paise: 1_000_00 });
  assert.deepEqual(b, { basic: "40000.00", hraPercent: "50", daPercent: "0", lta: "0.00", medical: "", special: "7500.50", other: "1000.00" });
  assert.equal(revisionQuestion(b), null);
});

test("what is not on file is blank, and the three a blank cannot answer are asked", () => {
  assert.deepEqual(revisionStart({}), NO_BOXES);
  assert.match(revisionQuestion(NO_BOXES) ?? "", /basic pay/);
  assert.match(revisionQuestion({ ...NO_BOXES, basic: "1", hraPercent: "40" }) ?? "", /dearness allowance/);
});
