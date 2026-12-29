// The further terms of a joint option for provident fund are recorded in the employee's details, and the browser works nothing out (POST-B-161).
//   node --experimental-strip-types --test scripts/pf-on-higher-wages-is-recorded-in-the-employees-details.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const read = (rel: string) => fs.readFileSync(path.join(import.meta.dirname, "..", rel), "utf8");

test("the drawer offers the section and the section holds no rate, no ceiling and no rule of its own", () => {
  assert.match(read("components/payroll/EmployeeDrawer.tsx"), /key: "pf-terms", label: "PF on higher wages"/);
  const section = read("components/payroll/PfTerms.tsx");
  assert.ok(!/9\.49|8\.33|15,?000|25,?000/.test(section), "a statutory figure is written on the screen");
  assert.match(section, /held\.notes\.agreed/);
  assert.match(section, /held\.notes\.pension/);
});
