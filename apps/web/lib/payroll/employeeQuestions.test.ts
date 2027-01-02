import { test } from "node:test";
import assert from "node:assert/strict";
import { employeeQuestion } from "./employeeQuestions.ts";

const said = { hra_percent: "0", da_percent: "0", pf_applicable: false, esi_applicable: false, eps_eligible: null } as const;

test("an employee with everything said is not asked anything", () => {
  assert.equal(employeeQuestion(said), null, "nobody outside the provident fund is asked about the pension scheme");
  assert.equal(employeeQuestion({ ...said, pf_applicable: true, eps_eligible: false }), null);
});

test("each thing nobody said is asked for, and a nought is an answer", () => {
  assert.match(employeeQuestion({ ...said, hra_percent: " " }) ?? "", /HRA/);
  assert.match(employeeQuestion({ ...said, da_percent: "" }) ?? "", /dearness allowance/);
  assert.match(employeeQuestion({ ...said, pf_applicable: null }) ?? "", /provident fund/);
  assert.match(employeeQuestion({ ...said, esi_applicable: null }) ?? "", /ESI/);
  assert.match(employeeQuestion({ ...said, pf_applicable: true }) ?? "", /Pension Scheme/);
});

test("an edit is not held up by something its record never said", () => {
  assert.equal(employeeQuestion({ ...said, pf_applicable: true }, true), null);
  assert.match(employeeQuestion({ ...said, hra_percent: "" }, true) ?? "", /HRA/, "a percentage emptied on an edit would be saved as nought");
});
