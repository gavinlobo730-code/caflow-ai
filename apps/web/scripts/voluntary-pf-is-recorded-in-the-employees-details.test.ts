/** An employee's voluntary provident fund contribution has a place on the screen, and what the screen says about it is the server's (POST-A-806). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readScreen } from "./screenParts.ts";

const read = (p: string) => readScreen(p);
const panel = read("components/payroll/VoluntaryPf.tsx") + read("components/payroll/ContributionRecords.tsx");

test("the employee's details have the section and it is wired to its three doors", () => {
  const drawer = read("components/payroll/EmployeeDrawer.tsx");
  assert.match(drawer, /key: "voluntary-pf", label: "Voluntary PF"/);
  assert.match(drawer, /section === "voluntary-pf" && \(\s*<VoluntaryPfSection /);
  for (const door of ["voluntaryPf(", "recordVoluntaryPf(", "stopVoluntaryPf(", "removeVoluntaryPf("]) assert.ok(panel.includes(`api.payroll.${door}`), door);
});

test("the form that offers the joint option sends the other case here", () => {
  const form = read("components/payroll/AddEmployeeModal.tsx").replace(/\s+/g, " ");
  assert.match(form, /record that under Voluntary PF in the employee&apos;s details/);
});

test("no rate, ceiling or paragraph number is written in the browser, and a typed figure goes through the one reader", () => {
  const code = panel.replace(/\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(code, /para 19|25,?000|15,?000|\b12\b|1200/);
  assert.match(code, /bpsFromPercentInput\(value\)/);
  assert.match(code, /paiseFromRupeeInput\(value\)/);
});

test("every screen that shows the employee's provident fund for a month says how much of it is voluntary", () => {
  assert.match(read("app/payroll/statutory/page.tsx"), /formatPaise\(r\.pf_voluntary_paise\)\} voluntary/);
  const count = read("components/payroll/PayrollWorkspace.tsx").split("s.pf_voluntary_paise)} of it voluntary").length - 1;
  assert.equal(count, 2);
});
