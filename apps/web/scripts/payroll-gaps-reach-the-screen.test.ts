// The gaps the server names must reach a CA. Run with:
//   node --experimental-strip-types --test scripts/payroll-gaps-reach-the-screen.test.ts
//
// WHY THIS EXISTS
//     create_run has ALWAYS returned statutory_gaps — the deductions it
//     refused to guess at, one sentence per employee — and this page threw
//     them away. `createRun` cast the response to `{success, error}` and never
//     read `res.data`, so a named gap existed only in a response body nobody
//     rendered. The payroll gap matrix found it in ZERO .tsx files.
//
//     A named gap that reaches nobody is an omitted statutory deduction with
//     extra steps. The whole refuse-rather-than-guess discipline in apps/api
//     is worth nothing if the refusal is silent by the time it reaches a CA.
//
//     attendance_gaps (migration 324) joins it: the employees for whom nobody
//     entered anything, who were paid a full month on the 26-day default.
import { gapsNamedBy } from "../lib/payroll/runGaps.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { readScreen } from "./screenParts.ts";

const PAGE = path.join(import.meta.dirname, "..", "components/payroll/PayrollWorkspace.tsx");
const page = () => readScreen(PAGE);

test("the run's response is read, not discarded", () => {
  const s = page();
  assert.match(s, /data\?: RunGaps \}/, "createRun must type the data it now reads");
  assert.equal(s.split("setRunGaps(gapsNamedBy(res))").length - 1, 2, "a run made and a run rebuilt each say what THEY could not establish");
  // Both lists, the attendance first because it is the one that changes pay; an answer without them names none.
  assert.deepEqual(gapsNamedBy({ data: { statutory_gaps: ["PT"], attendance_gaps: ["two days"] } }), ["two days", "PT"]);
  assert.deepEqual([gapsNamedBy({ data: {} }), gapsNamedBy(null)], [[], []]);
});

test("the gaps are rendered", () => {
  const s = page();
  assert.match(s, /runGaps\.length > 0 &&/, "the block must be conditional on there being gaps");
  assert.match(s, /runGaps\.map\(/, "every sentence must be shown, not a count");
  assert.match(s, /could not be established/, "and framed as what the run could not establish");
});

test("the sentences are the server's, not the browser's", () => {
  // CLAUDE.md: zero business logic in the frontend. The page must not compose
  // a gap of its own — deciding what counts as missing is a statutory
  // judgement that lives in apps/api, next to the rules it is judging against.
  const s = page();
  assert.doesNotMatch(s, /no attendance entered for this month/,
    "the sentence belongs to services/payroll/slip_gaps.py::_attendance_gap");
  assert.doesNotMatch(s, /26-day default/,
    "the browser must not restate the rule it is reporting");
});

test("a draft run is not presented as a failure", () => {
  // The gaps WARN; they do not block. A run is a draft — nothing posted,
  // nothing paid — so the copy must not read like a rejection, or a CA will
  // think the run did not happen.
  const s = page();
  assert.match(s, /The run is a draft: nothing is posted or paid/,
    "the CA must be told the run exists and what state it is in");
  assert.match(s, /press Recompute on the run/, "a month that has a draft cannot be created again, so the note must not send a CA to do that");
});

test("the note goes when it stops being true", () => {
  // Found by the browser robot's pictures (24 December 2026): after the run was released the note still said nothing was posted or paid.
  const s = page();
  const body = (name: string) => s.slice(s.indexOf(`async function ${name}(`), s.indexOf("\n  }\n", s.indexOf(`async function ${name}(`)));
  for (const name of ["finalizeRun", "deleteRun"]) {
    assert.match(body(name), /setRunGaps\(\[\]\);\s*await load\(\);/, `${name} leaves the note about the draft on the screen`);
  }
});

test("the month's state is spelt one way", () => {
  assert.match(page(), /status === "finalized" \? "finalised" : status/);
});
