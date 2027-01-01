/** The lines of a settlement that are not gratuity, leave or bonus: what is sent for each, and which boxes are named when they cannot be read (POST-B-166). */
import test from "node:test";
import assert from "node:assert/strict";
import { inLieuBoxes, inLieuPayload, NEW_IN_LIEU_LINE as NEW, yearsBefore } from "./inLieu.ts";

test("a fact is sent only for the kind that turns on it", () => {
  const typed = { ...NEW, amount: "9,00,000", section25f: "3,20,000", conditionsMet: "yes" as const, approvedScheme: true };
  const [severance, retrenched, scheme, voluntary] = inLieuPayload([
    { ...typed, kind: "termination" }, { ...typed, kind: "retrenchment", approvedScheme: false }, { ...typed, kind: "retrenchment" }, { ...typed, kind: "voluntary_retirement" },
  ]);
  assert.deepEqual(severance, { kind: "termination", amount_paise: 90000000, label: "", approved_scheme: null, section_25f_paise: 0, vrs_conditions_met: null });
  assert.equal(retrenched.section_25f_paise, 32000000);
  assert.deepEqual([scheme.approved_scheme, scheme.section_25f_paise], [true, 0]);
  assert.deepEqual([voluntary.vrs_conditions_met, voluntary.section_25f_paise], [true, 0]);
});

test("an unanswered question is not a no, and an empty row is not a payment", () => {
  assert.equal(inLieuPayload([{ ...NEW, kind: "voluntary_retirement", amount: "1" }])[0].vrs_conditions_met, null);
  assert.equal(inLieuPayload([{ ...NEW, kind: "retrenchment", amount: "1" }])[0].approved_scheme, null);
  assert.deepEqual(inLieuPayload([NEW]), []);
  assert.equal(inLieuPayload([{ ...NEW, kind: "termination" }])[0].amount_paise, 0);
});

test("the boxes are named, and one that is not asked for is not", () => {
  assert.deepEqual(inLieuBoxes([{ ...NEW, kind: "termination", amount: "12,50", section25f: "x" }]), [["Payment 1", "12,50"]]);
  assert.deepEqual(inLieuBoxes([NEW, { ...NEW, kind: "retrenchment", section25f: "x" }]).at(-1), ["Payment 2, the section 25F(b) sum", "x"]);
});

test("the years looked back on are the ones just before, across a century too", () => {
  assert.deepEqual(yearsBefore("2025-26", 3), ["2024-25", "2023-24", "2022-23"]);
  assert.deepEqual(yearsBefore("2100-01", 2), ["2099-00", "2098-99"]);
  assert.deepEqual(yearsBefore("", 2), []);
});
