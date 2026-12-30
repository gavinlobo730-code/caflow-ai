// Finalising a payroll run with an unresolved gap is refused, not warned about.
// Run with:
//   node --experimental-strip-types --test scripts/a-release-is-blocked-or-signed-for.test.ts
//
// WHY THIS EXISTS
//     The run returns statutory_gaps and attendance_gaps — things it could not
//     establish. They were shown on the draft and enforced nowhere. Finalising
//     posts a real, immutable general-ledger journal, so the warnings stopped
//     being advice at exactly the moment nothing was enforcing them.
//
//     The server now refuses (409) and NAMES the gaps. What is pinned here is
//     that the screen answers a block as a block:
//
//       * the gaps are rendered, not collapsed into "could not finalize".
//         A generic error would send the CA back to the draft to work out
//         which, and the sentences are the whole point of having collected
//         them.
//       * the override needs a typed reason of substance before the button
//         works. The floor matches the server and migration 328's CHECK.
//       * a block is separate state from an error, because they are answered
//         differently and merging them loses the gaps.
import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { readScreen } from "./screenParts.ts";

const ROOT = path.join(import.meta.dirname, "..");
const PAGE = "components/payroll/PayrollWorkspace.tsx";
const src = readScreen(path.join(ROOT, PAGE));

/** Comments stripped — the assertions are about CODE, and the notes in the page
 *  describe the very behaviour they guard. */
const code = src
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "");

test("a refused finalise is held as a block, not as an error string", () => {
  assert.match(code, /const \[blockedRun, setBlockedRun\] = useState</);
  assert.match(code, /Array\.isArray\(detail\.gaps\)/,
    "the 409 body carries the gaps; recognising it is what keeps them");
});

test("the gaps are rendered, each one", () => {
  assert.match(code, /blockedRun\.gaps\.map\(\(g, i\) =>/);
  // Not a count — the sentences are the whole point of having collected them.
  assert.doesNotMatch(code, /blockedRun\.gaps\.length\} problems/);
});

test("the override needs a reason of substance before the button works", () => {
  assert.match(code, /const OVERRIDE_REASON_MIN = 20;/);
  assert.match(code, /disabled=\{overrideReason\.trim\(\)\.length < OVERRIDE_REASON_MIN/);
});

test("the reason is passed explicitly, not read back from state", () => {
  // Otherwise the retry races the textarea.
  assert.match(code, /async function finalizeRun\(runId: string, overrideReason\?: string\)/);
  assert.match(code, /JSON\.stringify\(\(overrideReason \? \{ override_reason: overrideReason \} : \{\}\)/);
});

test("a plain failure still reaches the CA as an error", () => {
  // task #229: a silently discarded finalize failure left the CA thinking the
  // run had posted. The block must not swallow that path.
  assert.match(code, /setFinalizeError\(/);
  assert.match(code, /Could not finalize the payroll run/);
});

test("the CA is offered the way out that is not an override", () => {
  assert.match(src, /Go back and fix them/);
});

test("a successful finalise clears the block", () => {
  assert.match(code, /setBlockedRun\(null\);\s*\n\s*setOverrideReason\(""\);\s*\n(?:\s*\/\/.*\n)*\s*setRunGaps\(\[\]\);\s*\n\s*await load\(\)/);
});

/** The Register tab's own button read "Finalize"/"Finalized"/"Finalizing…"
 *  (American) while the Release tab two screens over — and this same page's
 *  own code comments — read "Finalise"/"Finalised" (British), so a firm
 *  reading both in one sitting saw two products' worth of spelling. British is
 *  what the rest of the payroll module uses (`app/payroll/page.tsx`,
 *  `EmployeeDrawer.tsx`), so that is the spelling this page's visible text
 *  is held to. Identifiers (`finalizeRun`, `finalizing`, `canFinalize`) are
 *  untouched on purpose — this is about what a CA reads, not what the code is
 *  named internally, and `Could not finalize the payroll run` (an error
 *  string, pinned by its own test above) is a separate, pre-existing spot not
 *  swept in with this fix. */
test("the Register tab's button and the Release tab's copy agree on one spelling", () => {
  for (const american of ['"Finalize"', '"Finalized"', '"Finalizing…"', '"Finalize anyway"']) {
    assert.ok(!src.includes(american),
      `${american} is still on screen somewhere — the Release tab reads British ` +
      "(\"Finalise\"/\"Finalised\"), so this is the odd one out");
  }
  assert.match(src, /"Finalise"/, "the Register tab's own button lost its label");
  assert.match(src, /"Finalised"/, "the finalised-run label is missing");
  assert.match(src, /"Finalising…"/);
  assert.match(src, /"Finalise anyway"/, "the blocked-run override button lost its label");
  // Already true and worth pinning alongside it: the Release tab's own hint.
  assert.match(src, /Finalise it under Register/);
});
