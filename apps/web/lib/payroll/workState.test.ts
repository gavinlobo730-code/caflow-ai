/** What the employee form sends about the State somebody works in. Run: node --experimental-strip-types lib/payroll/workState.test.ts */
import assert from "node:assert/strict";
import { welfareFundFields, workStateFields, type WorkState } from "./workState.ts";

const state = (code: string, leaves_out: { value: string; label: string }[] = []): WorkState => ({
  code, name: code, professional_tax: { status: "not_built", note: "" }, labour_welfare_fund: { status: "not_built", note: "", leaves_out } });
const MH = state("MH", [{ value: "manager", label: "A manager" }]);

assert.deepEqual(workStateFields("GJ", true), { pt_state: "GJ", pt_applicable: true }, "a State whose rates are not built in is kept, with its tax");
assert.deepEqual(workStateFields("GJ", false), { pt_state: "GJ", pt_applicable: false }, "a person the Act leaves out keeps their State");
assert.deepEqual(workStateFields("", true), { pt_applicable: false }, "nothing is charged where nobody said where they work");

assert.deepEqual(welfareFundFields(MH, "manager"), { lwf_left_out_as: "manager" });
assert.deepEqual(welfareFundFields(MH, ""), {}, "nobody is left out unless somebody says so");
assert.deepEqual(welfareFundFields(MH, "", { lwf_left_out_as: "manager" }), { lwf_left_out_as: null }, "a reason taken away is cleared");
assert.deepEqual(welfareFundFields(state("GJ"), "manager", { lwf_left_out_as: "manager" }), { lwf_left_out_as: null }, "the new State's Act has no such reason");
assert.deepEqual(welfareFundFields(null, "", { lwf_left_out_as: "manager" }), {}, "a list that could not be read takes nothing away");
console.log("work state: ok");
