/** Run: node --experimental-strip-types --test lib/sales/cycleLines.test.ts */
import { test } from "node:test";
import assert from "node:assert/strict";
import { gstPercentOf, linesNotSaid } from "./cycleLines.ts";

const LINE = { description: "Steel bar", quantity: "2", rate: "100", gst_rate_percent: "18" };
const ALL = { priced: true, taxed: true };

test("a whole line passes, and a line nobody described is not one", () => {
  assert.equal(linesNotSaid([LINE, { description: " ", quantity: "", rate: "", gst_rate_percent: "" }], ALL), null);
  assert.equal(linesNotSaid([{ ...LINE, rate: "0", gst_rate_percent: "0" }], ALL), null, "a nought somebody typed is an answer");
});

test("a blank quantity was saved as 1, a blank price as nothing and a blank rate as no tax: each is asked for", () => {
  assert.equal(linesNotSaid([LINE, { ...LINE, quantity: "", rate: "", gst_rate_percent: "" }], ALL),
    "Line 2: enter the quantity, price (0 where there is none) and GST rate (0 where no GST is charged).");
  assert.equal(linesNotSaid([{ ...LINE, gst_rate_percent: "18%" }], ALL), "Line 1: enter the GST rate (0 where no GST is charged).");
});

test("a movement that bears no tax is not asked its rate, and a receipt is not asked its price", () => {
  assert.equal(linesNotSaid([{ ...LINE, gst_rate_percent: "" }], { priced: true, taxed: false }), null);
  assert.equal(linesNotSaid([{ ...LINE, rate: "", gst_rate_percent: "" }], { priced: false, taxed: false }), null);
});

test("a rate is a number or it is not read", () => {
  assert.deepEqual(["18", " 7.5 ", "", "18%", "-5"].map(gstPercentOf), [18, 7.5, null, null, null]);
});
