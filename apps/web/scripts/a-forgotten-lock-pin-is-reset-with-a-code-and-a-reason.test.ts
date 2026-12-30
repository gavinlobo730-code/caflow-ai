// node --experimental-strip-types --test scripts/a-forgotten-lock-pin-is-reset-with-a-code-and-a-reason.test.ts
//
// POST-B-335: the lock screen offers a reset of a forgotten year-lock PIN. What the screen must do, read from its source:
//   * offer it only while a PIN is set, and ask for a reason before anything is sent;
//   * send the reason to the server's reset route through `withFreshCode`, so a refusal for a stale authenticator code asks for a code
//     and tries once more, and a failure is said on the screen;
//   * never ask for, show or send the PIN on this path, and say that locked years stay locked.
// The server half is apps/api/tests/test_a_forgotten_year_lock_pin_is_reset_with_a_fresh_code_and_a_reason.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";
import { withoutTypes } from "./withoutTypes.ts";

const WEB = path.resolve(import.meta.dirname, "..");
const src = stripComments(withoutTypes(fs.readFileSync(path.join(WEB, "app", "accounting", "lock-year", "page.tsx"), "utf8")));
const reset = /async function resetPin\(\) \{([\s\S]*?)\n  \}\n/.exec(src)?.[1] ?? "";

test("the reset is offered only while a PIN is set", () => {
  assert.match(src, /\{pinSet && \(\s*<button type="button" onClick=\{resetPin\}/);
});

test("a reason is asked for first, and the request goes through withFreshCode to the reset route", () => {
  assert.ok(reset, "resetPin was not found");
  assert.ok(reset.indexOf("promptDialog(") < reset.indexOf("withFreshCode("), "the reason is asked before anything is sent");
  assert.match(reset, /if \(!reason \|\| !reason\.trim\(\)\) return;/);
  assert.match(reset, /withFreshCode\(async \(\) => \{[\s\S]*?callApi\("\/api\/accounting\/year-lock\/pin-reset", "POST", \{ reason: reason\.trim\(\) \}\)/);
  assert.match(reset, /if \(!r\.success\) throw new Error\(/, "a refusal reaches withFreshCode as an error, so a stale code is asked for");
  assert.match(reset, /setError\(/, "a failure is said on the screen");
});

test("the PIN is not asked for, shown or sent on this path, and locked years stay locked is said", () => {
  assert.doesNotMatch(reset, /\bpin\b\s*:/);
  assert.match(reset, /Locked years stay locked\./);
});
