/**
 * PART A FROM THE BOOKS SAYS WHICH PRINTED FORMS PLACED EACH LINE, AND LISTS WHAT THE FORM DOES NOT SETTLE (POST-A-657). A client's
 * Tax > Filing, an ITR-5: "Part A from the books" shows the server's sentence on where the placements come from, puts a debit balance
 * in reserves in the form's own row on the application side, and lists a line the form has no row for with the server's reason and
 * no box. A company that follows Ind AS gets the return's Ind AS parts, with the accounts it still has to place listed (POST-B-342).
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "part-a-from-the-books";

const BASIS = "Each figure is placed by the printed forms for assessment year 2026-27; the Department has published no separate instructions "
  + "for them. A figure the form does not settle is listed and placed in no box.";
const WHY = "The form has no row of this name. Which of these the balance is depends on what is owed, which the books do not record.";
const slot = (key, label, paise, path) => ({ key, label, json_path: path, amount_paise: paise, amount_rupees: paise / 100, role: "box", parts_under: null,
  lines: [{ line: key, label, amount_paise: paise }], parts: [], not_split_paise: 0, question: "", note: "", deduct: false, negative_notes: [] });
const SHEET = {
  form: "ITR-5", assessment_year: "2026-27", financial_year: "2025-26", mapping_confirmed: true, mapping_basis: BASIS, framework: "AS", status: "draft",
  balance_sheet: {
    title: "Part A-BS: balance sheet", liability_side_label: "Sources of funds", asset_side_label: "Application of funds",
    liability_slots: [slot("deferred_tax_liability", "Deferred tax liability", 1000000, "ITR.ITR5.PARTA_BS.FundSrc.DeferredTax")],
    asset_slots: [slot("accumulated_loss", "Debit balance in profit and loss account / accumulated balance", 25000000,
      "ITR.ITR5.PARTA_BS.FundApply.MiscAdjust.AccumultedLosses")],
    unplaced: [{ line: "other_long_term_liabilities", label: "Other long-term liabilities", amount_paise: 4000000, side: "liability", question: WHY }],
    checks: [], reconciliation: {},
  },
  profit_loss: { title: "Part A-P&L: profit and loss account", slots: [], unplaced: [], checks: [], reconciliation: {} },
  depreciation: null, tie_out: { ok: true, difference_paise: 0, lines_misplaced: 0, checks: [] }, gaps: [],
};


const LEASE = "The form has no row for lease liabilities. It is listed here for the CA and placed in no box.";
const IND_AS_SHEET = {
  ...SHEET, form: "ITR-6", framework: "Ind AS (Schedule III, Division II)", gaps: ["1 account is not placed on a line of Division II yet."],
  balance_sheet: {
    ...SHEET.balance_sheet, title: "Part A-BS - Ind AS: balance sheet", liability_side_label: "Equity and liabilities", asset_side_label: "Assets",
    asset_slots: [slot("ppe", "Property, plant and equipment", 60000000, "ITR.ITR6.PARTA_BSIndAS.Assets.PPE")], liability_slots: [],
    unplaced: [{ line: "current_lease_liabilities", label: "Lease liabilities", amount_paise: 4000000, side: "liability", question: LEASE }],
  },
  profit_loss: { ...SHEET.profit_loss, title: "Part A-P&L - Ind AS", unplaced: [
    { line: "exceptional_items", label: "Exceptional items", amount_paise: 2500000, side: "expense", question: "The form has no row for exceptional items." }] },
};

export const scenarios = [
  {
    id: "part-a-of-an-ind-as-company-is-the-ind-as-parts",
    title: "Part A of an ITR-6 for a company that follows Ind AS: its own parts, and what the form has no row for",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
      stub.route({ method: "GET", re: /api\/itr\/filings\/itr-b6\/books-schedules$/, reply: () => ok(IND_AS_SHEET) });
      stub.setTable("itr_filings", [{
        id: "itr-b6", client_id: CLIENT_ROW.id, itr_form: "ITR-6", financial_year: "2025-26", assessment_year: "2026-27", status: "draft",
        acknowledgement_number: null, filing_date: null, created_at: "2026-10-01T00:00:00Z", return_type: "original",
        original_acknowledgement_number: null, original_filing_date: null, computation_snapshot_id: null }]);
      await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /ITR-6/ }).first().click();
      await page.getByRole("button", { name: "Part A from the books", exact: true }).click();
      await page.getByText("Statements: Ind AS (Schedule III, Division II).", { exact: false }).waitFor();
      await page.getByText("1 account is not placed on a line of Division II yet.").waitFor();
      assert.match(await page.getByRole("row", { name: /Lease liabilities/ }).innerText(), /no row for lease liabilities/);
      assert.match(await page.getByRole("row", { name: /Exceptional items/ }).innerText(), /no row for exceptional items/);
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.equal(wide, 0, "the page scrolls sideways");
    },
  },
  {
    id: "part-a-says-where-the-placements-come-from-and-lists-what-is-open",
    title: "Part A from the books: the basis sentence, a debit balance in its own row, and an open line with its reason and no box",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
      stub.route({ method: "GET", re: /api\/itr\/filings\/itr-b1\/books-schedules$/, reply: () => ok(SHEET) });
      stub.setTable("itr_filings", [{
        id: "itr-b1", client_id: CLIENT_ROW.id, itr_form: "ITR-5", financial_year: "2025-26", assessment_year: "2026-27", status: "draft",
        acknowledgement_number: null, filing_date: null, created_at: "2026-10-01T00:00:00Z", return_type: "original",
        original_acknowledgement_number: null, original_filing_date: null, computation_snapshot_id: null }]);
      await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /ITR-5/ }).first().click();
      await page.getByRole("button", { name: "Part A from the books", exact: true }).click();
      await page.getByText(BASIS, { exact: false }).waitFor();
      await page.getByText("PARTA_BS.FundApply.MiscAdjust.AccumultedLosses", { exact: true }).waitFor();
      const open = page.getByRole("row", { name: /Other long-term liabilities/ });
      assert.match(await open.innerText(), /The form has no row of this name/);
      assert.equal(await page.getByText("Key by hand", { exact: false }).count(), 0, "a line with no placement is told to be keyed somewhere");
    },
  },
];
