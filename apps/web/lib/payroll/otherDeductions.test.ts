/** A payslip's row adds up to its net (POST-A-934). Run: node --experimental-strip-types lib/payroll/otherDeductions.test.ts */
import assert from "node:assert/strict";
import { otherDeductionsOf, otherDeductionWords } from "./otherDeductions.ts";

const both = { loan_recovery_paise: 100000, lwf_employee_paise: 2500 };
assert.equal(otherDeductionsOf(both), 102500);
assert.equal(otherDeductionWords(both), "loan and Labour Welfare Fund");
assert.equal(otherDeductionsOf([both, { lwf_employee_paise: 5000 }, {}]), 107500);
assert.equal(otherDeductionWords([{}, { lwf_employee_paise: 5000 }]), "Labour Welfare Fund");
const all = { ...both, own_deductions_paise: 40000 };
assert.equal(otherDeductionsOf(all), 142500);
assert.equal(otherDeductionWords(all), "loan, Labour Welfare Fund and the client's own deductions");
assert.equal(otherDeductionWords({ own_deductions_paise: 40000 }), "the client's own deductions");
assert.equal(otherDeductionsOf({}), 0, "a slip from before the fund carries none");
assert.equal(otherDeductionWords({}), "");
console.log("other deductions: ok");
