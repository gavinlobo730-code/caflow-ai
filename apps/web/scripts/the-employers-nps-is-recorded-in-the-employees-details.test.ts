/** What an employer pays into an employee's NPS has a place on the screen, and what the screen says about it is the server's (POST-B-155). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readScreen } from "./screenParts.ts";

const read = (p: string) => readScreen(p);
const section = read("components/payroll/EmployerNps.tsx");
const code = section.replace(/\/\*[\s\S]*?\*\//g, "");

test("the employee's details have the section and it is wired to its four doors", () => {
  const drawer = read("components/payroll/EmployeeDrawer.tsx");
  assert.match(drawer, /key: "employer-nps", label: "Employer NPS"/);
  assert.match(drawer, /section === "employer-nps" && <EmployerNpsSection /);
  for (const door of ["employerNps(", "recordEmployerNps(", "stopEmployerNps(", "removeEmployerNps("]) assert.ok(code.includes(`api.payroll.${door}`), door);
});

test("it is the voluntary PF section's own form, so a figure is typed and read in one place", () => {
  assert.match(code, /<ContributionRecords kind=\{EMPLOYER_NPS\} \{\.\.\.props\} \/>/);
  assert.match(read("components/payroll/VoluntaryPf.tsx"), /ContributionRecords/);
});

test("no limit, rate or section is written in the browser: the server says what is deducted and up to what", () => {
  assert.doesNotMatch(code, /\b(10|14)\b|80CCD|7,?50,?000|750000/);
});
