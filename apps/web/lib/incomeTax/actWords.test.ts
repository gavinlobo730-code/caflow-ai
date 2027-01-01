import assert from "node:assert/strict";
import { test } from "node:test";
import { actWords, cited, halfSalaryCities } from "./actWords.ts";

test("a year to 2025-26, or none chosen, keeps the 1961 Act's numbers", () => {
  for (const year of ["2025-26", "2019-20", "", null, undefined]) assert.equal(actWords(year)("Section 80C (₹)"), "Section 80C (₹)");
});

test("from tax year 2026-27 a label is said in the 2025 Act's numbers, beside the old one", () => {
  for (const year of ["2026-27", "2027-28"]) assert.equal(actWords(year)("Section 80C (₹)"), "Section 123 (was §80C) (₹)");
});

test("a label the later Act does not change is drawn as it is written", () => {
  assert.equal(actWords("2026-27")("Turnover (₹)"), "Turnover (₹)");
  assert.equal(cited("Section 80C (₹)"), "Section 80C (₹)");
});

test("the function is the same one for every year of an Act, so a hook may depend on it", () => {
  assert.equal(actWords("2026-27"), actWords("2027-28"));
  assert.equal(actWords("2024-25"), actWords(""));
});

test("the cities where half of the salary counts are the year's own: four to 2025-26 and eight from 2026-27", () => {
  assert.equal(halfSalaryCities("2025-26", "or"), "Delhi, Mumbai, Kolkata or Chennai");
  assert.equal(halfSalaryCities("2026-27", "and"), "Delhi, Mumbai, Kolkata, Chennai, Hyderabad, Pune, Ahmedabad and Bengaluru");
});
