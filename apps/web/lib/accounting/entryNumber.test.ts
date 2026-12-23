// How an entry is cited (POST-B-178). Run with:
//   node --experimental-strip-types --test lib/accounting/entryNumber.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { citedAs, documentNumberOf } from "./entryNumber.ts";

test("a voucher number leads and the document's own number follows", () => {
  assert.equal(citedAs("RV/26-27/0004", "RCPT-0007"), "RV/26-27/0004 · RCPT-0007");
  assert.equal(citedAs("JV/26-27/0001", "Rent for June"), "JV/26-27/0001 · Rent for June");
});

test("a reference the product made up is not shown beside a voucher number", () => {
  assert.equal(citedAs("JV/26-27/0001", "MJ-0A1B2C3D"), "JV/26-27/0001");
  assert.equal(citedAs("CV/26-27/0002", "BANK-0a1b2c3d-0000-4000-8000-00000000abcd"), "CV/26-27/0002");
  assert.equal(documentNumberOf("JV/26-27/0001", "MJ-0A1B2C3D"), "");
});

test("without a voucher number the reference stands as it always did", () => {
  assert.equal(citedAs(null, "INV-0042"), "INV-0042");
  assert.equal(citedAs(null, "MJ-0A1B2C3D"), "MJ-0A1B2C3D");
  assert.equal(citedAs(undefined, null), "");
  assert.equal(citedAs("JV/26-27/0001", "  "), "JV/26-27/0001");
  // One somebody typed that only starts the same way is theirs.
  assert.equal(citedAs("JV/26-27/0001", "MJ-RENT"), "JV/26-27/0001 · MJ-RENT");
});
