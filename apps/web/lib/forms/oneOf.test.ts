/** Run with: node --experimental-strip-types --test lib/forms/oneOf.test.ts */
import { test } from "node:test";
import assert from "node:assert/strict";
import { oneOf } from "./oneOf.ts";

test("a value on the list is read back out of it, and one that is not is nothing", () => {
  const kinds = ["Asset", "Revenue"] as const;
  assert.equal(oneOf(kinds, "Revenue"), "Revenue");
  assert.equal(oneOf(kinds, "Income"), undefined);
  assert.equal(oneOf(kinds, ""), undefined);
});
