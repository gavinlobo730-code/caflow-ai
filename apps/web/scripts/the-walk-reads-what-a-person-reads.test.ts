/**
 * The walk with real rows reads the screens as a person does (24-12-2026): nothing written for a program, and at a phone's width nothing out of its box.
 *
 * `phoneFit.outOfTheirBox` runs in a browser, so what is held here is that the walk asks it; `notInWords` is tried on the words that were on the screens.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { statusWords } from "../lib/text/statusWords.ts";
import { notInWords } from "./plainWords.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));

test("a stored key, an id, a machine's date and a missing value are found, and ordinary writing is not", () => {
  assert.deepEqual(notInWords("/risks", "TDS_SALARY_DEPOSIT overdue by 596 days (due 2025-05-07)"), ["TDS_SALARY_DEPOSIT", "2025-05-07"]);
  assert.deepEqual(notInWords("/relationships/cross-client", "8548bcb2-7608-4327-945e-c5b5046c5565 Confidence: NaN% undefined"),
    ["8548bcb2-7608-4327-945e-c5b5046c5565", "NaN", "undefined"]);
  assert.deepEqual(notInWords("/clients", "INV-2025-26/0042, FY 2025-26, 07 May 2025, JV/26-27/0047, 27AAAAA0000A1Z5, VPMT-2526-0206 and 1,18,000.00"), []);
});

test("a screen that is about such words may show them, and only that screen", () => {
  assert.deepEqual(notInWords("/accounting/coa-import", "account_code"), []);
  assert.deepEqual(notInWords("/accounting", "account_code"), ["account_code"]);
  assert.deepEqual(notInWords("/settings/audit-log", "8548bcb2-7608-4327-945e-c5b5046c5565 GSTR1_RETURN"), ["GSTR1_RETURN"]);
});

test("the walk asks both, and the weekly job walks at both widths", () => {
  const walk = readFileSync(join(HERE, "smoke-walk.mjs"), "utf8");
  assert.match(walk, /if \(phone\) errors\.push\(\.\.\.await page\.evaluate\(outOfTheirBox, LEAST_READABLE\)\);/);
  assert.match(walk, /if \(stack\) \{\s*const main = [^;]+;[\s\S]{0,1200}const odd = notInWords\(route, main\);/);
  const job = readFileSync(join(HERE, "../../..", ".github/workflows/walk-real-rows.yml"), "utf8");
  assert.match(job, /smoke-walk\.mjs --stack "\$\{RUNNER_TEMP\}\/stack\.json" --shots/);
  assert.match(job, /smoke-walk\.mjs --stack "\$\{RUNNER_TEMP\}\/stack\.json" --phone/);
});

test("a stored status is drawn as words, and what is stored is not changed", () => {
  assert.equal(statusWords("partially_paid"), "partially paid");
  assert.equal(statusWords("na"), "not applicable");
  assert.equal(statusWords("Issued"), "Issued");
  assert.equal(statusWords(null), "");
});
