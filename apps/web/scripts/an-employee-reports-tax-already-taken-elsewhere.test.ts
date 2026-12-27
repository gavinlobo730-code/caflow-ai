/**
 * The two boxes for tax others have already deducted or collected (POST-A-929).
 *
 * An employee could report a bank's interest and not the tax the bank had taken from it, so payroll taxed the interest again. The boxes are drawn
 * only when the server names the form they go in: an older server would take the amounts and drop them, and the person would believe they counted.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const read = (p: string) => readFileSync(join(import.meta.dirname, "..", p), "utf8");
const tab = read("components/portal/TaxDeclarationTab.tsx");

test("both amounts go through the money fields, so each is parsed before anything is sent", () => {
  const fields = tab.slice(tab.indexOf("const MONEY_FIELDS = ["), tab.indexOf("] as const;"));
  for (const f of ["other_tds_declared_paise", "other_tcs_declared_paise"]) {
    assert.match(fields, new RegExp(`"${f}"`));
    assert.match(tab, new RegExp(`${f}: parsedMoney\\.${f} \\?\\? 0,`));
    assert.match(tab, new RegExp(`value=\\{money\\.${f} \\?\\? ""\\}`));
  }
});

test("the boxes wait for a server that keeps the amounts", () => {
  assert.match(tab, /\{otherForm && \(\s*<Section title="Tax already taken from you elsewhere"/);
});

test("the employee is told not to enter another employer's tax there, because that is a record of its own", () => {
  assert.match(tab, /Leave out tax deducted by another employer/);
});

test("the CA sees what the employee reported, and no box to verify it in", () => {
  const page = read("app/payroll/declarations/page.tsx");
  const card = page.slice(page.indexOf("function Reported("), page.indexOf("function Figure("));
  for (const f of ["other_income_declared_paise", "house_property_loss_declared_paise", "other_tds_declared_paise", "other_tcs_declared_paise"])
    assert.match(card, new RegExp(`row\\.${f} \\?\\? 0`));
  assert.match(page, /<Reported row=\{row\} provision=\{provisions\.reported_to_employer\} \/>/);
});
