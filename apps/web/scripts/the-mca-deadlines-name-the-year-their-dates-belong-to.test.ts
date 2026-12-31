// The firm's MCA screen shows a Deadlines tab: DIR-3 KYC, ADT-1, AOC-4 and MGT-7 dated from the next AGM on 30 September,
// recomputed from today's date every time the tab draws. Its heading named the year in words that never moved:
// "MCA Deadlines for FY 2025-26 / 2026-27". On 10-12-2026 the cards already showed the dates that follow an AGM on
// 30 September 2027, which closes FY 2026-27; from 1 October 2027 they show FY 2027-28's while the heading still named the
// two years before. A heading that names a different year from the dates under it is a screen saying something false.
//
// The rule: the heading's year comes from the same AGM date the cards are dated from, so the two cannot disagree, and no
// financial year is typed into it. An AGM by 30 September closes the year that ended on 31 March of the same calendar year.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SRC = readFileSync(join(process.cwd(), "app/mca/page.tsx"), "utf8");

test("the MCA deadlines heading types no financial year", () => {
  assert.doesNotMatch(
    SRC, /Deadlines for FY \d{4}-\d{2}/,
    "the Deadlines heading names a financial year typed into the page; derive it from the AGM the cards are dated from",
  );
});

test("the MCA deadlines heading takes its year and its AGM from the date the cards use", () => {
  assert.match(SRC, /Deadlines for FY \{_agmFinancialYear\(\)\}/, "the heading no longer reads the AGM's financial year");
  assert.match(SRC, /function _agmFinancialYear\(\)[\s\S]{0,200}_agm\(\)\.getFullYear\(\), 2, 31\)/,
    "the AGM's financial year is no longer the year of the 31 March before the AGM the cards are dated from");
  assert.match(SRC, /function keyDeadlines\(\)[\s\S]{0,200}_fromAgm\(15\)/, "the cards no longer date themselves from the AGM");
  assert.match(SRC, /function _fromAgm\(days: number\): Date \{\s*const agm = _agm\(\);/, "a card's date is no longer counted from the AGM the heading names");
});
