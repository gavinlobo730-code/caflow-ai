/**
 * AN IRN ON A NOTE, AN E-WAY BILL ON A CHALLAN, AND MANY IRNs FROM ONE FILE (POST-A-067, POST-A-439, POST-B-117), against a stubbed server.
 *
 *   1. an issued credit note's drawer has its own IRN section: the record is prepared with the NOTE's id, number and date, and once an IRN is
 *      recorded its cancellation asks for a reason and sends it; a draft note has no such section;
 *   2. the missing-IRN list names a note by its kind and the invoice it is against, and links to the note;
 *   3. a delivery challan shows the server's verdict, its reasons and what the challan cannot tell; the record is prepared with the challan's
 *      own id, number and value, and the number the portal gave is recorded on that record;
 *   4. a file of IRNs is previewed before anything is recorded: a column the server could not name is asked for with the file's headings,
 *      only the rows that are ready are sent, no document id is sent, and each row then says what happened.
 */
import assert from "node:assert/strict";
import { pick, until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { NOTE_KINDS, openNoteDrawer } from "../flows.mjs";

export const group = "notes-challans-irn";

const IRN = "b".repeat(64);
const windowOf = (rows, limit = 20) => ok({ records: rows, returned: rows.length, has_more: false, limit, max_limit: 500 });
const section = (page) => page.getByRole("region", { name: "E-invoice (IRN)" });

const issued = { ...NOTE_KINDS[0], row: { ...NOTE_KINDS[0].row, status: "issued" } };

function noteRecords(env) {
  const state = { records: [] };
  env.stub.route({ method: "GET", re: /api\/einvoice\/records\?.*sales_credit_note_id=n9/, reply: () => windowOf(state.records) });
  return state;
}

const noteRecord = {
  id: "an-issued-credit-note-prepares-its-own-irn-record",
  title: "Credit notes > an issued note's drawer: the IRN record is prepared with the note's id, number and date",
  async run(env) {
    const { page, stub } = env;
    const state = noteRecords(env);
    stub.route({ method: "POST", re: /api\/einvoice\/records$/, reply: () => {
      state.records = [{ id: "ei-1", client_id: CLIENT_ID, invoice_number: "CN-0009", invoice_date: "2026-10-02", status: "draft", irn: null, ack_number: null }];
      return ok(state.records[0]);
    } });
    await openNoteDrawer(env, issued);
    await section(page).getByRole("button", { name: "Prepare the e-invoice record" }).click();
    await section(page).getByText(/Record prepared for CN-0009/).waitFor();
    assert.deepEqual(stub.writesTo(/api\/einvoice\/records$/).map((w) => JSON.parse(w.body)), [
      { client_id: CLIENT_ID, invoice_number: "CN-0009", invoice_date: "2026-10-02", sales_credit_note_id: "n9" }]);
    assert.equal(await section(page).getByText(/supply type/).count(), 0, "a note has no RCM supply type to show");
  },
};

const noteCancel = {
  id: "a-notes-irn-is-cancelled-with-a-reason",
  title: "Credit notes > an issued note with an IRN: recording its cancellation asks for a reason, sends it, and the note can be prepared again",
  async run(env) {
    const { page, stub } = env;
    const state = noteRecords(env);
    state.records = [{ id: "ei-1", client_id: CLIENT_ID, invoice_number: "CN-0009", invoice_date: "2026-10-02", status: "generated", irn: IRN, ack_number: "112600000001" }];
    stub.route({ method: "POST", re: /api\/einvoice\/records\/ei-1\/cancel$/, reply: (_req, raw) => {
      state.records = [{ ...state.records[0], status: "cancelled", cancellation_reason: JSON.parse(raw).cancellation_reason }];
      return ok(state.records[0]);
    } });
    await openNoteDrawer(env, issued);
    await section(page).getByRole("button", { name: "Record a cancellation" }).click();
    const send = section(page).getByRole("button", { name: "Record the cancellation" });
    assert.equal(await send.isDisabled(), true, "a cancellation with no reason can be sent");
    await section(page).getByLabel("Cancellation reason").fill("Wrong value");
    await send.click();
    await section(page).getByText("An earlier IRN is recorded as cancelled: Wrong value").waitFor();
    await section(page).getByRole("button", { name: "Prepare the e-invoice record" }).waitFor();
    assert.deepEqual(stub.writesTo(/ei-1\/cancel$/).map((w) => JSON.parse(w.body)), [{ cancellation_reason: "Wrong value" }]);
  },
};

const draftNote = {
  id: "a-draft-note-has-no-irn-section",
  title: "Credit notes > a draft's drawer: no IRN section",
  async run(env) {
    noteRecords(env);
    await openNoteDrawer(env, NOTE_KINDS[0]);
    assert.equal(await section(env.page).count(), 0);
  },
};

const row = (over) => ({
  invoice_id: null, client_id: CLIENT_ID, client_name: "Acme Traders", invoice_no: "X", invoice_date: "2026-09-20", customer_name: "Beta Stores",
  total_paise: 1_18_000_00, treatment: "regular", irn_state: "none", why_in_scope: "", turnover_unknown: false, owes_an_irn: true,
  window: { status: "within_window", days: 30, deadline: "2026-10-19", days_left: 11, applies: true }, ...over,
});

const listed = {
  id: "the-missing-irn-list-names-a-note-and-the-invoice-it-is-against",
  title: "E-invoice page: a credit note that owes an IRN is listed as one, with its invoice, and links to the note",
  async run(env) {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /einvoice\/missing-irn/, reply: () => ok({
      scope: "firm", as_of: "2026-10-08", listed_since: "2026-04-01", counts: { within_window: 1 }, caveats: [], clients_not_assessed: [],
      invoices: [row({ invoice_no: "CN-7", document_kind: "credit_note", note_id: "n7", against_invoice_no: "INV-3", note: "This note carries no GST against an invoice that did." })] }) });
    await page.goto(`${env.base}/einvoice/`, { waitUntil: "networkidle" });
    const link = page.getByRole("link", { name: "CN-7" });
    await link.waitFor();
    assert.match(await link.getAttribute("href"), /sales.*credit-notes/);
    await page.getByText("Credit note against INV-3").waitFor();
    await page.getByText("This note carries no GST against an invoice that did.").waitFor();
    // The deadline is what the list is for, so it is inside the screen at every width and not clipped off a phone's edge.
    const deadline = page.getByText("11 days left, until 19 Oct 2026");
    const box = await deadline.boundingBox();
    assert.ok(box && box.x + box.width <= page.viewportSize().width, "the deadline runs off the screen");
  },
};

const unknown = {
  id: "the-missing-irn-list-says-when-it-is-not-known-whether-one-is-needed",
  title: "E-invoice page: where the customer's GSTIN cannot be read, the invoice is listed as a question with what to record, no deadline and no claim that an IRN is owed",
  async run(env) {
    const { page, stub } = env;
    const ask = "The customer's GSTIN is recorded but is not a well-formed GSTIN. Correct the customer's GSTIN.";
    stub.route({ method: "GET", re: /einvoice\/missing-irn/, reply: () => ok({
      scope: "firm", as_of: "2026-10-08", listed_since: "2026-04-01", counts: { not_known: 1 }, caveats: [], clients_not_assessed: [],
      invoices: [row({ invoice_no: "S/8", invoice_id: "inv-8", owes_an_irn: null, why_in_scope: ask, window: { status: "not_known", days: 30, deadline: null, days_left: null, applies: null } })] }) });
    await page.goto(`${env.base}/einvoice/`, { waitUntil: "networkidle" });
    await page.getByRole("heading", { name: "Invoices and notes with no IRN: it is not known whether they need one" }).waitFor();
    await page.getByText("Not known whether the IRP limit applies").waitFor();
    await page.getByText(ask).waitFor();
    assert.equal(await page.getByText(/days left|need an IRN and have none/).count(), 0);
  },
};

// ── the challan ──────────────────────────────────────────────────────────────

const CHALLAN = {
  id: "ch-2", document_no: "DC/26-27/0002", document_date: "2026-10-05", reason: "job_work", reason_label: "Job work", status: "draft",
  received_back_on: null, taxable_paise: 80_000_00, total_paise: 80_000_00,
  clock: { applies: false, statute: "", months: null, sent_on: null, due_back_by: null, overdue: null, days_remaining: null, gaps: [], consequence: "" },
};
const EWAY = { verdict: "required", reason: "The challan declares goods worth ₹80,000.00, which exceeds the ₹50,000 limit in Rule 138(1).", gaps: ["It does not say whether the goods are exempt."], consignment_value_paise: 80_000_00 };

const challan = {
  id: "a-challans-goods-get-their-e-way-bill-prepared-and-recorded",
  title: "Sales > Delivery Challans > a challan: the verdict is the server's, the record is prepared with the challan's id, number and value, and the portal's number is recorded on it",
  async run(env) {
    const { page, stub } = env;
    const state = { records: [] };
    stub.route({ method: "GET", re: /sales-cycle\/vocabulary/, reply: () => ok({ challan_reasons: [], goods_kinds: [], quote_kinds: [] }) });
    stub.route({ method: "GET", re: /sales-cycle\/(quotations|orders)\?/, reply: () => ok([]) });
    stub.route({ method: "GET", re: /sales-cycle\/challans\?/, reply: () => ok([CHALLAN]) });
    stub.route({ method: "GET", re: /sales-cycle\/challans\/ch-2\?/, reply: () => ok({
      challan: CHALLAN, lines: [{ description: "Castings", hsn_sac: "7325", is_service: false }], rule: "CGST Rule 55", reason_label: "Job work", particulars: [], missing: [],
      copies: [], clock: CHALLAN.clock, rule_55_5: { steps: [], gaps: [] }, itc_04: { decided: false, readings: [], refusal: "" }, eway: EWAY, ca_review_required: true }) });
    stub.route({ method: "GET", re: /\/customers/, reply: () => ok([]) });
    stub.route({ method: "GET", re: /api\/eway-bill\/records\?.*delivery_challan_id=ch-2/, reply: () => windowOf(state.records, 100) });
    stub.route({ method: "GET", re: /api\/eway-bill\/records\/ew-1\/validity/, reply: () => ok({ valid_upto: "2026-10-08", days: 2, slab_km: 200, source: "CGST Rule 138(10)", caveat: null, gap: null }) });
    stub.route({ method: "POST", re: /api\/eway-bill\/records$/, reply: () => {
      state.records = [{ id: "ew-1", status: "draft", ewb_number: null, ewb_date: null, ewb_valid_upto: null, distance_km: 320, vehicle_number: null }];
      return ok(state.records[0]);
    } });
    stub.route({ method: "POST", re: /api\/eway-bill\/records\/ew-1\/generated$/, reply: (_req, raw) => {
      state.records = [{ ...state.records[0], ...JSON.parse(raw), status: "generated" }];
      return ok(state.records[0]);
    } });
    await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Delivery Challans" }).click();
    await page.getByText(CHALLAN.document_no).first().click();
    const card = page.getByRole("region", { name: "E-way bill" });
    await card.getByText("An e-way bill is needed.").waitFor();
    await card.getByText(EWAY.reason).waitFor();
    await card.getByText(EWAY.gaps[0]).waitFor();
    await card.getByRole("button", { name: "Prepare an e-way bill" }).click();
    const form = page.getByRole("dialog");
    await form.getByLabel("Dispatch from (state)").fill("27");
    await form.getByLabel("Ship to (state)").fill("24");
    await form.getByLabel("Distance (km)").fill("320");
    await form.getByLabel("Vehicle type").selectOption("regular");
    await form.getByLabel("Transport mode").selectOption("road");
    await form.getByRole("button", { name: "Prepare record" }).click();
    await card.getByText("Prepared for 320 km.", { exact: false }).waitFor();
    const [sent] = stub.writesTo(/api\/eway-bill\/records$/).map((w) => JSON.parse(w.body));
    assert.deepEqual(sent, { client_id: CLIENT_ID, delivery_challan_id: "ch-2", invoice_number: CHALLAN.document_no, taxable_value_paise: 80_000_00, dispatch_from: "27",
      ship_to: "24", goods_description: "Goods per challan", hsn_code: "7325", distance_km: 320, vehicle_type: "regular", transport_mode: "road" });
    await card.getByRole("button", { name: "Record the number" }).click();
    await form.getByLabel("E-Way Bill number").fill("281000000001");
    await form.locator('input[aria-label="EWB date"]').fill("06/10/2026");
    await form.locator('input[aria-label="EWB date"]').blur();
    await form.getByRole("button", { name: "Record E-Way Bill" }).click();
    await card.getByText(/281000000001/).waitFor();
    await card.getByRole("button", { name: "Prepare another e-way bill" }).waitFor();
    const [number] = stub.writesTo(/ew-1\/generated$/).map((w) => JSON.parse(w.body));
    assert.deepEqual(number, { ewb_number: "281000000001", ewb_date: "2026-10-06", ewb_valid_upto: "2026-10-08" });
  },
};

// ── the import ───────────────────────────────────────────────────────────────

const READY = { irn: "a".repeat(64), ack_number: "", ack_date: "2026-10-06", qr_data: null, where: "row 2", note: null, state: "incomplete",
  sentence: "The file gives no acknowledgement number for this IRN.", document: { kind: "invoice", number: "INV-0001", date: "2026-10-05", total_paise: 1_18_000_00 } };
const STRANGER = { ...READY, irn: "c".repeat(64), where: "row 3", state: "no_document", sentence: "No issued invoice, credit note or debit note of this client gives this IRN.", document: null };

const imported = {
  id: "a-file-of-irns-is-shown-before-any-is-recorded",
  title: "E-invoice page > IRNs from a file: a column the server could not name is asked for, only the ready row is sent, and each row then says what happened",
  async run(env) {
    const { page, stub } = env;
    const headings = ["Doc", "Hash", "Reference", "When"];
    let reads = 0;
    stub.route({ method: "GET", re: /einvoice\/missing-irn/, reply: () => ok({ scope: "firm", invoices: [], counts: {}, caveats: [], clients_not_assessed: [] }) });
    stub.route({ method: "GET", re: /einvoice\/records/, reply: () => windowOf([], 100) });
    stub.route({ method: "POST", re: /einvoice\/import\/preview$/, reply: () => {
      reads++;
      return reads === 1
        ? ok({ rows: [READY, STRANGER], ready: 0, headings, columns: { ack_number: null, ack_date: 3 } })
        : ok({ rows: [{ ...READY, ack_number: "112600000001", state: "ready", sentence: "Will be recorded on the invoice." }, STRANGER], ready: 1, headings, columns: { ack_number: 2, ack_date: 3 } });
    } });
    stub.route({ method: "POST", re: /einvoice\/import$/, reply: () => ok({ recorded: 1, rows: [{ ...READY, ack_number: "112600000001", state: "recorded", sentence: "Recorded on the invoice.", recorded: "ei-1" }] }) });
    await page.goto(`${env.base}/einvoice/`, { waitUntil: "networkidle" });
    await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders");
    const panel = page.getByRole("region", { name: "IRNs from a file" });
    await panel.locator('input[type="file"]').setInputFiles({ name: "irns.csv", mimeType: "text/csv", buffer: Buffer.from("Doc,Hash,Reference,When\n") });
    await panel.getByText("Which column of this file holds the acknowledgement number?", { exact: false }).waitFor();
    assert.equal(await panel.getByRole("button", { name: /^Record / }).count(), 0, "a file with nothing ready offers to record");
    await panel.getByLabel("Acknowledgement number").selectOption({ label: "Reference" });
    await panel.getByRole("button", { name: "Read the file again" }).click();
    await panel.getByText("2 IRNs in the file · 1 ready to record · 1 to look at.").waitFor();
    assert.match(stub.writesTo(/import\/preview$/)[1].body, /name="ack_number_column"\r?\n\r?\n2/);
    assert.equal(stub.writesTo(/einvoice\/import$/).length, 0, "the preview recorded something");
    await panel.getByRole("button", { name: "Record this IRN" }).click();
    await panel.getByText("1 IRN was recorded.").waitFor();
    await until(() => stub.writesTo(/einvoice\/import$/).length === 1, "the import was not sent once");
    assert.deepEqual(JSON.parse(stub.writesTo(/einvoice\/import$/)[0].body), { client_id: CLIENT_ID,
      rows: [{ irn: "a".repeat(64), ack_number: "112600000001", ack_date: "2026-10-06", qr_data: null }] });
    await panel.getByText("2 IRNs in the file · 1 recorded now · 1 to look at.").waitFor();
    await panel.getByText("Not found (row 3)").waitFor();
  },
};

export const scenarios = [noteRecord, noteCancel, draftNote, listed, unknown, challan, imported];
