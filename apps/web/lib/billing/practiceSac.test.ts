import test from "node:test";
import assert from "node:assert/strict";

import { readSacOptions, sacLabel } from "./practiceSac.ts";

const ANSWER = {
  options: [{ code: "998222", description: "Accounting and bookkeeping services" }, { code: "998232", description: "Individual tax preparation and planning services" }],
  needs_a_code: "This billing schedule has no service code (SAC) yet.",
};

test("the server's answer is read whole, in its order", () => {
  const read = readSacOptions(ANSWER);
  assert.deepEqual(read?.options.map((o) => o.code), ["998222", "998232"]);
  assert.equal(read?.needsACode, ANSWER.needs_a_code);
});

test("an answer that is not the answer is unreadable, never an empty list", () => {
  assert.equal(readSacOptions(null), null);
  assert.equal(readSacOptions({ options: [] , needs_a_code: "x" }), null);
  assert.equal(readSacOptions({ options: ANSWER.options }), null);
  assert.equal(readSacOptions({ ...ANSWER, options: [...ANSWER.options, { code: "998239" }] }), null);
});

test("a stored code is worded with its description, and a code off the list is shown as itself", () => {
  const options = readSacOptions(ANSWER)!.options;
  assert.equal(sacLabel(options, "998222"), "998222 · Accounting and bookkeeping services");
  assert.equal(sacLabel(options, "998211"), "998211");
  assert.equal(sacLabel(options, null), null);
  assert.equal(sacLabel(null, "998222"), "998222");
});
