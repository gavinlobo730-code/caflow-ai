// The firm's own reading of the state PT notifications. Run with:
//   node --experimental-strip-types --test scripts/statutory-values-record-what-was-read.test.ts
//
// WHY THIS EXISTS
//     Professional tax is levied by twenty-two states, each setting its own
//     slabs by its own notification. The software models four and reports the
//     rest as gaps rather than deducting zero — right, because Article 276
//     makes the employer liable, so a silent nil is a shortfall with interest.
//
//     Correct, and not a product: the only remedy was that somebody edits
//     Python. This screen lets a CA record what they READ, once per firm.
//
//     Three properties are pinned here because losing any of them would
//     reintroduce the exact fault the mechanism exists to avoid, and none of
//     them looks wrong on screen:
//
//       * amounts through the exact parser. `parseFloat("1,25,000")` is 1, and
//         a slab band of one rupee deducts from everybody.
//       * the whole set posted in ONE call. A per-band save would let a
//         half-recorded state exist between two clicks, and a wage in the hole
//         comes out as a nil deduction.
//       * the notification reference and date required before saving. The only
//         reason a hand-entered figure may drive a statutory deduction is that
//         a named person read a named notification on a named date.
import { test } from "node:test";
import { screenRule } from "../lib/access/screenAccess.ts";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { whySettingsDoesNotLinkTo } from "./settingsLinks.ts";
import { withoutTypes } from "./withoutTypes.ts";

const ROOT = path.join(import.meta.dirname, "..");
const PAGE = "app/settings/statutory-values/page.tsx";
const src = withoutTypes(fs.readFileSync(path.join(ROOT, PAGE), "utf8"));
const api = withoutTypes(fs.readFileSync(path.join(ROOT, "lib/api/index.ts"), "utf8"));

/** Comments stripped — these assertions are about CODE, and the notes in this
 *  file and that one quote the forms they warn against. */
const code = src
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "");

test("the page exists and is reachable from Settings", () => {
  assert.match(code, /export default function StatutoryValuesPage/);
  // Settings' links are one list since PRE-A-023 (lib/settings/groups.ts), rendered by the home and the panel.
  assert.deepEqual(whySettingsDoesNotLinkTo("/settings/statutory-values"), []);
});

test("amounts go through the exact parser, never parseFloat", () => {
  assert.doesNotMatch(code, /parseFloat\s*\(/,
    "parseFloat('1,25,000') is 1 — a slab band of one rupee deducts from everybody");
  assert.match(code, /import \{ paiseFromRupeeInput \} from "@\/lib\/money\/rupeeInput"/);
  assert.match(code, /const from = paiseFromRupeeInput\(band\.from\)/);
  assert.match(code, /const amount = paiseFromRupeeInput\(band\.amount\)/);
});

test("a field the parser refuses stops the save instead of becoming a number", () => {
  assert.match(code, /if \(from === null \|\| amount === null/);
  assert.match(src, /must be plain figures in rupees \(commas only where an amount is usually grouped/);
});

test("the whole set is posted in one call", () => {
  // A per-band endpoint would let a half-recorded state exist between two
  // clicks, and during that window a wage in the hole is a nil deduction.
  assert.match(code, /api\.statutoryValues\.savePtSlabs\(\{/);
  assert.match(code, /bands: parsed\.map\(/);
  assert.doesNotMatch(code, /savePtBand\(/);
});

test("the notification reference and date are required before saving", () => {
  // The condition is DERIVED from the three boxes (so the sentence goes the moment they are filled) and Record refuses through it before anything is sent.
  assert.match(code, /const missing = !reference\.trim\(\) \|\| !notifiedOn \|\| !effectiveFrom \? REQUIRED_SENTENCE : null;/);
  assert.match(code, /if \(dates\.first \?\? missing\) \{\s*refusal\.refuse\(\);\s*return;\s*\}/);
  assert.match(src, /a recorded figure that names no source/);
});

test("the authority is printed beside the figures", () => {
  // It is the reason these numbers may drive a deduction at all, so it belongs
  // on the card and not only in the form.
  assert.match(code, /\{first\.notification_reference\} · notified \{formatDate\(first\.notification_date\)\}/);
});

test("states that still deduct nothing are named, not counted", () => {
  // So a CA can see whether any of them is one of their clients'.
  assert.match(code, /const stillMissing = levyingCodes\.filter\(/);
  assert.match(src, /still\s*\n?\s*deduct nothing/);
});

test("a set recorded against a modelled state is shown as not used", () => {
  // Never applied and never silently dropped: applying it would let one typo
  // replace a table verified against the state Act for every client.
  assert.match(code, /setConflicts\(res\.data\.pt_conflicts \?\? \[\]\)/);
  assert.match(src, /Recorded, but not used/);
});

test("the page holds no copy of who levies professional tax", () => {
  // It comes from the API. A hardcoded list would drift the moment a state
  // moved, and the drift would be invisible.
  assert.match(code, /setLevying\(res\.data\.pt_levying_states \?\? \{\}\)/);
  assert.doesNotMatch(code, /"Gujarat"|"Telangana"/);
});

test("the api client exposes the firm-scoped calls", () => {
  assert.match(api, /statutoryValues: \{/);
  assert.match(api, /"\/api\/payroll\/statutory-values"/);
  assert.match(api, /method: "PUT", body: JSON\.stringify\(body\) \}\),/);
});

test("the screen opens on payroll read, and recording or removing a set is offered only on payroll write", () => {
  // The page used to be opened by a role (Partner and Manager). It follows the permissions a Partner ticks now (POST-A-545):
  // the one access table opens it on the pair its read asks, and one recorded slab deducts from every client of the firm in
  // that state, so the two writes are offered only to somebody who holds the pair the server asks for them.
  assert.deepEqual(screenRule("/settings/statutory-values"), { all: [["payroll", "read"]] });
  assert.doesNotMatch(code, /RoleGuard/);
  assert.match(code, /const mayChange = useMayChange\("payroll", "write"\);/);
  assert.match(code, /actions=\{mayChange \? \(/, "Record a notification is offered to somebody who cannot record one");
  // The Remove button is the guarded one since POST-A-144 (it ignores a second click); what is held is that it sits under `mayChange`.
  assert.match(code, /\{mayChange && \(\s*<Button variant="plain" size="none" spinner=\{false\} disabled=\{actionInFlight\} onClick=\{\(\) => remove\(first\)\}/, "Remove is offered to somebody who cannot remove");
  assert.match(code, /<ReadOnlyNotice resource="payroll" action="write" page="Statutory values"/);
});
