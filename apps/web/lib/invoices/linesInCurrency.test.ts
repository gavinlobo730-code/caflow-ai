import { test } from "node:test";
import assert from "node:assert/strict";
import { computeLineGst, ratePaiseFromRupees } from "../money/gstLine.ts";
import { linesAsHundredths, linesAsTyped } from "./linesInCurrency.ts";
import { isValidLine } from "./gst.ts";

const line = (rate: string, cessPerUnit?: string) => ({ rate, ...(cessPerUnit === undefined ? {} : { cessPerUnit }) });

test("a line in yen or dinars reaches the arithmetic in that currency's own unit", () => {
  for (const [typed, unit, minor] of [["1000", 0, 1000], ["1,25,000", 0, 125000], ["1.234", 3, 1234], ["1", 3, 1000], ["99.99", 2, 9999]] as const) {
    const [read] = linesAsHundredths([line(typed)], unit);
    assert.equal(ratePaiseFromRupees(read.rate), minor, `${typed} at ${unit} decimals`);
  }
  const [yen] = linesAsHundredths([line("1000")], 0);
  assert.equal(computeLineGst({ qty: 3, rate: yen.rate, gst_rate: 0 }, true).taxable_paise, 3000);
});

test("more decimals than the currency has, and a currency nobody has described, are not read as nil", () => {
  const whole = { description: "x", hsn_sac: "9983", qty: "1", gst_rate: 0, serviceCatalogueId: "s" };
  for (const [typed, unit] of [["1000.5", 0], ["1.2345", 3], ["100", null]] as const) {
    const [read] = linesAsHundredths([{ ...whole, rate: typed }], unit);
    assert.equal(isValidLine(read as never), false, `${typed} at ${unit}`);
  }
  assert.equal(linesAsHundredths([line("")], 0)[0].rate, "", "an empty box stays empty");
});

test("a stored line comes back as it was typed, the cess included, and rupees and dollars are untouched", () => {
  assert.deepEqual(linesAsTyped([line("10", "0.05")], 0), [line("1000", "5")]);
  assert.deepEqual(linesAsTyped([line("12.34")], 3), [line("1.234")]);
  assert.deepEqual(linesAsTyped([line("12.34", "1")], 2), [line("12.34", "1")]);
  assert.deepEqual(linesAsHundredths(linesAsTyped([line("10.50", "0.07")], 3), 3), [line("10.50", "0.07")]);
});
