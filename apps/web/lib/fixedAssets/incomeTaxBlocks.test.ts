// POST-B-220: the names an asset's Income-tax block may be recorded under. Which names there are is the server's
// (apps/api/tests/test_an_income_tax_block_has_one_name.py); this is what the picker does with them.
//
// Run with: node --experimental-strip-types --test lib/fixedAssets/incomeTaxBlocks.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { blockOptions, offeredNames, readIncomeTaxBlocks } from "./incomeTaxBlocks.ts";

const ANSWER = { success: true, data: {
  blocks: [{ key: "Plant and machinery 15%", rate_percent: 15, includes: ["Machinery and plant, general"] },
           { key: "Land", rate_percent: null, includes: [] }],
  in_use: ["P&M 15%", 7],
} };

test("the client's own names come first and each block says what Appendix I puts in it", () => {
  const read = readIncomeTaxBlocks(ANSWER);
  assert.deepEqual(offeredNames(read), ["P&M 15%", "Plant and machinery 15%", "Land"]);
  assert.deepEqual(blockOptions(read, ""), [
    { value: "P&M 15%", label: "P&M 15%" },
    { value: "Plant and machinery 15%", label: "Plant and machinery 15%: Machinery and plant, general" },
    { value: "Land", label: "Land" }]);
});

test("the name on file is offered even where the server does not list it or could not be read", () => {
  assert.equal(blockOptions(readIncomeTaxBlocks(ANSWER), "PM15")[0].value, "PM15");
  assert.deepEqual(blockOptions(null, "PM15"), [{ value: "PM15", label: "PM15" }]);
  assert.deepEqual(blockOptions(null, ""), []);
});

test("an answer without the shape is not a list", () => {
  for (const bad of [null, {}, { success: false, data: ANSWER.data }, { success: true, data: { blocks: {} } }]) {
    assert.equal(readIncomeTaxBlocks(bad), null);
  }
});
