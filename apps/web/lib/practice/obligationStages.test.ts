import { test } from "node:test";
import assert from "node:assert/strict";
import { moved, readObligationStages, toSend, whenMade, type ObligationKind } from "./obligationStages.ts";

const KIND: ObligationKind = { obligation_type: "GSTR3B", name: "GSTR-3B", stages: ["Collect", "File"], own_stages: false, stages_without_own: ["Collect", "File"],
  make_task_days_before: null, days_from_general: false };

test("a list left as it was keeps following the product's, and a changed one is the firm's own", () => {
  assert.deepEqual(toSend(KIND, ["Collect ", "File"], 7), { stages: null, make_task_days_before: 7 });
  assert.deepEqual(toSend(KIND, ["File", "Collect"], null), { stages: ["File", "Collect"], make_task_days_before: null });
});

test("when the task is made is said in words, and whose choice it is", () => {
  assert.equal(whenMade(KIND), "When somebody presses Work as a task");
  assert.equal(whenMade({ make_task_days_before: 1, days_from_general: false }), "By itself, 1 day before the due date");
  assert.equal(whenMade({ make_task_days_before: 5, days_from_general: true }), "By itself, 5 days before the due date (your general choice)");
});

test("a stage moves one place and stops at the ends", () => {
  assert.deepEqual(moved(["a", "b", "c"], 2, -1), ["a", "c", "b"]);
  assert.deepEqual(moved(["a", "b"], 0, -1), ["a", "b"]);
  assert.deepEqual(moved(["a", "b"], 1, 1), ["a", "b"]);
});

test("an answer that is not a list of kinds is no answer", () => {
  assert.equal(readObligationStages(null), null);
  assert.equal(readObligationStages({ kinds: "no" }), null);
  assert.deepEqual(readObligationStages({ kinds: [{ ...KIND, stages: null }], max_stages: 20, max_stage_chars: 120, max_days: 90 })?.kinds[0].stages, []);
});
