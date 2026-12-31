import { test } from "node:test";
import assert from "node:assert/strict";
import { amountReader, asHundredths, currencyAmountHint, currencyInputFromMinor, minorFromCurrencyInput, NOT_READ, signedMinorFromCurrencyInput } from "./currencyAmount.ts";

test("an amount is read in its currency's own decimals", () => {
  const cases: [string, number, number | null][] = [
    ["1250.50", 2, 125050], ["1,250.5", 2, 125050], ["1250", 2, 125000], ["5000", 0, 5000], ["5,000", 0, 5000], ["12.345", 3, 12345], ["1", 3, 1000],
    ["5000.5", 0, null], ["12.345", 2, null], ["", 2, null], ["-5", 2, null], ["1e3", 2, null], ["1,2,5", 2, null], ["12abc", 2, null], ["5", 7, null],
    ["99999999999999999999", 2, null]];
  for (const [typed, unit, minor] of cases) assert.equal(minorFromCurrencyInput(typed, unit), minor, `${typed} at ${unit}`);
});

test("the hint names the decimals the currency takes", () => {
  assert.match(currencyAmountHint("JPY", 0), /no decimals/);
  assert.match(currencyAmountHint("KWD", 3), /at most 3 decimals, like 1250\.500/);
});

test("a stored amount is shown with its currency's own decimals and reads back as itself", () => {
  for (const [minor, unit, text] of [[1000, 0, "1000"], [0, 0, "0"], [1234, 3, "1.234"], [5, 3, "0.005"], [-150, 2, "-1.50"]] as const) {
    assert.equal(currencyInputFromMinor(minor, unit), text);
    if (minor >= 0) assert.equal(minorFromCurrencyInput(text, unit), minor);
  }
});

test("typed text is handed on as hundredths of the unit it is kept in, and text the currency cannot hold is not read", () => {
  for (const [typed, unit, handed] of [["1000", 0, "10.00"], ["1.234", 3, "12.34"], ["7", 0, "0.07"], ["1,250.50", 2, "1,250.50"], ["", 0, ""], ["1.5", 0, NOT_READ],
    ["abc", 3, NOT_READ]] as const) assert.equal(asHundredths(typed, unit), handed, typed);
});

test("a form's boxes are read in rupees or in the document's currency, an empty box as nil, and nothing before the currency is known", () => {
  assert.deepEqual(["1,000", "", "10.5"].map(amountReader(false, 2)), [100000, 0, 1050]);
  assert.deepEqual(["1,000", "", "10.5"].map(amountReader(true, 0)), [1000, 0, null]);
  assert.deepEqual(["1.234", " "].map(amountReader(true, 3)), [1234, 0]);
  assert.deepEqual(["1000", ""].map(amountReader(true, null)), [null, 0]);
});

test("a figure that may be below nil takes one minus sign ahead of it and is read as any other", () => {
  for (const [typed, unit, minor] of [["-1,250.50", 2, -125050], ["1250", 2, 125000], ["-5000", 0, -5000], ["-1.234", 3, -1234], ["-0", 2, 0], ["--5", 2, null], ["- 5", 2, null], ["-", 2, null],
    ["5-", 2, null], ["", 2, null], ["-1.5", 0, null]] as const) assert.equal(signedMinorFromCurrencyInput(typed, unit), minor, typed);
});
