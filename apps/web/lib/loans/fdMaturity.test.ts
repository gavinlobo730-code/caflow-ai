// What the fixed-deposit form sends about the maturity amount. Run with:
//   node --experimental-strip-types --test lib/loans/fdMaturity.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { maturityBasis, receiptAmount, termsToSend } from "./fdMaturity.ts";

const LAKH = 100_000_00; // Rs 1,00,000 in paise

test("a blank receipt box is no amount, not an estimate of one", () => {
  assert.deepEqual(receiptAmount("", LAKH), { ok: true, paise: null });
  assert.deepEqual(receiptAmount("   ", LAKH), { ok: true, paise: null });
});

test("a typed receipt amount is sent as typed, with grouping and the rupee sign tolerated", () => {
  assert.deepEqual(receiptAmount("1,07,186.50", LAKH), { ok: true, paise: 107_186_50 });
  assert.deepEqual(receiptAmount("₹ 107186", LAKH), { ok: true, paise: 107_186_00 });
});

test("a typed amount that is not an amount, is zero or is below the principal is refused in words", () => {
  for (const bad of ["abc", "1e5", "0", "-5", "1.2.3"]) assert.equal(receiptAmount(bad, LAKH).ok, false, bad);
  const below = receiptAmount("99000", LAKH);
  assert.equal(below.ok, false);
  assert.match((below as { error: string }).error, /below the principal/);
  assert.equal(receiptAmount("100000", LAKH).ok, true, "exactly the principal is allowed (the interest is paid out)");
});

test("a term the choice above it makes meaningless is sent as null", () => {
  const picked = { compounding_months: "3", days_left_terms: "simple_365" };
  assert.deepEqual(termsToSend({ interest_terms: "", ...picked }), { interest_terms: null, compounding_months: null, days_left_terms: null });
  assert.deepEqual(termsToSend({ interest_terms: "paid_out", ...picked }), { interest_terms: "paid_out", compounding_months: null, days_left_terms: null });
  assert.deepEqual(termsToSend({ interest_terms: "at_maturity", ...picked }), { interest_terms: "at_maturity", compounding_months: null, days_left_terms: "simple_365" });
  assert.deepEqual(termsToSend({ interest_terms: "compounded", ...picked }), { interest_terms: "compounded", compounding_months: 3, days_left_terms: "simple_365" });
});

test("only a row typed from the receipt is called the receipt's, and one with no amount is unknown", () => {
  assert.equal(maturityBasis({ maturity_amount_paise: LAKH, maturity_amount_is_estimate: false }), "receipt");
  for (const flag of [true, null, undefined]) assert.equal(maturityBasis({ maturity_amount_paise: LAKH, maturity_amount_is_estimate: flag }), "terms");
  assert.equal(maturityBasis({ maturity_amount_paise: null, maturity_amount_is_estimate: true }), "unknown");
  assert.equal(maturityBasis({}), "unknown");
});
