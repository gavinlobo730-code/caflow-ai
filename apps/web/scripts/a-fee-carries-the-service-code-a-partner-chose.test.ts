// POST-A-606: the practice's own fee invoices carry the service code (SAC) a Partner chose for the kind of service billed, from the
// server's list, and no screen supplies a code of its own. Every fee line used to carry 998211, which GSTN's HSN and SAC master gives
// to legal advice on criminal law. Run with:
//   node --experimental-strip-types --test scripts/a-fee-carries-the-service-code-a-partner-chose.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(import.meta.dirname, "..");
const code = (rel: string) => stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));
const SCREENS = ["app/practice/billing/page.tsx", "app/accounting/retainer/page.tsx", "components/time/BillTimeDialog.tsx"];

test("each screen that makes a fee schedule or a time bill reads the codes from the server and writes none of its own", () => {
  for (const rel of SCREENS) {
    const src = code(rel);
    assert.match(src, /api\.billing\.sacOptions\(\)/, `${rel} does not read the codes from the server`);
    assert.match(src, /readSacOptions\(/, `${rel} does not read the answer through readSacOptions`);
    assert.match(src, /<PracticeSacSelect\b/, `${rel} does not offer the shared choice`);
    assert.doesNotMatch(src, /["'`]99\d{4}["'`]/, `${rel} writes a code of its own`);
  }
});

test("a schedule is saved and a time bill sent only with the code chosen, and a schedule with none says so and makes no draft", () => {
  const schedules = code("app/practice/billing/page.tsx");
  assert.match(schedules, /sac_code: form\.sac_code,/);
  assert.match(schedules, /if \(!form\.sac_code\) \{ say\(/);
  assert.match(schedules, /disabled=\{rowBusy \|\| !s\.sac_code\}/, "a schedule with no code still offers Generate draft");
  assert.match(schedules, /api\.billing\.updateSchedule\(scheduleId, \{ sac_code: code \}\)/, "a schedule with no code cannot be given one");
  assert.match(schedules, /sac\?\.needsACode/, "the notice is not the server's sentence");
  const retainer = code("app/accounting/retainer/page.tsx");
  assert.match(retainer, /sac_code: sacCode,/);
  assert.match(retainer, /if \(!sacCode\) \{/);
  assert.match(retainer, /disabled=\{busy \|\| !sched\.sac_code\}/, "a retainer with no code still offers Generate draft invoice");
  assert.match(retainer, /sac\?\.needsACode/);
});

test("no sentence says the code comes from the catalogue or calls 998211 an accounting code", () => {
  const retainer = code("app/accounting/retainer/page.tsx");
  assert.doesNotMatch(retainer, /SAC and rate are the ones already recorded|carries the SAC you actually use/);
  const earlier = fs.readFileSync(path.join(WEB, "app/billing/page.tsx"), "utf8");
  assert.doesNotMatch(earlier, /998211[^\n]*(Accounting|CA services)|CA services[^\n]*998211/, "998211 is still called an accounting code");
  assert.match(earlier, /legal advice on criminal law/);
});
