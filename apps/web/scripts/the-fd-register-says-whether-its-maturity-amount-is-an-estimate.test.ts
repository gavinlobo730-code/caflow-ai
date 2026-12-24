// The fixed-deposit register does not present an estimate as the bank's figure. Run with:
//   node --experimental-strip-types --test scripts/the-fd-register-says-whether-its-maturity-amount-is-an-estimate.test.ts
//
// WHY THIS EXISTS
//     The register computed the maturity amount in the browser as annual compounding, stored it as though it were the bank's and showed it
//     with nothing to say it was an estimate. Migration 521 made the row say which it was; the estimate itself was still no bank's rule, so
//     POST-A-266 took it out of the browser: the amount is the receipt's as typed, or what the SERVER works out from the terms the person
//     states off it, or not recorded. This holds the page and the terms box to that. The browser half lives in lib/loans/fdMaturity.ts
//     (unit-tested), the arithmetic in apps/api/domain/loans/deposit_maturity.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const strip = (file: string) => fs.readFileSync(path.join(import.meta.dirname, "..", file), "utf8")
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "");
const src = strip("components/accounting/LoansAndDeposits.tsx");
const terms = strip("components/accounting/DepositTerms.tsx");
const helper = strip("lib/loans/fdMaturity.ts");

test("the browser works out no maturity amount", () => {
  for (const [name, text] of [["the page", src], ["the terms box", terms], ["the helper", helper]] as const) {
    assert.doesNotMatch(text, /Math\.pow|estimateFDMaturity|calculateFDMaturity|\*\*\s*\(/, `${name} raises nothing to a power: the server holds the rule`);
  }
  assert.match(terms, /api\.loansAndDeposits\.depositMaturity\(/);
});

test("the record sends the receipt's amount, or none, with the terms", () => {
  assert.match(src, /maturity_amount_paise: receipt\.paise,/);
  assert.match(src, /\.\.\.termsToSend\(fdForm\)/);
  assert.match(src, /if \(!receipt\.ok\) \{ setFDError\(receipt\.error\); return; \}/,
    "a typed receipt amount that is not an amount, or is below the principal, is refused in words");
  assert.doesNotMatch(src, /maturity_amount_is_estimate:\s/, "which of the two it is follows from what was typed, and the server says it");
});

test("nothing is picked before the person picks it", () => {
  assert.match(src, /interest_terms: "",\s*compounding_months: "",\s*days_left_terms: "",/);
  assert.match(terms, /<option value="">Not stated<\/option>/);
});

test("the register says whose each amount is, shows none where there is none, and the total says what it leaves out", () => {
  assert.match(src, /fd\.maturity_amount_paise === null \? <span[^>]*>Not recorded<\/span>/);
  assert.match(src, /maturityBasis\(fd\) === "terms" && \(/);
  assert.match(src, /leaves out \$\{fdsWithoutAmount\} with no amount recorded/);
  assert.match(src, /"some worked out from their terms" : "per the deposit receipts"/);
});

test("the stored row's type admits a missing amount and a missing flag", () => {
  assert.match(src, /maturity_amount_paise: number \| null;/);
  assert.match(src, /maturity_amount_is_estimate\?: boolean;/);
});
