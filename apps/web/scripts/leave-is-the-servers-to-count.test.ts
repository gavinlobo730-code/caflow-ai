/** Leave on the screens (POST-B-154): the server counts the days and the balance, an unknown is never drawn as nil, and the law's words are the server's. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const read = (rel: string) => readFileSync(join(import.meta.dirname, "..", rel), "utf8");
const bare = (rel: string) => read(rel).replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
const SHARED = bare("components/payroll/leaveShared.tsx");
const RULES = bare("components/payroll/LeaveRulesCard.tsx");
const SHEET = bare("app/payroll/attendance/page.tsx");

test("a balance nobody recorded reads Not recorded and is asked for before it is compared", () => {
  const drawn = SHARED.slice(SHARED.indexOf("export function LeftInWords"), SHARED.indexOf("type Half"));
  assert.match(drawn, /line\.left === null\) return <span[^>]*>Not recorded/);
  assert.ok(drawn.indexOf("line.left === null") < drawn.indexOf("line.left > 0"), "the unknown has to be answered before it is compared with nil");
  assert.doesNotMatch(drawn, /left \?\? 0/);
});

test("no screen counts the days of a leave or works a balance out", () => {
  for (const rel of ["components/payroll/leaveShared.tsx", "components/payroll/ClientLeaveTab.tsx", "components/portal/LeaveTab.tsx", "components/payroll/LeaveOwed.tsx"]) {
    assert.doesNotMatch(bare(rel), /getDay\(|86400|\.left\s*[-+]\s*|\.given\s*[-+]\s*|new Date\(/, rel);
  }
});

test("the Code's rule and its words come from the server", () => {
  assert.match(RULES, /fresh\(data\.the_code\)/);
  assert.match(RULES, /\{data\.the_codes_words\}/);
  assert.doesNotMatch(RULES, /\b180\b|\b30 days\b|section 32/i);
});

test("filling the sheet leaves alone whoever was entered or typed into, and saves nothing by itself", () => {
  const fill = SHEET.slice(SHEET.indexOf("async function fillFromLeave"), SHEET.indexOf("async function saveAttendance"));
  assert.match(fill, /l\.days && !entered\.has\(l\.employee_id\) && !touched\.has\(l\.employee_id\)/);
  assert.doesNotMatch(fill, /saveAttendance\(/);
});

test("the portal's leave routes name nobody", () => {
  const api = bare("lib/api/leave.ts");
  const portal = api.slice(api.indexOf("mine:"));
  assert.doesNotMatch(portal, /employee_id|client_id|firm_id/);
});
