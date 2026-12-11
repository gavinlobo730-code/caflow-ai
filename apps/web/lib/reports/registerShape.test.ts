import test from "node:test";
import assert from "node:assert/strict";
import { FY_MONTH_ORDER, fyMonths, readRegisterShape, showsColumn, writeRegisterShape } from "./registerShape.ts";

test("an address with no shape is the register's own: by month, its own columns, no comparison", () => {
  const s = readRegisterShape(new URLSearchParams("report=sales-register"));
  assert.deepEqual(s, { group: "month", cols: null, compare: false });
  assert.equal(showsColumn(s, "cess", false), false);
  assert.equal(showsColumn(s, "cess", true), true);
  assert.equal(showsColumn(s, "igst", false), true);
});

test("a shape is read, unknown columns dropped, and written back with only what differs", () => {
  const s = readRegisterShape(new URLSearchParams("group=party&cols=taxable,igst,bogus&compare=previous"));
  assert.deepEqual(s, { group: "party", cols: ["taxable", "igst"], compare: true });
  const q = writeRegisterShape(new URLSearchParams("report=sales-register"), s);
  assert.equal(q.toString(), "report=sales-register&group=party&cols=taxable%2Cigst&compare=previous");
  assert.equal(writeRegisterShape(q, { group: "month", cols: null, compare: false }).toString(), "report=sales-register");
  assert.deepEqual(readRegisterShape(new URLSearchParams("cols=")).cols, [], "every optional column switched off is a choice too");
});

test("the months of a financial year run April to March", () => {
  assert.equal(FY_MONTH_ORDER.length, 12);
  assert.deepEqual([FY_MONTH_ORDER[0], FY_MONTH_ORDER[11]], ["04", "03"]);
  assert.deepEqual(fyMonths("2026-27").slice(0, 2), ["2026-04", "2026-05"]);
  assert.deepEqual(fyMonths("2026-27").slice(-3), ["2027-01", "2027-02", "2027-03"]);
});
