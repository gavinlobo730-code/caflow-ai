/**
 * WHAT A CA RECORDS ON A BANK LINE AND A CHEQUE, driven in a browser.
 *
 *   1. a memo typed on a line and ticked for the voucher is sent as typed, and a line already in the books offers no tick (POST-B-229);
 *   2. a line that is a returned cheque: the cheques it could be are listed, and picking one sends that one and nothing else (POST-B-234);
 *   3. a receipt whose cheque came back is recorded from its own row with the day, the reason and the charge as integer paise, and with no day it is
 *      said and nothing is sent (POST-B-234);
 *   4. a split states GST on one part: the rate and the blocked clause go with that part and the other part says nothing (POST-B-230);
 *   5. a transaction on a dollar account is shown before it is posted, asks for the rupees where the other side is a rupee bank, and a change after
 *      it was shown takes the shown entry away (POST-A-617);
 *   6. an OFX file is offered no column mapping and the balance it states is shown (POST-B-242);
 *   7. a line the bank brought for a receipt already recorded is TIED to the receipt's entry in one click, and is never linked and posted.
 */
import assert from "node:assert/strict";
import { expectWrites, pick, until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { ACCOUNTS, CUSTOMER } from "../fixtures.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "banking-records";

const LINE = {
  id: "e-1", transaction_date: "2026-05-04", description: "CHQ RTN 000123 ASHA STORES", reference_no: null, match_status: "unmatched", category: null,
  account_id: null, matched_entity_type: null, matched_entity_id: null, matched_document_no: null, posted_journal_id: null, transfer_pair_id: null,
  transfer_is_primary: null, payee_name: null, payee_type: null, payee_id: null, has_splits: false, entry_state: "needs_you", draft_source: null,
  draft_grade: null, draft_label: null, draft_reason: null, draft_account_id: null, draft_category: null, draft_entity_type: null, draft_entity_id: null,
  draft_rule_id: null, draft_gst_rate_bps: null, draft_is_interstate: false, draft_error: null, drafted_at: null, posted_by_rule_id: null,
  gst_allowed: false, attachments: [], splits: [], parsed: null, memo: null, memo_is_narration: false, cheque_returned_on: null,
  debit_paise: 1180000, credit_paise: 0, kind: "payment",
};
const COUNTS = { needs_you: 1, proposed: 0, ready: 0, covered: 0, passed: 0, set_aside: 0, to_do: 1, undrafted: 0, trusted_pending: 0, tds_decision_pending: 0 };
const EXPENSE = ACCOUNTS.find((a) => a.account_type === "Expense");
const OTHER = ACCOUNTS.filter((a) => a.account_type === "Expense")[1] ?? ACCOUNTS.find((a) => a.id !== EXPENSE.id && a.account_type !== "Asset");

async function atTheBank(env, line = LINE, suggestions = []) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/banking\/entries\/counts/, reply: () => ok(COUNTS) });
  stub.route({ method: "GET", re: /api\/banking\/entries\/e-1/, reply: () => ok({ ...line, suggestions, history: null, suggested_payee: null, transfer_candidate: null }) });
  stub.route({ method: "GET", re: /api\/banking\/entries\?/, reply: () => ok({ rows: [line], total: 1, ledger_order: [] }) });
  await page.goto(env.at("/bank/"), { waitUntil: "networkidle" });
}

async function atTheLine(env, line, suggestions) {
  await atTheBank(env, line, suggestions);
  const { page } = env;
  await page.locator("tr[data-row-clickable]").first().click();
  const dialog = page.getByRole("dialog").first();
  await dialog.waitFor();
  return dialog;
}

const sent = (stub, re, method) => JSON.parse(stub.writesTo(re, method)[0].body);

const OFFER = { amount_paise: 1180000, confidence: 80, confidence_label: "high", difference_paise: 0, tds_rate_bps: null, party_id: null, outstanding_paise: null };

export const scenarios = [
  {
    id: "money-already-in-the-books-is-tied-and-never-posted-again",
    title: "Bank > a line: a payment already recorded is offered with Tie, an open bill with Link, and a line linked before says passing it posts nothing",
    async run(env) {
      const { stub } = env;
      const TIE = /api\/banking\/transactions\/e-1\/tie$/;
      stub.route({ method: "POST", re: TIE, reply: () => ok({ id: "e-1", match_status: "posted", posted_journal_id: "j-pay", tied: true }) });
      const dialog = await atTheLine(env, LINE, [
        { ...OFFER, matched_entity_type: "purchase_payment", matched_entity_id: "pay-1", label: "Payment PV/26-27/0004", reasons: ["exact amount", "same date", "already in the books"], journal_entry_id: "j-pay" },
        { ...OFFER, matched_entity_type: "purchase_bill", matched_entity_id: "bill-1", label: "AS/101 · Asha Stores", reasons: ["exact amount", "open document"], journal_entry_id: null },
      ]);
      const row = (text) => dialog.getByRole("listitem").filter({ hasText: text });
      await row("Payment PV/26-27/0004").getByText(/already in the books/).waitFor();
      assert.equal(await row("Payment PV/26-27/0004").getByRole("button", { name: "Link" }).count(), 0, "a recorded payment is still offered to be linked and posted");
      assert.equal(await row("AS/101").getByRole("button", { name: "Link" }).count(), 1, "an open bill lost its Link");
      await row("Payment PV/26-27/0004").getByRole("button", { name: "Tie" }).click();
      await expectWrites(stub, TIE, 1, "tying the line");
      assert.deepEqual(sent(stub, TIE, "POST"), { journal_entry_id: "j-pay" });
      await expectWrites(stub, /api\/banking\/transactions\/e-1\/match$/, 0, "linking a line to money already in the books");
      const linked = await atTheLine(env, { ...LINE, matched_entity_type: "purchase_payment", matched_entity_id: "pay-1", matched_document_no: "PV/26-27/0004", entry_state: "ready", match_status: "matched" });
      await linked.getByText(/already in the books, so passing this line ties it to that entry and posts nothing/).waitFor();
    },
  },
  {
    id: "a-memo-is-kept-and-ticked-for-the-voucher",
    title: "Bank > a line: the memo and the tick are sent as typed; a line in the books keeps the memo box and has no tick",
    async run(env) {
      const { page, stub } = env;
      const SAVE = /api\/banking\/transactions\/e-1\/memo$/;
      stub.route({ method: "PUT", re: SAVE, reply: () => ok({ id: "e-1", memo: "Diwali gifts to staff", memo_is_narration: true, note: null }) });
      const dialog = await atTheLine(env, LINE);
      assert.equal(await dialog.getByRole("button", { name: "Save memo" }).count(), 0, "nothing was typed and Save is offered");
      await dialog.getByLabel("Your memo").fill("Diwali gifts to staff");
      await dialog.getByLabel("Use it as the voucher's narration").check();
      await dialog.getByRole("button", { name: "Save memo" }).click();
      await expectWrites(stub, SAVE, 1, "saving the memo", "PUT");
      assert.deepEqual(sent(stub, SAVE, "PUT"), { memo: "Diwali gifts to staff", use_as_narration: true });
      const posted = await atTheLine(env, { ...LINE, memo: "Diwali gifts to staff", entry_state: "passed", posted_journal_id: "j-1", account_id: EXPENSE.id });
      assert.equal(await posted.getByLabel("Your memo").inputValue(), "Diwali gifts to staff");
      assert.equal(await posted.getByLabel("Use it as the voucher's narration").count(), 0);
      await page.keyboard.press("Escape");
      await page.getByRole("cell", { name: /Diwali gifts to staff/ }).first().waitFor();
    },
  },
  {
    id: "a-bank-line-is-said-to-be-a-returned-cheque",
    title: "Bank > a line > This line is a returned cheque: the cheques it could be are listed and the one picked is sent",
    async run(env) {
      const { stub } = env;
      const SAVE = /api\/banking\/transactions\/e-1\/returned-cheque$/;
      stub.route({ method: "GET", re: /returned-cheque-candidates$/, reply: () => ok({ transaction_id: "e-1", amount_paise: 1180000, returned_on: "2026-05-04", window_days: 92, direction: "received",
        cheques: [{ kind: "receipt", id: "r-9", no: "RCPT-2627-0009", date: "2026-04-28", party: "Asha Stores", reference_no: "000123" },
                  { kind: "bank_line", id: "t-4", no: null, date: "2026-04-20", party: "ASHA STORES CHQ", reference_no: null }] }) });
      stub.route({ method: "POST", re: SAVE, reply: () => ok({ cheque_returned_on: "2026-05-04", reversal_journal_id: "j-2" }) });
      const dialog = await atTheLine(env, LINE);
      await dialog.getByRole("button", { name: "This line is a returned cheque" }).click();
      await dialog.getByText("Which cheque came back on 04 May 2026?").waitFor();
      await dialog.getByLabel("Why the bank returned it (optional)").fill("Funds insufficient");
      await dialog.locator("li", { hasText: "RCPT-2627-0009" }).getByRole("button", { name: "This one was returned" }).click();
      await expectWrites(stub, SAVE, 1, "recording the return", "POST");
      assert.deepEqual(sent(stub, SAVE, "POST"), { kind: "receipt", document_id: "r-9", reason: "Funds insufficient" });
      await env.page.getByText("Receipt RCPT-2627-0009 recorded as returned").first().waitFor();
    },
  },
  {
    id: "a-receipts-cheque-is-recorded-as-returned-from-its-row",
    title: "Sales > Receipts > Cheque returned: with no day it is said and nothing is sent; the day, the reason and the charge go as typed",
    async run(env) {
      const { page, stub } = env;
      const SAVE = /api\/receipts\/r-1\/cheque-returned$/;
      stub.setTable("customers", [CUSTOMER]);
      const receipt = { id: "r-1", receipt_no: "RCPT-2627-0001", receipt_date: "2026-09-28", customer_id: CUSTOMER.id, customers: { name: CUSTOMER.name }, amount_paise: 1180000,
        tds_paise: 118000, payment_mode: "cheque", reference_no: "000123", allocated_paise: 1298000, unallocated_paise: 0, is_reversed: false, txn_currency: "INR" };
      stub.setTable("receipts", [receipt]);
      stub.route({ method: "POST", re: SAVE, reply: () => ok({ cheque_returned_on: "2026-10-03", reversal_journal_id: "j-2", charge_note: null }) });
      await page.goto(env.at("/sales/?tab=receipts"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Cheque returned" }).first().click();
      const dialog = page.getByRole("dialog", { name: "Cheque returned" });
      await dialog.getByText(/The TDS of .*1,180\.00 recorded with it is taken back too/).waitFor();
      await dialog.getByRole("button", { name: "Record the return" }).click();
      await dialog.getByText("Give the day the bank returned it.").waitFor();
      await expectWrites(stub, SAVE, 0, "a return with no day", "POST");
      await typeAndLeave(dialog.locator("#cheque-returned-on"), "03/10/2026");
      await dialog.getByLabel("Why (optional)").fill("Funds insufficient");
      await dialog.getByLabel(/^Bank's charge/).fill("590");
      stub.setTable("receipts", [{ ...receipt, is_reversed: true, cheque_returned_on: "2026-10-03", cheque_return_reason: "Funds insufficient" }]);
      await dialog.getByRole("button", { name: "Record the return" }).click();
      await expectWrites(stub, SAVE, 1, "recording the return", "POST");
      assert.deepEqual(sent(stub, SAVE, "POST"), { returned_on: "2026-10-03", reason: "Funds insufficient", charge_paise: 59000 });
      // In the Status column on a laptop and beside the number on a phone, whose card keeps that column behind Details.
      await page.getByText("Cheque returned 03 Oct 2026").filter({ visible: true }).first().waitFor();
    },
  },
  {
    id: "a-split-states-gst-on-one-part",
    title: "Bank > Split across several: the rate and the section 17(5) clause go with the part they were stated on, and the other part says nothing",
    async run(env) {
      const { page, stub } = env;
      const SAVE = /api\/banking\/transactions\/e-1\/splits$/;
      stub.route({ method: "GET", re: SAVE, reply: () => ok({ splits: [], editable: true }) });
      stub.route({ method: "GET", re: /api\/banking\/gst-facts$/, reply: () => ok({ blocked_clauses: [{ key: "b_i", label: "s.17(5)(b)(i): food and beverages" }],
        recipient_classes: [{ key: "unregistered", label: "Unregistered person" }] }) });
      stub.route({ method: "PUT", re: SAVE, reply: () => ok({ splits: [] }) });
      const line = await atTheLine(env, LINE);
      await line.getByRole("button", { name: /Split across several/ }).click();
      const dialog = page.getByRole("dialog", { name: "Split across ledgers" });
      await pick(page, dialog.getByRole("button", { name: "Ledger for line 1" }), EXPENSE.account_name);
      await dialog.getByLabel("Amount for line 1").fill("1180");
      await dialog.getByLabel("GST inside line 1").selectOption("1800");
      assert.equal(await dialog.getByLabel("Which GST is inside line 1").inputValue(), "", "nothing on a statement says it, so nothing is picked");
      await dialog.getByLabel("Which GST is inside line 1").selectOption("no");
      await dialog.getByLabel("Credit blocked under section 17(5)").selectOption("b_i");
      await dialog.getByText(/Each amount includes its GST/).waitFor();
      await pick(page, dialog.getByRole("button", { name: "Ledger for line 2" }), OTHER.account_name);
      await dialog.getByRole("button", { name: "Take the rest" }).nth(1).click();
      await dialog.getByText("Fully allocated").waitFor();
      await dialog.getByRole("button", { name: "Save the split" }).click();
      await expectWrites(stub, SAVE, 1, "saving the split", "PUT");
      assert.deepEqual(sent(stub, SAVE, "PUT").splits, [
        { account_id: EXPENSE.id, amount_paise: 118000, narration: null, gst_rate_bps: 1800, gst_is_interstate: false, gst_credit_blocked_clause: "b_i" },
        { account_id: OTHER.id, amount_paise: 1062000, narration: null }]);
    },
  },
  {
    id: "a-dollar-account-takes-a-transaction-at-the-days-rate",
    title: "Bank > Accounts > Record a transaction: the entry is shown first, a rupee bank asks for the rupees, and a change takes the shown entry away",
    async run(env) {
      const { page, stub } = env;
      const PREVIEW = /foreign-entries\/preview$/;
      const RECORD = /foreign-entries$/;
      const bank = ACCOUNTS.find((a) => a.account_type === "Asset");
      const base = { account_type: "Current", ifsc: null, is_active: true, opening_balance_paise: 0, opening_balance_date: null };
      stub.route({ method: "GET", re: /api\/banking\/accounts\/deletable\?/, reply: () => ok({}) });
      stub.route({ method: "GET", re: /api\/banking\/accounts\?/, reply: () => ok([
        { ...base, id: "ba-usd", bank_name: "HDFC EEFC", account_no: "50100099998888", currency: "USD", coa_account_id: "acc-usd" },
        { ...base, id: "ba-inr", bank_name: "HDFC Bank", account_no: "50100012345678", currency: "INR", coa_account_id: bank.id }]) });
      stub.route({ method: "GET", re: /api\/currencies$/, reply: () => ok([{ code: "USD", symbol: "$", display_name: "US Dollar", minor_unit: 2, is_active: true }]) });
      const answer = { currency: "USD", minor_unit: 2, amount_minor: 100000, rate: "83", base_paise: 8300000, rupees_paise: 8310000, difference_paise: 10000, entry_date: "2026-10-05",
        lines: [{ account_id: "acc-usd", account_name: "HDFC EEFC", debit_paise: 0, credit_paise: 8300000 }, { account_id: bank.id, account_name: bank.account_name, debit_paise: 8310000, credit_paise: 0 },
                { account_id: "fx", account_name: "Foreign Exchange Gain/Loss", debit_paise: 0, credit_paise: 10000 }], notes: ["No GST is separated on an entry recorded here."] };
      stub.route({ method: "POST", re: PREVIEW, reply: () => ok(answer) });
      stub.route({ method: "POST", re: RECORD, reply: () => ok({ ...answer, journal_entry_id: "j-1" }) });
      await atTheBank(env);
      await page.getByRole("button", { name: "Accounts", exact: true }).click();
      await page.getByRole("button", { name: "Record a transaction" }).click();
      const dialog = page.getByRole("dialog", { name: "Record a transaction" });
      await typeAndLeave(dialog.locator("#foreign-entry-date"), "05/10/2026");
      await dialog.getByLabel(/^Money/).selectOption("out");
      await dialog.getByLabel("Amount (USD)").fill("1000.005");
      await dialog.getByLabel(/^Rate that day/).fill("83");
      await pick(page, dialog.getByRole("button", { name: "Other side" }), bank.account_name);
      await dialog.getByRole("button", { name: "Show the entry" }).click();
      await dialog.getByText(/at most 2 decimals/).waitFor();
      await dialog.getByLabel("Amount (USD)").fill("1,000");
      await dialog.getByRole("button", { name: "Show the entry" }).click();
      await dialog.getByText("Give the rupees that moved on the other account.").waitFor();
      await expectWrites(stub, PREVIEW, 0, "an entry that is not complete", "POST");
      await dialog.getByLabel(/^Rupees that reached that account/).fill("83,100");
      await dialog.getByRole("button", { name: "Show the entry" }).click();
      await dialog.getByText("Foreign Exchange Gain/Loss").waitFor();
      await dialog.getByLabel("Narration (optional)").fill("Sold dollars");
      await until(async () => (await dialog.getByText("Foreign Exchange Gain/Loss").count()) === 0, "a change to take the shown entry away");
      await dialog.getByRole("button", { name: "Show the entry" }).click();
      await dialog.getByRole("button", { name: "Record it" }).click();
      await expectWrites(stub, RECORD, 1, "recording the transaction", "POST");
      assert.deepEqual(sent(stub, RECORD, "POST"), { entry_date: "2026-10-05", direction: "out", amount_minor: 100000, exchange_rate: "83", counter_account_id: bank.id,
        rupees_paise: 8310000, narration: "Sold dollars" });
      await page.getByText(/Recorded on HDFC EEFC/).waitFor();
    },
  },
  {
    id: "an-ofx-file-needs-no-mapping-and-its-balance-is-shown",
    title: "Bank > Import statement: an OFX file offers no Map columns, warns of a second import in another form, and its stated balance is shown",
    async run(env) {
      const { page, stub } = env;
      const UPLOAD = /api\/banking\/statements\/upload$/;
      stub.route({ method: "GET", re: /api\/banking\/accounts/, reply: () => ok([{ id: "ba-1", bank_name: "HDFC Bank", account_no: "50100012345678", is_active: true, currency: "INR" }]) });
      stub.route({ method: "POST", re: UPLOAD, reply: () => ok({ imported: 3, duplicates_skipped: 0, verified: false, verification_gap: "This statement prints no totals of its own.",
        stated_balance: { balance_paise: 7541050, on: "2026-10-05" }, unread_rows: [], unread_note: null }) });
      await atTheBank(env);
      const open = page.getByRole("button", { name: /Import statement/ }).first();
      await until(async () => (await open.count()) > 0 && await open.isEnabled(), "Import statement to be offered", 20000);
      await open.click();
      const box = page.locator('input[type="file"][aria-label^="Statement File"]');
      await box.setInputFiles({ name: "oct.csv", mimeType: "text/csv", buffer: Buffer.from("Date,Description\n") });
      await page.getByRole("button", { name: "Map columns" }).waitFor();
      await box.setInputFiles({ name: "oct.ofx", mimeType: "application/x-ofx", buffer: Buffer.from("<OFX></OFX>") });
      await page.getByText(/names its own values, so there is nothing to map/).waitFor();
      assert.equal(await page.getByRole("button", { name: "Map columns" }).count(), 0, "an OFX file was offered a column mapping");
      await page.getByRole("button", { name: /^Import$/ }).click();
      await page.getByText(/The file says the balance was ₹75,410\.50 on 05 Oct 2026/).waitFor();
      assert.equal(stub.writesTo(UPLOAD, "POST").length, 1);
    },
  },
];
