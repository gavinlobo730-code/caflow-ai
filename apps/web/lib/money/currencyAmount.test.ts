import { test } from "node:test";
import assert from "node:assert/strict";
import { currencyAmountHint, minorFromCurrencyInput } from "./currencyAmount.ts";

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
