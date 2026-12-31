/**
 * A CREDIT OR A DEBIT NOTE IS IN THE CURRENCY OF THE INVOICE OR BILL IT CORRECTS (POST-A-585).
 *
 * On each of the four note editors: picking a document billed in dollars makes the note a dollar note, empties a rate already typed in rupees and says so, asks how the books
 * take it (Accounting Standard 11 leaves it open, so nothing is picked for a client that has never answered) and sends the answer with the amounts in cents. A yen note is
 * kept in whole yen. What of the note is more than the document owes is said to stay as the party's credit; it used to be called a refusal. On an issued note's own page what
 * is left of it is put against another document in one dialog. And the bank's "settle several" asks for dollars and sends no rate: it sent the line's rupees as dollars.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, pick, until } from "../kit.mjs";
import { CLIENT_ID, CUSTOMER, VENDOR } from "../fixtures.mjs";
import { atTheEntry } from "./bankDialogs.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "note-currency";

const SALE = {
  id: "inv-usd", invoice_no: "EXP/7", invoice_date: "2026-09-01", customer_id: CUSTOMER.id, client_id: CLIENT_ID, status: "issued", total_paise: 8300000, outstanding_paise: 830000,
  paid_paise: 7470000, credited_paise: 0, debit_note_paise: 0, txn_currency: "USD", txn_total: 100000, txn_outstanding: 10000, exchange_rate: "83", is_interstate: false,
  service_catalogue: null, customers: { name: CUSTOMER.name },
};
const PURCHASE = {
  id: "bill-usd", bill_no: "GS/77", our_reference: null, bill_date: "2026-09-01", vendor_id: VENDOR.id, client_id: CLIENT_ID, status: "received", total_paise: 8300000,
  net_payable_paise: 8300000, outstanding_paise: 830000, paid_paise: 7470000, debited_paise: 0, credit_note_paise: 0, txn_currency: "USD", txn_outstanding: 10000, exchange_rate: "83",
  is_interstate: false, is_reverse_charge: false, vendors: { name: VENDOR.name },
};

const question = (over = {}) => ({
  currency: "USD", minor_unit: 2, exchange_rate: "83", document_no: "EXP/7", document_open_minor: 10000, document_left_to_take_back_minor: 100000, note_date: "2026-10-08", rate_of_the_day: { rate: "84.1", source: "RBI" },
  question: "EXP/7 is billed in USD, so this note is too. Its value for GST is at the document's own rate either way. How the books take it is left open by Accounting Standard 11, so say which.",
  choices: [
    { rate_basis: "document_rate", label: "At the document's own rate, Rs 83 to 1 USD", effect: "There is no exchange gain or loss." },
    { rate_basis: "own_day_rate", label: "At the rate of the note's own day", effect: "Its difference from the document's rate is an exchange gain or loss." },
  ],
  standard: [{ paragraph: "9", words: "A foreign currency transaction should be recorded, on initial recognition in the reporting currency." }, { paragraph: "14", words: "An exchange difference results." }],
  last_answer: null, no_rate_on_record: null, ...over,
});

const NOTES = [
  { id: "sales-credit-note", kind: "credit_note", path: "/sales/credit-notes/new/edit/", party: { label: "Customer", name: CUSTOMER.name }, doc: SALE, number: "EXP/7", against: "Against invoice",
    table: "client_sales_invoices", fk: "sales_invoice_id", write: /\/api\/credit-notes\/$/, left: /stays as the customer's credit/ },
  { id: "sales-debit-note", kind: "sales_debit_note", path: "/sales/debit-notes/new/edit/", party: { label: "Customer", name: CUSTOMER.name }, doc: SALE, number: "EXP/7", against: "Against invoice",
    table: "client_sales_invoices", fk: "sales_invoice_id", write: /\/api\/sales-debit-notes\/$/, left: /and this note adds to it/ },
  { id: "purchase-debit-note", kind: "debit_note", path: "/purchases/debit-notes/new/edit/", party: { label: "Vendor", name: VENDOR.name }, doc: PURCHASE, number: "GS/77", against: "Against bill",
    table: "purchase_bills", fk: "purchase_bill_id", write: /\/api\/debit-notes\/$/, left: /stays as your credit with the supplier/ },
  { id: "purchase-credit-note", kind: "purchase_credit_note", path: "/purchases/credit-notes/new/edit/", party: { label: "Vendor", name: VENDOR.name }, doc: PURCHASE, number: "GS/77", against: "Against bill",
    table: "purchase_bills", fk: "purchase_bill_id", write: /\/api\/purchase-credit-notes\/$/, left: /and this note adds to it/ },
];

const RATE = "Line 1 rate";
const sent = (stub, re, n = 0) => JSON.parse(stub.writesTo(re, "POST")[n].body);

async function openAgainst(env, n, asked, doc = n.doc) {
  const { page, stub } = env;
  stub.setTable(n.table, [doc]);
  const AT = new RegExp(`/api/note-currency/${n.kind}\\?`);
  stub.route({ method: "GET", re: AT, reply: () => ok(asked) });
  stub.route({ method: "POST", re: n.write, reply: () => ok({ id: "note-new" }) });
  await page.goto(env.at(n.path), { waitUntil: "networkidle" });
  await pick(page, page.locator(`button[aria-label="${n.party.label}"]`), n.party.name);
  await pick(page, page.locator('button[aria-label="Line 1 product or service"]'), "Consulting");
  await page.getByLabel("Reason").fill("Goods sent back");
}

const editors = NOTES.map((n) => ({
  id: `a-${n.id}-against-a-dollar-document-is-in-dollars-and-asks-how-the-books-take-it`,
  title: `A ${n.id.replaceAll("-", " ")} against a document in dollars: the rupee rate is emptied, the question is asked, and the answer goes with the amounts in cents`,
  async run(env) {
    const { page, stub } = env;
    await openAgainst(env, n, question());
    const rate = page.getByLabel(RATE, { exact: true });
    await rate.fill("9000");
    await pick(page, page.getByRole("button", { name: n.against, exact: true }), n.number);
    await page.getByText(/The rates already typed were emptied: type them in USD/).waitFor();
    assert.equal(await rate.inputValue(), "", "a rate typed in rupees was carried into dollars");
    assert.equal(await page.getByRole("columnheader", { name: "Rate (USD)" }).count(), 1);

    const own = page.getByRole("radio", { name: /At the rate of the note's own day/ });
    const documents = page.getByRole("radio", { name: /At the document's own rate/ });
    await own.waitFor();
    assert.deepEqual([await own.isChecked(), await documents.isChecked()], [false, false], "an answer was picked for a client that has never given one");
    await rate.fill("150.25");
    await page.getByText(n.left).waitFor();
    await page.getByText(/In rupees, at the (invoice|bill)'s rate of 83/).waitFor();
    await own.check();
    const box = page.getByLabel("Rupees for 1 USD on 08 Oct 2026");
    await until(async () => (await box.inputValue()) === "84.1", "the rate on record to be put in the box");
    await box.fill("84.25");
    await page.getByText("What Accounting Standard 11 says").click();
    await page.getByText(/should be recorded, on initial recognition/).waitFor();

    stub.forgetWrites();
    await page.getByRole("button", { name: "Save Draft", exact: true }).click();
    await expectWrites(stub, n.write, 1, "one note saved");
    const body = sent(stub, n.write);
    assert.deepEqual([body[n.fk], body.rate_basis, body.books_rate, body.lines[0].rate_paise], [n.doc.id, "own_day_rate", "84.25", 15025]);
  },
}));

export const scenarios = [
  ...editors,
  {
    id: "a-yen-note-is-kept-in-whole-yen-and-starts-from-the-last-answer",
    title: "A credit note against a yen invoice takes no decimals, sends whole yen, and starts from what this client answered last time",
    async run(env) {
      const { page, stub } = env;
      const n = NOTES[0];
      const yen = { ...SALE, id: "inv-yen", invoice_no: "EXP/8", txn_currency: "JPY", txn_outstanding: 5000 };
      await openAgainst(env, n, question({ currency: "JPY", minor_unit: 0, exchange_rate: "0.55", document_no: "EXP/8", document_open_minor: 5000, document_left_to_take_back_minor: 100000, rate_of_the_day: null,
        no_rate_on_record: "No rate for JPY is on record for 08 Oct 2026, so type that day's rate if you choose it.",
        last_answer: { rate_basis: "document_rate", note_no: "CN/3", note_date: "2026-09-02" } }), yen);
      await pick(page, page.getByRole("button", { name: n.against, exact: true }), "EXP/8");
      await until(async () => page.getByRole("radio", { name: /At the document's own rate/ }).isChecked(), "the last answer to be where it starts");
      await page.getByText(/Last time, on CN\/3 of 02 Sep 2026/).waitFor();
      const rate = page.getByLabel(RATE, { exact: true });
      await rate.fill("1000.5");
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await page.waitForTimeout(300);
      assert.equal(stub.writesTo(n.write, "POST").length, 0, "half a yen was sent");
      await rate.fill("1000");
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, n.write, 1, "one note saved");
      const body = sent(stub, n.write);
      assert.deepEqual([body.rate_basis, body.books_rate, body.lines[0].rate_paise], ["document_rate", undefined, 1000]);
    },
  },
  {
    id: "the-rate-of-one-day-is-not-kept-for-another",
    title: "Changing the note's date takes the new day's rate on record, and one typed for the old day is emptied and said so",
    async run(env) {
      const { page, stub } = env;
      const n = NOTES[0];
      const on = { "2026-10-08": "84.1", "2026-10-05": "85.5" };
      await openAgainst(env, n, question());
      stub.route({ method: "GET", re: new RegExp(`/api/note-currency/${n.kind}\\?`), reply: (req) => {
        const day = new URL(req.url, "http://x").searchParams.get("note_date");
        return ok(question({ note_date: day, rate_of_the_day: on[day] ? { rate: on[day], source: "RBI" } : null, no_rate_on_record: on[day] ? null : "No rate for USD is on record for that day." }));
      } });
      await pick(page, page.getByRole("button", { name: n.against, exact: true }), n.number);
      await page.getByRole("radio", { name: /At the rate of the note's own day/ }).check();
      const box = page.getByLabel(/^Rupees for 1 USD on/);
      await until(async () => (await box.inputValue()) === "84.1", "the rate on record for the 8th");
      const date = page.locator("#sales-cn-date");
      await typeAndLeave(date, "05/10/2026");
      await until(async () => (await box.inputValue()) === "85.5", "the rate on record for the 5th, and not the 8th's");
      await box.fill("90");
      await typeAndLeave(date, "03/10/2026");
      await page.getByText(/the exchange rate you had typed for the old day was emptied/).waitFor();
      assert.equal(await box.inputValue(), "", "a rate typed for one day was kept for another");
      await page.getByLabel(RATE, { exact: true }).fill("10");
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await page.getByText(/Type the exchange rate of the note's own day/).waitFor();
      assert.equal(stub.writesTo(n.write, "POST").length, 0);
    },
  },
  {
    id: "a-note-for-more-than-the-invoice-charged-is-said-to-be-refused-and-not-to-be-a-credit",
    title: "A dollar credit note for more than the notes may still take back: the screen says so before it is issued, with the most it can be",
    async run(env) {
      const { page } = env;
      const n = NOTES[0];
      await openAgainst(env, n, question({ document_left_to_take_back_minor: 40000 }));
      await pick(page, page.getByRole("button", { name: n.against, exact: true }), n.number);
      const rate = page.getByLabel(RATE, { exact: true });
      await rate.fill("300");
      await page.getByText(n.left).waitFor();
      await rate.fill("400.01");
      await page.getByText(/It can be for \$400\.00 at most, and it is refused when you issue it/).waitFor();
      assert.equal(await page.getByText(n.left).count(), 0, "what will be refused is promised as a credit");
    },
  },
  {
    id: "a-draft-kept-before-notes-followed-their-bill-opens-in-line-with-it",
    title: "An older draft debit note on a reverse-charge bill opens with the box ticked and the supplier's total without the tax, and nothing is unsaved",
    async run(env) {
      const { page, stub } = env;
      const bill = { ...PURCHASE, id: "bill-rcm", bill_no: "GS/90", txn_currency: "INR", txn_outstanding: 0, exchange_rate: null, is_reverse_charge: true };
      stub.setTable("purchase_bills", [bill]);
      const note = {
        id: "dn-old", client_id: CLIENT_ID, debit_note_no: "DN/4", debit_note_date: "2026-10-01", vendor_id: VENDOR.id, purchase_bill_id: "bill-rcm", reason: "Overcharged", status: "draft",
        is_interstate: false, is_reverse_charge: false, taxable_amount_paise: 100000, cgst_paise: 9000, sgst_paise: 9000, igst_paise: 0, cess_paise: 0, total_gst_paise: 18000, total_paise: 118000,
        txn_currency: "INR", exchange_rate: 1, minor_unit: 2, goods_returned: null, vendors: { name: VENDOR.name },
        lines: [{ id: "l1", description: "Consulting", hsn_sac: "998313", quantity: 1, unit: "HRS", rate_paise: 100000, gst_rate_bps: 1800, service_catalogue_id: null }],
      };
      stub.setTable("debit_notes", [note]);
      stub.route({ method: "GET", re: /\/api\/debit-notes\/dn-old$/, reply: () => ok(note) });
      await page.goto(env.at("/purchases/debit-notes/dn-old/edit/"), { waitUntil: "networkidle" });
      const box = page.getByRole("checkbox", { name: /Reverse Charge/ });
      await until(async () => box.isChecked(), "the box to say what the bill says");
      await page.getByText(/still owes/).waitFor();
      assert.equal(await page.getByText(/unsaved/i).count(), 0, "a draft nobody touched is called changed");
    },
  },
  {
    id: "a-currency-that-could-not-be-read-stops-the-save-and-says-so",
    title: "The document's currency could not be read: the screen says so with a way to try again, and nothing is saved on a guess of two decimals",
    async run(env) {
      const { page, stub } = env;
      const n = NOTES[0];
      await openAgainst(env, n, question());
      stub.route({ method: "GET", re: new RegExp(`/api/note-currency/${n.kind}\\?`), ...refuse("The invoice could not be read.", 503) });
      await pick(page, page.getByRole("button", { name: n.against, exact: true }), n.number);
      const panel = page.getByRole("region", { name: "This note is in USD" });
      await panel.getByRole("button", { name: /try again|retry/i }).waitFor();
      await page.getByLabel(RATE, { exact: true }).fill("10");
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await page.getByText(/currency of the document could not be read, so its amounts cannot be/).waitFor();
      assert.equal(stub.writesTo(n.write, "POST").length, 0);
      stub.route({ method: "GET", re: new RegExp(`/api/note-currency/${n.kind}\\?`), reply: () => ok(question()) });
      await panel.getByRole("button", { name: /try again|retry/i }).click();
      await page.getByRole("radio", { name: /At the document's own rate/ }).check();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, n.write, 1, "one note saved once it could be read");
    },
  },
  {
    id: "what-is-left-of-an-issued-note-is-put-against-another-invoice",
    title: "An issued dollar credit note says what is left of it and how the books took it, and the dialog puts it against another invoice",
    async run(env) {
      const { page, stub } = env;
      const note = {
        id: "cn-1", client_id: CLIENT_ID, credit_note_no: "CN/9", credit_note_date: "2026-09-20", customer_id: CUSTOMER.id, sales_invoice_id: "inv-usd", document_no: "EXP/7", reason: "Goods sent back",
        status: "issued", is_interstate: false, taxable_amount_paise: 1245000, cgst_paise: 0, sgst_paise: 0, igst_paise: 0, cess_paise: 0, total_gst_paise: 0, total_paise: 1245000, applied_paise: 830000,
        journal_entry_id: "j9", txn_currency: "USD", exchange_rate: "83", txn_taxable: 15000, txn_total_gst: 0, txn_total: 15000, rate_basis: "own_day_rate", books_rate: "84.1", minor_unit: 2,
        left_minor: 5000, left_paise: 420500, lines: [{ id: "l1", description: "Consulting", hsn_sac: "998313", quantity: 1, unit: "HRS", rate_paise: 15000, gst_rate_bps: 0 }],
      };
      stub.setTable("credit_notes", [{ ...note, customers: { name: CUSTOMER.name }, client_sales_invoices: { invoice_no: "EXP/7" } }]);
      stub.route({ method: "GET", re: /\/api\/credit-notes\/cn-1$/, reply: () => ok(note) });
      const ADVANCE = /\/api\/foreign-advances\/credit_note\/cn-1/;
      stub.route({ method: "POST", re: new RegExp(`${ADVANCE.source}/(preview|apply)$`), reply: () => ok({ why: "EXP/10 is settled by USD 50.00.", difference_paise: 0, left_after: 0, carried_after_paise: 0, minor_unit: 2, currency: "USD" }) });
      stub.route({ method: "GET", re: new RegExp(`${ADVANCE.source}$`), reply: () => ok({ kind: "credit_note", paid_no: "CN/9", paid_on: "2026-09-20", currency: "USD", minor_unit: 2, left: 5000, carried_paise: 420500,
        documents: [{ document_id: "inv-10", document_no: "EXP/10", document_date: "2026-09-25", left: 90000, exchange_rate: "84" }] }) });
      await page.goto(env.at("/sales/?tab=credit-notes&note=cn-1"), { waitUntil: "networkidle" });
      await page.getByText("In the books at the rate of the note's own day, 84.1 to 1 USD.").waitFor();
      await page.getByText(/\$50\.00 \(₹4,205\.00 in the books\)/).waitFor();
      await page.getByText("$150.00").first().waitFor();
      await page.getByRole("button", { name: "Put it against another invoice" }).click();
      const dialog = page.getByRole("dialog", { name: "Apply CN/9" });
      await dialog.getByRole("button", { name: "All", exact: true }).click();
      await dialog.getByText("EXP/10 is settled by USD 50.00.").waitFor();
      await dialog.getByText(`To take it off again, use "Take back" on the customer's statement.`).waitFor();
      stub.forgetWrites();
      await dialog.getByRole("button", { name: "Apply", exact: true }).click();
      await expectWrites(stub, new RegExp(`${ADVANCE.source}/apply$`), 1, "one application");
      assert.deepEqual(sent(stub, new RegExp(`${ADVANCE.source}/apply$`)).allocations, [{ document_id: "inv-10", amount: 5000 }]);
      await dialog.waitFor({ state: "detached" });
    },
  },
  {
    id: "a-bank-line-that-pays-a-dollar-bill-asks-for-dollars-and-sends-no-rate",
    title: "Settling a dollar bill from the bank: how many dollars is asked and never filled in, the rate they come to stands beside the bill's own, and no rate is sent",
    async run(env) {
      const { page, stub } = env;
      const MULTI = /transactions\/e-1\/match-multi$/;
      stub.setTable("vendors", [{ ...VENDOR }]);
      stub.setTable("purchase_bills", [PURCHASE]);
      stub.route({ method: "GET", re: /\/api\/currencies$/, reply: () => ok([{ code: "USD", symbol: "$", display_name: "US Dollar", minor_unit: 2, is_active: true }]) });
      stub.route({ method: "POST", re: MULTI, reply: () => ok({ id: "e-1", match_status: "posted", purchase_payment: { id: "p-1", gap_details: [] } }) });
      await atTheEntry(env, { debit_paise: 841000, credit_paise: 0, kind: "payment", description: "FOREIGN REMITTANCE" });
      await page.getByRole("button", { name: /Split across several/ }).first().click();
      await page.getByRole("tab", { name: "Across bills" }).click();
      const dialog = page.getByRole("dialog", { name: "Settle bills" });
      await dialog.waitFor();
      await dialog.getByRole("button", { name: "Vendor" }).click();
      await page.getByRole("option", { name: new RegExp(VENDOR.name) }).click();
      await dialog.getByText(/Outstanding \$100\.00/).waitFor();
      await dialog.getByRole("checkbox", { name: "Settle GS/77" }).check();
      assert.equal(await dialog.getByLabel("Amount to settle on GS/77").inputValue(), "", "dollars nobody stated were filled in");
      await dialog.getByText("Say how much USD the bank's ₹8,410.00 paid.").waitFor();
      stub.forgetWrites();
      await dialog.getByRole("button", { name: "Confirm allocation" }).click();
      await dialog.getByRole("alert").waitFor();
      assert.equal(stub.writesTo(MULTI, "POST").length, 0, "a settlement of an amount nobody typed was sent");
      await dialog.getByLabel("Amount to settle on GS/77").fill("50");
      await dialog.getByText(/The bank took ₹8,410\.00 for \$50\.00, which is Rs 168\.2 to 1 USD\. GS\/77 is in the books at Rs 83\./).waitFor();
      await dialog.getByRole("button", { name: "All of it" }).click();
      await dialog.getByText(/for \$100\.00, which is Rs 84\.1 to 1 USD/).waitFor();
      assert.equal(await dialog.getByLabel(/Exchange rate/).count(), 0, "a rate is still asked for");
      stub.forgetWrites();
      await dialog.getByRole("button", { name: "Confirm allocation" }).click();
      await expectWrites(stub, MULTI, 1, "one settlement");
      const body = sent(stub, MULTI);
      assert.deepEqual([body.allocations, body.currency, body.exchange_rate], [[{ entity_id: "bill-usd", allocated_paise: 10000 }], "USD", undefined]);
    },
  },
];
