/**
 * POST-A-998: the places where a screen left a fact out of its request and the server filled it in, found on 2-1-2027 when the browser's contract began to ask for
 * every fact with no question mark. Each is held here on the thing it got wrong; that no NEW one is left out is the type checker's work
 * (`apps/api/tests/test_a_fact_is_said_and_never_filled_in.py` and `contract/routes.generated.ts`).
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const read = (f: string) => fs.readFileSync(path.resolve(import.meta.dirname, "..", f), "utf8");

test("a return raised in one click carries the bill line's own credit, cess and unit", () => {
  const src = read("components/purchases/PurchaseBillViewDrawer.tsx");
  const made = [...src.matchAll(/service_catalogue_id: l\.service_catalogue_id \?\? undefined,([\s\S]*?)\}\)\);/g)].map((m) => m[1]);
  assert.equal(made.length, 2, "the debit note and the credit note made from a bill");
  for (const line of made) {
    assert.match(line, /\.\.\.blockedCreditPayload\(l\)/, "a return against a blocked line would reverse credit that was never claimed");
    for (const key of ["unit", "cess_rate_bps", "cess_specific_paise_per_unit"]) assert.match(line, new RegExp(`${key}: l\\.${key}`), key);
  }
});

test("a salary template starts with nothing filled in and sends every part of the pay", () => {
  const src = read("components/payroll/SalaryStructuresTab.tsx");
  assert.match(src, /const NEW_STRUCTURE = \{ name: "", basic: "", hra: "", da: "", lta: "", medical: "" \};/);
  for (const key of ["basic_percent", "hra_percent", "da_percent", "lta_percent", "medical_paise"]) assert.match(src, new RegExp(`${key}: `), key);
  assert.doesNotMatch(src, /pf_applicable|esi_applicable/, "the template claims a fund that is set on each employee");
});

test("who the person is starts on no answer, on both tax screens", () => {
  const planner = read("components/tax/DeductionsPlanner.tsx"), computation = read("app/clients/[id]/tax/computation/page.tsx");
  assert.match(planner, /age: "",\n  isResident: null,/);
  assert.match(planner, /cityType: "",/);
  assert.match(computation, /useState<AgeInTheYear>\(""\)/);
  for (const fact of ["isResident", "hraMetro"]) assert.match(computation, new RegExp(`const \\[${fact}, \\w+\\] = useState<boolean \\| null>\\(null\\)`), fact);
  assert.match(computation, /if \(unsaid\) \{ setComputeError\(unsaid\); return; \}/, "a tax is worked out before the person is described");
  assert.match(read("components/tax/CompanyRegime.tsx"), /const \[regime, setRegime\] = useState\(""\)/);
  assert.match(read("components/tax/TrustAndSociety.tsx"), /const \[societyRegime, setSocietyRegime\] = useState\(""\)/);
});

test("a benefit's facts start on no answer", () => {
  const src = read("components/payroll/EmployeeDrawer.tsx");
  const section = src.slice(src.indexOf("function PerquisitesSection("));
  for (const box of ["populationLakh", "accommodationMonths", "engineLitres", "carMonths", "loanMonths"]) assert.match(section, new RegExp(`const \\[${box}, \\w+\\] = useState\\(""\\)`), box);
  for (const box of ["employerOwns", "withDriver", "employerBearsRunning", "loanForDisease", "electricCar"]) assert.match(section, new RegExp(`const \\[${box}, \\w+\\] = useState<boolean \\| null>\\(null\\)`), box);
});

test("how an asset left, and what a recorded rate is for, are asked", () => {
  assert.match(read("components/fixed-assets/DisposalTab.tsx"), /const \[how, setHow\] = useState\(""\)/);
  assert.match(read("components/fixed-assets/DisposalTab.tsx"), /disposal_type:\s+how,/);
  assert.match(read("components/settings/RecordedRates.tsx"), /supply_type: kind,/);
});
