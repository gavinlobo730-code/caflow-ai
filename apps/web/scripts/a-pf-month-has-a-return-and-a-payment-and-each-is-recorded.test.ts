/**
 * The PF return and the PF payment are two records on the payroll hand-off (POST-A-267).
 *
 * The panel recorded the return alone and said the payment was not recorded here, so the month's deposit stayed open on the compliance calendar and
 * PF Payable had no payment to be matched with. The server says what to write down of the payment (`payment_record_back`) and what is recorded
 * (`payment_recorded`); an older server sends neither and the screen draws no payment form.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const panel = readFileSync(join(import.meta.dirname, "..", "components/payroll/StatutoryHandoff.tsx"), "utf8");
const form = panel.slice(panel.indexOf("function RecordBack("), panel.indexOf("function MappedIpCheck("));

test("the payment is offered only where the server keeps it apart, and is drawn from what the server holds", () => {
  assert.match(panel, /o\.payment_recorded \? \(/);
  assert.match(panel, /\) : o\.payment_record_back \? \(\s*<RecordBack [^>]*payment\b/);
});

test("a payment goes to the register of payments and a return to EPFO's own record", () => {
  assert.match(form, /const isEpf = obligation\.scheme === "epf" && !payment;/);
  assert.match(form, /if \(isEpf\) \{[\s\S]*recordEcrFiled\([\s\S]*\} else \{[\s\S]*recordRemittance\(clientId, \{\s*scheme: obligation\.scheme,/);
});

test("a payment has no 'not paid yet' to tick, because an entry that is not a payment is the return's", () => {
  assert.match(form, /\{!payment && (?:!obligation\.payment_only && )?<label[\s\S]*type="checkbox" checked=\{paid\}/);
});

test("retracting a payment says the return's record is unchanged", () => {
  assert.match(panel, /remittanceId=\{o\.payment_recorded\.id\} paymentOnly/);
  assert.match(panel, /the return's own record is unchanged/);
});
