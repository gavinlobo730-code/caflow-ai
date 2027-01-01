// A capital gain whose tax turns on a fact nobody has said has no figure on the screen, and the server's question stands in its place. Run with:
//   node --experimental-strip-types --test scripts/a-sale-that-waits-for-an-answer-shows-no-gain-and-no-tax.test.ts
//
// WHY THIS EXISTS (ledger POST-A-998, and POST-A-077 before it)
//     The engine used to answer with the figure for one of the answers (an unlisted security, a holding worth nothing on 31-01-2018, last year's index)
//     and a sentence beside it. It answers with `questions` and no figure now, so the page must draw them INSTEAD of the panels, and must read the
//     figures that are null for a gain taxed at the client's own slab rate as what they are.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { blankImprovement, improvementsToSend, improvementTotalPaise, improvementYears } from "../lib/income-tax/improvements.ts";

const read = (rel: string) => fs.readFileSync(path.join(import.meta.dirname, "..", rel), "utf8");
const page = () => read("components/tax/CapitalGains.tsx");

test("the figures are drawn only where there is a gain, and the questions in their place", () => {
  const s = page();
  assert.match(s, /\) : result\.gain_paise == null \? \(\s*<GainQuestions questions=\{result\.questions\}/);
  assert.match(s, /\{regPreview && regPreview\.gain_paise != null && \(/);
  assert.match(s, /\{regPreview && <GainQuestions questions=\{regPreview\.questions\}/);
});

test("the page composes no question of its own, and no longer knows a provisional or an estimated figure", () => {
  const s = page() + read("components/tax/GainQuestions.tsx") + read("lib/data/income-tax.ts");
  for (const gone of [/indexation_is_estimated/, /\(provisional\)/, /rate is an ESTIMATE/, /is_slab_rate_estimate/, /rate_is_a_slab_estimate/]) assert.doesNotMatch(s, gone);
  assert.doesNotMatch(read("components/tax/GainQuestions.tsx"), /s\.\d|section \d/i, "the question is the server's sentence, whatever it asks");
});

test("an improvement is sent with its year, without one where nobody has said, and not at all where no amount was typed", () => {
  const row = (cost_rs: string, financial_year = "") => ({ ...blankImprovement(), cost_rs, financial_year });
  const sent = improvementsToSend([row("200000", "2015-16"), row("50000"), row("", "2016-17"), row("0", "2017-18")]);
  assert.deepEqual(sent, [{ cost_paise: 2_00_000_00, financial_year: "2015-16" }, { cost_paise: 50_000_00, financial_year: null }]);
  assert.equal(improvementTotalPaise(sent), 2_50_000_00);
  assert.equal(improvementsToSend([row("12abc", "2015-16")]), null, "an amount nobody can read is not an improvement of nothing");
});

test("the years offered run from the purchase, or 2001-02, to the sale", () => {
  assert.deepEqual(improvementYears("2022-23", "2025-26"), ["2022-23", "2023-24", "2024-25", "2025-26"]);
  const old = improvementYears("1995-96", "2025-26");
  assert.equal(old[0], "2001-02");
  assert.equal(old.at(-1), "2025-26");
  assert.deepEqual(improvementYears("", "2025-26"), []);
  assert.deepEqual(improvementYears("2025-26", "2022-23"), []);
});
