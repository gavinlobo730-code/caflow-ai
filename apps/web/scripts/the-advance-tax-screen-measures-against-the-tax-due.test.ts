// The advance-tax screen sends the tax deducted at source with the instalment
// working, and what is typed for one client is not the next client's
// (POST-A-732, 25-12-2026).
//
// Run with:
//   node --experimental-strip-types --test scripts/the-advance-tax-screen-measures-against-the-tax-due.test.ts
//
// WHAT WAS WRONG
//     Section 234C measures each instalment against "the tax due on the
//     returned income", which its Explanation 1 makes the tax less the tax
//     deducted or collected at source and the reliefs. This screen took ONE
//     figure, "Estimated Annual Tax", sent it to the s.234A and s.234B working
//     as the tax BEFORE that credit (with the credit in a box of its own), and
//     sent the same figure to the s.234C working with no credit at all. So for
//     a client with tax deducted at source one of the two panels was wrong
//     whichever figure the CA typed.
//
//     And nothing typed here was cleared when the client or the year changed.
//     The estimate, the credit, the relief, the "furnished on" date and the
//     presumptive tick of one client were worked into the next client's
//     interest, and a presumptive client's register (one instalment) reopened
//     on the four-instalment schedule, showing interest on three never due.
//
// THE ARITHMETIC IS PINNED IN PYTHON
//     `apps/api/tests/test_interest_on_advance_tax_is_measured_as_the_sections_say.py`
//     holds the engine to the Act's words. What it cannot see is what THIS
//     screen sends, which is the three rules below.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const SCREEN = "components/tax/AdvanceTaxTracker.tsx";

function code(rel: string): string {
  return fs.readFileSync(path.join(WEB, rel), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, " ").replace(/^\s*\/\/.*$/gm, " ");
}

/** The argument of each call of `name(` in the screen: the object it passes. */
function callsOf(name: string): string[] {
  const body = code(SCREEN);
  const out: string[] = [];
  let at = body.indexOf(`${name}(`);
  while (at !== -1) {
    let i = body.indexOf("(", at), depth = 0, end = i;
    for (; end < body.length; end += 1) {
      if (body[end] === "(") depth += 1;
      else if (body[end] === ")") { depth -= 1; if (depth === 0) break; }
    }
    out.push(body.slice(i + 1, end));
    at = body.indexOf(`${name}(`, end);
  }
  assert.ok(out.length > 0, `the screen no longer calls ${name}: this guard has gone vacuous`);
  return out;
}

test("the instalment working is sent the credit and the relief the other working is sent", () => {
  for (const call of callsOf("computeAdvanceTaxInterest")) {
    assert.match(call, /tds_tcs_paise\s*:/,
      "the s.234C request carries no tds_tcs_paise, so every instalment is measured against the tax before the credit");
    assert.match(call, /relief_paise\s*:/, "the s.234C request carries no relief_paise");
  }
  for (const call of callsOf("saveAdvanceTaxPayments")) {
    assert.match(call, /tds_tcs_paise\s*:/,
      "saving sends no tds_tcs_paise, so the calendar's instalments are judged against a different tax from the table's");
    assert.match(call, /relief_paise\s*:/, "saving sends no relief_paise");
  }
});

test("a credit that is not an amount stops the instalment working, it is never read as nil", () => {
  const body = code(SCREEN);
  // One reading of each box, used by both workings.
  assert.equal((body.match(/const tdsTcsPaise\s*=/g) ?? []).length, 1);
  assert.equal((body.match(/const reliefPaise\s*=/g) ?? []).length, 1);
  assert.match(body, /estimatedTaxPaise <= 0 \|\| tdsTcsPaise === null \|\| reliefPaise === null/,
    "the s.234C effect computes on a credit it could not read");
  for (const call of [...callsOf("computeAdvanceTaxInterest"), ...callsOf("saveAdvanceTaxPayments")]) {
    assert.doesNotMatch(call, /tds_tcs_paise\s*:\s*[^,}]*\?\?\s*0/, "an unreadable credit is coerced to nil in a request");
  }
});

test("what is typed for one client and year is cleared when either changes", () => {
  const body = code(SCREEN);
  const reset = [...body.matchAll(/useEffect\(\(\) => \{([^}]*)\}, \[clientId, fy\]\)/g)].map(m => m[1]);
  const cleared = reset.find(r => /setTdsTcsRs\(""\)/.test(r));
  assert.ok(cleared, "no effect keyed on the client and the year clears the TDS / TCS credit");
  for (const setter of ['setEstimatedTaxRs("")', "setPresumptive(false)", 'setReliefRs("")', 'setFurnishedOn("")',
                        "setHasAudit(false)", "setHasTP(false)", "setUnforeseenRows([])"]) {
    assert.ok(cleared.includes(setter), `changing the client or the year does not ${setter}`);
  }
});

test("a register holding the 15 March instalment alone is read back as presumptive", () => {
  assert.match(code(SCREEN), /setPresumptive\(rows\.every\(r => r\.installment_number === 4\)\)/);
});

test("the server's sentences on what was measured are shown, and the rounded sum is what the formula shows", () => {
  const body = code(SCREEN);
  assert.match(body, /result\?\.notes\?\.map/, "the screen does not show what the instalments were measured against");
  assert.match(body, /formatPaise\(r\.rounded_base_paise \?\? r\.base_paise\)/,
    "the formula under s.234A and s.234B shows a sum the 1% was not applied to");
});

test("the presumptive instalment is cited to clause (b), not to a proviso", () => {
  for (const rel of [SCREEN, "lib/data/income-tax.ts"]) {
    const text = fs.readFileSync(path.join(WEB, rel), "utf8");
    assert.doesNotMatch(text, /211\(1\)(?:'s)? proviso|proviso to (?:§|s\.|section )211\(1\)/i, rel);
  }
});
