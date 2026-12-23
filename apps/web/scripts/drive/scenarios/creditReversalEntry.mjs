/**
 * CREDIT TO GIVE BACK IS PREPARED FROM ITS WORKING AND POSTED IN ONE STEP (POST-B-101), A SUPPLIER'S GSTR-3B IS RECORDED AS THE CA FOUND IT
 * (POST-B-100), AND THE SUPPLIERS WHO PUT CREDIT AT RISK ARE LISTED ACROSS THE PRACTICE (POST-B-105; all migration 873).
 *
 * GST > GSTR-3B: the Rule 37 bill opens the entry with the figure, the ledgers and the day filled in, an amount that cannot be read and an
 * entry that adds to one already registered stay in the browser, and one press sends one entry. A month of a supplier marked "Not filed"
 * is what gives the 37A panel something to reverse. Every figure is the server's.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { expectWrites, pick, sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "credit-reversal-entry";

const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const GSTIN = "27AAACA1234A1ZK", SUPPLIER = "27AAPFU0939F1ZV";
const heads = (igst, cgst, sgst) => ({ igst_paise: igst, cgst_paise: cgst, sgst_paise: sgst, cess_paise: 0, total_paise: igst + cgst + sgst });
const interest = { days: 10, interest_paise: 5000, basis: "at 18% a year" };

const rule37 = (state) => ({ as_of: "2026-09-30", rule: "CGST Rule 37", bills: [{ bill_id: "bill-1", bill_no: "S-19", bill_date: "2026-03-10", vendor_id: "V1",
  status: "received", total_paise: 118_000_00, paid_paise: 0, unpaid_paise: 118_000_00, days_outstanding: 204, payment_due_by: "2026-09-06", reverse_in_period: state.period,
  reversal: heads(0, 9_000_00, 9_000_00), already_reversed_paise: state.reversed, left_to_reverse_paise: 18_000_00 - state.reversed,
  interest: { from_invoice_date: interest, from_reversal_due_date: interest } }], bill_count: 1, totals: heads(0, 9_000_00, 9_000_00),
  interest_totals: { from_invoice_date_paise: 5000, from_reversal_due_date_paise: 5000 }, interest_caveats: [], ca_review_required: true });

const rule37a = (state) => {
  const filed = state.filed;
  return { financial_year: "2026-27", as_of: "2026-10-08", rule: "CGST Rule 37A", supplier_deadline: "2027-09-30", recipient_deadline: "2027-11-30",
    supplier_deadline_passed: false, recipient_deadline_passed: false, gaps: [], caveats: ["Whether a supplier filed is in no file."], source: "books", ca_review_required: true,
    suppliers: [{ vendor_id: "V1", vendor_name: "Acme Tools", vendor_gstin: SUPPLIER, bill_count: 1, ...heads(1_100_00, 0, 0), supplier_filed_gstr3b: filed,
      months: [{ return_period: "062026", bill_count: 1, total_paise: 1_100_00, gstr3b_filed: filed, checked_on: filed === null ? null : "2026-10-08" }],
      at_risk_paise: filed ? 0 : 1_100_00, to_reverse: filed === false ? heads(1_100_00, 0, 0) : heads(0, 0, 0), reversed_paise: 0, interest_if_unreversed_paise: null }],
    totals: { ...heads(1_100_00, 0, 0), at_risk_paise: filed ? 0 : 1_100_00, to_reverse_paise: filed === false ? 1_100_00 : 0, not_checked_months: filed === null ? 1 : 0,
      interest_if_unreversed_paise: null, supplier_count: 1, bill_count: 1 } };
};

const prepared = (state) => ({ ground: "rule_37", ground_text: "Rule 37: the supplier was not paid within 180 days", table: "4(B)(2)", period: state.period, entry_date: "2026-09-30",
  narration: "Input tax credit reversed under Rule 37, bill S-19", about: "bill S-19", ...heads(0, 9_000_00, 9_000_00),
  credit_lines: [{ account_id: "gst-in", account_name: "GST Input", credit_paise: 18_000_00 }],
  debit_accounts: [{ id: "exp-1", account_code: "5900", account_name: "GST Credit Reversed", account_type: "expense" }], suggested_debit_account_id: null,
  already_reversed_paise: state.registered ?? 0, debit_hint: "Choose where the reversed credit goes.", notes: ["It can be claimed again when the supplier is paid."] });

async function open(env, state) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"], accounting: ["read", "write"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN }]);
  stub.route({ method: "POST", re: /api\/(gst\/gstr3b\/from-books|gst-workspace\/gstr3b\/build)$/, reply: (_req, raw) => {
    state.period = JSON.parse(raw).period;
    return ok({ ...GST_ANSWERS.gstr3b_from_books, period: state.period, gstin: GSTIN, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN, ret_period: state.period } });
  } });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The other ITC workings are not worked in this drive.") });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule37\?/, reply: () => ok(rule37(state)) });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule37a\?/, reply: () => ok(rule37a(state)) });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/reversal-entry\?/, reply: () => ok(prepared(state)) });
  stub.route({ method: "POST", re: /gst-workspace\/itc\/reversal-entry$/, reply: (_req, raw) => {
    state.sent = JSON.parse(raw);
    state.reversed = 18_000_00;
    return ok({ journal: { id: "je-1", reference_no: "ITC/26-27/001" }, register: { id: "r-1" }, table: "4(B)(2)" });
  } });
  stub.route({ method: "POST", re: /gst-workspace\/itc\/rule37a\/supplier-filing$/, reply: (_req, raw) => {
    const body = JSON.parse(raw);
    state.said = body;
    state.filed = body.filed;
    return ok({ periods: body.periods, checked_on: "2026-10-08" });
  } });
  await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
  await page.getByRole("heading", { name: /Rule 37A/ }).waitFor();
}

export const scenarios = [
  {
    id: "a-reversal-is-prepared-from-the-rule-37-bill-and-posted-once",
    title: "the Rule 37 bill opens its entry filled in, a ledger is chosen, and one press posts it once",
    async run(env) {
      const { page, stub } = env;
      const state = { reversed: 0, filed: null };
      await open(env, state);
      await page.getByRole("button", { name: "Prepare the reversal of S-19" }).click();
      const dialog = page.getByRole("dialog", { name: "Prepare the reversal" });
      await dialog.getByText("bill S-19", { exact: true }).waitFor();
      const post = dialog.getByRole("button", { name: "Post the entry" });
      assert.equal(await post.isDisabled(), true, "an entry with no ledger chosen can be posted");
      await pick(page, dialog.locator('button[aria-label="Ledger the reversed credit is put to"]'), "GST Credit Reversed");
      const cgst = dialog.getByLabel("CGST");
      await cgst.fill("9,000x");
      await dialog.getByText("CGST: this is not an amount.").waitFor();
      assert.equal(await post.isDisabled(), true, "an amount that cannot be read can be posted");
      await cgst.fill("9,000");
      await typeAndLeave(dialog.getByLabel("Entry date"), "25/09/2026");
      await sameTickDouble(post);
      await page.getByText("Posted as ITC/26-27/001.", { exact: false }).waitFor();
      await expectWrites(stub, /gst-workspace\/itc\/reversal-entry$/, 1, "a double press on Post");
      const body = state.sent;
      assert.deepEqual([body.client_id, body.ground, body.purchase_bill_id, body.period, body.entry_date, body.debit_account_id, body.cgst_paise, body.sgst_paise, body.igst_paise, body.in_addition],
        [CLIENT_ID, "rule_37", "bill-1", state.period, "2026-09-25", "exp-1", 9_000_00, 9_000_00, 0, false]);
      await until(async () => (await page.getByRole("button", { name: "Prepare the reversal of S-19" }).count()) === 0, "the bill has nothing left to give back");
    },
  },
  {
    id: "a-second-reversal-says-it-is-in-addition",
    title: "where something is registered already the entry waits for the CA to say it is in addition",
    async run(env) {
      const { page } = env;
      await open(env, { reversed: 0, filed: null, registered: 5_000_00 });
      await page.getByRole("button", { name: "Prepare the reversal of S-19" }).click();
      const dialog = page.getByRole("dialog", { name: "Prepare the reversal" });
      await pick(page, dialog.locator('button[aria-label="Ledger the reversed credit is put to"]'), "GST Credit Reversed");
      const post = dialog.getByRole("button", { name: "Post the entry" });
      assert.equal(await post.isDisabled(), true, "a second reversal can be posted without being said to be one");
      await dialog.getByLabel(/₹5,000\.00 is already registered/).check();
      assert.equal(await post.isDisabled(), false);
    },
  },
  {
    id: "a-suppliers-gstr3b-is-recorded-month-by-month",
    title: "a month marked not filed is recorded and gives the panel something to reverse",
    async run(env) {
      const { page, stub } = env;
      const state = { reversed: 0, filed: null };
      await open(env, state);
      const panel = page.locator("section").filter({ has: page.getByRole("heading", { name: /Rule 37A/ }) });
      await panel.getByText("1 not checked").waitFor();
      assert.equal(await panel.getByRole("button", { name: "Prepare the reversal" }).count(), 0, "a reversal is offered for a month nobody checked");
      await panel.getByRole("button", { name: /Acme Tools/ }).click();
      await panel.getByLabel("GSTR-3B of Acme Tools for June 2026").selectOption({ label: "Not filed" });
      await panel.getByText("1 not filed").waitFor();
      await expectWrites(stub, /rule37a\/supplier-filing$/, 1, "one answer recorded");
      assert.deepEqual(state.said, { client_id: CLIENT_ID, supplier_gstin: SUPPLIER, periods: ["062026"], filed: false });
      await panel.getByRole("button", { name: "Prepare the reversal" }).waitFor();
    },
  },
  {
    id: "suppliers-who-put-credit-at-risk-are-listed-across-clients",
    title: "the practice's supplier list shows what each did, which clients it touches, and how it is counted",
    async run(env) {
      const { page, stub } = env;
      const client = { client_id: CLIENT_ID, client_name: "Acme Traders Pvt Ltd", unfiled_count: 2, unfiled_paise: 40_000_00, short_count: 0, short_paise: 0, unpaid_months: 0, unpaid_paise: 0, at_risk_paise: 40_000_00 };
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read"] } }) });
      stub.route({ method: "GET", re: /gst-workspace\/suppliers\/reliability\?/, reply: (_req, _raw, url) => ok({ financial_year: url.searchParams.get("financial_year"),
        suppliers: [{ supplier_gstin: SUPPLIER, supplier_name: "Acme Tools", client_count: 1, documents_filed: 4, unfiled_count: 2, unfiled_paise: 40_000_00, short_count: 0, short_paise: 0,
          furnished_later_count: 1, unpaid_months: 0, unpaid_paise: 0, at_risk_paise: 40_000_00, clients: [client] }], supplier_count: 1, shown: 1, list_is_cut: false, at_risk_paise: 40_000_00,
        no_gstin: { bill_count: 1, credit_paise: 1_800_00, client_count: 1 }, clients_in_scope: 7, clients_reconciled: 3, scoped: false, how_it_is_counted: ["A bill counts as not filed when the GSTR-2B does not carry it."] }) });
      await page.goto(`${env.base}/gst/suppliers/`, { waitUntil: "networkidle" });
      await page.getByText("A GSTR-2B has been reconciled in this year for 3 of 7 clients.", { exact: false }).waitFor();
      await page.getByText("1 more bill with ₹1,800.00 of credit not filed", { exact: false }).waitFor();
      await page.getByRole("button", { name: /Acme Tools/ }).click();
      const link = page.getByRole("link", { name: "Acme Traders Pvt Ltd" });
      assert.match(await link.getAttribute("href"), new RegExp(`/clients/${CLIENT_ID}/compliance/gst/?\\?tab=gstr2b`));
      await page.getByText("How it is counted").waitFor();
    },
  },
];
