/**
 * WHICH GST A DOCUMENT BEARS IS NEVER PICKED FOR THE PERSON (POST-A-998), driven in a browser.
 *
 * A note, a quotation, an order and a challan each had a box, "Interstate (IGST)", that started unticked, and an unticked box was saved as CGST and SGST whatever the two States
 * were. The screen asks the server now (`GET /api/tax-heads`, the function the document is saved by), shows what it answered and why, and sends nothing unless the person says
 * otherwise. Where a State is not on record it says whose to record. Against a stubbed server, in Chromium.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { expectWrites, pick, until } from "../kit.mjs";
import { CLIENT_ID, CUSTOMER, VENDOR } from "../fixtures.mjs";

export const group = "tax-heads";

const AT = /\/api\/tax-heads\?/;
const IGST = { inter_state: true, said: "IGST Act section 7: this client is in State 27 and the place of supply is State 29, so the tax is IGST.", by: "states" };
const NOT_KNOWN = { inter_state: null, by: "nobody",
  said: "No State is recorded for the customer, so whether the tax is IGST, or CGST with SGST, is not known (IGST Act sections 7 and 8). Record the State or the GSTIN of the customer first." };
const NOTE = /\/api\/credit-notes\/$/;
const sent = (stub, re) => JSON.parse(stub.writesTo(re, "POST")[0].body);

/** A new credit note to the customer, with one taxed line. */
async function aNote(env, answer) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: AT, reply: typeof answer === "function" ? answer : () => ok(answer) });
  stub.route({ method: "POST", re: NOTE, reply: () => ok({ id: "note-new" }) });
  await page.goto(env.at("/sales/credit-notes/new/edit/"), { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Customer"]'), CUSTOMER.name);
  await pick(page, page.locator('button[aria-label="Line 1 product or service"]'), "Consulting");
  await page.getByLabel("Line 1 rate", { exact: true }).fill("1000");
  await page.getByLabel("Reason").fill("Goods sent back");
}

export const scenarios = [
  {
    id: "a-note-to-a-customer-in-another-state-is-in-igst-without-anybody-ticking-anything",
    title: "a credit note to a customer in another State shows IGST with the reason, and sends no answer of the screen's own",
    async run(env) {
      const { page, stub } = env;
      await aNote(env, IGST);
      const box = page.getByLabel("Which GST");
      await until(async () => (await box.locator("option").first().textContent()) === "By the two States: IGST", "the box to say what the two States answer");
      await page.getByText(IGST.said, { exact: false }).waitFor();
      assert.equal(await page.getByText("IGST", { exact: true }).count() > 0, true, "the totals are not in IGST");
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, NOTE, 1, "saving the note", "POST");
      assert.equal("is_interstate" in sent(stub, NOTE), false, "the screen sent an answer nobody gave");
    },
  },
  {
    id: "a-note-to-a-customer-with-no-state-says-whose-to-record-and-takes-the-persons-word",
    title: "with no State on record the box says it is not known and whose to record, nothing is picked, and what the person picks is sent",
    async run(env) {
      const { page, stub } = env;
      await aNote(env, NOT_KNOWN);
      const box = page.getByLabel("Which GST");
      await until(async () => (await box.locator("option").first().textContent()) === "Not known yet", "the box to say it is not known");
      assert.equal(await box.inputValue(), "", "an answer was picked for the person");
      await page.getByText("Record the State or the GSTIN of the customer first", { exact: false }).waitFor();
      await page.getByText("Which GST applies is not known yet.", { exact: false }).waitFor();
      await box.selectOption("igst");
      await page.getByText("You chose: IGST.").waitFor();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, NOTE, 1, "saving the note", "POST");
      assert.equal(sent(stub, NOTE).is_interstate, true);
    },
  },
  {
    id: "a-note-against-an-invoice-takes-the-invoices-gst-and-the-box-cannot-be-changed",
    title: "a note against an invoice is in the invoice's own tax: the box says so and is shut",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("client_sales_invoices", [{ id: "inv-1", invoice_no: "S/9", invoice_date: "2026-09-01", customer_id: CUSTOMER.id, client_id: CLIENT_ID, status: "issued",
        total_paise: 1_180_000, outstanding_paise: 1_180_000, paid_paise: 0, credited_paise: 0, debit_note_paise: 0, txn_currency: "INR", is_interstate: true, customers: { name: CUSTOMER.name } }]);
      await aNote(env, (_req, _body, url) => ok(url.searchParams.get("document_id") === "inv-1"
        ? { inter_state: true, said: "The invoice it corrects is in IGST, so this is too (CGST Act section 34).", by: "document" } : { ...IGST, inter_state: false, said: "Both are in State 27." }));
      const box = page.getByLabel("Which GST");
      await box.selectOption("cgst-sgst");
      await pick(page, page.getByRole("button", { name: "Against invoice", exact: true }), "S/9");
      await until(async () => await box.isDisabled(), "the box to shut");
      assert.equal(await box.locator("option").first().textContent(), "As the document it corrects: IGST");
      await page.getByText("The invoice it corrects is in IGST", { exact: false }).waitFor();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, NOTE, 1, "saving the note", "POST");
      assert.equal("is_interstate" in sent(stub, NOTE), false, "a choice made before the invoice was picked was still sent");
    },
  },
  {
    id: "a-bill-says-which-gst-it-bears-in-the-servers-words",
    title: "the purchase bill shows the server's sentence under the totals, and IGST where the supplier is in another State",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: AT, reply: () => ok({ ...IGST, said: "IGST Act section 7: the supplier is in State 29 and this client in State 27, so the tax is IGST." }) });
      await page.goto(env.at("/purchases/bills/new/edit/"), { waitUntil: "networkidle" });
      await page.getByText("Pick a vendor to see CGST and SGST, or IGST.").waitFor();
      await pick(page, page.locator('button[aria-label="Vendor"]'), VENDOR.name);
      await page.getByText("the supplier is in State 29 and this client in State 27", { exact: false }).waitFor();
      assert.equal(await page.getByText("IGST", { exact: true }).count() > 0, true, "the totals are not in IGST");
      assert.equal(await page.getByText("SGST", { exact: true }).count(), 0, "State tax is shown on a bill from another State");
    },
  },
];
