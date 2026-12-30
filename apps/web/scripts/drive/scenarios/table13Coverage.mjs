/**
 * GSTR-1's TABLE 13 SAYS WHAT IT DECLARES AND WHAT IT DOES NOT, DRIVEN IN A BROWSER (POST-A-415).
 *
 * The from-books reply carries `table_13_coverage`: the natures the build looks for, the ones the product issues no document of, and an answer each about the period's delivery challans and about its
 * reverse-charge self-invoices and payment vouchers. On a client's GST > GSTR-1 > Compute from Books, against a stubbed server, in Chromium:
 *
 *   1. a challan no row of the form names is asked about under its own heading, in the server's words, and the self-invoice that is in the table is said in the standing note;
 *   2. challans that are all in the table ask nothing: the sentence is inside the standing note;
 *   3. registers that could not be read say so, each under its own heading (never a zero);
 *   4. a client with none sees the settled zeros in the standing note, and no heading asking about either;
 *   5. a server that sent nothing (an older one) draws no heading, because the screen makes no sentence up.
 *
 * The sentences are the server's, word for word (tests/test_gstr1_table_13_says_what_it_did_not_look_at.py reads the constants below out of this file and compares them with what the rule produces).
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { ok } from "../stub.mjs";

export const group = "table-thirteen-coverage";

const GSTIN_OF_THE_CLIENT = "27AAACA1234A1ZK";
const STANDING_HEADING = "Table 13 — what this build looked at";
const CHALLAN_HEADING = "Delivery challans and Table 13";
const VOUCHER_HEADING = "Self-invoices, vouchers and Table 13";

// Each is the whole block as the server sends it, on one line so the server's test can read it back.
const MIXED = {"declared_natures": ["Invoices for outward supply", "Invoices for inward supply from unregistered person", "Debit Note", "Credit Note", "Receipt Voucher", "Payment Voucher", "Refund Voucher", "Delivery Challan for job work", "Delivery Challan for supply on approval", "Delivery Challan in case of liquid gas", "Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11)"], "not_read_natures": ["Revised Invoice"], "note": "This build looks for 11 natures of document for Table 13: Invoices for outward supply; Invoices for inward supply from unregistered person; Debit Note; Credit Note; Receipt Voucher; Payment Voucher; Refund Voucher; Delivery Challan for job work; Delivery Challan for supply on approval; Delivery Challan in case of liquid gas; Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11). It does not look for the other 1 nature the form lists: Revised Invoice. The product issues no such document, so it holds no numbers for it. Any this client issued in the period is not in this return and is for the CA to add on the portal.", "challans": {"read": true, "count": 3, "by_reason": [{"reason": "job_work", "label": "Job work (Rule 55(1)(b), Rule 45, s.143)", "count": 2}, {"reason": "supply_invoice_to_follow", "label": "Supply \u2014 tax invoice to follow delivery (Rule 55(4))", "count": 1}], "not_declared": 1, "needs_answer": true, "note": "2 delivery challans issued in this period are in Table 13: 2 under \"Delivery Challan for job work\". 1 delivery challan issued in this period is not in Table 13: 1 for Supply \u2014 tax invoice to follow delivery (Rule 55(4)). The form's four challan rows are for job work, supply on approval, liquid gas and movement other than by way of supply, and none of them names this. Which row it goes in, if any, is for the CA to settle against the form."}, "vouchers": {"read": true, "count": 1, "needs_answer": false, "note": "Also in Table 13: 1 self-invoice under \"Invoices for inward supply from unregistered person\"."}};
const PLACED = {"declared_natures": ["Invoices for outward supply", "Invoices for inward supply from unregistered person", "Debit Note", "Credit Note", "Receipt Voucher", "Payment Voucher", "Refund Voucher", "Delivery Challan for job work", "Delivery Challan for supply on approval", "Delivery Challan in case of liquid gas", "Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11)"], "not_read_natures": ["Revised Invoice"], "note": "This build looks for 11 natures of document for Table 13: Invoices for outward supply; Invoices for inward supply from unregistered person; Debit Note; Credit Note; Receipt Voucher; Payment Voucher; Refund Voucher; Delivery Challan for job work; Delivery Challan for supply on approval; Delivery Challan in case of liquid gas; Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11). It does not look for the other 1 nature the form lists: Revised Invoice. The product issues no such document, so it holds no numbers for it. Any this client issued in the period is not in this return and is for the CA to add on the portal.", "challans": {"read": true, "count": 2, "by_reason": [{"reason": "job_work", "label": "Job work (Rule 55(1)(b), Rule 45, s.143)", "count": 2}], "not_declared": 0, "needs_answer": false, "note": "2 delivery challans issued in this period are in Table 13: 2 under \"Delivery Challan for job work\"."}, "vouchers": {"read": true, "count": 0, "needs_answer": false, "note": "The books record no self-invoice, payment voucher, receipt voucher or refund voucher issued in this period."}};
const UNREAD = {"declared_natures": ["Invoices for outward supply", "Invoices for inward supply from unregistered person", "Debit Note", "Credit Note", "Receipt Voucher", "Payment Voucher", "Refund Voucher", "Delivery Challan for job work", "Delivery Challan for supply on approval", "Delivery Challan in case of liquid gas", "Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11)"], "not_read_natures": ["Revised Invoice"], "note": "This build looks for 11 natures of document for Table 13: Invoices for outward supply; Invoices for inward supply from unregistered person; Debit Note; Credit Note; Receipt Voucher; Payment Voucher; Refund Voucher; Delivery Challan for job work; Delivery Challan for supply on approval; Delivery Challan in case of liquid gas; Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11). It does not look for the other 1 nature the form lists: Revised Invoice. The product issues no such document, so it holds no numbers for it. Any this client issued in the period is not in this return and is for the CA to add on the portal.", "challans": {"read": false, "count": null, "by_reason": [], "not_declared": null, "needs_answer": true, "note": "The delivery challans issued in this period could not be read, so whether any of them is missing from Table 13 is not known."}, "vouchers": {"read": false, "count": null, "needs_answer": true, "note": "The self-invoices and vouchers issued in this period could not be read, so whether any of them is missing from Table 13 is not known."}};
const NONE = {"declared_natures": ["Invoices for outward supply", "Invoices for inward supply from unregistered person", "Debit Note", "Credit Note", "Receipt Voucher", "Payment Voucher", "Refund Voucher", "Delivery Challan for job work", "Delivery Challan for supply on approval", "Delivery Challan in case of liquid gas", "Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11)"], "not_read_natures": ["Revised Invoice"], "note": "This build looks for 11 natures of document for Table 13: Invoices for outward supply; Invoices for inward supply from unregistered person; Debit Note; Credit Note; Receipt Voucher; Payment Voucher; Refund Voucher; Delivery Challan for job work; Delivery Challan for supply on approval; Delivery Challan in case of liquid gas; Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11). It does not look for the other 1 nature the form lists: Revised Invoice. The product issues no such document, so it holds no numbers for it. Any this client issued in the period is not in this return and is for the CA to add on the portal.", "challans": {"read": true, "count": 0, "by_reason": [], "not_declared": 0, "needs_answer": false, "note": "The books record no delivery challan issued in this period. Drafts are not counted."}, "vouchers": {"read": true, "count": 0, "needs_answer": false, "note": "The books record no self-invoice, payment voucher, receipt voucher or refund voucher issued in this period."}};

// The route's whole answer, as the builder writes it: the screen reads every key the route says it answers.
const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const RESULT = {
  ...GST_ANSWERS.gstr1_from_books, table_13_coverage: undefined,
  payload: {}, summary: {}, invoice_count: 3, taxable_total_paise: 1000000, tax_total_paise: 180000, total_igst_paise: 0, total_cgst_paise: 90000, total_sgst_paise: 90000, total_cess_paise: 0,
  validation_errors: [], validation_warnings: [], payload_gaps: [], reconciliation: { ...GST_ANSWERS.gstr1_from_books.reconciliation, reconciled: true, net_output_gst: { books_paise: 180000, ledger_paise: 180000, difference_paise: 0 } },
};

/** The client's GST tab with the GSTR-1 compute dialog open, the stub answering the compute with `result`. */
async function computeWith(env, result) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: [], gstr3b: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
    registration_types: [{ value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, other_return_form: null }],
    composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
    { id: null, gstin: GSTIN_OF_THE_CLIENT, state_code: "27", registration_type: "regular", filing_frequency: "monthly", is_primary: true, trade_name: null,
      effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false }]) });
  stub.route({ method: "POST", re: /api\/gst\/gstr1\/from-books$/, reply: (_req, raw) => ok({ ...result, period: JSON.parse(raw).period, gstin: GSTIN_OF_THE_CLIENT }) });
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GSTR-1", exact: true }).click();
  await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();
  await page.getByLabel("GSTR-1 return period to compute (MMYYYY)", { exact: true }).fill("092026");
  await page.getByRole("button", { name: "Compute", exact: true }).click();
  await page.getByRole("button", { name: "Save as Draft", exact: true }).waitFor({ timeout: 4000 });
}

/** A callout by its heading: the `<div>` that holds the `<h4>` carrying it. */
const callout = (page, heading) => page.locator("div", { has: page.locator("h4", { hasText: heading }) }).last();
const sentenceIn = async (box, sentence) => (await box.getByText(sentence, { exact: true }).count()) === 1;

export const scenarios = [
  {
    id: "a-gstr1-compute-with-a-challan-no-row-names-asks-about-it-and-says-the-rest-are-in",
    title: "A client's GST > GSTR-1 > Compute from Books: two job-work challans and one sent before its invoice — the question under its own heading, the self-invoice in the standing note, word for word",
    async run(env) {
      const { page } = env;
      await computeWith(env, { ...RESULT, table_13_coverage: MIXED });
      assert.equal(await page.getByRole("heading", { name: CHALLAN_HEADING }).count(), 1, "the challan question was not drawn under its heading");
      assert.equal(await page.getByRole("heading", { name: VOUCHER_HEADING }).count(), 0, "a voucher that is in the table was drawn as a question");
      assert.ok(await sentenceIn(callout(page, CHALLAN_HEADING), MIXED.challans.note), "the challan sentence is not the server's, word for word");
      const standing = callout(page, STANDING_HEADING);
      assert.ok(await sentenceIn(standing, MIXED.note), "the standing note is not the server's, word for word");
      assert.ok(await sentenceIn(standing, MIXED.vouchers.note), "the self-invoice in the table was not said");
      assert.equal(await standing.getByText(MIXED.challans.note).count(), 0, "the challan sentence was drawn twice");
    },
  },
  {
    id: "a-gstr1-compute-whose-challans-are-all-in-the-table-asks-nothing",
    title: "A client's GST > GSTR-1 > Compute from Books: every challan is in a row of the form — said in the standing note, with no heading asking about challans",
    async run(env) {
      const { page } = env;
      await computeWith(env, { ...RESULT, table_13_coverage: PLACED });
      assert.equal(await page.getByRole("heading", { name: CHALLAN_HEADING }).count(), 0, "challans that are declared were drawn as a question");
      assert.ok(await sentenceIn(callout(page, STANDING_HEADING), PLACED.challans.note), "the standing note does not say the challans are in the table");
    },
  },
  {
    id: "a-gstr1-compute-whose-registers-could-not-be-read-says-so",
    title: "A client's GST > GSTR-1 > Compute from Books: registers that could not be read are each asked about with the server's sentence and never drawn as a nil",
    async run(env) {
      const { page } = env;
      await computeWith(env, { ...RESULT, table_13_coverage: UNREAD });
      assert.ok(await sentenceIn(callout(page, CHALLAN_HEADING), UNREAD.challans.note), "the unread sentence was not drawn under the challan heading");
      assert.ok(await sentenceIn(callout(page, VOUCHER_HEADING), UNREAD.vouchers.note), "the unread sentence was not drawn under the voucher heading");
      assert.equal(await page.getByText(NONE.challans.note).count(), 0, "an unread register was drawn as 'no challan issued'");
      assert.ok(await sentenceIn(callout(page, STANDING_HEADING), UNREAD.note), "the standing note was dropped");
    },
  },
  {
    id: "a-gstr1-compute-with-no-challan-shows-the-settled-zero-inside-the-standing-note",
    title: "A client's GST > GSTR-1 > Compute from Books: none issued — the zeros are readings inside the standing note and nothing asks about them",
    async run(env) {
      const { page } = env;
      await computeWith(env, { ...RESULT, table_13_coverage: NONE });
      assert.equal(await page.getByRole("heading", { name: CHALLAN_HEADING }).count(), 0, "a settled zero was drawn as a question");
      assert.equal(await page.getByRole("heading", { name: VOUCHER_HEADING }).count(), 0, "a settled zero was drawn as a question");
      const standing = callout(page, STANDING_HEADING);
      for (const sentence of [NONE.note, NONE.challans.note, NONE.vouchers.note]) assert.ok(await sentenceIn(standing, sentence), `not in the standing note: ${sentence}`);
    },
  },
  {
    id: "a-gstr1-compute-from-a-server-that-sent-no-coverage-draws-neither-heading",
    title: "A client's GST > GSTR-1 > Compute from Books: a server that sent no coverage (an older one, or a build that was not asked for it) draws no heading — the screen makes no sentence up",
    async run(env) {
      const { page } = env;
      await computeWith(env, RESULT);
      for (const heading of [STANDING_HEADING, CHALLAN_HEADING, VOUCHER_HEADING]) {
        assert.equal(await page.getByRole("heading", { name: heading }).count(), 0, `${heading} was drawn with nothing to say`);
      }
      assert.equal(await page.getByText("does not look for").count(), 0, "a sentence about natures was drawn that the server never sent");
    },
  },
];
