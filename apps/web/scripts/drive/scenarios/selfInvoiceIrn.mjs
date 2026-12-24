/**
 * THE IRN OF A SELF-INVOICE (POST-A-711). From 1 January 2027 a self-invoice under s.31(3)(f) is prepared through the IRP by a
 * client above the e-invoice limit (Notification 04/2026-Central Tax), and its IRN is recorded on the self-invoice's own panel.
 *
 * Driven here, end to end: Purchases > a bill's row menu > Self-invoice opens the panel on an issued self-invoice dated in
 * January 2027; "Prepare the e-invoice record" sends the document's own number and date and its id, and shows the supply type the
 * server derived; the IRN, the acknowledgement number and the acknowledgement date are typed and "Record IRN" sends them, the date
 * as the ISO day it reads (the date box is the shared one, so this is also its drive row for the date-box register); the panel then
 * shows the IRN as recorded. A self-invoice dated before 15 December 2026 shows no IRN section at all.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "self-invoice-irn";

const DOC = {
  id: "rd-1", firm_id: "f-1", client_id: CLIENT_ID, vendor_id: "v-1", kind: "self_invoice", purchase_bill_id: "pb-1",
  purchase_payment_id: null, document_no: "RCM-SI/2026-27/001", document_date: "2027-01-05", particulars_json: {},
  taxable_paise: 1_00_000_00, cgst_paise: 2_500_00, sgst_paise: 2_500_00, igst_paise: 0, cess_paise: 0, amount_paid_paise: 0,
  notes: null, created_at: "2027-01-05T10:00:00+00:00", created_by: null, deleted_at: null,
};
const BILL = { id: "pb-1", client_id: CLIENT_ID, firm_id: "f-1", vendor_id: "v-1", bill_no: "B-1", bill_date: "2027-01-05",
  status: "posted", total_paise: 1_00_000_00, net_payable_paise: 1_00_000_00, outstanding_paise: 1_00_000_00, is_reverse_charge: true,
  deleted_at: null };
const RECORDS = /api\/einvoice\/records\?.*rcm_document_id=rd-1/;
const PREPARE = /api\/einvoice\/records$/;
const RECORD_IRN = /api\/einvoice\/records\/ei-9\/irn-generated$/;
const IRN = "a".repeat(64);

function atThePanel(env, doc) {
  const { page, stub } = env;
  const state = { records: [] };
  stub.setTable("purchase_bills", [BILL]);
  stub.setTable("vendors", [{ id: "v-1", client_id: CLIENT_ID, name: "Ramesh Transport", gstin: null }]);
  stub.route({ method: "GET", re: /api\/rcm-documents\/preview\/self-invoice\?/, reply: () => ok({
    kind: "self_invoice", section: "CGST Act s.31(3)(f)", rule: "CGST Rule 46", due: true, reasons: [], gaps: [],
    vendor_registration: "unregistered", existing: doc, particulars: null }) });
  stub.route({ method: "GET", re: RECORDS, reply: () => ok({ records: state.records, returned: state.records.length, has_more: false, limit: 20, max_limit: 200 }) });
  stub.route({ method: "POST", re: PREPARE, reply: () => {
    state.records = [{ id: "ei-9", client_id: CLIENT_ID, invoice_number: doc.document_no, invoice_date: doc.document_date,
      rcm_document_id: doc.id, irp_supply_type: "RCMDOM", status: "draft", irn: null, ack_number: null, ack_date: null }];
    return ok({ ...state.records[0], ca_review_required: true, irp_type_gap: null });
  } });
  stub.route({ method: "POST", re: RECORD_IRN, reply: (_req, raw) => {
    const sent = JSON.parse(raw);
    state.records = [{ ...state.records[0], status: "generated", irn: sent.irn, ack_number: sent.ack_number, ack_date: sent.ack_date }];
    return ok(state.records[0]);
  } });
  return state;
}

async function openSelfInvoice(page) {
  await page.getByRole("button", { name: "Actions for bill B-1" }).click();
  await page.getByRole("button", { name: "Self-invoice (s.31(3)(f))" }).click();
}

const prepareAndRecord = {
  id: "a-self-invoice-from-january-gets-its-irn-recorded-on-its-own-panel",
  title: "Purchases > a bill > Self-invoice dated January 2027: the record is prepared with the document's own number, date and id, the IRN and its acknowledgement are recorded, the date sent as the ISO day",
  async run(env) {
    const { page, stub } = env;
    atThePanel(env, DOC);
    await page.goto(env.at("/purchases/"), { waitUntil: "networkidle" });
    await openSelfInvoice(page);
    const section = page.getByRole("region", { name: "E-invoice (IRN)" });
    await section.waitFor();
    await section.getByRole("button", { name: "Prepare the e-invoice record" }).click();
    await section.getByText("Record prepared under supply type").waitFor();
    const prepared = stub.writesTo(PREPARE).map((w) => JSON.parse(w.body));
    assert.equal(prepared.length, 1);
    assert.deepEqual(prepared[0], { client_id: CLIENT_ID, rcm_document_id: "rd-1", invoice_number: "RCM-SI/2026-27/001", invoice_date: "2027-01-05" });
    await section.getByPlaceholder("64-character IRN").fill(IRN);
    await section.getByLabel("Acknowledgement no.").fill("112010036563310");
    const box = page.locator("#irn-ack-date");
    // The drive's clock is pinned (8 October 2026), and an acknowledgement date cannot be after India's today.
    await box.fill("01/10/2026");
    await box.blur();
    await section.getByRole("button", { name: "Record IRN", exact: true }).click();
    await until(() => stub.writesTo(RECORD_IRN).length === 1, "the IRN was never sent");
    const sent = JSON.parse(stub.writesTo(RECORD_IRN)[0].body);
    assert.deepEqual(sent, { irn: IRN, ack_number: "112010036563310", ack_date: "2026-10-01" });
    await section.getByText("IRN recorded under supply type RCMDOM").waitFor();
  },
};

const beforeTheIrpTakesIt = {
  id: "a-self-invoice-dated-before-15-december-2026-has-no-irn-section",
  title: "Purchases > a bill > Self-invoice dated November 2026: no IRN section, because the IRP takes none before 15 December 2026",
  async run(env) {
    const { page } = env;
    atThePanel(env, { ...DOC, document_date: "2026-11-20" });
    await page.goto(env.at("/purchases/"), { waitUntil: "networkidle" });
    await openSelfInvoice(page);
    await page.getByText("Issued as").waitFor();
    assert.equal(await page.getByRole("region", { name: "E-invoice (IRN)" }).count(), 0);
  },
};

const linesInOrder = {
  id: "a-self-invoice-states-each-lines-quantity-and-unit",
  title: "Purchases > a bill > Self-invoice: each line states its quantity and the unit the bill records, in the order the server gives, and a line with no unit shows its quantity alone",
  async run(env) {
    const { page, stub } = env;
    atThePanel(env, null);
    const party = { name: "Ramesh Transport", address: "Pune", gstin: null, state_code: "27" };
    stub.route({ method: "GET", re: /api\/rcm-documents\/preview\/self-invoice\?/, reply: () => ok({
      kind: "self_invoice", section: "CGST Act s.31(3)(f)", rule: "CGST Rule 46", due: true, reasons: [], gaps: [], vendor_registration: "unregistered", existing: null,
      particulars: { kind: "self_invoice", section: "CGST Act s.31(3)(f)", rule: "CGST Rule 46", document_no: "RCM-SI/2026-27/001", document_date: "2026-10-01",
        supplier: party, recipient: { ...party, name: "Buyer" },
        lines: [{ description: "Cashew nuts, not shelled", hsn_sac: "0801", quantity: "12.5", unit: "KGS", taxable_paise: 100000 },
          { description: "Loading", hsn_sac: "996719", quantity: "1", unit: null, taxable_paise: 5000 }],
        taxable_paise: 105000, amount_paid_paise: 0, taxes: [{ head: "CGST", amount_paise: 2625 }, { head: "SGST", amount_paise: 2625 }], total_tax_paise: 5250,
        place_of_supply: ["27", "Maharashtra"], tax_payable_on_reverse_charge: true, gaps: [], caveats: [] } }) });
    await page.goto(env.at("/purchases/"), { waitUntil: "networkidle" });
    await openSelfInvoice(page);
    const rows = page.getByRole("row").filter({ hasText: /Cashew|Loading/ });
    await rows.first().waitFor();
    const read = (await rows.allInnerTexts()).map((t) => t.split(/\s*\t\s*/).map((c) => c.trim()));
    assert.deepEqual(read.map((r) => r.slice(0, 3)), [["Cashew nuts, not shelled", "0801", "12.5 KGS"], ["Loading", "996719", "1"]]);
  },
};

export const scenarios = [prepareAndRecord, beforeTheIrpTakesIt, linesInOrder];
