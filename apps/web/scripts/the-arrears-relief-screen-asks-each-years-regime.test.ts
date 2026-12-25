/** POST-A-872: Rule 21A(2) compares each earlier year's tax as it was, so the panel asks that year's regime, sends "not stated" as null and
 *  shows what the answer rests on. Its second figure used to be labelled as the tax spread over the years, which it is not. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const drawer = readFileSync(join(import.meta.dirname, "../components/payroll/EmployeeDrawer.tsx"), "utf8");
const panel = drawer.slice(drawer.indexOf("function ReliefSection("));

test("each earlier year has its own regime, and one nobody stated is sent as null", () => {
  assert.match(panel, /use_new_regime: s\.regime === "" \? null : s\.regime === "new"/);
  assert.match(panel, /<option value="">Not stated<\/option>/);
  assert.match(drawer, /NEW_ARREAR_YEAR: ArrearYear = \{[^}]*regime: "" \}/, "a new year must not start on a regime nobody chose");
});

test("the answer's notes are drawn, and each figure is named for what it is", () => {
  assert.match(panel, /result\.notes\?\.map/);
  assert.match(panel, /\["The same without them", result\.tax_without_arrears_paise\]/);
  assert.match(panel, /\["What they add in the earlier years", result\.difference_b_paise\]/);
  assert.doesNotMatch(panel, /Tax spread over the years/);
});
