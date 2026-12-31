// A GSTR-1 carrying an error the portal will reject is a DRAFT, and the CA can
// see the error. Run with:
//   node --experimental-strip-types --test scripts/a-gstr1-with-errors-is-not-validated.test.ts
//
// WHY THIS EXISTS
//     domain/gst/validator.validate_gstr1 was reachable from POST
//     /gst/gstr1/build and POST /gst/validate/gstr1 only, and no screen calls
//     either — lib/data/gst.ts posts to /gst/gstr1/from-books. So the checks
//     that stop a return being rejected at the portal never ran on a return.
//
//     Two things in this file made that invisible from the browser side:
//
//       validation_warnings: [],          // a literal empty array
//       status: "validated",              // unconditional
//
//     under a comment reading "the from-books builder raises on anything it
//     will not compute, so a result in hand is a validated one". That was true
//     while the validator was unreachable and false the moment it was wired in:
//     a duplicate invoice number does not raise, it comes back as an error.
//
//     "Validated" is a claim that the checks RAN AND PASSED. It is written to
//     gstr1_returns.status, and ca_approved follows it.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");

function code(rel: string): string {
  return fs.readFileSync(path.join(WEB, rel), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/\/\/.*$/gm, "");
}

test("the from-books response type declares both validation fields", () => {
  const src = code("lib/data/gst.ts");
  assert.match(src, /interface FromBooksGSTR1[\s\S]*?validation_errors:\s*ValidationError\[\]/,
    "if the type does not carry them, tsc cannot tell anyone they were dropped");
  assert.match(src, /interface FromBooksGSTR1[\s\S]*?validation_warnings:\s*ValidationError\[\]/);
});

test("neither list is replaced by an empty array on the way through", () => {
  const src = code("lib/data/gst.ts");
  assert.doesNotMatch(src, /validation_warnings:\s*\[\]\s*,/,
    "this was a literal [] discarding whatever the endpoint returned");
  assert.doesNotMatch(src, /validation_errors:\s*\[\]\s*,/);
  assert.match(src, /validation_errors:\s*result\.validation_errors/);
  assert.match(src, /validation_warnings:\s*result\.validation_warnings/);
});

// THE STATUS IS THE SERVER'S SINCE POST-A-619 (12-12-2026, IST): the browser no longer writes the row, the server's
// build-and-keep does, so the three rules below read that function. Its behaviour is held in Python too, by
// apps/api/tests/test_a_gst_return_is_built_and_kept_by_the_server.py.
function keepGstr1(): string {
  const src = fs.readFileSync(path.resolve(WEB, "..", "api", "services", "gst_workspace", "gstr1_desk.py"), "utf8");
  const start = src.indexOf("def build_and_keep_gstr1(");
  assert.ok(start >= 0, "the server's GSTR-1 build-and-keep is gone — has it been renamed?");
  const end = src.indexOf("\ndef ", start + 10);
  return src.slice(start, end === -1 ? undefined : end);
}

test("status is not unconditionally validated", () => {
  const fn = keepGstr1();
  assert.doesNotMatch(fn, /"status":\s*"validated"\s*,/,
    'an unconditional status "validated" claims the checks passed without looking at them');
  assert.match(fn, /"status":\s*"validated" if ready else "draft"/);
  assert.doesNotMatch(code("lib/data/gst.ts"), /status:\s*"validated"\s*,/, "the browser decides a status again");
});

test("one predicate decides the status, and it reads BOTH lists", () => {
  // Named rather than inlined twice, so the status and its timestamp cannot disagree about the same return.
  const decl = /ready = (.*)/.exec(keepGstr1());
  assert.ok(decl, "the build-and-keep must name the condition it files on");
  assert.match(decl![1], /errors/, "an error the portal rejects must stop a return being called validated");
  assert.match(decl![1], /payload_gaps/,
    "so must a document the payload does not carry — filing SHORT is the failure a CA hears about from the recipient");
});

test("validated_at is not stamped on a draft", () => {
  // A timestamp saying when it was validated, on a return that was not, is the same false claim in a second column.
  assert.match(keepGstr1(), /"validated_at":\s*now if ready else None/);
});

test("both status values are ones the table's CHECK accepts", () => {
  const migration = fs.readFileSync(
    path.resolve(WEB, "..", "api", "migrations", "036_gst_engine.sql"), "utf8");
  const check = /gstr1_returns[\s\S]*?status\s+TEXT[\s\S]*?CHECK \(status IN \(([^)]*)\)\)/.exec(migration);
  assert.ok(check, "gstr1_returns.status CHECK not found");
  const allowed = new Set([...check![1].matchAll(/'([^']+)'/g)].map((m) => m[1]));
  for (const v of ["draft", "validated"]) {
    assert.ok(allowed.has(v),
      `the server writes "${v}" and the CHECK rejects it — the write ` +
      "fails and the screen shows a state the database never took.");
  }
});

// BOTH SCREENS THAT COMPUTE A GSTR-1, NOT JUST THE ONE (GST-16).
//
// These two used to assert that app/gst/gstr1/page.tsx rendered
// `result.payload_gaps.map(...)` and `result.validation_errors.map(...)`
// inline — true, and a spelling of the rule rather than the rule. The CLIENT
// workspace's "Compute from Books" panel calls the same endpoint, got the same
// three lists, and rendered none of them: the reconciliation banner, the
// invoice count and two totals. So one computed return looked clean from
// inside a client and carried errors from the firm-level page.
//
// The lists now go through components/gst/Gstr1Findings on both, which is what
// makes them describe one return the same way, so the assertion is about the
// SCREENS THAT COMPUTE rather than about one file's JSX.
const COMPUTES_A_GSTR1 = [
  "app/gst/gstr1/page.tsx",
  "components/gst/GstWorkspace.tsx",
];

test("every screen that computes a GSTR-1 renders what the validator said", () => {
  for (const rel of COMPUTES_A_GSTR1) {
    const src = code(rel);
    assert.match(src, /Gstr1Findings/, (
      `${rel} computes a GSTR-1 and does not render components/gst/Gstr1Findings. ` +
      "A gap, an error or a warning the builder computes and no screen shows is " +
      "not a fixed bug — and this is the screen a CA reaches from the client " +
      "they are working on."
    ));
    for (const key of ["validation_errors", "validation_warnings", "payload_gaps"]) {
      assert.match(src, new RegExp(key), `${rel} does not pass ${key} to it`);
    }
  }
});

test("the findings component keeps the three lists apart, in that order", () => {
  const src = code("components/gst/Gstr1Findings.tsx");
  // NOT DECLARED before ERRORS before WARNINGS. A gap is a document the return
  // does not carry at all and is the only one a CA cannot see any other way; an
  // error is a rejection and a warning is a judgement call, and one list would
  // make them look alike.
  const gaps = src.indexOf("Not declared in this return");
  const errors = src.indexOf("Errors — the portal will reject these");
  const warnings = src.indexOf("Warnings");
  assert.ok(gaps > 0 && errors > gaps, "a gap must be shown before an error");
  assert.ok(warnings > errors, "a rejection must be shown before a judgement call");
  // And nothing claims the return is clean: an "all checks passed" banner would
  // be a claim about checks this component does not run. The ONE other thing that keeps the panel open is Table 13's coverage (POST-A-415): the
  // server's own sentence about what the build did NOT look at, which is the opposite of a reassurance.
  assert.match(src, /if \(!errors\.length && !warnings\.length && !gaps\.length && !coverage\) return null/,
    "with nothing to report it must render nothing rather than a reassurance");
});
