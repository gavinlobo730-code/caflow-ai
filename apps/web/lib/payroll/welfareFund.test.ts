/** What the employee form sends about the Labour Welfare Fund. Run: node --experimental-strip-types lib/payroll/welfareFund.test.ts */
import assert from "node:assert/strict";
import { welfareFundFields } from "./welfareFund.ts";

assert.deepEqual(welfareFundFields("MH", "manager"), { lwf_left_out_as: "manager" });
assert.deepEqual(welfareFundFields("MH", ""), {}, "nobody is left out unless somebody says so");
assert.deepEqual(welfareFundFields("MH", "", { lwf_left_out_as: "manager" }), { lwf_left_out_as: null }, "a reason taken away is cleared");
assert.deepEqual(welfareFundFields("KA", "manager", { lwf_left_out_as: "manager" }), { lwf_left_out_as: null }, "Karnataka's Act has no such reason");
assert.deepEqual(welfareFundFields("GJ", "manager"), {});
console.log("welfare fund fields: ok");
