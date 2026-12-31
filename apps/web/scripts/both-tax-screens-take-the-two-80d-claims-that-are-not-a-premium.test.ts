/**
 * Section 80D reaches a preventive health check-up and the medical expenditure on a senior citizen with no policy, and both screens that
 * compute the deduction take them (POST-A-862). The server took all four figures and no screen sent one, so a CA could not claim them.
 *
 *   node --test scripts/both-tax-screens-take-the-two-80d-claims-that-are-not-a-premium.test.ts
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { NO_80D_CLAIMS, section80dAmounts, section80dBody, section80dFields } from "../lib/tax/section80dClaims.ts";

const COMPUTATION = readFileSync("app/clients/[id]/tax/computation/page.tsx", "utf8");
const PLANNER = readFileSync("components/tax/DeductionsPlanner.tsx", "utf8");
const FIELDS = ["self_family_preventive_paise", "parents_preventive_paise", "self_family_medical_paise", "parents_medical_paise"];

test("both screens send the four figures the server's request declares", () => {
  const model = readFileSync("../api/models/income_tax_requests.py", "utf8").split("class S80DInput(BaseModel):")[1].split("\nclass ")[0];
  for (const field of FIELDS) {
    assert.ok(model.includes(`${field}: int`), `the server no longer takes ${field}`);
    assert.match(PLANNER, new RegExp(`${field}:`), `the planner does not send ${field}`);
  }
  assert.deepEqual(Object.keys(section80dBody(NO_80D_CLAIMS, { self: true, parents: true }, Number)).sort(), [...FIELDS].sort());
  assert.match(COMPUTATION, /\.\.\.section80dBody\(s80dClaims, s80dSeniors, toP\)/, "the computation screen does not send them");
  assert.match(COMPUTATION, /\.\.\.section80dFields\(s80dClaims, setS80dClaims, s80dSeniors, say\)/, "the computation screen does not draw them");
});

test("medical expenditure is asked for and sent only for a side marked senior, because the server counts no other", () => {
  const typed = { selfCheckup: "1", parentsCheckup: "2", selfMedical: "3", parentsMedical: "4" };
  const sent = (self: boolean, parents: boolean) => {
    const b = section80dBody(typed, { self, parents }, Number);
    return [b.self_family_preventive_paise, b.parents_preventive_paise, b.self_family_medical_paise, b.parents_medical_paise];
  };
  assert.deepEqual([sent(false, false), sent(true, false), sent(false, true)], [[1, 2, 0, 0], [1, 2, 3, 0], [1, 2, 0, 4]]);
  const boxes = (self: boolean, parents: boolean) => section80dFields(typed, () => {}, { self, parents }, label => label).map((f) => f.value);
  assert.deepEqual([boxes(false, false), boxes(true, true)], [["1", "2"], ["1", "2", "3", "4"]]);
  assert.match(PLANNER, /self_family_medical_paise: state\.s80d\.selfFamilySenior \? state\.s80d\.selfFamilyMedical : 0/);
  assert.match(PLANNER, /parents_medical_paise: state\.s80d\.parentsSenior \? state\.s80d\.parentsMedical : 0/);
  assert.match(PLANNER, /\{state\.s80d\.selfFamilySenior && \(\s*<PaiseInput label="Medical Expenditure, Self \+ Family"/);
});

test("the computation screen reads each new box with the others before it computes", () => {
  assert.match(COMPUTATION, /\.\.\.section80dAmounts\(s80dClaims, s80dSeniors\)/);
  const typed = { selfCheckup: "a", parentsCheckup: "b", selfMedical: "c", parentsMedical: "d" };
  assert.deepEqual(section80dAmounts(typed, { self: true, parents: true }).map(([, v]) => v), ["a", "b", "c", "d"]);
  assert.deepEqual(section80dAmounts(typed, { self: false, parents: false }).map(([, v]) => v), ["a", "b"], "a box not drawn is not asked about");
});

test("what the planner saves for section 80D is all that was entered for it", () => {
  const saved = PLANNER.split("health_insurance_80d_paise:")[1].split("home_loan_interest_24b_paise")[0];
  for (const field of ["self_family_premium_paise", "parents_premium_paise", ...FIELDS]) assert.ok(saved.includes(field), field);
});
