// The Tax Audit tracker offers "Completed" and "Filed" only to someone who may approve income tax work, and it counts
// the rows an update reached.
// Run with:
//   node --experimental-strip-types --test scripts/the-tax-audit-screen-asks-who-may-close-an-audit.test.ts
//
// WHY THIS EXISTS (POST-A-226, migration 496)
//     The tracker wrote `tax_audits` straight from the browser (until POST-B-014 moved it behind the server), including `status = 'completed'` or `'filed'` with a
//     UDIN, an acknowledgement number and a filing date. That is a statement that the auditor has signed and the report
//     is on the portal, and the matching ITR filing record is a Manager's (it goes through the API's mark-filed door).
//     Migration 496 makes the database refuse both statuses, and any change to an audit already in either, to anyone who
//     may not approve (`income_tax:approve`). A policy that refuses an UPDATE finds no row to change and raises no
//     error, so two things have to be true of the screen or it would show a save that did not happen:
//       * a person who may not close an audit is not OFFERED the two statuses and is told, in words, why;
//       * the update asks for the ids it reached and treats none as "not saved".
//
// WHAT THIS DOES NOT DO
//     It reads source. The database half is `apps/api/tests/test_496_..._pg.py`, run against a real Postgres.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const PAGE = "components/tax/TaxAuditTracker.tsx";

function read(rel: string): string {
  return fs.readFileSync(path.join(WEB, rel), "utf8");
}

/** Code only: the notes in these files quote the very writes they replaced. */
function code(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name === ".next" || e.name.startsWith(".")) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(e.name) && !p.includes(`${path.sep}scripts${path.sep}`)) out.push(p);
  }
  return out;
}

test("the screen asks the permission the database asks, once the person is known", () => {
  const src = code(read(PAGE));
  assert.match(src, /usePermissions\(\)/, "the screen no longer asks what the person may do");
  assert.match(src, /can\(\s*"income_tax"\s*,\s*"approve"\s*\)/, "the permission asked is not income_tax:approve");
  assert.match(src, /!resolved\s*\|\|/, "until the map loads the form must not be narrowed (a gate that waited would never open)");
});

test("a person who may not close an audit is not offered the two statuses", () => {
  const src = code(read(PAGE));
  assert.match(src, /FINISHED_STATUSES\s*:\s*AuditStatus\[\]\s*=\s*\["completed",\s*"filed"\]/);
  assert.match(src, /STATUS_OPTIONS\.filter\(s => !FINISHED_STATUSES\.includes\(s\)\)/,
    "the status choices are not narrowed for a person who may not approve");
  assert.match(src, /statusChoices\.map\(/, "the select must render the narrowed list, not STATUS_OPTIONS");
});

test("an audit already completed or filed is read-only to a person who may not approve", () => {
  const src = code(read(PAGE));
  assert.match(src, /lockedForYou/);
  assert.match(src, /disabled=\{saving \|\| lockedForYou\}/, "Save must be disabled for a locked audit");
  assert.match(src, /disabled=\{lockedForYou\}/, "the status select must be disabled for a locked audit");
});

test("the save goes through the server and a refusal is shown in the server's words, never as saved", () => {
  // Since POST-B-014 the server saves the audit (`routers/tax_audits`) and asks migration 496's line itself, so a refused change
  // is a refusal with a sentence, not an update that reached no row.
  const src = code(read(PAGE));
  const at = src.indexOf("async function handleSave");
  const body = src.slice(at, src.indexOf("\n  }\n", at));
  assert.match(body, /api\.taxAudits\.update\(target\.id,/, "an audit already recorded is changed through the server");
  assert.match(body, /api\.taxAudits\.create\(/, "a new audit is recorded through the server");
  assert.match(body, /if \(!res\.success\) throw new Error\(res\.error/, "a refusal must be shown, not taken as saved");
  assert.ok(body.indexOf("if (!res.success)") < body.indexOf("onSaved("), "the answer is read before the screen says it saved");
});

test("a found record counts only while the form still names its client and year", () => {
  const src = code(read(PAGE));
  assert.match(src, /existingMatch\.client_id === form\.clientId/, "the match is not tied to the form's client");
  assert.match(src, /existingMatch\.financial_year === form\.financialYear/, "the match is not tied to the form's year");
  assert.match(src, /const target = editAudit \?\? \(matchIsForThisForm \? existingMatch : null\)/,
    "the save target must be the match only while it is for this form (an update keyed on a stale id rewrites the wrong audit)");
});

test("the fields copied from a found record are cleared when the pair no longer has one", () => {
  const src = code(read(PAGE));
  const at = src.indexOf("copiedFromMatch");
  assert.notEqual(at, -1, "the reset is gone");
  const eff = src.slice(at, at + 1100);
  for (const field of ["status: BLANK.status", 'udin: ""', 'ackNumber: ""', 'filingDate: ""']) {
    assert.ok(eff.includes(field), `the reset does not clear ${field}`);
  }
});

test("no file in the browser names the tax_audits table: the server reads and writes it", () => {
  const naming: string[] = [];
  let read = 0;
  for (const f of walk(WEB)) {
    read++;
    if (/\.from\(\s*["']tax_audits["']\s*\)/.test(code(fs.readFileSync(f, "utf8")))) naming.push(path.relative(WEB, f));
  }
  assert.ok(read > 200, `only ${read} files were read: the walk is broken`);
  assert.deepEqual(naming, [], "the tracker reads and writes through /api/income-tax/tax-audits (POST-B-014); a direct read or write "
    + "skips rbac(), the person's own grid and the calendar's Tax Audit obligation");
});
