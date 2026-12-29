/**
 * GST DEDUCTED AT SOURCE (POST-B-102), driven in a browser against a stubbed server. GST > Registrations.
 *
 *   1. a registration nobody has described is asked first what it deducts from, and nothing else is shown until it is;
 *   2. one bill is deducted from in part, once for two clicks, with its amount in paise and an amount that cannot be read refused before anything is sent;
 *   3. several bills are deducted from on one day, and the one the server refuses is named beside the ones that went through;
 *   4. bills are answered for together with a reason, a bill with no HSN code is asked about only when it is asked for, and an answer is taken back;
 *   5. an advance is deducted from by its own document, and a deduction is taken back after a question;
 *   6. a month with nothing in it is still owed, the tables are opened to be keyed, and the filing needs its number and day;
 *   7. a row of an earlier return is said again whole;
 *   8. a person who may only read sees the month and none of the ways to change it;
 *   9. what a customer deducted settles its invoice, waits until it is accepted, and is taken back;
 *  10. a ledger entry opens the month it is in;
 *  11. on a phone the page is no wider than the phone, and each wide table scrolls in its own box.
 */
import assert from "node:assert/strict";
import { DEDUCTOR, MH, NOTHING, ONE_ROW, TAKEN, atTheCustomersTax, atTheMonth, bill, heads, made, month, row } from "../gstDeducted.mjs";
import { CLIENT_ID, CUSTOMER, VENDOR } from "../fixtures.mjs";
import { expectWrites, pick, sameTickDouble } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "gst-deducted";

const sent = (stub, re, n = 0) => JSON.parse(stub.writesTo(re, "POST")[n].body);
const deducted = (number, tax) => ({ id: "d", voucher_no: "GTD/26-27/0001", on: "2026-09-30", supplier: "Bharat Scrap", number, tax_paise: tax });

export const scenarios = [
  {
    id: "what-it-deducts-from-is-asked-before-anything-else",
    title: "a registration nobody has described is asked which of the two it is, and its bills follow",
    async run(env) {
      const { stub } = env;
      const { panel, reads } = await atTheMonth(env, (p, n) => month(p, n === 1 ? { deducts_on: null } : { bills: [bill("b-1", "SC/1")] }));
      assert.deepEqual(reads, ["092026"], "the month that has just ended opens, not the one running");
      assert.equal(await panel.getByText("1. Bills nobody has answered for").count(), 0, "bills are listed before it is known which are in question");
      assert.equal(await panel.getByRole("button", { name: "Save" }).isDisabled(), true);
      await panel.getByLabel(/buys metal scrap/).check();
      stub.route({ method: "POST", re: /\/api\/gst-tds\/deducts-on$/, reply: () => ok({ gstin: DEDUCTOR, deducts_on: "metal_scrap" }) });
      await panel.getByRole("button", { name: "Save" }).click();
      await panel.getByText("Saved. The bills it reaches are below.").waitFor();
      assert.deepEqual(sent(stub, /deducts-on$/), { client_id: CLIENT_ID, gstin: DEDUCTOR, deducts_on: "metal_scrap" });
      await panel.getByText("Over ₹2,50,000 by itself").waitFor();
      await panel.getByRole("button", { name: "Change" }).click();
      await panel.getByRole("button", { name: "Cancel" }).click();
      await panel.getByText("1. Bills nobody has answered for").waitFor();
    },
  },
  {
    id: "one-bill-is-deducted-from-in-part-and-once",
    title: "part of a bill is deducted from, one request for two clicks, and an amount that cannot be read is refused before it is sent",
    async run(env) {
      const { stub } = env;
      const { panel } = await atTheMonth(env, (p, n) => month(p, n === 1 ? { bills: [bill("b-1", "SC/1")] } : { bills: [bill("b-1", "SC/1", { left_paise: 3_00_000_00, tax: heads(0, 3_000_00), in_part: true })], deductions: [made()] }));
      await panel.getByLabel("Choose SC/1 of Bharat Scrap").check();
      await panel.getByRole("button", { name: "Deduct the tax" }).click();
      const form = panel.getByRole("group", { name: "Deduct the tax" });
      const amount = form.getByLabel("From how much of it, without tax (₹)");
      assert.equal(await amount.inputValue(), "400000.00", "what is left of the bill is offered");
      assert.equal(await form.getByLabel("Deducted on").inputValue(), "30/09/2026", "the month's last day is offered for a month that has ended");
      await amount.fill("1,0,000");
      await form.getByRole("button", { name: "Deduct", exact: true }).click();
      await form.getByText("From how much of it: enter an amount in rupees.").waitFor();
      assert.equal(stub.writesTo(/deductions\/bill$/, "POST").length, 0, "an amount that cannot be read was sent");
      await amount.fill("1,00,000");
      await typeAndLeave(form.getByLabel("Deducted on"), "12/09/2026");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/deductions\/bill$/, reply: () => ok(deducted("SC/1", 2_000_00)), delay: 150 });
      await sameTickDouble(form.getByRole("button", { name: "Deduct", exact: true }));
      await panel.getByText("₹2,000.00 deducted from SC/1. Each supplier is owed that much less.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/deductions\/bill$/, 1, "the deduction", "POST");
      assert.deepEqual(sent(stub, /deductions\/bill$/), { client_id: CLIENT_ID, gstin: DEDUCTOR, purchase_bill_id: "b-1", deducted_on: "2026-09-12", liable_paise: 1_00_000_00 });
      await panel.getByText("left of ₹4,00,000.00").waitFor();
    },
  },
  {
    id: "several-bills-go-through-and-the-refused-one-is-named",
    title: "two bills are deducted from on one day; one is refused and is named with why, and the other's tax is said",
    async run(env) {
      const { stub } = env;
      const two = [bill("b-2", "KM/9", { supplier: "Kaveri Metals", inter_state: true, tax: heads(1_000_00), left_paise: 50_000_00, over_the_limit: false }), bill("b-1", "SC/1")];
      const { panel } = await atTheMonth(env, (p, n) => month(p, { bills: n === 1 ? two : [two[0]] }));
      await panel.getByText("Integrated ₹1,000.00").waitFor();
      await panel.getByLabel("Choose every bill shown").check();
      await panel.getByText("2 chosen").waitFor();
      await panel.getByRole("button", { name: "Deduct the tax" }).click();
      const form = panel.getByRole("group", { name: "Deduct the tax" });
      assert.equal(await form.getByLabel("From how much of it, without tax (₹)").count(), 0, "a part is asked for one bill only");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/deductions\/bill$/, reply: () => ok(deducted("SC/1", 8_000_00)) });
      stub.refuseNextWrite(/\/api\/gst-tds\/deductions\/bill$/, "FY 2026-27 is closed for this client.");
      await form.getByRole("button", { name: "Deduct", exact: true }).click();
      await panel.getByText("₹8,000.00 deducted from 1 bill. Each supplier is owed that much less.").waitFor();
      await panel.getByText("Not deducted from: KM/9: FY 2026-27 is closed for this client.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/deductions\/bill$/, 2, "the two bills", "POST");
      assert.equal("liable_paise" in sent(stub, /deductions\/bill$/), false, "all of what is left is the server's to say");
      await panel.getByLabel("Choose KM/9 of Kaveri Metals").waitFor();
      assert.equal(await panel.getByLabel("Choose SC/1 of Bharat Scrap").count(), 0);
    },
  },
  {
    id: "bills-are-answered-for-together-and-an-answer-is-taken-back",
    title: "none is due on two bills for one reason, a bill with no HSN code is shown when asked for, and one is asked about again",
    async run(env) {
      const { stub } = env;
      const silent = bill("b-3", "OLD/2", { dated: "2026-08-20" });
      const said = { bill_id: "b-1", number: "SC/1", dated: "2026-09-10", supplier: "Bharat Scrap", reason: "contract_within_the_limit", words: "The contract is not above the limit", note: "PO 14" };
      const { panel } = await atTheMonth(env, (p, n) => month(p, n === 1 ? { bills: [bill("b-1", "SC/1", { over_the_limit: false })], no_code: [silent], no_code_in_all: 1, no_gstin: 2 } : { not_due: [said] }));
      await panel.getByText(/1 more bill has no HSN code on a line/).waitFor();
      await panel.getByText(/2 bills of September 2026 bear GST and the supplier has no GSTIN recorded/).waitFor();
      assert.equal(await panel.getByLabel("Choose OLD/2 of Bharat Scrap").count(), 0);
      await panel.getByRole("button", { name: "Show them too" }).click();
      await panel.getByText("From an earlier month").waitFor();
      await panel.getByLabel("Choose every bill shown").check();
      await panel.getByRole("button", { name: "No tax is due" }).click();
      const form = panel.getByRole("group", { name: "No tax is due" });
      await form.getByRole("button", { name: "Save" }).click();
      await form.getByText("Choose why no tax is due.").waitFor();
      await form.getByLabel("Why").selectOption("contract_within_the_limit");
      await form.getByLabel("Note").fill(" PO 14 ");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/not-due$/, reply: () => ok({ bills: ["OLD/2", "SC/1"], reason: "contract_within_the_limit" }), delay: 150 });
      await sameTickDouble(form.getByRole("button", { name: "Save" }));
      await panel.getByText("2 bills: no tax is due.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/not-due$/, 1, "the answer", "POST");
      assert.deepEqual(sent(stub, /not-due$/), { client_id: CLIENT_ID, gstin: DEDUCTOR, purchase_bill_ids: ["b-1", "b-3"], reason: "contract_within_the_limit", note: "PO 14" });
      await panel.getByRole("button", { name: "1 bill of September 2026 where none is due" }).click();
      await panel.getByText(/SC\/1, Bharat Scrap: The contract is not above the limit \(PO 14\)/).waitFor();
      stub.route({ method: "POST", re: /\/api\/gst-tds\/not-due\/ask-again$/, reply: () => ok({ client_id: CLIENT_ID, bill_id: "b-1" }) });
      await panel.getByRole("button", { name: "Ask about SC/1 again" }).click();
      await panel.getByText("SC/1 waits for an answer again.").waitFor();
      assert.deepEqual(sent(stub, /ask-again$/), { client_id: CLIENT_ID, purchase_bill_id: "b-1" });
    },
  },
  {
    id: "an-advance-is-deducted-from-and-a-deduction-is-taken-back",
    title: "an advance is typed with its own document, and a deduction made by mistake is taken back after a question",
    async run(env) {
      const { page, stub } = env;
      const { panel } = await atTheMonth(env, (p, n) => month(p, { deductions: n < 3 ? [made()] : [], return: n < 3 ? ONE_ROW : NOTHING }));
      await panel.getByRole("button", { name: "Deduct from an advance or an older bill" }).click();
      const form = panel.getByRole("group", { name: "A document not in the books" });
      await form.getByRole("button", { name: "Deduct", exact: true }).click();
      await form.getByText("Choose the supplier and enter the document's number.").waitFor();
      await pick(page, form.getByLabel("Supplier", { exact: true }), "Bharat Scrap");
      await form.getByLabel("Document number").fill("ADV/1");
      await typeAndLeave(form.getByLabel("Document date"), "02/09/2026");
      await typeAndLeave(form.getByLabel("Deducted on"), "02/09/2026");
      await form.getByLabel("Value with tax (₹)").fill("2,36,000");
      await form.getByLabel("Amount tax is deducted from, without tax (₹)").fill("2,00,000");
      await form.getByLabel("GST on it").selectOption("yes");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/deductions\/document$/, reply: () => ok(deducted("ADV/1", 4_000_00)), delay: 150 });
      await sameTickDouble(form.getByRole("button", { name: "Deduct", exact: true }));
      await panel.getByText("₹4,000.00 deducted from Bharat Scrap on ADV/1.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/deductions\/document$/, 1, "the advance", "POST");
      assert.deepEqual(sent(stub, /deductions\/document$/), { client_id: CLIENT_ID, gstin: DEDUCTOR, vendor_id: VENDOR.id, document_no: "ADV/1", document_date: "2026-09-02", document_value_paise: 2_36_000_00,
        inter_state: true, deducted_on: "2026-09-02", liable_paise: 2_00_000_00 });
      stub.route({ method: "POST", re: /\/api\/gst-tds\/deductions\/d-1\/take-back\?client_id=/, reply: () => ok({ id: "d-1", voucher_no: "GTD/26-27/0001" }) });
      await panel.getByRole("button", { name: "Take back GTD/26-27/0001" }).click();
      const asked = page.getByRole("alertdialog");
      await asked.getByText(/Bharat Scrap is owed ₹8,000.00 again/).waitFor();
      await asked.getByRole("button", { name: "Take it back" }).click();
      await panel.getByText("GTD/26-27/0001 is taken back.").waitFor();
      await panel.getByText("Nothing yet.").waitFor();
    },
  },
  {
    id: "the-return-is-owed-with-nothing-in-it-and-is-recorded-as-filed",
    title: "a month with nothing deducted is still owed; its tables are opened to be keyed; the filing needs a number and a day, and is taken off",
    async run(env) {
      const { page, stub } = env;
      const late = { days: 20, interest_paise: 7_890, fee_paise: 1_000_00, said: [], on: "2026-10-08" };
      const states = { "092026": (n) => (n < 3 ? { deductions: [made()], return: { ...ONE_ROW, refusals: ["Invoice number SC 1: the portal takes letters, digits, / and - only."], late } } : {}), "082026": () => ({}) };
      let filed = null;
      const { panel } = await atTheMonth(env, (p, n) => month(p, { ...states[p](n), filed: p === "092026" ? filed : null }));
      await panel.getByText(/Tax to pay with it: ₹8,000.00, by 10 Oct 2026\./).waitFor();
      await panel.getByText(/If filed on 08 Oct 2026 it is 20 days late: interest ₹78.90, late fee ₹1,000.00\./).waitFor();
      await panel.getByRole("button", { name: "Open its tables, to key on the portal" }).click();
      await panel.getByText("Table 3. Tax deducted").waitFor();
      await panel.getByText(/The portal would not take this as it is\. Invoice number SC 1/).waitFor();
      await panel.getByLabel("Month").selectOption("082026");
      await panel.getByText("Nothing was deducted in August 2026. A return with nothing in it is still owed, by 10 Sep 2026.").waitFor();
      await panel.getByLabel("Month").selectOption("092026");
      await panel.getByRole("button", { name: "Record as filed" }).click();
      await panel.getByText("Enter the acknowledgement number (ARN) the portal gave.").waitFor();
      await panel.getByLabel("ARN", { exact: true }).fill("aa270926000001x");
      await panel.getByRole("button", { name: "Record as filed" }).click();
      await panel.getByText("Enter the day it was filed on the portal.").waitFor();
      await typeAndLeave(panel.getByLabel("Filed on"), "07/10/2026");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/filed$/, reply: () => { filed = { filed_on: "2026-10-07", arn: "AA270926000001X" }; return ok({ month: "September 2026", ...filed,
        obligation: { closed: false, message: "Its deadline is not on the calendar." } }); }, delay: 150 });
      await sameTickDouble(panel.getByRole("button", { name: "Record as filed" }));
      await panel.getByText("The GSTR-7 of September 2026 is recorded as filed. Its deadline is not on the calendar.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/filed$/, 1, "the filing", "POST");
      assert.deepEqual(sent(stub, /filed$/), { client_id: CLIENT_ID, gstin: DEDUCTOR, period: "092026", arn: "AA270926000001X", filed_on: "2026-10-07" });
      assert.equal(await panel.getByRole("button", { name: "Deduct from an advance or an older bill" }).count(), 0, "nothing is added to a filed month");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/filed\/take-back$/, ...refuse("October 2026 already corrects a row of this return (SC/1). Take that back first.", 409) });
      await panel.getByRole("button", { name: "It was recorded by mistake" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it off" }).click();
      await panel.getByText("October 2026 already corrects a row of this return (SC/1). Take that back first.").waitFor();
    },
  },
  {
    id: "a-filed-row-is-said-again-whole",
    title: "a row of an earlier return opens with what was declared, and is sent whole with the deductions it replaces",
    async run(env) {
      const { stub } = env;
      const old = { ...row({ ids: ["d-1", "d-2"] }), month: "2026-08", month_named: "August 2026", bill_id: "b-1", inter_state: false, by_invoice: true };
      const again = { ...row({ ids: ["a-1"], liable_paise: 3_00_000_00, ...heads(0, 3_000_00), tax_paise: 6_000_00 }), by_invoice: true, was: row() };
      const { panel } = await atTheMonth(env, (p, n) => month(p, n === 1 ? { correctable: [old] } : { return: { ...NOTHING, table_4: [again], lowered_paise: 2_000_00 } }));
      await panel.getByRole("button", { name: "Correct a row of an earlier return" }).click();
      await panel.getByRole("button", { name: "Correct Bharat Scrap, August 2026" }).click();
      const form = panel.getByRole("group", { name: "Correct SC/1 of August 2026" });
      assert.deepEqual([await form.getByLabel("Document number").inputValue(), await form.getByLabel("Document date").inputValue(), await form.getByLabel("Amount tax is deducted from, without tax (₹)").inputValue()],
        ["SC/1", "10/09/2026", "400000.00"], "the row opens empty");
      await form.getByLabel("Amount tax is deducted from, without tax (₹)").fill("3,00,000");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/deductions\/correct$/, reply: () => ok(deducted("SC/1", 6_000_00)), delay: 150 });
      await sameTickDouble(form.getByRole("button", { name: "Save the correction" }));
      await panel.getByText("SC/1 of August 2026 is said again in Table 4: tax ₹6,000.00.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/deductions\/correct$/, 1, "the correction", "POST");
      const body = sent(stub, /correct$/);
      assert.deepEqual([body.replaces, body.liable_paise, body.document_value_paise, body.vendor_id, body.deducted_on], [["d-1", "d-2"], 3_00_000_00, 4_72_000_00, VENDOR.id, "2026-09-30"]);
      await panel.getByText(/Table 4 takes ₹2,000.00 off what was declared before\./).waitFor();
      await panel.getByRole("button", { name: "Open its tables, to key on the portal" }).click();
      await panel.getByText(/Declared before: ₹4,00,000.00, Central ₹4,000.00, State ₹4,000.00/).waitFor();
    },
  },
  {
    id: "a-reader-sees-the-month-and-cannot-change-it",
    title: "somebody who may only read GST sees the bills and the return and none of the ways to change them",
    async run(env) {
      env.stub.signInAs("Reviewer");
      const { panel } = await atTheMonth(env, (p) => month(p, { bills: [bill("b-1", "SC/1")], deductions: [made()], return: ONE_ROW, correctable: [{ ...row(), month_named: "August 2026", bill_id: null, inter_state: false,
        by_invoice: true }] }));
      await panel.getByText("SC/1", { exact: true }).first().waitFor();
      for (const name of ["Change", "Deduct the tax", "Take back GTD/26-27/0001", "Deduct from an advance or an older bill", "Correct a row of an earlier return", "Record as filed"])
        assert.equal(await panel.getByRole("button", { name }).count(), 0, `a reader is offered ${name}`);
      assert.equal(await panel.getByRole("checkbox").count(), 0);
      await panel.getByText("Recording the filing needs permission to approve GST returns.").waitFor();
    },
  },
  {
    id: "what-a-customer-deducted-is-recorded-accepted-and-taken-back",
    title: "tax a customer deducted is recorded against its invoice, waits until it is accepted, and is taken back after a question",
    async run(env) {
      const { page, stub } = env;
      const states = [{ rows: [], accepted_paise: 0, waiting_paise: 0 }, { rows: [TAKEN], accepted_paise: 0, waiting_paise: 20_000_00 }, { rows: [{ ...TAKEN, accepted_on: "2026-10-02" }], accepted_paise: 20_000_00, waiting_paise: 0 }];
      const part = await atTheCustomersTax(env, (n) => states[Math.min(n, 3) - 1]);
      await part.getByText("None is recorded.").waitFor();
      await part.getByRole("button", { name: "Record one" }).click();
      const form = part.getByRole("group", { name: "Tax a customer deducted" });
      assert.equal(await form.getByLabel("Invoice", { exact: true }).isDisabled(), true, "an invoice is chosen before its customer");
      await pick(page, form.getByLabel("Customer", { exact: true }), "Public Works");
      await form.getByLabel("Invoice", { exact: true }).selectOption("i-7");
      await form.getByLabel("Their GSTIN on the certificate").fill("27aaaaa0000a1db");
      await typeAndLeave(form.getByLabel("Taken on"), "20/09/2026");
      await form.getByLabel("Amount it was taken from, without tax (₹)").fill("10,00,000");
      await form.getByLabel("Central tax (₹)").fill("10,000");
      await form.getByLabel("State or UT tax (₹)").fill("10,000");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/credits$/, reply: () => ok({ id: "c-1", voucher_no: "GTC/26-27/0001", customer: "Public Works", tax_paise: 20_000_00 }), delay: 150 });
      await sameTickDouble(form.getByRole("button", { name: "Save" }));
      await part.getByText("GTC/26-27/0001 is recorded. Public Works owes that much less.").waitFor();
      await expectWrites(stub, /\/api\/gst-tds\/credits$/, 1, "the tax taken", "POST");
      assert.deepEqual(sent(stub, /credits$/), { client_id: CLIENT_ID, gstin: MH, kind: "tds", customer_id: CUSTOMER.id, sales_invoice_id: "i-7", taken_by_gstin: DEDUCTOR, taken_on: "2026-09-20", liable_paise: 10_00_000_00,
        cgst_paise: 10_000_00, sgst_paise: 10_000_00, accepted_on: null });
      await part.getByText("Accepted on the portal: ₹0.00. Not accepted yet: ₹20,000.00.").waitFor();
      await part.getByRole("button", { name: "Record the day GTC/26-27/0001 was accepted" }).click();
      await typeAndLeave(part.getByLabel("Day GTC/26-27/0001 was accepted"), "02/10/2026");
      stub.route({ method: "POST", re: /\/api\/gst-tds\/credits\/c-1\/accepted$/, reply: () => ok({ id: "c-1", voucher_no: "GTC/26-27/0001", accepted_on: "2026-10-02" }) });
      await part.getByRole("button", { name: "Save" }).click();
      await part.getByText("GTC/26-27/0001 was accepted on 02 Oct 2026.").waitFor();
      assert.deepEqual(sent(stub, /accepted$/), { client_id: CLIENT_ID, accepted_on: "2026-10-02" });
      stub.route({ method: "POST", re: /\/api\/gst-tds\/credits\/c-1\/take-back\?client_id=/, ...refuse("FY 2026-27 is closed for this client.", 409) });
      await part.getByRole("button", { name: "Take back GTC/26-27/0001" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it back" }).click();
      await part.getByText("FY 2026-27 is closed for this client.").waitFor();
    },
  },
  {
    id: "a-ledger-entry-opens-the-month-it-is-in",
    title: "a ledger row of a deduction opens its registration at the month it was made in",
    async run(env) {
      const { stub } = env;
      stub.route({ method: "GET", re: /\/api\/gst-tds\/entries\/d-1\?client_id=/, reply: () => ok({ kind: "deduction", gstin: DEDUCTOR, period: "082026" }) });
      stub.route({ method: "GET", re: /\/api\/isd\/runs\/d-1\?client_id=/, ...refuse("Not found.", 404) });
      const { panel } = await atTheMonth(env, (p) => month(p, { deductions: [made({ on: "2026-08-12" })] }), "?tab=registrations&doc=d-1");
      await panel.getByText("2. What was deducted in August 2026").waitFor();
      assert.equal(await panel.getByLabel("Month").inputValue(), "082026");
    },
  },
  {
    id: "on-a-phone-the-month-is-as-wide-as-the-phone",
    title: "on a phone the month's tables scroll in their own boxes and the page is not pushed sideways",
    async run(env) {
      const { page } = env;
      await page.setViewportSize({ width: 390, height: 844 });
      const { panel } = await atTheMonth(env, (p) => month(p, { bills: [bill("b-1", "SC/1")], deductions: [made()], return: ONE_ROW }));
      await panel.getByRole("button", { name: "Open its tables, to key on the portal" }).click();
      await panel.getByText("Table 3. Tax deducted").waitFor();
      const [held, shown] = await page.evaluate(() => { const main = document.querySelector("main"); return [main.scrollWidth, main.clientWidth]; });
      assert.ok(held <= shown, `the page is ${held} pixels wide on a phone that shows ${shown}`);
    },
  },
];
