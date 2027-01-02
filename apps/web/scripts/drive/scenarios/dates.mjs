/**
 * Group D: a date a person types is read by one rule, in every money editor, in any browser locale and zone
 * (frontend_ux-19).
 *
 * `<input type="date">` is drawn by the browser, in the browser's locale, and nobody can type 15/03/2026 into a
 * US-locale one. `DateInput` replaced all 172 of them with a text box read by `lib/dates/typedDate`, and the
 * claim that matters, that the date a CA typed is the date the server receives, was driven once, on the journal
 * editor, by a script nobody kept. This drives the same claims on every editor of slice one, under three
 * browser contexts (en-US in Los Angeles, en-IN in Kolkata, en-GB on Kiritimati at UTC+14) with the clock pinned
 * to one instant, so a date read through the browser's own zone arithmetic is a day out in at least one of them.
 *
 * FOR EACH EDITOR, THE SAME SIX CLAIMS
 *   1. there is no native date input on the screen;
 *   2. `15/1` is 15 January of the NEXT year: the short form is read inside the financial year the field is in
 *      (FY 2026-27 at the pinned clock), and `150326` is 15/03/2026;
 *   3. `31/02/2026` is refused, in words, at the field (`aria-invalid` and a `role=alert` sentence);
 *   4. pressing Save over unreadable text sends NOTHING and says so in the form's own sentence, naming the
 *      field (`Payment date: Feb 2026 has only 28 days.`), which is a different sentence from the field's own;
 *   5. a date typed in full reaches the request body as the ISO date typed, whatever the locale or zone;
 *   (4a) the form's own sentence is withdrawn the moment the date is put right, before any Save (POST-A-381).
 *
 * The second slice (4-11-2026) added Mark as Filed (the one prompt Deadlines, a client's Compliance tab and Practice Compliance
 * share), the fee engagement and fee receipt forms, a customer receipt, the retainer, the payroll disbursement prompt, an asset's
 * purchase and disposal dates, the three Work in Progress forms, an opening invoice or bill, a Bill of Entry and the sales and
 * purchase cycle forms. Each is one row in `EDITORS`, because the claims are the same; the ones not here are listed on ledger
 * line PRE-A-015. The TDS deduction and challan forms, the advance-tax register's paid-on date and the section 140A challan's
 * deposit date were rows before it.
 *
 * A prompt may HOLD its button while the text is unreadable instead of refusing the click in a sentence (`heldWhileUnreadable`):
 * Mark as Filed does, so the claim there is a disabled button, the field's own sentence, and no write.
 */
import assert from "node:assert/strict";
import { TZ_MATRIX, choose, pick, sameTickDouble, expectWrites, until } from "../kit.mjs";
import { openBillDrawer, openInvoiceDrawer, openTdsChallanForm, openTdsDeductionFormOnASection } from "../flows.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID, CLIENT_ROW, CUSTOMER, ITEM, PAYROLL_RUN, VENDOR, billRow, invoiceDetail, invoiceRow } from "../fixtures.mjs";
import { openPayBack } from "./creditsHeld.mjs";
import { atTheEntry } from "./bankDialogs.mjs";
import { openClaimsTab } from "./expenseClaims.mjs";
import { leaveSetup, openLeaveTab } from "./leaveRecord.mjs";
import { openNotBilled, openTheDelivery } from "./goodsNotBilled.mjs";
import { openIt as openLoanSchedule } from "./loanSchedule.mjs";
import { atTheDesk, deskRow } from "./returnsDesk.mjs";
import { openLastDay } from "./assignmentTerm.mjs";
import { openAsk, openGive } from "./clientRequest.mjs";
import { openGiveATeam } from "./staffTeams.mjs";
import { openDistributor } from "../distributor.mjs";
import { openDeducted } from "../gstDeducted.mjs";
import { openVisitorsFiling } from "../gstr5.mjs";
import fs from "node:fs";

/** The GST routes' whole answers, written from the builders by apps/api/scripts/write_drive_gst_answers.py and held to them by
 *  apps/api/tests/test_the_drives_gst_answers_have_the_routes_shape.py (POST-A-396): an opener overrides the period and the GSTIN and nothing else. */
const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));

export const group = "dates";

/** The sentence the drive's own refusal carries (POST-A-650): a screen that shows it said what the server said. */
export const DRIVE_REFUSAL = "The server refused this save on purpose, for the nightly walk.";

const FEB_SENTENCE = "Feb 2026 has only 28 days.";

/** Type into a date box the way a person does, and leave it: the value is committed on blur. */
/** Tab out of a box. Where nothing on the page can take the keyboard next, a person's Tab goes on to the browser's own bar and the box is
 *  left; Firefox under automation has no such place and keeps the keyboard in the box, so the box is told it was left. */
export async function tabOut(box) {
  await box.press("Tab");
  if (await box.evaluate((el) => el.isConnected && el === document.activeElement)) await box.blur();
}

export async function typeAndLeave(box, text) {
  await box.fill("");
  await box.pressSequentially(text);
  await tabOut(box);
  // A committed date can make its parent work out another field (an invoice date re-derives the due date and
  // asks the server for the next number), and that lands after the blur. Typing into the next box before it
  // has landed races it: the derived value is written over, or under, what is being typed. A person is slower
  // than the answer; the script is not, so it waits for the page to go quiet.
  await box.page().waitForLoadState("networkidle");
  await box.page().waitForTimeout(150);
}

// ── how each editor is opened and made otherwise valid ─────────────────────────────────────────────────

async function openJournal(env) {
  env.stub.route({ method: "POST", re: /accounting\/journal$/, reply: () => ok({ id: "j-1" }) });
  const { page } = env;
  await page.goto(env.at("/accounting/journal/new/edit/"), { waitUntil: "networkidle" });
  await page.waitForSelector("#je-narration");
  await page.fill("#je-narration", "Being cash sale");
  await pick(page, page.locator("#je-account-l0"), "Cash in Hand");
  await page.locator('input[aria-label="Debit"]').first().fill("125000");
  await pick(page, page.locator("#je-account-l1"), "Sales");
}

export async function openInvoice(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /next-number/, reply: () => ok({ suggested_number: "INV-0001", series_head: "INV-" }) });
  stub.route({ method: "POST", re: /sales-invoices\/$/, reply: () => ok({ id: "inv-1", invoice_no: "INV-0001" }) });
  await page.goto(env.at("/sales/invoices/new/edit/"), { waitUntil: "networkidle" });
  await page.click('button:has-text("Select customer")');
  await page.locator("[role=listbox] [role=option]", { hasText: "Beta Stores" }).first().click();
  await page.click('button[aria-label="Line 1 product or service"]');
  await page.locator("[role=listbox] [role=option]", { hasText: "Consulting" }).first().click();
}

export async function openBill(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /purchase-bills\/$/, reply: () => ok({ id: "b-new" }) });
  await page.goto(env.at("/purchases/bills/new/edit/"), { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Vendor"]'), "Gamma Supplies");
  await page.fill('input[placeholder="INV-001"]', "GS/2026/114");
  await pick(page, page.locator('button[aria-label="Line 1 product or service"]'), "Consulting");
}

/** What the server previews for a payee under section 195 (`ServerTdsPreview`): it is what makes the bill editor draw its Form 15CA / 15CB block. */
const TDS_195_PREVIEW = {
  taxable_amount_paise: 100000, total_paise: 118000, total_gst_paise: 18000, tds_paise: 20800, tds_rate_bps: 2000, tds_section: "195", tds_surcharge_paise: 0, tds_cess_paise: 800,
  tds_nature_of_income: "Fees for technical services", tds_basis: "Part II of the First Schedule", tds_citation: "s.195", tds_shortfall_paise: 0, net_payable_paise: 97200,
  txn_currency: "INR", txn_total: 1180, txn_net_payable: 972 };

/** The purchase bill editor for a payee the server previews under section 195 (a payment to a non-resident), which is when it asks for Form 15CA, Form 15CB and the day the first was
 *  filed: the TDS preview is stubbed in the server's shape (`ServerTdsPreview`), the 15CA section is drawn and the bill is otherwise filled as `openBill` fills it. */
async function openBill15ca(env) {
  const { page, stub } = env;
  stub.setTable("vendors", [{ ...VENDOR, tds_applicable: true, tds_section: "195", tds_rate_bps: 2000 }]);
  stub.route({ method: "POST", re: /purchase-bills\/tds-preview/, reply: () => ok(TDS_195_PREVIEW) });
  await openBill(env);
  await page.getByLabel("Line 1 rate", { exact: true }).fill("1000");
  await page.locator("#bill-15ca-date").waitFor({ timeout: 10000 });
}

/** The sales invoice editor on a zero-rated supply, which is when it draws the shipping bill block (GSTR-1 Table 6A, an export's refund evidence): customer and product chosen as `openInvoice`
 *  does, the supply type set to Zero-rated. */
async function openExportInvoice(env) {
  const { page } = env;
  await openInvoice(env);
  await page.locator("#inv-supply-type").selectOption("zero_rated");
  await page.locator("#inv-sb-date").waitFor({ timeout: 10000 });
}

/** A client's Purchases > Vendors with "Add Vendor" open on a non-resident supplier whose no-PE declaration is ticked, so the declaration's date box is on the form. */
async function openVendorDeclaration(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/vendors\/$/, reply: () => ok({ id: "v-new" }) });
  await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Vendor" }).first().click();
  await page.getByLabel("Name", { exact: true }).fill("Acme GmbH");
  await page.locator("#residential-status").selectOption("non_resident");
  await page.getByLabel("No-PE declaration on file").check();
  await page.locator("#no-pe-on").waitFor({ timeout: 10000 });
}
/** A client's Purchases > Vendors with "Add Vendor" open: the day the supplier's GST registration ended is always on the form (POST-B-109). */
async function openVendorGstEnded(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/vendors\/$/, reply: () => ok({ id: "v-new" }) });
  await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Vendor" }).first().click();
  await page.getByLabel("Name", { exact: true }).fill("Acme Services");
  await page.locator("#gst-registration-ended-on").waitFor({ timeout: 10000 });
}
/** A new customer's or supplier's form, where the day its opening balance is as at is always on it (POST-A-998). */
const openPartyOpening = (add, tab, write) => async (env) => {
  const { page, stub } = env;
  stub.route({ method: "POST", re: write, reply: () => ok({ id: "p-new", name: "Gamma Traders" }) });
  await page.goto(env.at(tab), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: add }).first().click();
  await page.getByLabel("Name", { exact: true }).fill("Gamma Traders");
};
/** A client's Purchases with the self-invoice panel of a listed bill open, and the day it is issued on it (POST-B-109). */
async function openSelfInvoiceDate(env) {
  const { page, stub } = env;
  const clock = { received_on: "2026-07-01", basis: "bill_date", state: "in_time", last_day: "2026-07-31", days: 9, says: "To be issued by 31 Jul 2026, 9 days left.", stands_in: null };
  stub.route({ method: "GET", re: /api\/rcm-documents\/self-invoices-to-issue/, reply: () => ok({
    to_issue: [{ ...clock, bill_id: "rcm-b1", bill_no: "GTA/9", vendor_id: "v1", supplier: "Sharma Transport", bill_date: "2026-07-01", tax_paise: 50000 }],
    not_decided: [], counts: { in_time: 1 }, as_of: "2026-07-22", rests_on_it: "The credit rests on it." }) });
  stub.route({ method: "GET", re: /api\/rcm-documents\/preview\/self-invoice/, reply: () => ok({
    kind: "self_invoice", section: "CGST Act s.31(3)(f)", rule: "CGST Rule 46", due: true, reasons: [], gaps: [], vendor_registration: "unregistered", existing: null, clock,
    particulars: { kind: "self_invoice", document_no: "RCM-SI/001", document_date: "", supplier: { name: "Sharma Transport", address: null, gstin: null },
      recipient: { name: "Demo", address: null, gstin: null }, lines: [], taxes: [], taxable_paise: 1000000, total_tax_paise: 50000, amount_paid_paise: 0,
      place_of_supply: [null, null], gaps: [], caveats: [] } }) });
  stub.route({ method: "POST", re: /api\/rcm-documents$/, reply: () => ok({ id: "doc-1" }) });
  await page.goto(env.at("/purchases/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Open self-invoice" }).click();
  await page.locator("#rcm-document-date").waitFor({ timeout: 10000 });
}
/** A client's Purchases > Vendors with "Add Vendor" open and "PAN found inoperative" ticked, so the day it was found so is on the form (POST-A-408). */
async function openVendorPanInoperative(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/vendors\/$/, reply: () => ok({ id: "v-new" }) });
  await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Vendor" }).first().click();
  await page.getByLabel("Name", { exact: true }).fill("Acme Services");
  await page.getByLabel(/PAN found inoperative on the portal/).check();
  await page.locator("#pan-inoperative-from").waitFor({ timeout: 10000 });
}
/** The vendor form's card (the heading is "New Vendor"), so its Save is not mistaken for the toolbar's or the empty state's Add Vendor. */
const vendorForm = (page) => page.locator("div.bg-white.rounded-xl.border").filter({ has: page.getByRole("heading", { name: "New Vendor" }) });

// ── the four edit screens that hold a date on file (POST-A-388) ────────────────────────────────────────

/** An ISSUED export invoice opened to edit, with its shipping bill on file: the soft fields of an issued invoice are the ones left editable, and the shipping bill is the one that exists only
 *  after the goods have left, so this is where it is recorded and corrected. */
async function openIssuedExportInvoice(env) {
  const { page, stub } = env;
  const detail = { ...invoiceDetail("issued", "inv-9"), supply_type: "zero_rated", invoice_type: "Regular", shipping_bill_no: "SB-0042", shipping_bill_date: "2026-07-15", port_code: "INMAA" };
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok(detail) });
  stub.route({ method: "PATCH", re: /sales-invoices\/inv-9$/, reply: () => ok({ id: "inv-9" }) });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.locator("#inv-sb-date").waitFor({ timeout: 10000 });
}

/** A draft purchase bill from a payee the server previews under section 195, opened to edit, with the day Form 15CA was filed on file. */
async function openBillWith15caOnFile(env) {
  const { page, stub } = env;
  stub.setTable("vendors", [{ ...VENDOR, tds_applicable: true, tds_section: "195", tds_rate_bps: 2000 }]);
  stub.route({ method: "POST", re: /purchase-bills\/tds-preview/, reply: () => ok(TDS_195_PREVIEW) });
  const bill = { ...billRow("draft", "b9"), form_15ca_ack_no: "ACK-0042", form_15ca_filed_on: "2026-07-15", form_15cb_udin: null };
  stub.route({ method: "GET", re: /purchase-bills\/b9$/, reply: () => ok(bill) });
  stub.route({ method: "PATCH", re: /purchase-bills\/b9$/, reply: () => ok({ id: "b9" }) });
  await page.goto(env.at("/purchases/bills/b9/edit/"), { waitUntil: "networkidle" });
  await page.locator("#bill-15ca-date").waitFor({ timeout: 10000 });
}

/** A non-resident supplier with a no-PE declaration and its date on file, opened from the row's menu to edit. */
async function openVendorWithDeclarationOnFile(env) {
  const { page, stub } = env;
  stub.setTable("vendors", [{ ...VENDOR, residential_status: "non_resident", no_pe_declaration_on_file: true, no_pe_declaration_on: "2026-07-15", no_pe_declaration_ref: "DECL/2026/07" }]);
  stub.route({ method: "PATCH", re: /api\/vendors\/v1$/, reply: () => ok({ id: "v1" }) });
  await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
  // The row's menu is drawn under its button at a fixed position (POST-A-395): the row is brought to the middle of the window first, as a person would scroll to it.
  const actions = page.getByRole("button", { name: "Actions for Gamma Supplies" });
  await actions.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await actions.click({ timeout: 5000 });
  await page.getByRole("button", { name: "Edit", exact: true }).click({ timeout: 5000 });
  await page.locator("#no-pe-on").waitFor({ timeout: 10000 });
}

/** A bank account with no balance and an opening-balance date on file (the only kind whose date could be emptied), opened from the Accounts tab to edit. */
async function openBankAccountWithDateOnFile(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { banking: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/banking\/accounts\/deletable\?/, reply: () => ok({}) });
  stub.route({ method: "GET", re: /api\/banking\/accounts\?/, reply: () => ok([
    { id: "ba-1", client_id: CLIENT_ID, bank_name: "Axis Bank", account_no: "918020033445566", ifsc: "UTIB0000915", account_type: "Current", is_active: true,
      opening_balance_paise: 0, opening_balance_date: "2026-04-01", coa_account_id: null, currency: "INR" }]) });
  stub.route({ method: "PATCH", re: /api\/banking\/accounts\/ba-1$/, reply: () => ok({ id: "ba-1" }) });
  await page.goto(env.at("/bank/?tab=entries"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Accounts", exact: true }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).first().click();
  await page.locator("#bank-opening-date").waitFor({ timeout: 10000 });
}

/** An ISSUED sales invoice opened to edit with its due date on file (31/10/2026): the due date is one of the soft particulars left editable once an invoice is issued (POST-A-399). */
async function openIssuedInvoiceWithDueDate(env) {
  const { page, stub } = env;
  const detail = { ...invoiceDetail("issued", "inv-9"), credit_days: 30 };
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok(detail) });
  stub.route({ method: "PATCH", re: /sales-invoices\/inv-9$/, reply: () => ok({ id: "inv-9" }) });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.locator("#inv-due-date").waitFor({ timeout: 10000 });
}

/** A RECEIVED purchase bill opened to edit with its due date on file (01/11/2026), likewise (POST-A-399). */
async function openReceivedBillWithDueDate(env) {
  const { page, stub } = env;
  stub.setTable("vendors", [VENDOR]);
  const bill = billRow("received", "b9");
  stub.route({ method: "GET", re: /purchase-bills\/b9$/, reply: () => ok(bill) });
  stub.route({ method: "PATCH", re: /purchase-bills\/b9$/, reply: () => ok({ id: "b9" }) });
  await page.goto(env.at("/purchases/bills/b9/edit/"), { waitUntil: "networkidle" });
  await page.locator("#bill-due-date").waitFor({ timeout: 10000 });
}

/** The advance-tax register with an estimate typed, so the four instalments (and their paid-on dates) are drawn. */
export async function openAdvanceTaxRegister(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/income-tax\/advance-tax(\?|$)/, reply: () => ok({ installments: [], compliance_obligations: [] }) });
  await page.goto(`${env.base}/income-tax/advance-tax/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
  await page.getByPlaceholder("Enter tax amount").fill("100000");
  await page.getByLabel("Instalment 1 paid on").waitFor();
}

/** What the §234A/§234B working answers (`Section234ABResult`): nothing late and nothing short, so the screen has a result to draw and the box under test is the only thing that varies. */
const INTEREST_234AB = {
  fy: "2026-27",
  section_234a: { section: "234A", applies: false, base_paise: 0, months: 0, interest_paise: 0, from_date: null, to_date: null, reasons: ["The return was furnished by the due date."] },
  section_234b: { section: "234B", applies: false, base_paise: 0, months: 0, interest_paise: 0, from_date: null, to_date: null, reasons: ["Advance tax paid is at least 90% of the assessed tax."] },
  total_interest_paise: 0, section_140a_tax_due_paise: 10000000,
  itr_due_date: { financial_year: "2026-27", due_date: "2027-07-31", is_audit: false, decided: true, basis: "Section 139(1): 31 July of the assessment year.", statutory_gaps: [] },
  assessment_date: "2026-10-08", return_furnished_on: null,
};

const STOCK_ITEM = { id: "sc1", name: "Copier paper", description: null, hsn_sac: "4802", unit: "NOS", is_active: true, stock_qty_units: 40, avg_cost_paise: 25000, stock_value_paise: 1000000 };

/** What the three practice analytics reads answer, so a scenario can read from the screen which window it was answered for: the `period` the server echoes is drawn under the title. */
function profitabilityAnswer(period) {
  return { period, firm_metrics: { total_revenue_paise: 0, total_cost_paise: null, cost_is_complete: true, unrated_minutes: 0, profit_paise: 0, profit_margin_pct: null, profit_on_known_paise: 0,
    clients_with_cost: 0, clients_without_cost: 0, num_clients_billed: 0, num_clients_not_billed: 0, avg_profit_per_client_paise: null, minutes_without_client: 0 },
  cost_rates_missing: [], not_measured: [], by_client: [] };
}

/** The window the request asked for, in the words the stub echoes it. */
function windowEcho(url) {
  const q = url.searchParams;
  return q.get("period") === "custom" ? `WINDOW ${q.get("date_from")} to ${q.get("date_to")}` : `WINDOW ${q.get("period")}`;
}

/** The practice's profitability screen, its three reads answered (and recorded, by endpoint) and the cost-rate list empty. */
async function openProfitability(env, asked) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { billing: ["read", "write"], analytics: ["read"] } }) });
  stub.route({ method: "GET", re: /api\/billing\/staff-cost-rates$/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /api\/analytics\/profitability\?/, reply: (req, body, url) => { asked.profit.push(url.search); return ok(profitabilityAnswer(windowEcho(url))); } });
  stub.route({ method: "GET", re: /api\/analytics\/revenue-vs-effort\?/, reply: (req, body, url) => {
    asked.real.push(url.search);
    return ok({ period: windowEcho(url), total_revenue_paise: 0, revenue_without_time_paise: 0, revenue_without_engagement_paise: 0, total_billable_minutes: 0, unpriced_minutes: 0,
      billable_time_value_paise: null, minutes_without_engagement: 0, avg_revenue_per_hour_paise: null, realization_rate: null, by_client: [], by_engagement: [], not_measured: [] });
  } });
  stub.route({ method: "GET", re: /api\/analytics\/concentration\?/, reply: (req, body, url) => { asked.conc.push(url.search); return ok({ period: windowEcho(url), shares: [], not_measured: [] }); } });
  await page.goto(`${env.base}/practice/profitability/`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "What an hour costs the practice" }).waitFor();
}

/** The stock register with one item, its closing-stock read and its movement ledger answered from the stub: `asked.summary` and `asked.ledger` collect the query string each read was sent. */
async function openStockRegisterReads(env, asked) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { inventory: ["read", "write"], accounting: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([STOCK_ITEM]) });
  stub.route({ method: "GET", re: /api\/inventory\/stock-summary\?/, reply: (req, body, url) => {
    asked.summary.push(url.search);
    return ok({ as_of: url.searchParams.get("as_of"), items: [{ service_catalogue_id: "sc1", name: "Copier paper", unit: "NOS", hsn_sac: "4802", qty_units: "30", value_paise: 750000,
      avg_cost_paise: 25000, last_movement_date: "2026-06-30", movements: 3 }], total_value_paise: 750000, total_items: 1 });
  } });
  stub.route({ method: "GET", re: /api\/inventory\/items\/sc1\/ledger\?/, reply: (req, body, url) => {
    asked.ledger.push(url.search);
    return ok({ item: { id: "sc1", name: "Copier paper" }, lines: [], opening: { qty_units: "40", value_paise: 1000000, as_at: "2026-03-31" }, closing: { qty_units: "40", value_paise: 1000000, as_at: "2027-03-31" } });
  } });
  await page.goto(env.at("/inventory/"), { waitUntil: "networkidle" });
}

/** The §140A challan form on the same screen, filled with everything the server needs but the date. */
async function openSelfAssessmentChallan(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/income-tax\/self-assessment$/, reply: () => ok({ id: "sa-1" }) });
  await page.goto(`${env.base}/income-tax/advance-tax/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
  // The §140A challan is the tracker's third part since the instalments, the interest and the self-assessment tax were split
  // into parts (POST-A-749's batch, 18-12-2026): it is drawn once its button is pressed.
  await page.getByRole("button", { name: "Self-assessment tax", exact: true }).click();
  await page.getByPlaceholder("7 digits").fill("0510001");
  await page.getByPlaceholder("e.g. 00123").fill("00045");
  await page.locator("label:has-text('Tax (₹)') input").first().fill("125000");
  await page.getByLabel("Major head").selectOption("0021");   // both as the challan prints them (POST-A-998)
  await page.getByLabel("Minor head").selectOption("300");
}

/** The post-dated cheque form on the sales screen's cheques tab, with the party, the number and the amount filled. */
async function openPostDatedCheque(env) {
  const { page, stub } = env;
  const register = { as_of: "2026-10-31", cheques: [], notes: [], includes_finished: false, summary: {
    received: { due: { count: 0, amount_paise: 0 }, not_due: { count: 0, amount_paise: 0 }, converted: { count: 0, amount_paise: 0 }, cancelled: { count: 0, amount_paise: 0 } },
    issued: { due: { count: 0, amount_paise: 0 }, not_due: { count: 0, amount_paise: 0 }, converted: { count: 0, amount_paise: 0 }, cancelled: { count: 0, amount_paise: 0 } },
  } };
  stub.route({ method: "GET", re: /post-dated-cheques\/options/, reply: () => ok({
    parties: [{ id: "c-beta", name: "Beta Stores", gstin: null }], bank_accounts: [], documents: [],
  }) });
  stub.route({ method: "GET", re: /post-dated-cheques\?/, reply: () => ok(register) });
  stub.route({ method: "POST", re: /post-dated-cheques$/, reply: () => ok({ id: "pdc-1" }) });
  await page.goto(env.at("/sales/?tab=post-dated-cheques"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record a cheque" }).click();
  await pick(page, page.locator('button[aria-label="Customer"]'), "Beta Stores");
  await page.getByLabel("Cheque number").fill("000451");
  await page.getByLabel("Amount (₹)").fill("25000");
}

/** A modal over a drawer: the open dialog is the last one. */
const modalOf = (page) => page.getByRole("dialog").last();

/** The value-change drawer on a class of two assets, one of them given its fair value, so the two days are what is left. */
async function openValueChange(env) {
  const { page, stub } = env;
  const shop = (id, code) => ({ id, asset_code: code, asset_name: `Shop ${id}`, asset_category: "Buildings", purchase_date: "2020-04-01", purchase_cost_paise: 10000000, salvage_value_paise: 0,
    depreciation_method: "SL", useful_life_years: 30, accumulated_depreciation_paise: 0, is_disposed: false });
  stub.setTable("fixed_assets", [shop("fa-1", "FA-0001"), shop("fa-2", "FA-0002")]);
  stub.route({ method: "GET", re: /fixed-assets\/valuations\?client_id=/, reply: () => ok({ entries: [] }) });
  stub.route({ method: "POST", re: /fixed-assets\/valuations\/preview$/, reply: () => ok({ kind: "revaluation", title: "Revaluation", valued_on: "2026-09-30", charges_from: null, assets: [], notes: [], entry: [], totals: {} }) });
  await page.goto(env.at("/fixed-assets/?tab=values"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Change a value" }).click();
  await page.getByLabel("Class of assets").selectOption("Buildings");
  await page.getByLabel("Fair value of FA-0001, Shop fa-1").fill("120000");
  await page.getByLabel("Who valued the assets").fill("R. Iyer");
  for (const question of ["Are they independent of the client?", "Are they a registered valuer?", "Were the values taken from market prices or recent sales?"]) await page.getByLabel(question).selectOption("yes");
  await page.getByLabel("How the fair values were found").fill("Sales nearby");
}

/** The Add Asset drawer on the register, its categories loaded and the name and cost typed, so only the date is left. */
async function openAddAsset(env) {
  const { page, stub } = env;
  stub.setTable("fixed_assets", []);
  stub.route({ method: "GET", re: /fixed-assets\/categories/, reply: () => ok([{
    category: "Computers and data processing", depreciable: true, residual_value_cap_percent: 5,
    classes: [{ label: "Laptops and desktops", useful_life_years: 3, wdv_rate_percent: 63.16 }],
  }]) });
  stub.route({ method: "POST", re: /api\/fixed-assets$/, reply: () => ok({ id: "fa-1" }) });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Asset" }).first().click();
  const name = page.getByPlaceholder("e.g. Dell Laptop SN12345");
  await name.waitFor();
  // The category list lands after the drawer opens.
  await page.locator("select", { has: page.locator("option", { hasText: "Computers and data processing" }) })
    .and(page.locator("select")).first().waitFor();
  await page.locator("select", { has: page.locator("option", { hasText: "Computers and data processing" }) }).first().selectOption("Computers and data processing");
  await name.fill("Dell Laptop");
  await page.getByPlaceholder("100000").fill("125000");
  // The salvage value, the method and how it was paid for are asked (POST-A-998).
  await page.getByPlaceholder("0", { exact: true }).first().fill("0");
  await page.locator('input[name="dep_method"][value="WDV"]').check();
  await page.locator('input[name="acq_mode"][value="paid"]').check();
  await choose(page, "cash");
}

/** The Disposal tab with one live asset chosen and the proceeds typed, so only the date is left. */
async function openDisposal(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/fixed-assets\?client_id=/, reply: () => ok([{
    id: "fa-9", asset_code: "FA-0009", asset_name: "Dell Laptop", asset_category: "Computers and data processing",
    purchase_date: "2025-04-01", purchase_cost_paise: 12500000, salvage_value_paise: 0, depreciation_method: "WDV",
    wdv_rate_percent: 63.16, accumulated_depreciation_paise: 2000000, is_disposed: false, current_wdv_paise: 10500000,
  }]) });
  stub.route({ method: "PATCH", re: /api\/fixed-assets\/fa-9\/dispose$/, reply: () => ok({ gain_loss_paise: 0, depreciation_to_the_sale: null }) });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Disposal", exact: true }).click();
  await page.getByRole("button", { name: "Dispose", exact: true }).first().click();
  await page.getByText("Dispose: Dell Laptop").waitFor();
  await page.getByLabel("How it left").selectOption("Sale");
  await page.locator("label:has-text('Sale Proceeds') input").fill("90000");
}

/** The Monthly Retainer Tracker with the "Set retainer" form open, the fee, the service and its code chosen, so only the date is left. */
export async function openRetainer(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /billing\/schedules/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /billing\/service-options$/, reply: () => ok({
    internal_client_id: CLIENT_ID,
    services: [{ id: "sv-1", name: "Monthly retainer", hsn_sac: "998221", default_rate_paise: 1500000, gst_rate_bps: 1800 }],
  }) });
  stub.route({ method: "POST", re: /billing\/schedules$/, reply: () => ok({ id: "bs-1" }) });
  stub.route({ method: "GET", re: /billing\/sac-options$/, reply: () => ok({
    options: [{ code: "998222", description: "Accounting and bookkeeping services" }],
    needs_a_code: "This billing schedule has no service code (SAC) yet, so no draft invoice is made from it." }) });
  await page.goto(`${env.base}/accounting/retainer/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Set retainer/ }).first().click();
  await page.locator("#retainer-fee").fill("15000");
  await page.locator("#retainer-service").selectOption("sv-1");
  await page.locator("#retainer-sac").selectOption("998222");
}

/** The client's payroll Release tab with a finalised run and the "Record payment" prompt open on a linked bank account. */
export async function openDisbursement(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /payroll\/runs\?/, reply: () => ok([{ ...PAYROLL_RUN, client_id: CLIENT_ID }]) });
  stub.route({ method: "GET", re: /banking\/accounts/, reply: () => ok([
    { id: "ba-1", bank_name: "HDFC Bank", account_no: "50100012345678", coa_account_id: "a1", is_active: true },
  ]) });
  stub.route({ method: "POST", re: /payroll\/runs\/run1\/disburse$/, reply: () => ok({ id: "run1", status: "paid" }) });
  await page.goto(env.at("/payroll/?tab=release"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record payment", exact: true }).first().click();
  await page.locator("#disburse-date").waitFor();
}

/** The client's payroll Setup tab with the Labour Welfare Fund answered "Yes" for Maharashtra, so only the day it began is left. */
export async function openWelfareFund(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve"] } }) });
  const states = [{ state: "MH", name: "Maharashtra", act: "Bombay Labour Welfare Fund Act 1953", owed: "Owed twice a year.", reaches: "an establishment the Act reaches",
    leaves_out: [], staff: 2, recorded: null }];
  stub.route({ method: "GET", re: /payroll\/labour-welfare-fund\?/, reply: () => ok({ states }) });
  stub.route({ method: "PUT", re: /payroll\/labour-welfare-fund$/, reply: () => ok({ states }) });
  await page.goto(env.at("/payroll/?tab=setup"), { waitUntil: "networkidle" });
  await page.getByLabel(/^Is this client an establishment the Act reaches/).selectOption("yes");
}

/** The Opening Balances tab with the "Add a document" drawer open on a customer, a number and an amount, so only the dates are left. */
async function openOpeningDocument(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/customers/, reply: () => ok([{ id: "cu1", name: "Beta Stores" }]) });
  stub.route({ method: "POST", re: /api\/opening-documents$/, reply: () => ok({ id: "od-1" }) });
  await page.goto(env.at("/accounting/?tab=opening-balances"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add a document" }).first().click();
  await page.getByText("Add an opening invoice").waitFor();
  await page.locator("label:has-text('Customer') select").selectOption("cu1");
  await page.locator("label:has-text('Invoice number') input").fill("OLD/2025/0042");
  await page.locator("label:has-text('Still outstanding') input").fill("15000");
}

/** The Bills of Entry tab with "Record a Bill of Entry" open, the number and the assessable value typed, so only the date is left. */
export async function openBillOfEntry(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/bills-of-entry$/, reply: () => ok({ id: "be-1" }) });
  await page.goto(env.at("/purchases/?tab=bills-of-entry"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record a Bill of Entry" }).first().click();
  await page.getByPlaceholder("e.g. 1234567").fill("1234567");
  await page.locator("label:has-text('Assessable value') input").fill("100000");
}

/** What the server says about a Bill of Entry's credit, its deferral and its refunds, as far as the form and the record read it. */
const boeAuthorities = () => ok({
  credit_authority: "CGST Act s.2(62)(a)", cost_authority: "AS-2 paragraph 6", table_4a_row: "4(A)(1)", gstr2b_sections: ["IMPG"], not_modelled: [],
  deferral_classes: [{ value: "aeo_tier_two", label: "Authorised Economic Operator, Tier Two" }], credit_waits: "The tax is credit from the day the duty is paid.",
  interest_is_typed: "Type what Customs charged.", due_dates_from: "2026-03-01", passed_on: "The law presumes it was.",
  refund_bases: [{ value: "payment", label: "Within a year of the payment", day_label: null }, { value: "appeal", label: "After an appeal", day_label: "Date of the order" }],
});

/** The Bill of Entry form with "The duty is paid later" ticked. `returned` is typed first where the due date's own box is wanted: it shows only for an older document. */
function openDeferredBillOfEntry(returned) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /api\/bills-of-entry\/authorities$/, reply: boeAuthorities });
    stub.route({ method: "GET", re: /api\/bills-of-entry\/supplier-bills/, reply: () => ok({ bills: [], more: false }) });
    await openBillOfEntry(env);
    if (returned) await typeAndLeave(page.locator("#boe-date"), returned);
    await page.getByLabel(/The duty is paid later/).check();
    if (returned) {
      await typeAndLeave(page.locator("#boe-returned-on"), returned);
      await page.locator("#boe-due-on").waitFor();
    }
  };
}

/** A posted Bill of Entry's own sheet: its deferred duty not paid yet, and one refund claim waiting. */
async function openBillOfEntryRecord(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/bills-of-entry\/authorities$/, reply: boeAuthorities });
  stub.route({ method: "GET", re: /api\/bills-of-entry\?/, reply: () => ok([{
    id: "be-1", client_id: CLIENT_ID, be_number: "1234567", be_date: "2026-06-20", port_code: "INNSA1", is_sez: false, status: "posted", vendor_id: null, purchase_bill_id: null,
    assessable_value_paise: 100_000_00, basic_customs_duty_paise: 10_000_00, social_welfare_surcharge_paise: 0, other_duty_paise: 0, igst_paise: 19_800_00, cess_paise: 0,
    ineligible_igst_paise: 0, ineligible_cess_paise: 0, total_paise: 29_800_00, creditable_igst_paise: 19_800_00, creditable_cess_paise: 0, non_creditable_duty_paise: 10_000_00,
    gstr2b_section: "IMPG", can_post: false, refusals: [], caveats: [], lines: [], duty_expense_account_id: "acc-duty", payment_account_id: "acc-owed", is_deferred: true,
    deferral: { due_on: "2026-07-01", paid_on: null, is_paid: false, days_late: 0, sentence: "The duty is due on 01 Jul 2026." },
    refund: { left_to_claim_paise: 6_000_00, apply_before: "2027-06-20", claims: [{
      id: "rf-1", applied_on: "2026-07-10", application_reference: null, amount_paise: 4_000_00, basis_label: "Within a year of the payment", reason: "Wrong rate", decided_on: null,
      received_on: null, received_paise: 0, to_the_fund_paise: 0, interest_paise: 0, outcome: "Waiting for Customs", notes: [] }] },
  }]) });
  stub.route({ method: "POST", re: /bills-of-entry\/be-1\/duty-payment\?/, reply: () => ok({ id: "be-1" }) });
  stub.route({ method: "POST", re: /bills-of-entry\/be-1\/refunds\?/, reply: () => ok({ id: "rf-2" }) });
  stub.route({ method: "POST", re: /bills-of-entry\/be-1\/refunds\/rf-1\/outcome\?/, reply: () => ok({ id: "rf-1" }) });
  stub.setTable("chart_of_accounts", [{ id: "acc-bank", account_code: "1002", account_name: "Current account", account_type: "Asset", is_active: true }]);
  await page.goto(env.at("/purchases/?tab=bills-of-entry"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Items, duty and refund", exact: true }).click();
}

/** The Work in Progress tab with one live project, for the three forms that carry a date (new project, a cost on it, capitalising it). */
export async function atCwip(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/cwip\?client_id=/, reply: () => ok({
    does_not_depreciate: "Capital work in progress is not depreciated.",
    projects: [{ id: "p1", project_code: "BLD-1", project_name: "Warehouse", started_on: "2026-04-10", approved_cost_paise: 500000000,
      status: "in_progress", incurred_paise: 120000000, over_approved_cost: false }],
  }) });
  stub.route({ method: "GET", re: /api\/cwip\/schedules/, reply: () => ok({
    ageing: { as_of: "2026-10-08", bucket_order: [], bucket_labels: {}, row_order: [], row_labels: {}, rows: {}, total_paise: 0, notes: [] },
    completion_schedule: { bucket_labels: {}, rows: [], gaps: [] },
    does_not_depreciate: "Capital work in progress is not depreciated.",
  }) });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Work in Progress", exact: true }).click();
  await page.getByText("Warehouse").first().waitFor();
}
async function openCwipProject(env) {
  env.stub.route({ method: "POST", re: /api\/cwip$/, reply: () => ok({ id: "p2" }) });
  await atCwip(env);
  await env.page.getByRole("button", { name: "New project" }).click();
  await modalOf(env.page).getByRole("button", { name: "Create", exact: true }).waitFor();
  await modalOf(env.page).locator("label:has-text('Project name') input").fill("Showroom");
}
async function openCwipCost(env) {
  env.stub.route({ method: "POST", re: /api\/cwip\/p1\/costs$/, reply: () => ok({ id: "c1" }) });
  await atCwip(env);
  await env.page.getByRole("button", { name: "Add cost", exact: true }).click();
  await modalOf(env.page).getByRole("button", { name: "Record", exact: true }).waitFor();
  await modalOf(env.page).getByPlaceholder("Contractor running bill").fill("Running bill 4");
  await modalOf(env.page).locator("label:has-text('Amount (₹)') input").fill("250000");
}
async function openCwipCapitalise(env) {
  env.stub.route({ method: "GET", re: /fixed-assets\/categories/, reply: () => ok([{ category: "Building", depreciable: true, residual_value_cap_percent: 5, classes: [{ label: "Factory buildings", useful_life_years: 30, wdv_rate_percent: 9.5 }] }]) });
  env.stub.route({ method: "POST", re: /api\/cwip\/p1\/capitalise$/, reply: () => ok({ id: "fa-5" }) });
  await atCwip(env);
  await env.page.getByRole("button", { name: /Capitalise/ }).first().click();
  await modalOf(env.page).getByRole("button", { name: "Capitalise", exact: true }).waitFor();
  await modalOf(env.page).getByLabel("Kind of asset").selectOption("Building");
}

/** The Orders & Goods Receipts tab with the "New" form open on a supplier, a number and one line. `tab` is "orders" or "receipts". */
/** A line of an order, a quotation or a challan starts with neither: its price and its GST rate are asked before it is saved (POST-A-998). */
async function priceTheLine(page) {
  await page.getByLabel("Line 1 rate (₹)", { exact: true }).fill("500");
  await page.getByLabel("Line 1 GST rate (%)", { exact: true }).fill("18");
}

function openPurchaseCycleForm(tab) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /api\/vendors/, reply: () => ok([{ id: "v1", name: "Gamma Supplies" }]) });
    stub.route({ method: "POST", re: /api\/purchase-cycle\/(orders|receipts)$/, reply: () => ok({ id: "pc-1" }) });
    await page.goto(env.at("/purchases/?tab=purchase-cycle"), { waitUntil: "networkidle" });
    if (tab === "receipts") await page.getByRole("button", { name: "Goods Receipts", exact: true }).click();
    await page.getByRole("button", { name: "New", exact: true }).click();
    await page.locator("label:has-text('Supplier') select").first().selectOption("v1");
    await page.locator("label:has-text('Number') input").first().fill(tab === "orders" ? "PO/2026-27/0001" : "GRN/2026-27/0001");
    await page.getByLabel("Line 1 description").fill("Paper");
    if (tab === "orders") await priceTheLine(page);
  };
}

/** The Quotes, Orders & Challans tab with "New" open on a customer, a number and one line. `tab` is the tab's own label. */
export function openSalesCycleForm(tab, number) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /api\/customers/, reply: () => ok([{ id: "cu1", name: "Beta Stores" }]) });
    stub.route({ method: "GET", re: /sales-cycle\/vocabulary$/, reply: () => ok({
      quote_kinds: [{ value: "quotation", label: "Quotation" }, { value: "proforma", label: "Proforma invoice" }],
      quote_statuses: [], order_statuses: [], challan_statuses: [],
      challan_reasons: [{ value: "supply", label: "Supply of goods", is_a_supply: true }],
      goods_kinds: [{ value: "inputs", label: "Inputs" }],
      not_a_tax_invoice: "This is not a tax invoice.", no_tax_on_a_non_supply: "No tax is charged on a non-supply.",
      job_work_exclusion: "", rule_55_5_steps: [], copies: [], itc_04: { decided: false, readings: [], refusal: "" },
    }) });
    stub.route({ method: "POST", re: /api\/sales-cycle\/(quotations|orders|challans)$/, reply: () => ok({ id: "sc-1" }) });
    await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: tab, exact: true }).click();
    await page.getByRole("button", { name: "New", exact: true }).click();
    await page.getByText("Number", { exact: true }).waitFor();
    await page.locator("select:has(option[value='cu1'])").first().selectOption("cu1");
    await page.locator("label:has-text('Number') input").first().fill(number);
    if (tab === "Delivery Challans") await choose(page, "supply");
    await page.getByLabel("Line 1 description").fill("Consulting");
    await priceTheLine(page);
  };
}

/** The client's Receipts tab with "Record Receipt" open on a customer and an amount, so only the date is left. */
async function openCustomerReceipt(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/receipts\/$/, reply: () => ok({ id: "r-new" }) });
  await page.goto(env.at("/sales/?tab=receipts"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record Receipt" }).first().click();
  await page.locator("#receipt-date").waitFor();
  await pick(page, page.locator('button[aria-label="Customer"]'), "Beta Stores");
  await page.getByLabel("Amount (₹)").fill("25000");
  await choose(page, "cash");   // how the money came is asked (POST-A-998)
}

/** One of the four note editors, opened on a new note with the party and one line chosen so only the date is left. */
export function openNoteEditor({ path, party, write }) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "POST", re: write, reply: () => ok({ id: "note-new" }) });
    await page.goto(env.at(path), { waitUntil: "networkidle" });
    await pick(page, page.locator(`button[aria-label="${party.label}"]`), party.name);
    await pick(page, page.locator('button[aria-label="Line 1 product or service"]'), "Consulting");
    await page.getByLabel("Reason").fill("Rate correction");
  };
}

/** The client list's Add Client form with a name, a PAN and a GSTIN typed, which is what shows the GST registration date box (POST-A-663). */
async function openClientForm(env) {
  const { page, stub } = env;
  // The save is answered with the client it made, as the server answers it (POST /api/clients since POST-A-619): the list puts the saved
  // client at its top, and an empty answer drew a client with no name, which threw on the list's initial.
  stub.route({ method: "POST", re: /api\/clients$/, reply: (req, body) => ok({ client: { id: "c-new", status: "active", created_at: "2026-10-01T00:00:00Z", ...JSON.parse(body) } }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({ composition_categories: [], filing_frequencies: ["monthly", "quarterly"],
    registration_types: [{ value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, other_return_form: null }] }) });
  await page.goto(`${env.base}/clients/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Client" }).first().click();
  await page.getByPlaceholder("e.g. Sharma Enterprises").fill("Demo Traders");
  await choose(page, "Partnership");   // the entity type is asked (POST-A-998)
  await page.getByLabel("PAN", { exact: true }).fill("AAPFU0939F");
  await page.getByLabel("GSTIN", { exact: true }).fill("27AAPFU0939F1ZV");
  await page.locator("#client-gst-registration-type").selectOption("regular");
  await choose(page, "monthly");
}

/** A client on the list opened with Edit, on its GSTIN: the form then asks the day a registration ended, which Add Client does not (POST-A-851). */
async function openClientEditForm(env) {
  const { page, stub } = env;
  stub.setTable("clients", [{ ...CLIENT_ROW, gstin: "27AAACA1234A1ZK", pan: "AAACA1234A", gst_registration_date: "2019-07-01" }]);
  stub.route({ method: "PATCH", re: new RegExp(`api/clients/${CLIENT_ID}$`), reply: (_req, body) => ok({ client: { ...CLIENT_ROW, ...JSON.parse(body) } }) });
  await page.goto(`${env.base}/clients/`, { waitUntil: "networkidle" });
  await page.getByTitle("Edit client").first().click();
  await page.locator("#client-gst-registration-end-date").waitFor();
}

/** GST > GSTR-1 built for a quarter, the first month's Invoice Furnishing Facility prepared, and "Record ... as furnished" open on its one document (POST-A-850). */
async function openIffFurnished(env) {
  const { page, stub } = env;
  await atGstr1(env);
  stub.route({ method: "POST", re: /api\/gst-workspace\/gstr1\/build$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr1_from_books,
    period: JSON.parse(raw).period, period_window: { ...GST_ANSWERS.gstr1_from_books.period_window, frequency: "quarterly", months: ["072026", "082026", "092026"] },
    gstin: GSTIN_OF_THE_CLIENT, payload: { ...GST_ANSWERS.gstr1_from_books.payload, gstin: GSTIN_OF_THE_CLIENT, fp: JSON.parse(raw).period } }) });
  stub.route({ method: "GET", re: /gst-workspace\/iff\/compute\?/, reply: () => ok({
    period: "072026", gstin: GSTIN_OF_THE_CLIENT, available: true, month_in_quarter: 1, due_date: "2026-08-13", payload: {}, document_count: 1,
    cumulative_value_paise: 11800000, cap_paise: 500000000, cap_exceeded: false, excess_paise: 0, not_carried: [], notes: [], furnished: null,
    documents: [{ key: "invoice:INV-0001", kind: "Invoice", number: "INV-0001", date: "2026-07-10", ctin: "29AABCU9603R1ZJ", value_paise: 11800000 }] }) });
  stub.route({ method: "POST", re: /gst-workspace\/iff\/furnished$/, reply: () => ok({ id: "iff-1" }) });
  await page.getByRole("button", { name: "Build GSTR-1", exact: true }).click();
  await page.getByRole("button", { name: /^Prepare Jul/ }).click();
  await page.getByRole("button", { name: /as furnished on the portal$/ }).click();
  await page.locator("#iff-furnished-on-072026").waitFor();
  await stub.quiet();
  stub.forgetWrites();
}

const GSTR1A_SHEET = { period: "082026", gstin: "27AAACA1234A1ZK", status: "open", message: null, gstr1_filed_on: "2026-09-11", gstr1_arn: "AA1", portal_opens_on: "2026-09-11",
  gstr3b_filed_on: null, statement: null, left_over: 0, notes: [], registration_caveat: null, entries: [{ key: "invoice:INV-9", table: "4A", action: "add", why: "Not in the filed GSTR-1.",
    kind: "invoice", doc_no: "INV-9", doc_date: "10-08-2026", party: "29AABCU9603R1ZJ", can_be_entered: true, taxable_paise: 10000000, igst_paise: 1800000, cgst_paise: 0, sgst_paise: 0,
    cess_paise: 0, rows: [{ rate: 18, taxable_paise: 10000000, igst_paise: 1800000, cgst_paise: 0, sgst_paise: 0, cess_paise: 0 }] }] };

/** GST > Amendments: the GSTR-1A of a filed August, with one missed invoice ticked and the ARN typed (POST-B-097). */
async function openGstr1a(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /gst-workspace\/gstr1a\?/, reply: () => ok(GSTR1A_SHEET) });
  stub.route({ method: "POST", re: /gst-workspace\/gstr1a\/filed$/, reply: (_req, raw) => ok({ ...GSTR1A_SHEET, status: "filed",
    statement: { arn: JSON.parse(raw).arn, filed_on: JSON.parse(raw).filed_on } }) });
  await page.goto(env.at("/compliance/gst/?tab=amendments"), { waitUntil: "networkidle" });
  await page.getByLabel("Filed period to check").fill("082026");
  await page.getByRole("button", { name: "Prepare a GSTR-1A" }).click();
  await page.locator("#gstr1a-filed-on-082026").waitFor();
  await page.getByLabel("Entered: Table 4A, INV-9").check();
  await page.getByLabel("ARN of the GSTR-1A").fill("AC270826000001Z");
  await stub.quiet();
  stub.forgetWrites();
}

/** The purchase bill editor on a US dollar bill from a supplier the server previews under section 195, which is when it asks the State Bank rate the tax is worked at (POST-A-859). */
async function openForeignBillTdsRate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/currencies\/policy/, reply: () => ok({ active: true }) });
  stub.route({ method: "GET", re: /api\/currencies\?active_only/, reply: () => ok([{ code: "USD", symbol: "$", display_name: "US Dollar", minor_unit: 2, is_active: true }]) });
  stub.setTable("vendors", [{ ...VENDOR, tds_applicable: true, tds_section: "195", tds_rate_bps: 2000 }]);
  stub.route({ method: "POST", re: /purchase-bills\/tds-preview/, reply: () => ok({ ...TDS_195_PREVIEW, txn_currency: "USD", tds_exchange_rate_note: "The tax is worked at the bill's own rate." }) });
  await openBill(env);
  await page.getByLabel("Currency", { exact: true }).selectOption("USD");
  await page.getByLabel("Exchange Rate", { exact: true }).fill("84.5");
  await page.getByLabel("Line 1 rate", { exact: true }).fill("1000");
  await page.locator("#pb-tds-rate-day").waitFor({ timeout: 10000 });
  await page.locator("#pb-tds-rate").fill("84.1");
}

/** Loans & Fixed Deposits: the "Add Loan" or "Add FD" form open on a client and the amounts, so only the dates are left. */
function openLoanOrDeposit(kind) {
  return async (env) => {
    const { page } = env;
    await page.goto(`${env.base}/accounting/loans/`, { waitUntil: "networkidle" });
    if (kind === "fd") await page.getByRole("button", { name: /Fixed Deposits/ }).first().click();
    await page.getByRole("button", { name: kind === "loan" ? "Add Loan" : "Add FD", exact: true }).first().click();
    const form = page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: kind === "loan" ? "Add Loan" : "Add Fixed Deposit" }) });
    await form.waitFor();
    await pick(page, form.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
    const amounts = form.locator('input[type="number"]');
    if (kind === "loan") {
      await form.getByPlaceholder("e.g. HDFC Bank").fill("HDFC Bank");
      await amounts.nth(0).fill("1000000");   // principal
      await amounts.nth(1).fill("900000");    // outstanding
      await amounts.nth(2).fill("10.5");      // rate
    } else {
      await form.getByPlaceholder("e.g. State Bank of India").fill("State Bank of India");
      await amounts.nth(0).fill("500000");    // principal
      await amounts.nth(1).fill("7");         // rate
      await form.getByLabel("Does the bank deduct TDS on its interest?").selectOption("yes");
    }
  };
}

/** The client's Inventory tab with one stocked item, and a row's "Adjust" or "Write down" form open with its quantity or value typed. */
function openStockForm(kind) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([{
      id: "sc1", name: "Copier paper", description: null, hsn_sac: "4802", unit: "NOS", is_active: true,
      stock_qty_units: 40, avg_cost_paise: 25000, stock_value_paise: 1000000,
    }]) });
    stub.route({ method: "POST", re: /api\/inventory\/items\/sc1\/(adjust|writedown)$/, reply: () => ok({ id: "mv-1" }) });
    await page.goto(env.at("/inventory/"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: kind === "adjust" ? "Adjust" : "Write down", exact: true }).first().click();
    if (kind === "adjust") { await page.getByLabel("Quantity", { exact: true }).fill("2"); await page.getByLabel("Direction", { exact: true }).selectOption("decrease"); await page.getByLabel("Reason", { exact: true }).selectOption("damage"); }
    else await page.getByLabel("Net realisable value / unit (₹)").fill("200");
  };
}

/** The client's payroll Inputs tab with "Add Employee" open on a name and a basic salary, so only the dates are left. */
export async function openEmployeeForm(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve"] } }) });
  stub.route({ method: "POST", re: /api\/payroll\/employees$/, reply: () => ok({ id: "emp-1" }) });
  await page.goto(env.at("/payroll/?tab=inputs"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Employee" }).first().click();
  await page.getByRole("heading", { name: "Add Employee" }).waitFor();
  await page.getByLabel("Name", { exact: true }).fill("Asha Rao");
  await page.getByLabel("Basic Salary (Rs/month)").fill("40000");
  await sayWhatTheEmployeeFormAsks(page);
}

/** The answers a new employee's form starts without (POST-A-998), each given as no or nothing, so a scenario about something else only changes what it is about. */
export async function sayWhatTheEmployeeFormAsks(page) {
  await page.getByLabel("HRA %").fill("0");
  await page.getByLabel("DA %").fill("0");
  await page.getByLabel(/^Provident fund \(PF\)/).selectOption("no");
  await page.getByLabel(/^ESI \*/).selectOption("no");
}

/** An employee's drawer (Profile, Full & final, Salary revisions, Loans & advances) on the client's payroll screen, open at one tab, for a person who may finalise. */
export function openEmployeeDrawer(tab, { status = "active", more = {} } = {}) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
    stub.route({ method: "GET", re: /api\/payroll\/employees\?/, reply: () => ok([{
      id: "emp-1", name: "Asha Rao", designation: "Accountant", basic_paise: 40_000_00, hra_percent: 40, da_percent: 0, pf_applicable: true, esi_applicable: false,
      pt_applicable: true, status, ...more }]) });   // no joining date recorded: a short date in a box that already holds one is read in THAT date's year (DateInput's anchor), so a stored one would change what 15/1 means
    stub.route({ method: "GET", re: /employees\/emp-1\/salary-revisions\?/, reply: () => ok({ revisions: [] }) });
    stub.route({ method: "GET", re: /employees\/emp-1\/loans\?/, reply: () => ok({ loans: [] }) });
    stub.route({ method: "PATCH", re: /api\/payroll\/employees\/emp-1$/, reply: () => ok({ id: "emp-1" }) });
    stub.route({ method: "POST", re: /employees\/emp-1\/salary-revisions$/, reply: () => ok({ id: "rev-1" }) });
    stub.route({ method: "POST", re: /employees\/emp-1\/loans$/, reply: () => ok({ loan: { id: "loan-1" }, notes: [] }) });
    stub.route({ method: "POST", re: /employees\/emp-1\/settlement$/, reply: () => ok({ employee_id: "emp-1", components: [], deductions: [], totals: { gross_paise: 0, taxable_paise: 0, net_payable_paise: 0 }, gaps: [], problems: [] }) });
    stub.route({ method: "GET", re: /payroll\/profits-in-lieu\/kinds$/, reply: () => ok({
      at_leaving: [{ key: "termination", label: "Compensation for ending the employment", hint: "All of it is taxed.", section: "s.18(1)(a)(i)" }],
      after_leaving: [{ key: "after_leaving", label: "Paid after leaving", hint: "All of it is taxed.", section: "s.18(1)(b)(ii)" }],
      voluntary_retirement_limit: "₹5,00,000", retrenchment_limit: "₹5,00,000" }) });
    stub.route({ method: "POST", re: /employees\/emp-1\/after-leaving$/, reply: () => ok({ financial_year: "2026-27", paid_on: "2026-07-15", components: [], gross_paise: 0, tds_paise: 0, net_paid_paise: 0, gaps: [] }) });
    await page.goto(env.at("/payroll/?tab=inputs"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Open", exact: true }).first().click();
    if (tab) await page.getByRole("button", { name: tab, exact: true }).click();
  };
}

/** The client's payroll File tab (the statutory handoff) for a finalised run, with ONE obligation to record: ESI/professional tax record a remittance, EPF an ECR filing. */
function openStatutoryHandoff(scheme, { twoMonths = false } = {}) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
    stub.route({ method: "GET", re: /payroll\/runs\?/, reply: () => ok([{ ...PAYROLL_RUN, client_id: CLIENT_ID }, ...(twoMonths ? [{ ...PAYROLL_RUN, id: "run0", month: "2026-08", client_id: CLIENT_ID }] : [])]) });
    stub.route({ method: "GET", re: /payroll\/clients\/[^/]+\/remittance-reconciliation$/, reply: () => ok({ client_id: CLIENT_ID, window_days: 30, unmatched: [], stale_links: [] }) });
    // The obligation's key is the SAME in every month ("epf", "esic", "professional_tax:<state>": domain/payroll/handoff.py), which is what a card is keyed by.
    const handoffOf = (id, month, label) => ok({
      run_id: id, client_id: CLIENT_ID, month, unattributed_pt_paise: 0,
      obligations: [{
        scheme, key: scheme, title: scheme === "epf" ? "EPF: Electronic Challan cum Return" : "ESI: monthly contribution",
        authority: scheme === "epf" ? "EPFO" : "ESIC", portal: "the portal", portal_host: "", wage_month: month, period_label: label,
        state: null, due_date: null, due_note: null, statute: null, identity: [], confirm: [],
        artefact: { available: false, filename: null, endpoint: null, why_not: "Not built for this drive." },
        blocking: [], warnings: [], record_back: scheme === "epf" ? "the TRRN" : "the challan", record_options: scheme === "epf" ? ["regular"] : [], recorded: null,
      }],
    });
    stub.route({ method: "GET", re: /payroll\/runs\/run1\/handoff$/, reply: () => handoffOf("run1", "2026-09", "September 2026") });
    if (twoMonths) stub.route({ method: "GET", re: /payroll\/runs\/run0\/handoff$/, reply: () => handoffOf("run0", "2026-08", "August 2026") });
    stub.route({ method: "POST", re: /payroll\/clients\/[^/]+\/remittances$/, reply: () => ok({ client_id: CLIENT_ID, remittance: { id: "rem-1" }, compliance_obligations: [] }) });
    stub.route({ method: "POST", re: /payroll\/runs\/run1\/ecr\/filed$/, reply: () => ok({ id: "ecr-1" }) });
    await page.goto(env.at("/payroll/?tab=file"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Record it", exact: true }).waitFor();
  };
}

/** The Tax Computation screen with the house-property worksheet open on one SELF-OCCUPIED property, whose loan and completion dates are the two boxes. */
export async function openHousePropertyWorksheet(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "compute", "write"] } }) });
  stub.route({ method: "GET", re: /income-tax\/financial-years$/,
               reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }, { fy: "2025-26", verified: true }], current_fy: "2026-27" }) });
  stub.route({ method: "GET", re: /income-tax\/worksheets\/house_property\?/, reply: () => ok({ payload: {}, result: null, saved: false }) });
  stub.route({ method: "PUT", re: /income-tax\/worksheets\/house_property$/, reply: () => ok({
    payload: {}, saved: true, result: { properties: [], head_income_paise: 0, is_loss: false, gaps: [], caveats: [] } }) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/tax/computation/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Working papers/ }).click();
  await page.getByRole("button", { name: "Add a property" }).click();
  await page.getByLabel("Use", { exact: true }).first().selectOption("self_occupied");
  await page.getByLabel("Loan taken on").waitFor();
}

/** The same worksheet on a builder's unsold house, whose completion certificate decides when its nil value ends (POST-B-127). */
export async function openUnsoldHouse(env) {
  await openHousePropertyWorksheet(env);
  await env.page.getByLabel("Use", { exact: true }).first().selectOption("stock_in_trade");
  await env.page.getByLabel("Completion certificate obtained on").waitFor();
}

/** The salary worksheet of an individual with one employer and a leave encashment, whose day of retirement decides the limit (POST-B-127). */
export async function openSalaryWorksheet(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "compute", "write"] } }) });
  stub.route({ method: "GET", re: /income-tax\/financial-years$/,
               reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }, { fy: "2025-26", verified: true }], current_fy: "2026-27" }) });
  stub.route({ method: "GET", re: /api\/income-tax\/assessee-kind\?/, reply: () => ok({ kind: "individual", refusal: null, implies_business_income: false, unavailable_reliefs: [] }) });
  stub.route({ method: "GET", re: /income-tax\/worksheets\/salary\?/, reply: () => ok({ saved: true, result: null,
    choices: { retirement_benefits: [{ key: "leave_encashment", label: "Leave encashed on retirement", paid_by: [{ key: "other", label: "Any other employer" }] }] },
    payload: { employers: [{ key: "e1", name: "Asha Mills", salary_17_1_paise: 200000000,
      retirement_benefits: [{ kind: "leave_encashment", paid_by: "other", received_paise: 80000000, average_monthly_salary_paise: 6000000, years: 10, leave_days: 300 }] }] } }) });
  stub.route({ method: "PUT", re: /income-tax\/worksheets\/salary$/, reply: () => ok({ payload: {}, saved: true, result: null }) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/tax/computation/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Working papers/ }).click();
  await page.getByLabel("Retired on").waitFor();
}

/** The same screen with one income taxed abroad, disputed there, so the day it was paid and the day the dispute was settled are both on it (POST-C-103). */
async function openForeignTaxCredit(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "compute", "write"] } }) });
  stub.route({ method: "GET", re: /income-tax\/financial-years$/,
               reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }, { fy: "2025-26", verified: true }], current_fy: "2026-27" }) });
  stub.route({ method: "GET", re: /income-tax\/worksheets\/foreign_tax_credit\?/, reply: () => ok({ saved: true, result: null,
    choices: { countries: [{ code: "65", name: "Singapore" }], heads: [{ key: "other_sources", label: "Other sources", rate_day: "the last day of the year" }] },
    payload: { countries: [{ code: "65", relief: "treaty", tax_id: "S1" }], year: {}, refund: null, incomes: [{ key: "i1", country: "65", head: "other_sources", description: "Interest",
      income_paise: 10000000, currency: "SGD", foreign_tax: "200", paid_on: "2026-05-04", rate: "66.5", disputed: true, settled_on: "2026-06-05", basis: "average", article: "" }] } }) });
  stub.route({ method: "PUT", re: /income-tax\/worksheets\/foreign_tax_credit$/, reply: () => ok({ payload: {}, saved: true, result: null }) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/tax/computation/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Working papers/ }).click();
  await page.getByLabel("Dispute settled on").waitFor();
}

/** The same screen with one bank account on the register of foreign assets (POST-C-103). The table and its boxes are the server's. */
async function openForeignAssets(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "compute", "write"] } }) });
  stub.route({ method: "GET", re: /income-tax\/financial-years$/,
               reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }, { fy: "2025-26", verified: true }], current_fy: "2026-27" }) });
  const box = (key, label, kind) => ({ key, label, kind, required: true, max_length: null, choices: [] });
  stub.route({ method: "GET", re: /income-tax\/worksheets\/foreign_assets\?/, reply: () => ok({ saved: true, result: null,
    choices: { countries: [], tables: [{ key: "DetailsForiegnBank", item: "A1", title: "Bank and other deposit accounts", named_by: "Bankname",
      fields: [box("Bankname", "Name of the institution", "text"), box("AccOpenDate", "Opened on", "date")] }] },
    payload: { rows: [{ key: "r1", table: "DetailsForiegnBank", values: { Bankname: "DBS Bank", AccOpenDate: "2021-06-01" } }] } }) });
  stub.route({ method: "PUT", re: /income-tax\/worksheets\/foreign_assets$/, reply: () => ok({ payload: {}, saved: true, result: null }) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/tax/computation/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Working papers/ }).click();
  await page.getByLabel("Opened on").waitFor();
}

/** Sales > Quotes, Orders & Challans, FORM GST ITC-04 panel: one challan line still with a job worker, and "Record a lot" open on it with a quantity typed, so only the dates are left. */
async function openItc04Lot(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/customers/, reply: () => ok([{ id: "cu1", name: "Beta Stores" }]) });
  stub.route({ method: "GET", re: /sales-cycle\/vocabulary$/, reply: () => ok({
    quote_kinds: [], quote_statuses: [], order_statuses: [], challan_statuses: [], challan_reasons: [], goods_kinds: [],
    not_a_tax_invoice: "", no_tax_on_a_non_supply: "", job_work_exclusion: "", rule_55_5_steps: [], copies: [], itc_04: { decided: false, readings: [], refusal: "" },
  }) });
  stub.route({ method: "GET", re: /sales-cycle\/itc-04\?/, reply: () => ok({
    client_id: CLIENT_ID, financial_year: "2026-27", as_of: "2026-10-08",
    period: { decided: true, readings: [], refusal: "", preceding_year_aato_paise: null, verified: false },
    readings: [], selected_window: null, table_4: null, table_5a: null,
    table_5b: { derived: false, reason: "" }, table_5c: { derived: false, reason: "" },
    outstanding: [{
      challan_id: "ch-1", challan_no: "JW/001", challan_date: "2026-06-01", job_worker: { name: "Gamma Works" }, goods_kind: "inputs",
      lines: [{ challan_line_id: "cl-1", description: "Steel sheet", uqc: "KGS", sent: "5", returned: "0", lost_or_wasted: "0", outstanding: "5", taxable_value_at_stake_paise: 100000 }],
      taxable_value_at_stake_paise: 100000,
      clock: { applies: true, due_back_by: "2027-06-01", days_remaining: 236, overdue: false, consequence: "", gaps: [] },
    }],
    gaps: [], nothing_is_filed: true, verified: false, ca_review_required: true,
  }) });
  stub.route({ method: "POST", re: /sales-cycle\/challans\/ch-1\/returns$/, reply: () => ok({ id: "ret-1", challan_marked_received_back: false }) });
  await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Delivery Challans", exact: true }).click();
  await page.getByRole("button", { name: "Record a lot", exact: true }).click();
  await page.getByText("Quantity returned", { exact: true }).waitFor();
  await page.locator("label:has-text('Quantity returned') input").first().fill("2");
}

/** The same panel with the lot said to have been sold from the job worker's premises, which asks the client's own invoice and its date (POST-C-043). */
async function openItc04Sold(env) {
  const { page } = env;
  await openItc04Lot(env);
  await page.locator("label:has-text('What happened to the goods') select").selectOption("supplied_from_the_premises");
  await page.locator("label:has-text('Quantity sold') input").first().fill("2");
  await page.locator("label:has-text(\"Client's invoice no.\") input").fill("INV-0009");
  await page.locator("#itc04-came-back-on").fill("12/09/2026");
}

/** Sales > Quotes, Orders & Challans > Delivery Challans: one job-work challan sent on 1 June 2026 whose goods are not back, so "Mark a whole challan back at once" lists it with a date box
 *  and a "Record goods back" button. The ITC-04 panel under it is answered with nothing outstanding. */
async function openGoodsBack(env, { second = false } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/customers/, reply: () => ok([{ id: "cu1", name: "Beta Stores" }]) });
  stub.route({ method: "GET", re: /sales-cycle\/vocabulary$/, reply: () => ok({
    quote_kinds: [], quote_statuses: [], order_statuses: [], challan_statuses: [], challan_reasons: [], goods_kinds: [],
    not_a_tax_invoice: "", no_tax_on_a_non_supply: "", job_work_exclusion: "", rule_55_5_steps: [], copies: [], itc_04: { decided: false, readings: [], refusal: "" },
  }) });
  stub.route({ method: "GET", re: /sales-cycle\/itc-04\?/, reply: () => ok({
    client_id: CLIENT_ID, financial_year: "2026-27", as_of: "2026-10-08",
    period: { decided: true, readings: [], refusal: "", preceding_year_aato_paise: null, verified: false },
    readings: [], selected_window: null, table_4: null, table_5a: null,
    table_5b: { derived: false, reason: "" }, table_5c: { derived: false, reason: "" },
    outstanding: [], gaps: [], nothing_is_filed: true, verified: false, ca_review_required: true,
  }) });
  const challan = (id, no, sent) => ({
    id, document_no: no, document_date: sent, reason: "job_work", status: "issued", goods_kind: "inputs", received_back_on: null, consignee_name: "Gamma Works",
    taxable_paise: 100000, total_paise: 100000,
    clock: { applies: true, statute: "CGST Act s.143", months: 12, sent_on: sent, due_back_by: "2027-06-01", overdue: false, days_remaining: 236, consequence: "", gaps: [] },
  });
  stub.route({ method: "GET", re: /api\/sales-cycle\/challans\?/, reply: () => ok([challan("ch-1", "JW/001", "2026-06-01"), ...(second ? [challan("ch-2", "JW/002", "2026-06-15")] : [])]) });
  stub.route({ method: "PATCH", re: /api\/sales-cycle\/challans\/ch-1\?/, reply: () => ok({ id: "ch-1", received_back_on: "2026-10-07", status: "received_back" }) });
  await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Delivery Challans", exact: true }).click();
  await page.getByRole("button", { name: "Record goods back", exact: true }).first().waitFor();
}

/** `openGoodsBack` with a second open challan (JW/002, sent on 15 June 2026) under the first, so a sentence can be told to be in ITS row and not in the other's. */
const openGoodsBackTwo = (env) => openGoodsBack(env, { second: true });
/** The row of one challan in "Mark a whole challan back at once": its number, its date box and its button, and what is said about it. */
const goodsBackRow = (page, no) => page.getByLabel(`Date the goods came back, challan ${no}`).locator("xpath=ancestor::div[contains(@class,'flex-wrap')][1]");

/** The ITR tracker (Income Tax) with one pending return listed: `how` is "single" (its own Mark Filed prompt), "batch" (the bulk prompt, one row ticked) or "add" (the Add ITR Deadline prompt on a chosen client). */
export function openItrTracker(how) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { compliance_record: ["read", "write", "approve"], income_tax: ["read", "write", "compute"] } }) });
    stub.route({ method: "GET", re: /income-tax\/financial-years$/, reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }, { fy: "2025-26", verified: true }], current_fy: "2026-27", current_fy_advance_tax: [] }) });
    const dueDateAsks = { n: 0 };
    stub.route({ method: "GET", re: /compliance\/itr-due-date\?/, reply: () => { dueDateAsks.n += 1; return ok({
      due_date: "2026-07-31", decided: true, basis: "Stubbed: IT Act s.139(1).", statutory_gaps: [] }); } });
    stub.route({ method: "PATCH", re: /compliance\/calendar\/itr-1\/filed$/, reply: () => ok({
      record: { id: "itr-1", filing_status: "filed" }, filing_recorded: true, filing_not_recorded_reason: null,
      period_locked_from: null, period_locked_to: null, workspace_return: null }) });
    // The tracker reads its rows through the API (POST-A-208), each with its client under `clients`, and adds one through POST /api/compliance/calendar.
    stub.route({ method: "GET", re: /compliance\/calendar\/tracker\?family=itr$/, reply: () => ok([{
      id: "itr-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, compliance_type: "ITR", period_start: "2025-04-01", period_end: "2026-03-31",
      due_date: "2026-07-31", filing_status: "pending", filed_date: null, arn_number: null, notes: "ITR-3",
      clients: { client_name: "Acme Traders Pvt Ltd", pan: "AAACA1234A", entity_type: "Company" },
    }]) });
    stub.route({ method: "POST", re: /\/api\/compliance\/calendar$/, reply: (_req, body) => ok({ ...JSON.parse(body), id: "itr-new", filing_status: "pending" }) });
    await page.goto(`${env.base}/income-tax/`, { waitUntil: "networkidle" });
    if (how === "add") {
      await page.getByRole("button", { name: /Add ITR Deadline/ }).first().click();
      await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders");
      await page.locator("#itr-add-due-date").waitFor();
      await page.getByText("Stubbed: IT Act s.139(1).").waitFor();
      // The listed return is for FY 2025-26, the form's default, and a second ITR row for the same client and period is refused by the table's
      // unique key (client, type, period start): add the next year's.
      await page.getByRole("combobox", { name: "Financial year" }).last().selectOption("2026-27");
      await until(() => dueDateAsks.n >= 2, "the due date asked for again for the year chosen");
      await page.getByText("Stubbed: IT Act s.139(1).").waitFor();
      return;
    }
    if (how === "batch") {
      await page.locator("tr", { hasText: "Acme Traders" }).locator("input[type=checkbox]").first().check();
      await page.getByRole("button", { name: "Mark Filed", exact: true }).first().click();
      await page.getByLabel(/Acknowledgement number \(ARN\) — /).fill("123456789012345");
      return;
    }
    await page.getByRole("button", { name: "Mark Filed", exact: true }).first().click();
    await page.getByLabel("Acknowledgement number (ARN)", { exact: true }).fill("123456789012345");
  };
}

/** The GST filing tracker with one pending GSTR-3B listed: `how` is "single" (its own Mark Filed prompt), "batch" (the bulk prompt, one row ticked), "add" (the Add GST Filing prompt, with the engine's due date in the box) or "add-filed" (the same prompt with Status set to Filed, which asks the day it was filed). */
export function openGstTracker(how) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { compliance_record: ["read", "write", "approve"], gst: ["read", "write"] } }) });
    stub.route({ method: "GET", re: /compliance\/due-dates\/calculate\?/, reply: () => ok({
      gstr1_due_date: "2026-10-11", gstr3b_due_date: "2026-10-20", gstr9_due_date: "2026-12-31" }) });
    // The reply the real route sends (routers/compliance.py): the record and what became of the period lock and the workspace return.
    stub.route({ method: "PATCH", re: /compliance\/calendar\/gst-1\/filed$/, ...answersAnEarlyFilingDate({
      door: "422", dateKey: "filed_date", endOf: () => "2026-09-30", sentence: (e) => GSTR_BEFORE_PERIOD_SENTENCE(e.filed, e.end),
      okBody: ok({ record: { id: "gst-1", filing_status: "filed" }, filing_recorded: true, filing_not_recorded_reason: null,
        period_locked_from: "2026-09-01", period_locked_to: "2026-09-30", workspace_return: null }) }) });
    // The tracker reads its rows through the API (POST-A-208), each with its client under `clients`.
    stub.route({ method: "GET", re: /compliance\/calendar\/tracker\?family=gst$/, reply: () => ok([{
      id: "gst-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, compliance_type: "GSTR3B", period_start: "2026-09-01", period_end: "2026-09-30",
      due_date: "2026-10-20", filing_status: "pending", filed_date: null, created_at: "2026-10-01T00:00:00Z",
      clients: { client_name: "Acme Traders Pvt Ltd", gstin: "27AAACA1234A1ZK" },
    }]) });
    await page.goto(`${env.base}/gst/`, { waitUntil: "networkidle" });
    if (how === "add" || how === "add-filed") {
      // The new row is added through POST /api/compliance/calendar (POST-A-208), which answers with the row it made, pending, so the page can record
      // the filing against its id. The door reads the period the NEW row declares, as the real one does (the default period is the month of the
      // pinned today, which cannot have ended).
      let inserted = null;
      stub.route({ method: "POST", re: /\/api\/compliance\/calendar$/, reply: (_req, body) => ok(inserted = {
        ...JSON.parse(body), id: "gst-new", firm_id: "00000000-0000-4000-8000-0000000000f1", filing_status: "pending", filed_date: null, created_at: "2026-10-08T00:00:00Z" }) });
      stub.route({ method: "PATCH", re: /compliance\/calendar\/gst-new\/filed$/, ...answersAnEarlyFilingDate({
        door: "422", dateKey: "filed_date", endOf: () => inserted?.period_end ?? null, sentence: (e) => GSTR_BEFORE_PERIOD_SENTENCE(e.filed, e.end),
        okBody: ok({ record: { id: "gst-new", filing_status: "filed" }, filing_recorded: true, filing_not_recorded_reason: null,
          period_locked_from: "2026-09-01", period_locked_to: "2026-09-30", workspace_return: null }) }) });
      await page.getByRole("button", { name: /Add GST Filing/ }).first().click();
      await page.locator("#gst-add-filing-due-date").waitFor();
      await until(async () => (await page.locator("#gst-add-filing-due-date").inputValue()) !== "", "the engine's due date in the box");
      if (how === "add-filed") {
        // A return can be recorded as filed only for a period that has ended: the previous month, at the pinned clock.
        await page.locator("select[aria-label='Period']").last().selectOption({ label: "Sep 2026" });
        await until(async () => (await page.locator("#gst-add-filing-due-date").inputValue()) !== "", "the due date for the period chosen");
        await page.locator("select[aria-label='Status']").last().selectOption("Filed");   // the dialog's, after the page's own filter
        await page.locator("#gst-add-filing-filed-on").waitFor();
        await page.getByLabel("Acknowledgement number (ARN)", { exact: true }).fill("AA270125001234A");
      }
      return;
    }
    if (how === "batch") {
      await page.locator("tr", { hasText: "Acme Traders" }).locator("input[type=checkbox]").first().check();
      await page.getByRole("button", { name: "Mark Filed", exact: true }).first().click();
      await page.getByLabel(/Acknowledgement number \(ARN\) — /).fill("AA270125001234A");
      return;
    }
    await page.getByRole("button", { name: "Mark as Filed", exact: true }).first().click();
    await page.getByLabel("Acknowledgement number (ARN)", { exact: true }).fill("AA270125001234A");
  };
}

/** The MCA tracker's Filings tab with one pending AOC-4 listed: `how` is "single" (its own Mark Filed prompt, an SRN typed), "batch" (the bulk prompt, one row ticked, an SRN typed), "add" (the Add Filing form with a client and the CIN typed: only the due date is left) or "add-filed" (the same form with a due date, Status Filed and an SRN: only the day it was filed is left). */
export function openMcaTracker(how) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { mca: ["read", "write", "approve"], compliance_record: ["read", "write", "approve"] } }) });
    // The reply the real route sends for a status change (routers/mca_workspace.py): the filing, and what became of the compliance calendar.
    // The door judges a date against the year the filing declares (the tracker's rows are FY 2025-26; the Add form's new row declares the period typed into it).
    let inserted = null;
    stub.route({ method: "PATCH", re: /mca-workspace\/filings\/m-1\/status$/, ...answersAnEarlyFilingDate({
      door: "200", dateKey: "filing_date", endOf: () => "2026-03-31", sentence: () => MCA_BEFORE_YEAR_SENTENCE, okBody: ok({ id: "m-1", status: "filed" }) }) });
    stub.route({ method: "PATCH", re: /mca-workspace\/filings\/m-new\/status$/, ...answersAnEarlyFilingDate({
      door: "200", dateKey: "filing_date", endOf: () => yearEndOfFy(inserted?.period), sentence: () => MCA_BEFORE_YEAR_SENTENCE, okBody: ok({ id: "m-new", status: "filed" }) }) });
    // The Add Filing form creates the row through POST /api/mca-workspace/filings (POST-A-442), which answers with the filing it made.
    stub.route({ method: "POST", re: /\/api\/mca-workspace\/filings$/, reply: (_req, body) => ok(inserted = {
      ...JSON.parse(body), id: "m-new", firm_id: "00000000-0000-4000-8000-0000000000f1", client_name: "Acme Traders Pvt Ltd", status: "not_started", filed_date: null, srn: null }) });
    stub.setTable("mca_filings", [{
      id: "m-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, client_name: "Acme Traders Pvt Ltd", company_cin: "U12345MH2020PTC123456",
      form_type: "AOC-4", period: "FY 2025-26", due_date: "2026-10-30", filed_date: null, srn: null, status: "not_started", notes: null,
    }]);
    await page.goto(`${env.base}/mca/`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Filings", exact: true }).click();
    await page.locator("tr", { hasText: "Acme Traders" }).first().waitFor();
    if (how === "add" || how === "add-filed") {
      await page.getByRole("button", { name: /Add Filing/ }).first().click();
      await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders");
      await page.getByLabel("Form Type", { exact: true }).last().selectOption("AOC-4");
      await page.getByLabel("CIN / LLPIN", { exact: true }).fill("U12345MH2020PTC123456");
      // The default period is the CURRENT financial year, which has not ended: a form cannot be recorded as filed for it, so the form is for the last one.
      await page.locator("input[aria-label='Period']").last().fill("FY 2025-26");
      if (how === "add") return;
      await typeAndLeave(page.locator("#mca-due-date"), "30/10/2026");
      await page.locator("select[aria-label='Status']").last().selectOption("Filed");   // the dialog's, after the page's own filter
      await page.getByLabel("SRN (if filed)", { exact: true }).fill("SRN12345678");
      await page.locator("#mca-filed-on").waitFor();
      return;
    }
    if (how === "batch") {
      await page.locator("tr", { hasText: "Acme Traders" }).locator("input[type=checkbox]").first().check();
      await page.getByRole("button", { name: "Mark Filed", exact: true }).first().click();
      await page.getByLabel(/SRN \(Service Request Number\) — /).fill("SRN12345678");
      return;
    }
    await page.getByRole("button", { name: "Mark Filed", exact: true }).first().click();
    await page.getByLabel("SRN (Service Request Number)", { exact: true }).fill("SRN12345678");
  };
}

/** A client's MCA compliance page, Annual Filings tab, with one AOC-4 in progress and its "Mark Filed (CA)" panel open on an SRN: only the day it was filed is left. */
async function openClientMcaConfirm(env, { two = false } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { mca: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /mca-workspace\/filings\?client_id=/, reply: () => ok([{
    id: "mf-1", client_id: CLIENT_ID, category: "annual", form_type: "AOC-4", financial_year: "2025-26", due_date: "2026-10-30", status: "in_progress" },
    ...(two ? [{ id: "mf-2", client_id: CLIENT_ID, category: "annual", form_type: "MGT-7", financial_year: "2025-26", due_date: "2026-11-29", status: "in_progress" }] : [])]) });
  stub.route({ method: "PATCH", re: /mca-workspace\/filings\/mf-1\/status$/, ...answersAnEarlyFilingDate({
    door: "200", dateKey: "filing_date", endOf: () => "2026-03-31", sentence: () => MCA_BEFORE_YEAR_SENTENCE, okBody: ok({ id: "mf-1", status: "filed" }) }) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/compliance/mca/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Annual Filings", exact: true }).click();
  await page.getByRole("button", { name: "Mark Filed (CA)", exact: true }).first().click();
  await page.getByLabel("SRN (required)", { exact: true }).fill("SRN12345678");
}

/** A client's MCA compliance page, ready for a tab to be clicked. The lists it reads answer with what the forms below have made so far (`env.made`), so a record that
 *  was saved can be looked for in its list. The four forms are the page's own (not the tracker's). */
export async function atClientMca(env) {
  const { page, stub } = env;
  const made = { filings: [], directors: [] };
  env.made = made;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { mca: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /mca-workspace\/filings\?client_id=/, reply: () => ok(made.filings) });
  stub.route({ method: "GET", re: /mca-workspace\/directors\?client_id=/, reply: () => ok(made.directors) });
  stub.setTable("mca_companies", []);
  await page.goto(`${env.base}/clients/${CLIENT_ID}/compliance/mca/`, { waitUntil: "networkidle" });
}

/** A client's MCA page with one company, its "Record AGM or correct dates" form open (POST-A-664). */
async function openClientMcaCompanyDates(env) {
  const { page, stub } = env;
  stub.route({ method: "PATCH", re: /mca-workspace\/companies\/mc-1$/, reply: () => ok({ id: "mc-1", deadlines_moved: [] }) });
  await atClientMca(env);
  stub.setTable("mca_companies", [{ id: "mc-1", company_name: "Acme Traders Pvt Ltd", cin: "U74999MH2020PTC123456", incorp_date: null,
    last_agm_date: null, company_category: "Private Limited", authorized_capital_paise: 250000000, paid_up_capital_paise: 100000000 }]);
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record AGM or correct dates", exact: true }).click();
}

/** A client's MCA page, Company Master tab, "+ Add Company" open on a CIN, a name and the two capitals: only the incorporation date is left. */
async function openClientMcaCompany(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /mca-workspace\/companies$/, reply: (_req, raw) => {
    const b = JSON.parse(raw);
    stub.setTable("mca_companies", [{ id: "mc-1", company_name: b.company_name, cin: b.cin, incorp_date: b.incorporation_date, company_category: "Private Limited",
      authorized_capital_paise: b.authorized_capital_paise, paid_up_capital_paise: b.paid_up_capital_paise, registered_office: b.registered_address }]);
    return ok({ id: "mc-1" });
  } });
  await atClientMca(env);
  await page.getByRole("button", { name: "+ Add Company" }).click();
  await page.getByLabel("CIN (e.g. U74999MH2020PTC123456)", { exact: true }).fill("U74999MH2020PTC123456");
  await page.getByLabel("Company Name", { exact: true }).fill("Acme Traders Pvt Ltd");
  await page.getByLabel("Authorised Capital (₹)", { exact: true }).fill("2500000");
  await page.getByLabel("Paid-up Capital (₹)", { exact: true }).fill("1000000");
  await page.getByLabel("Company type", { exact: true }).selectOption("PVT");   // asked (POST-A-998)
}

/** A client's MCA page, Annual Filings tab, "+ New Filing" open on a form and a year: only the due date is left. */
async function openClientMcaNewFiling(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /mca-workspace\/filings$/, reply: (_req, raw) => {
    const b = JSON.parse(raw);
    const row = { id: "mf-new", client_id: CLIENT_ID, category: "annual", form_type: b.form_type, financial_year: b.financial_year, due_date: b.due_date, status: "not_started" };
    env.made.filings.push(row);
    return ok(row);
  } });
  await atClientMca(env);
  await page.getByRole("button", { name: "Annual Filings", exact: true }).click();
  await page.getByRole("button", { name: "+ New Filing" }).click();
  await page.getByLabel("Form", { exact: true }).selectOption("AOC-4");
  await page.getByLabel("Financial year (for example 2025-26)", { exact: true }).fill("2025-26");
}

/** A client's MCA page, Directors tab, "+ Add Director" open on a DIN and a name: only the date of appointment is left. */
async function openClientMcaDirector(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /mca-workspace\/directors$/, reply: (_req, raw) => {
    const b = JSON.parse(raw);
    // The door stores the name as `director_name` (the column), which is what the table prints.
    const row = { id: "md-1", client_id: CLIENT_ID, din: b.din, director_name: b.name, designation: b.designation, date_of_appointment: b.date_of_appointment, kyc_status: "pending" };
    env.made.directors.push(row);
    return ok(row);
  } });
  await atClientMca(env);
  await page.getByRole("button", { name: "Directors", exact: true }).click();
  await page.getByRole("button", { name: "+ Add Director" }).click();
  await page.getByLabel("DIN (8 digits)", { exact: true }).fill("01234567");
  await page.getByLabel("Full Name", { exact: true }).fill("Asha Rao");
}

/** A client's MCA page, Directors tab, one director with no KYC due date and its "Record KYC due date" form open (POST-A-735). */
async function openClientMcaDirectorKycDate(env) {
  const { page, stub } = env;
  stub.route({ method: "PATCH", re: /mca-workspace\/directors\/md-1$/, reply: (_req, raw) => ok({ id: "md-1", ...JSON.parse(raw) }) });
  await atClientMca(env);
  env.made.directors.push({ id: "md-1", client_id: CLIENT_ID, din: "01234567", director_name: "Asha Rao", designation: "Director",
    date_of_appointment: "2025-04-01", kyc_status: "pending", kyc_due_date: null });
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Directors", exact: true }).click();
  await page.getByRole("button", { name: "Record KYC due date", exact: true }).first().click();
}

/** A client's TDS compliance page, Challans tab, "+ New Challan" open on a number, a BSR code, a section, an amount and a year: only the date is left. The list answers
 *  with the challans the form has recorded; `env.challanAnswer` is what the door says about the compliance calendar (`compliance_obligations`). */
async function openClientTdsChallan(env) {
  const { page, stub } = env;
  const made = [];
  env.challanAnswer = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "write", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/tds-workspace\/challans\?/, reply: () => ok({ challans: made, has_more: false, limit: 200, max_limit: 200 }) });
  stub.route({ method: "POST", re: /api\/tds-workspace\/challans$/, reply: (_req, raw) => {
    const b = JSON.parse(raw);
    const row = { id: "tc-1", challan_no: b.challan_no, payment_date: b.challan_date, bsr_code: b.bsr_code, section: b.section, total_paise: b.amount_paise, tds_paise: b.amount_paise, quarter: b.quarter, minor_head: "200" };
    made.push(row);
    return ok({ ...row, compliance_obligations: env.challanAnswer });
  } });
  await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Challans", exact: true }).click();
  await page.getByRole("button", { name: "+ New Challan" }).click();
  await page.getByLabel("Challan No.", { exact: true }).fill("00123");
  await page.getByLabel("BSR Code (7 digits)", { exact: true }).fill("0510308");
  await page.getByLabel("Section (e.g. 194C, or 206C for TCS)", { exact: true }).fill("194C");
  await page.getByLabel("Amount (₹)", { exact: true }).fill("12345");
  await page.getByLabel("FY (e.g. 2025-26)", { exact: true }).fill("2026-27");
  await page.getByLabel("Quarter", { exact: true }).selectOption("Q2");
  await page.getByLabel("Minor head", { exact: true }).selectOption("200");
}

/** Settings > Statutory values, "Record a notification" open on a state, a reference and one band's tax: only the two dates are left. The write is answered with the state, the day and the
 *  number of bands, as the real route answers it; the list the page reads again afterwards is a stub that always says no set is recorded (the real list would show the set stored). */
export async function openStatutoryValues(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write"], settings: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/payroll\/statutory-values$/, reply: () => ok({
    pt_slabs: [], states: { GJ: "Gujarat", KL: "Kerala", RJ: "Rajasthan" }, pt_levying_states: { GJ: "Gujarat", KL: "Kerala" }, pt_modelled_states: [], pt_recorded_states: [], pt_conflicts: [] }) });
  stub.route({ method: "GET", re: /labour-welfare-fund\/amounts$/, reply: () => ok(LWF_FIRM_ANSWER) });
  stub.route({ method: "PUT", re: /labour-welfare-fund\/amounts$/, reply: () => ok(LWF_FIRM_ANSWER) });
  stub.route({ method: "PUT", re: /api\/payroll\/statutory-values\/pt$/, reply: (_req, raw) => { const b = JSON.parse(raw); return ok({ state: b.state, effective_from: b.effective_from, bands: b.bands.length }); } });
  await page.goto(`${env.base}/settings/statutory-values/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record a notification" }).click();
  await page.getByLabel("State", { exact: true }).selectOption("GJ");
  await page.getByLabel("Notification reference", { exact: true }).fill("PFT/2026/12");
  await page.getByLabel("Read against", { exact: true }).selectOption("monthly");
  await page.getByLabel("Band 1: tax (₹)", { exact: true }).fill("200");
}

/** A State's Labour Welfare Fund on the same screen (POST-B-159), with everything but its two dates filled. */
const LWF_FIRM_ANSWER = { recorded: [], may_be_recorded: { GA: "Goa" }, held_here: ["Maharashtra", "Karnataka"], leaves_out: [{ value: "apprentice", label: "an apprentice" }] };
async function openLabourWelfareFund(env) {
  await openStatutoryValues(env);
  const { page } = env;
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.getByRole("button", { name: "Record a State" }).click();
  await page.getByLabel("Labour Welfare Fund State").selectOption("GA");
  await page.getByLabel("From each employee (₹)").fill("60");
  await page.getByLabel("From the employer for each (₹)").fill("180");
  await page.getByRole("button", { name: "Jun", exact: true }).click();
  await page.getByLabel("Last day it can be paid on").fill("14");
  await page.getByLabel("Who the Act reaches, in its own words").fill("a factory");
  await page.getByLabel("Notification or section you read").fill("section 14");
}

/** The "New Engagement Letter" dialog (the page's column chooser also has a "Title" box, so every locator is scoped to the dialog). */
const engagementDialog = (page) => page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "New Engagement Letter" }) });

/** Engagements with "New Engagement" open on a title: only the two dates (both optional) are left. */
export async function openNewEngagementLetter(env) {
  const { page, stub } = env;
  const made = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { engagements: ["read", "write"], billing: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/engagement-letters$/, reply: () => ok({ engagements: made }) });
  stub.route({ method: "GET", re: /api\/engagement-letters\/templates$/, reply: () => ok({ templates: [] }) });
  stub.route({ method: "POST", re: /api\/engagement-letters$/, reply: (_req, raw) => {
    const b = JSON.parse(raw);
    const row = { id: "en-1", engagement_number: "ENG-0001", title: b.title, status: "Draft", fee_amount_paise: b.fee_amount_paise ?? 0, recipient_name: b.recipient_name, recipient_email: b.recipient_email,
      lead_id: null, client_id: null, template_id: b.template_id, content: "", start_date: b.start_date, expiry_date: b.expiry_date, sent_at: null, last_sent_at: null, resend_count: 0,
      signed_at: null, signed_by_name: null, rejected_at: null, rejection_notes: null, sign_token: null, created_at: "2026-10-08T05:00:00Z" };
    made.push(row);
    return ok({ engagement: row });
  } });
  await page.goto(`${env.base}/engagements/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Engagement" }).first().click();
  await engagementDialog(page).waitFor();
  await engagementDialog(page).getByLabel("Title", { exact: true }).fill("GST Compliance — FY 2026-27");
}

/** The "Record a notification" overlay on the statutory values screen. */
const statutoryDialog = (page) => page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "Record a notification" }) });
/** The New lot dialog on the stock locations block. */
const lotDialog = (page) => page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "New lot" }) });
/** The Move stock panel, and its date box found by the caption above it (a span reading "Date"; the label's own text also holds the box's sentence once the text is unreadable): the
 *  previous product left that box unnamed, and a scenario that needs the name would fail there on the name and not on the behaviour it is about. The name is held by the table row
 *  `stock-transfer-date`. */
const transferPanel = (page) => page.locator("div.rounded-xl.overflow-hidden").filter({ has: page.getByRole("heading", { name: /Move stock between godowns/ }) }).last();
const transferDateBox = (page) => transferPanel(page).locator("label").filter({ has: page.locator("span").filter({ hasText: /^Date$/ }) }).locator("input").first();

/** The inventory page's stock-locations block with two godowns and one item held in the first. `how` is "transfer" (the Move stock panel, with the item and a quantity typed)
 *  or "lot" (the New lot dialog, with the item and a lot number typed). The stub is LIGHTER than the real routes (routers/inventory.py): the reads leave out default_godown_id, kind,
 *  as_of, total_value_paise, same_registration and gaps, the transfer and lot writes answer {id} and not the real body, and the routes' own refusals (for example "Only X is held…") are not driven. */
export function openStockLocations(how) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { inventory: ["read", "write"], accounting: ["read", "write"] } }) });
    stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([{
      id: "sc1", name: "Copier paper", description: null, hsn_sac: "4802", unit: "NOS", is_active: true, stock_qty_units: 40, avg_cost_paise: 25000, stock_value_paise: 1000000 }]) });
    stub.route({ method: "GET", re: /api\/inventory\/godowns\?/, reply: () => ok({ unallocated_means: "Stock not yet placed in a godown.", godowns: [
      { id: "g1", name: "Main godown", code: "MAIN", state_code: "27", gstin: null, is_default: true, is_active: true },
      { id: "g2", name: "Pune godown", code: "PUN", state_code: "27", gstin: null, is_default: false, is_active: true }] }) });
    stub.route({ method: "GET", re: /api\/inventory\/position-detail\?/, reply: () => ok({ rows: [{
      service_catalogue_id: "sc1", item_name: "Copier paper", unit: "NOS", godown_id: "g1", godown_name: "Main godown", batch_id: null, batch_no: null, expiry_date: null, qty_units: "40", value_paise: 1000000 }] }) });
    stub.route({ method: "GET", re: /api\/inventory\/expiry\?/, reply: () => ok({ bucket_order: [], bucket_labels: {}, buckets: {}, rows: [], notes: [] }) });
    stub.route({ method: "GET", re: /api\/inventory\/batches\?/, reply: () => ok([]) });
    stub.route({ method: "GET", re: /api\/inventory\/transfer-preview\?/, reply: () => ok({ is_supply: false, reason: "Both godowns are in the same state, so this is not a supply." }) });
    stub.route({ method: "POST", re: /api\/inventory\/transfer$/, reply: () => ok({ id: "tr-1" }) });
    stub.route({ method: "GET", re: /api\/inventory\/transfer-supplies\?/, reply: () => ok({ rows: [], owing: 0, bases: [], not_listed: "", what_issuing_does: "" }) });
    stub.route({ method: "POST", re: /api\/inventory\/batches$/, reply: () => ok({ id: "b-1" }) });
    // The inventory page shows one section at a time beside the list of them since POST-A-681 (11-12-2026): the godowns and lots are ?tab=locations.
    await page.goto(env.at("/inventory/?tab=locations"), { waitUntil: "networkidle" });
    if (how === "transfer") {
      const panel = transferPanel(page);
      await panel.waitFor();
      await panel.locator("select").nth(2).selectOption("sc1");
      await panel.locator("input[inputmode=decimal]").fill("5");
      return;
    }
    await page.getByRole("button", { name: /Add lot/ }).first().click();
    const dialog = lotDialog(page);
    await dialog.waitFor();
    await dialog.locator("select").selectOption("sc1");
    await dialog.getByPlaceholder("As printed on the carton").fill("L-2026-001");
  };
}

/** Inventory > Production runs > New run (POST-B-217): two goods in the register, no run yet, one expense account; the dialog open with the
 *  finished good, the quantity and one component chosen, so only the date is left. The stub is LIGHTER than the real routes
 *  (routers/production.py): the save answers the run's id and number only, and the server's refusals (a shortfall, a closed year) are not driven. */
export async function openProductionRun(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { inventory: ["read", "write"], accounting: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([
    { id: "sc1", name: "Dining table", description: null, hsn_sac: "9403", unit: "NOS", is_active: true, stock_qty_units: 0, avg_cost_paise: 0, stock_value_paise: 0 },
    { id: "sc2", name: "Table leg", description: null, hsn_sac: "9403", unit: "NOS", is_active: true, stock_qty_units: 40, avg_cost_paise: 2000, stock_value_paise: 80000 }]) });
  stub.route({ method: "GET", re: /api\/production-runs\?/, reply: () => ok({ runs: [], has_more: false, limit: 50, max_limit: 500 }) });
  stub.route({ method: "GET", re: /api\/bills-of-materials\?/, reply: () => ok({ recipes: [], has_more: false, limit: 100, max_limit: 500 }) });
  stub.route({ method: "GET", re: /api\/accounting\/accounts\?/, reply: () => ok([{ id: "a1", account_name: "Factory wages", account_type: "Expense", is_active: true }]) });
  stub.route({ method: "POST", re: /api\/production-runs$/, reply: () => ok({ id: "pr-1", voucher_no: "PRD-0001" }) });
  // One section at a time since POST-A-681: production runs are ?tab=production.
  await page.goto(env.at("/inventory/?tab=production"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New run", exact: true }).click();
  const dialog = productionDialog(page);
  await dialog.waitFor();
  await dialog.locator("select").first().selectOption("sc1");
  await dialog.locator("input[inputmode=decimal]").first().fill("2");
  await dialog.getByLabel("Component line 1 item").selectOption("sc2");
  await dialog.getByLabel("Component line 1 quantity").fill("8");
}

const productionDialog = (page) => page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "New production run" }) });

/** A client's GST > Registrations tab with the primary registration and one other listed: `how` is "add" (the Add a registration prompt, with a GSTIN typed) or "close" (the Cancelled… date box on the other registration). */
export function openGstRegistrations(how) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve"], client: ["read", "write"] } }) });
    stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
      registration_types: [{ value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, other_return_form: null }],
      composition_categories: [], filing_frequencies: ["monthly", "quarterly"] }) });
    stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "No aggregate turnover is recorded for this year.", years: [] }) });
    stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
      { id: null, gstin: "27AAACA1234A1ZK", state_code: "27", registration_type: "regular", filing_frequency: "monthly", is_primary: true, trade_name: null,
        effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false },
      { id: "reg-2", gstin: "29AAACA1234A1ZG", state_code: "29", registration_type: "regular", filing_frequency: "monthly", is_primary: false, trade_name: "Bengaluru depot",
        effective_from: "2025-04-01", effective_to: null, label: "Karnataka", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false },
    ]) });
    stub.route({ method: "POST", re: /api\/client-gst-registrations$/, reply: () => ok({ id: "reg-3" }) });
    stub.route({ method: "POST", re: /client-gst-registrations\/reg-2\/close$/, reply: () => ok({ id: "reg-2" }) });
    await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Registrations", exact: true }).click();
    if (how === "add") {
      await page.getByRole("button", { name: "Add a registration" }).click();
      await page.locator("#gst-reg-registered-from").waitFor();
      await page.getByPlaceholder("29AABCU9603R1ZJ").fill("29AABCU9603R1ZJ"); // a valid GSTIN the client does not hold yet
      await page.getByLabel("Registration type").selectOption("regular");
      await page.getByLabel("Filing frequency").selectOption("monthly");
      return;
    }
    await page.getByRole("button", { name: "Cancelled…" }).click();
    await page.getByLabel(/was cancelled or surrendered/).waitFor();
  };
}

/** The bank screen's Entries tab with the Accounts panel open on "Add Bank Account", a bank, an account number and an opening balance typed, so only the date is left. */
async function openBankAccountForm(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { banking: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/banking\/accounts\/deletable\?/, reply: () => ok({}) });
  stub.route({ method: "GET", re: /api\/banking\/accounts\?/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /api\/banking\/accounts$/, reply: () => ok({ id: "ba-new" }) });
  await page.goto(env.at("/bank/?tab=entries"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Accounts", exact: true }).click();
  await page.getByRole("button", { name: "Add Account" }).first().click();
  await page.getByLabel("Bank Name", { exact: true }).fill("Axis Bank");
  await page.getByLabel("Account Number", { exact: true }).fill("918020033445566");
  await page.getByLabel(/^Opening balance/i).first().fill("100000");
}

/** The bank screen's Reconcile tab with "New Reconciliation" open on a bank account, so only the statement dates and balances are left. */
async function openNewReconciliation(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { banking: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/banking\/accounts(\?|$)/, reply: () => ok([
    { id: "ba-1", client_id: CLIENT_ID, bank_name: "Axis Bank", account_no: "918020033445566", ifsc: "UTIB0000915", account_type: "Current", is_active: true,
      opening_balance_paise: 0, opening_balance_date: null, coa_account_id: null, currency: "INR" }]) });
  stub.route({ method: "GET", re: /api\/banking\/reconciliations\/opening-suggestion\?/, reply: () => ok({
    suggested_opening_paise: 0, source: "bank_account_opening", previous_reconciliation: null, matches: true, reconciled_book_balance_paise: 0, mismatch_paise: 0 }) });
  stub.route({ method: "GET", re: /api\/banking\/reconciliations(\?|$)/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /api\/banking\/reconciliations$/, reply: () => ok({ id: "rec-1", status: "in_progress" }) });
  await page.goto(env.at("/bank/?tab=reconcile"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Reconciliation", exact: true }).click();
  await page.locator("select").filter({ has: page.locator("option[value='ba-1']") }).first().selectOption("ba-1");
  await page.locator("#recon-start").waitFor();
  await page.getByLabel("Opening balance (₹)").fill("0");
  await page.getByLabel("Closing balance (₹)").fill("100000");
}

/** The received cheques register (Sales > Post-dated cheques) with one cheque that has fallen due, so "Convert to receipt" and the "Presented on" box beside it are live. */
async function openChequeToConvert(env) {
  const { page, stub } = env;
  const count = { count: 0, amount_paise: 0 };
  const cheque = {
    id: "pdc-9", direction: "received", customer_id: "c-beta", vendor_id: null, party_name: "Beta Stores", cheque_no: "000451", cheque_date: "2026-10-01",
    amount_paise: 2_500_000, drawee_bank: "HDFC Bank", bank_account_id: "ba-1", allocations: [], status: "held", state: "due", is_due: true, is_stale: false,
    stale_note: null, stale_after: null, notes: null, converted_receipt_id: null, converted_payment_id: null, cancel_reason: null, posting_account_notice: null,
  };
  stub.route({ method: "GET", re: /post-dated-cheques\/options/, reply: () => ok({ parties: [{ id: "c-beta", name: "Beta Stores", gstin: null }], bank_accounts: [], documents: [] }) });
  stub.route({ method: "GET", re: /post-dated-cheques\?/, reply: () => ok({ as_of: "2026-10-08", cheques: [cheque], notes: [], includes_finished: false, summary: {
    received: { due: { count: 1, amount_paise: 2_500_000 }, not_due: count, converted: count, cancelled: count },
    issued: { due: count, not_due: count, converted: count, cancelled: count } } }) });
  stub.route({ method: "POST", re: /post-dated-cheques\/pdc-9\/convert$/, reply: () => ok({
    cheque: { ...cheque, status: "converted", state: "converted", is_due: false },
    document: { kind: "receipt", id: "r-1", number: "RCT/0001", date: "2026-10-05", amount_paise: 2_500_000, journal_entry_id: "j-1", unallocated_paise: 2_500_000, posting_account_notice: null },
    stale_note: null }) });
  await page.goto(env.at("/sales/?tab=post-dated-cheques"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Convert to receipt", exact: true }).waitFor();
}

/** A client's Income Tax > Filing screen with one ITR-3 ready for filing, selected, and "Record Acknowledgement" open with the acknowledgement number typed, so only the date is left. */
async function openRecordItrAcknowledgement(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "POST", re: /api\/itr\/filings\/itr-f1\/acknowledge$/, reply: () => ok({
    id: "itr-f1", client_id: CLIENT_ID, status: "filed", brought_forward_losses: { losses: [] },
    compliance_obligation: { state: "closed", closed: true, obligation_id: "ob-itr", message: "The compliance calendar's ITR obligation for FY 2025-26 is closed." } }) });
  stub.setTable("itr_filings", [{
    id: "itr-f1", client_id: CLIENT_ID, itr_form: "ITR-3", financial_year: "2025-26", assessment_year: "2026-27", status: "ready_for_filing",
    acknowledgement_number: null, filing_date: null, created_at: "2026-10-01T00:00:00Z", return_type: "original",
    original_acknowledgement_number: null, original_filing_date: null, computation_snapshot_id: null }]);
  await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /ITR-3/ }).first().click();
  await page.getByRole("button", { name: "Record Acknowledgement", exact: true }).click();
  await page.getByLabel("Acknowledgement Number", { exact: true }).fill("123456789012345");
}

/** A client's Income Tax > Filing screen on a return recorded as filed and not yet verified, with "E-verified" chosen, so only the day is left. */
async function openRecordItrVerification(env) {
  const { page, stub } = env;
  const waiting = { state: "waiting", label: "Not verified yet, 25 days left", sentence: "Verify it by 14 Aug 2026 (25 days left).", last_day: "2026-08-14",
    days_left: 25, counts_as_filed_on: null, how: null, verified_on: null };
  const ways = [
    { how: "electronic", label: "E-verified", day_label: "The day it was e-verified" },
    { how: "itr_v", label: "Signed ITR-V received at CPC", day_label: "The day CPC received the ITR-V" },
    { how: "digital_signature", label: "Uploaded under a digital signature", day_label: "The day it was filed" }];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/itr\/filings\/itr-f1\/verification$/, reply: () => ok({ verification: waiting, ways }) });
  stub.route({ method: "POST", re: /api\/itr\/filings\/itr-f1\/verification$/, reply: () => ok({
    id: "itr-f1", verification: waiting, compliance_obligation: { state: "closed", closed: true, message: "The verification deadline is closed." } }) });
  stub.setTable("itr_filings", [{
    id: "itr-f1", client_id: CLIENT_ID, itr_form: "ITR-3", financial_year: "2025-26", assessment_year: "2026-27", status: "filed",
    acknowledgement_number: "123456789012345", filing_date: "2026-07-15", created_at: "2026-07-01T00:00:00Z", return_type: "original",
    original_acknowledgement_number: null, original_filing_date: null, computation_snapshot_id: null }]);
  await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /ITR-3/ }).first().click();
  await page.getByLabel("How it was verified", { exact: true }).selectOption("electronic");
  await page.locator("#itr-verified-on").waitFor();
}

/** Income Tax > Filing season with "Papers in hand" open on a client nobody has said it of, so the day is all there is to give. */
async function openPapersInHand(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/itr\/season\?/, reply: () => ok({
    financial_year: "2026-27", total_clients: 1, counts: { not_started: 1 }, stage_labels: { not_started: "Not started" }, matching: 1, offset: 0, limit: 100,
    papers_not_in_hand: 1, filed_without_a_verification: 0, max_bulk_clients: 100, rows: [{
      client_id: CLIENT_ID, client_name: "Acme Traders Pvt Ltd", entity_type: "Private Limited", stage: "not_started", stage_label: "Not started", itr_form: null,
      filing_status: null, acknowledgement_number: null, filing_date: null, verification: null, papers: null, computation_id: null, computation_version: null,
      computation_status: null, net_payable_paise: null, is_refund: null }] }) });
  stub.route({ method: "PUT", re: /api\/itr\/season\/papers$/, reply: () => ok({ client_id: CLIENT_ID, papers: { received_on: "2026-07-24", note: null } }) });
  await page.goto(`${env.base}/income-tax/season/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record the day the papers of Acme Traders Pvt Ltd came in" }).click();
  await page.locator("#papers-in-hand-on").waitFor();
}

/** Income Tax > Tax Audit with "Add Audit" open on a client, so only the audit and filing dates are left. */
export async function openAddTaxAudit(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.setTable("tax_audits", []);
  await page.goto(`${env.base}/income-tax/tax-audit/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Audit", exact: true }).first().click();
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.locator("#tax-audit-date").waitFor();
}

/** A client's Income Tax > Filing screen with "New Filing" open on a REVISED return, whose earlier return's acknowledgement number is typed, so only that return's filing date is left. */
/** The same screen with TWO returns ready for filing (an ITR-3 and an ITR-4), the first selected and its acknowledgement panel open. */
async function openAcknowledgementOfTwoReturns(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "POST", re: /api\/itr\/filings\/itr-f[12]\/acknowledge$/, reply: () => ok({ id: "itr-f1", client_id: CLIENT_ID, status: "filed", brought_forward_losses: { losses: [] } }) });
  const row = (id, form) => ({ id, client_id: CLIENT_ID, itr_form: form, financial_year: "2025-26", assessment_year: "2026-27", status: "ready_for_filing",
    acknowledgement_number: null, filing_date: null, created_at: "2026-10-01T00:00:00Z", return_type: "original", original_acknowledgement_number: null,
    original_filing_date: null, computation_snapshot_id: null });
  stub.setTable("itr_filings", [row("itr-f1", "ITR-3"), row("itr-f2", "ITR-4")]);
  await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /ITR-3/ }).first().click();
  await page.getByRole("button", { name: "Record Acknowledgement", exact: true }).click();
}
async function openNewRevisedReturn(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "POST", re: /api\/itr\/filings$/, reply: () => ok({ id: "itr-f2", status: "draft" }) });
  stub.setTable("itr_filings", []);
  await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Filing" }).first().click();
  await page.getByLabel("Form", { exact: true }).selectOption("ITR-3");
  await page.getByLabel("Kind of return", { exact: true }).selectOption("revised");
  await page.getByLabel("Earlier return's acknowledgement number").fill("123456789012345");
}

/** Income Tax > Notices with "Add Notice" open on a client, so only the date received and the response due date are left. */
export async function openAddIncomeTaxNotice(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/income-tax\/notices$/, reply: () => ok({ notices: [] }) });
  stub.route({ method: "POST", re: /api\/income-tax\/notices$/, reply: () => ok({ notice: { id: "n-1", task_wanted: true, task_created: true } }) });
  await page.goto(`${env.base}/income-tax/notices/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Notice", exact: true }).first().click();
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.locator("#notice-date-received").waitFor();
}

/** A client's Compliance screen with one government notice awaiting review, and "Correct" open on it. */
async function openCorrectNoticeReading(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { compliance: ["read", "write", "approve"] } }) });
  stub.route({ method: "PATCH", re: /document-intelligence-v2\/notices\/gn-1\/reading$/, reply: () => ok({ id: "gn-1" }) });
  stub.setTable("government_notices", [{
    id: "gn-1", client_id: CLIENT_ID, authority: "Income Tax Department", notice_type: "income_tax_notice", reference_no: "ITBA/AST/S/143(2)/2026-27/1", issue_date: "2026-09-20",
    response_due_date: "2026-10-20", description: "Details of expenses claimed", status: "open", ca_approved: false, created_at: "2026-09-21T00:00:00Z" }]);
  await page.goto(env.at("/compliance/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Correct", exact: true }).first().click();
  await modalOf(page).locator("#notice-issued").waitFor();
}

/** A client's TDS compliance screen on its §197 Certificates tab, with "Record Certificate" open and a vendor, a certificate number, a rate and an amount typed, so only the validity dates are left. */
async function openRecordLowerDeductionCertificate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "compute", "write"] } }) });
  stub.route({ method: "GET", re: /tds-workspace\/lower-deduction-certificates\?/, reply: () => ok({
    lower_deduction_certificates: [], has_more: false, limit: 200, max_limit: 200, vendors: [{ id: "v1", name: "Gamma Supplies" }] }) });
  stub.route({ method: "GET", re: /api\/tds\/sections$/, reply: () => ok({ sections: [{ section: "194C", section_197_eligible: true }], section_197_not_priced: [] }) });
  stub.route({ method: "POST", re: /tds-workspace\/lower-deduction-certificates$/, reply: () => ok({ id: "ldc-1" }) });
  await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "§197 Certificates", exact: true }).click();
  await page.getByRole("button", { name: "+ Record Certificate" }).click();
  await page.getByLabel("Vendor", { exact: true }).selectOption("v1");
  await page.getByLabel("Certificate number").fill("LDC/2025/0042");
  await page.getByLabel("Certified rate in percent (0 for nil)").fill("0.5");
  await page.getByLabel("Amount the certificate applies up to, in rupees").fill("500000");
}

/** Accounting > Recurring journals with "New template" open on a client, a name, two different accounts and an amount typed, so only the dates are left. */
export async function openRecurringJournalTemplate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/recurring-journals(\?|$)/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /api\/recurring-journals$/, reply: () => ok({ id: "rj-1" }) });
  stub.setTable("chart_of_accounts", [
    { id: "ca-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, account_code: "5010", account_name: "Rent expense", account_type: "Expense", is_active: true },
    { id: "ca-2", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, account_code: "2010", account_name: "Rent payable", account_type: "Liability", is_active: true },
  ]);
  await page.goto(`${env.base}/accounting/recurring/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New template", exact: true }).first().click();
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.locator("#rj-name").fill("Monthly office rent");
  await page.locator("#rj-dr").selectOption("ca-1");
  await page.locator("#rj-cr").selectOption("ca-2");
  await page.locator("#rj-amount").fill("125000");
}

const GSTIN_OF_THE_CLIENT = "27AAACA1234A1ZK";
const GSTR_FILED_SENTENCE = (form) => `Say the date this ${form} was filed on the portal. Recording it closes the period for new entries, and the lock message quotes the date — so it is asked for, not assumed.`;

/** A refusal inside a 200 with `success: false` and a sentence: the shape the GST workspace gave until POST-A-033 and other doors still give, which a screen must say. */
const refusal = (error) => ({ success: false, data: null, error });
/** The sentence the route says for a date filed before the period it declares had ended (`checked_filed_date`). Pinned to the Python by
 *  tests/test_the_drives_filing_sentences_are_the_servers.py, so a reworded server sentence fails there and not in a browser nobody runs. */
const inWords = (iso) => `${iso.slice(8)} ${"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
const GSTR_BEFORE_PERIOD_SENTENCE = (filed, end) => `A return cannot have been filed on ${inWords(filed)}, before the period it declares ended on ${inWords(end)}.`;
/** What the doors add for a GSTR-1: GSTN's two exceptions, and what to record for one of them (POST-A-851). A monthly GSTR-3B has neither. */
const GSTR1_EARLIER_ONLY_FOR = " The portal allows it earlier only for a casual taxable person and for a registration being cancelled. If this is one, record it first: the registration's type on GST > Registrations, or the day the registration ended.";
/** The MCA door's answer to a filing date before the financial year it declares has ended (routers/mca_workspace.py); an HTTP 200 with success:false. */
const MCA_BEFORE_YEAR_SENTENCE = "An AOC-4 for FY 2025-26 cannot have been filed before the year ended on 31 Mar 2026. Check the filing date. Nothing was changed.";
/** What the MCA door says when its insert fails (routers/mca_workspace.py, create_company and create_filing): an HTTP 500 since POST-A-033; the drive also answers it inside a 200, which the screen must say too. */
/** What an MCA door says when its write fails in a way nobody anticipated: `_could_not` in routers/mca_workspace.py, naming the door's own action (POST-A-392). */
const MCA_COULD_NOT_SENTENCE = (action) => `Could not ${action}. The cause has been logged; please try again, and report it if it keeps failing.`;
/** What `assert_client_access` raises (HTTP 404, core/authz.py) for a client the caller is not assigned to; the create doors of the client MCA and TDS tabs re-raise it. */
const CLIENT_NOT_FOUND_SENTENCE = "Not found";
/** What the statutory-values door says for a slab set with a hole in it (services/payroll/pt_schedule.py `put_pt_slabs`): an HTTP 422 whose detail is this sentence. */
const PT_UNCOVERED_SENTENCE = "These slabs do not cover every wage. They must start at 0, each band's upper bound must be the next band's lower bound, and the highest band must be left open ('and above'). A wage falling in a hole would come out as nil, which is indistinguishable from a state saying nothing is due.";
/** What the statutory-values screen says itself, before anything is sent. */
const PT_STATE_SENTENCE = "Choose the State these slabs are for.";
const PT_BAND_COMMA_SENTENCE = "Band 1: the amounts must be plain figures in rupees (commas only where an amount is usually grouped, as in 1,25,000).";
/** What the MCA door says for the one refusal a CA meets in the ordinary course, adding a director twice (routers/mca_workspace.py `create_director`, migration 038's UNIQUE (client_id, din)): an HTTP 200 with success:false. */
const MCA_DUPLICATE_DIN_SENTENCE = "This DIN is already recorded for this client.";
/** What the TDS door says for a failure nobody anticipated, here the challan (routers/tds_workspace.py `_could_not`): an HTTP 500 since POST-A-033; the drive also answers it inside a 200, which the screen must say too. */
const TDS_COULD_NOT_CHALLAN_SENTENCE = "Could not record the TDS challan. The cause has been logged; please try again, and report it if it keeps failing.";
/** What a box that refuses a date after today says about 15 October 2026 at the pinned clock (8 October 2026). */
const AFTER_TODAY_SENTENCE = "15 Oct 2026 is after today's date in India, 08 Oct 2026.";
/** The instant at which the browser's day is AHEAD of India's on Kiritimati (UTC+14): 17:30 on 8 October in India and 02:00 on 9 October there. At the instant every scenario is pinned to (08:00 UTC)
 *  the day is 8 October in Los Angeles, Kolkata and Kiritimati, so only a scenario that re-pins to this one can tell India's day from the browser's. */
const AHEAD_OF_INDIA = "2026-10-08T12:00:00Z";
/** The instant at which INDIA has moved on to the next day while UTC and Los Angeles have not: 00:30 on 9 October in India, 09:00 on 9 October on Kiritimati, 19:00 on 8 October in UTC and 12:00 in
 *  Los Angeles. A bound taken from the UTC clock, or from a browser that is behind India, refuses India's own today here; nothing pinned at 08:00 or at 12:00 UTC can see it, because at both the day in
 *  UTC is India's (found by the independent read of the seventeenth slice: the project's risk window, 18:30 to 24:00 UTC, was never pinned). */
const INDIA_NEXT_DAY = "2026-10-08T19:00:00Z";
/** The day the page itself says it is (its own clock, in the zone the context runs in), checked against the instant the scenario pinned: a re-pin that did not take would leave the
 *  scenario passing on a day every zone agrees about. */
async function assertBrowserDay(page, instant) {
  const seen = await page.evaluate(() => ({ day: new Date().toLocaleDateString("en-CA"), zone: Intl.DateTimeFormat().resolvedOptions().timeZone }));
  const expected = new Date(instant).toLocaleDateString("en-CA", { timeZone: seen.zone });
  assert.equal(seen.day, expected, `the page's clock is not at ${instant}: it says ${seen.day} in ${seen.zone}`);
  if (seen.zone === "Pacific/Kiritimati") assert.equal(seen.day, "2026-10-09", "the browser is not a day ahead of India on Kiritimati at this instant, so this scenario cannot tell the two days apart");
  return seen;
}
/** What the statutory-values screen says, derived from its boxes, when a notification names no source or one of its two days (the start of the sentence is enough to find it). */
const STATUTORY_REQUIRED_SENTENCE = "The notification reference, its date and the effective-from date are all required";
/** What the new-letter modal says while its Expiry box is before its Start box. */
const ENGAGEMENT_ORDER_SENTENCE = "Expiry date: it cannot be before the start date.";
/** What the lot dialog says while its Expires box is before its Manufactured box. */
const LOT_ORDER_SENTENCE = "Expires: it cannot be before the manufacture date.";
/** What the Move stock panel says of a quantity the server could not read. */
const TRANSFER_QUANTITY_SENTENCE = "Quantity: enter a number, like 5 or 12.5 (up to three decimals).";

/**
 * A route that answers a status change as the real filing doors do: a date before the period or year the filing declares ended is refused in the door's own
 * words, and any other date is accepted with `okBody`. The stubs used to answer success for every date, so a drive could record as filed a combination the server
 * refuses (found by an independent read of the thirteenth slice). `door` "422" is the calendar and obligation doors (HTTP 422, the sentence as `detail`, which the
 * API client RAISES); "200" is the MCA door (HTTP 200 with success false). `endOf(request body)` is the day the period or year ended, or null where there is none.
 */
function answersAnEarlyFilingDate({ door, dateKey, endOf, sentence, okBody }) {
  const early = (raw) => {
    let b;
    try { b = JSON.parse(raw); } catch { return null; }
    const end = endOf(b);
    return end && b[dateKey] && b[dateKey] < end ? { filed: b[dateKey], end } : null;
  };
  return door === "422"
    ? { status: (_req, raw) => (early(raw) ? 422 : 200), reply: (_req, raw) => { const e = early(raw); return e ? { detail: sentence(e) } : okBody; } }
    : { reply: (_req, raw) => { const e = early(raw); return e ? refusal(sentence(e)) : okBody; } };
}
/** The last day of the financial year a period "FY 2025-26" names (the MCA door reads a filing's year from it), or null. */
const yearEndOfFy = (period) => { const m = /FY (\d{4})-\d{2}/.exec(period ?? ""); return m ? `${Number(m[1]) + 1}-03-31` : null; };

/** The GST workspace's answer to a status change: a blank date on the move to submitted, and a date before the period ended, are refused in the
 *  route's own words. (A date after today is refused by the box before anything is sent, so the route's wording for it is never reached from here.) */
function gstStatusReply(form, periodEnd = "2026-09-30") {
  return (_req, raw) => {
    const b = JSON.parse(raw);
    if (b.status === "submitted") {
      if (!String(b.filed_date ?? "").trim()) return refusal(GSTR_FILED_SENTENCE(form));
      if (b.filed_date < periodEnd) return refusal(GSTR_BEFORE_PERIOD_SENTENCE(b.filed_date, periodEnd) + (form === "GSTR-1" ? GSTR1_EARLIER_ONLY_FOR : ""));
      // A return recorded as filed is answered with what became of its compliance obligation, in the server's words (gst-answers.json, POST-A-396).
      return ok({ status: b.status, filed_date: b.filed_date, arn: b.arn ?? null,
        compliance_obligation: GST_ANSWERS[form === "GSTR-1" ? "gstr1_submitted_obligation" : "gstr3b_submitted_obligation"][periodEnd === "2026-08-31" ? "082026" : "092026"] });
    }
    return ok({ status: b.status });
  };
}

/** GST > GSTR-1 with the client chosen and its build, approval and filing answered: nothing pressed yet. */
export async function atGstr1(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN_OF_THE_CLIENT }]);
  // The route's whole answer, amendments block included, as the builder writes it (gst-answers.json, POST-A-396): only the period and the GSTIN are this request's.
  // The firm-level page builds and keeps the return in one request (POST-A-619): the build route, never the client tab's compute.
  stub.route({ method: "POST", re: /api\/gst-workspace\/gstr1\/build$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr1_from_books,
    period: JSON.parse(raw).period, gstin: GSTIN_OF_THE_CLIENT, payload: { ...GST_ANSWERS.gstr1_from_books.payload, gstin: GSTIN_OF_THE_CLIENT, fp: JSON.parse(raw).period } }) });
  // The saved row the approval and the filing look up (the build's own save is a PostgREST write the stub answers, and reads answer these rows).
  stub.setTable("gstr1_returns", [{ id: "g1-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, period: "092026", gstin: GSTIN_OF_THE_CLIENT, status: "validated" }]);
  stub.route({ method: "PATCH", re: /gst-workspace\/gstr1\/g1-1\/status$/, reply: gstStatusReply("GSTR-1") });
  await page.goto(`${env.base}/gst/gstr1/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
}

/** GST > GSTR-1 built for a client and period, approved, with "Mark as Filed" open on an ARN: only the date is left. The opener's own writes
 *  (the build's save, the approval) are forgotten, so a row counts what the prompt writes. */
export async function openGstr1MarkFiled(env) {
  const { page, stub } = env;
  await atGstr1(env);
  await page.getByRole("button", { name: "Build GSTR-1", exact: true }).click();
  await page.getByRole("button", { name: "CA Approve", exact: true }).click();
  await page.getByRole("button", { name: "Mark as Filed", exact: true }).click();
  await page.getByLabel("ARN (Application Reference Number)", { exact: true }).fill("AA2710260000001");
  await page.locator("#gstr1-filed-date").waitFor();
  await stub.quiet();
  stub.forgetWrites();
}

/** GST > GSTR-3B computed for a client and period, approved, with "Mark as Filed" open on an ARN: only the date is left. */
export async function openGstr3bMarkFiled(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN_OF_THE_CLIENT }]);
  // The route's whole answer, the credit ledger and the set-off workings included, as the builder writes it (gst-answers.json, POST-A-396).
  // The firm-level page builds and keeps the return in one request (POST-A-619): the build route, never the client tab's compute.
  stub.route({ method: "POST", re: /api\/gst-workspace\/gstr3b\/build$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr3b_from_books,
    period: JSON.parse(raw).period, gstin: GSTIN_OF_THE_CLIENT, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN_OF_THE_CLIENT, ret_period: JSON.parse(raw).period } }) });
  // The three side reports (Rule 37, 37A and 43) are asked for after the build and may fail without failing the return: they are refused here,
  // which the page shows as "not checked" beside the figures, so no fixture of their large shapes is carried.
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The ITC working is not worked in this drive.") });
  stub.setTable("gstr3b_returns", [{ id: "g3-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, period: "092026", gstin: GSTIN_OF_THE_CLIENT, status: "validated" }]);
  stub.route({ method: "PATCH", re: /gst-workspace\/gstr3b\/g3-1\/status$/, reply: gstStatusReply("GSTR-3B") });
  await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
  await page.getByRole("button", { name: "CA Approve", exact: true }).click();
  await page.getByRole("button", { name: "Mark as Filed", exact: true }).click();
  await page.getByLabel("ARN (Application Reference Number)", { exact: true }).fill("AA2710260000002");
  await page.locator("#gstr3b-filed-date").waitFor();
  await stub.quiet();
  stub.forgetWrites();
}

/** GST > GSTR-3B computed for a client and period, the Rule 42 working on its year-end true-up with every amount typed as nil, so only
 *  "Paid on" is left (POST-B-093). The true-up itself is refused by the stub: the row is about the date the request carries. */
export async function openRule42TrueUp(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN_OF_THE_CLIENT }]);
  stub.route({ method: "POST", re: /api\/(gst\/gstr3b\/from-books|gst-workspace\/gstr3b\/build)$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr3b_from_books,
    period: JSON.parse(raw).period, gstin: GSTIN_OF_THE_CLIENT, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN_OF_THE_CLIENT, ret_period: JSON.parse(raw).period } }) });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The ITC working is not worked in this drive.") });
  stub.route({ method: "POST", re: /gst-workspace\/itc\/rule-42\/year$/, ...refuse("The Rule 42 true-up is not worked in this drive.") });
  await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
  const panel = page.getByRole("region", { name: "Rule 42 working" });
  await panel.getByRole("button", { name: /^Year-end true-up, / }).click();
  for (const input of await panel.locator("input[inputmode=decimal]").all()) await input.fill("0");
  await stub.quiet();
  stub.forgetWrites();
}

/** Team > Performance with one member and no appraisal yet, the appraisal box open with a rating chosen and an increment typed, so
 *  only "Takes effect from" is left (POST-A-589). The save is refused by the stub: the row is about the date the request carries. */
export async function openTeamAppraisal(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { team: ["read", "write"] } }) });
  const zero = { tasks_due: 0, tasks_on_time: 0, tasks_late: 0, tasks_done_when_unrecorded: 0, tasks_overdue: 0, tasks_open: 0,
    filings_due: 0, filings_on_time: 0, filings_late: 0, filings_filed_undated: 0, filings_not_required: 0, filings_overdue: 0,
    filings_open: 0, wait_median_days: null, wait_measured: 0, wait_unmeasured: 0, minutes_logged: 0, clients_carried: 0,
    client_filings_late: 0, client_filings_overdue: 0 };
  stub.route({ method: "GET", re: /api\/team\/performance\?/, reply: () => ok({ financial_year: "2026-27", from: "2026-04-01", to: "2027-03-31",
    as_of: "2026-10-08", scoped: false, not_counted: [],
    members: [{ user_id: "u-asha", name: "Asha Rao", email: "asha@example.com", role: "Executive", is_active: true, ...zero }] }) });
  stub.route({ method: "GET", re: /api\/team\/appraisals\?/, reply: () => ok({ financial_year: "2026-27", appraisals: [], payroll_note: "" }) });
  stub.route({ method: "PUT", re: /api\/team\/appraisals\/u-asha\?/, ...refuse("The appraisal is not saved in this drive.") });
  await page.goto(`${env.base}/team/performance/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Appraise", exact: true }).click();
  await page.getByRole("button", { name: "4", exact: true }).click();
  await page.getByLabel("Increment, ₹ a month").fill("5000");
  await stub.quiet();
  stub.forgetWrites();
}

/** A client's GST page on its GSTR-9 tab, the GSTR-9C working's Table 17 open, nothing recorded yet: "Day the GSTR-9C was furnished"
 *  (POST-A-600). The save is refused by the stub: the row is about the date the request carries. */
export async function openGstr9cTable17(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: [], gstr3b: [] }) });
  stub.route({ method: "GET", re: /api\/gstr9c\/reconciliation\?/, reply: () => ok(null) });
  stub.route({ method: "POST", re: /api\/gstr9c\/reconciliation$/, ...refuse("The GSTR-9C reconciliation is not saved in this drive.") });
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GSTR-9", exact: true }).click();
  await page.getByRole("button", { name: /^Table 17 — Late fee payable and paid/ }).click();
  await page.locator("#gstr9c-furnished-on").waitFor();
  await stub.quiet();
  stub.forgetWrites();
}

/** A client's GST page (compliance) on its GSTR-1 or GSTR-3B tab with one approved return, "Mark as filed" open: the dialog that records a filing and locks the period. */
function openClientGstFiling(tab, { second = false } = {}) {
  const [label, route, id] = tab === "gstr1" ? ["GSTR-1", "gstr1", "g1-1"] : ["GSTR-3B", "gstr3b", "g3-1"];
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
    const row = { id, period: "092026", gstin: GSTIN_OF_THE_CLIENT, status: "ca_approved", total_taxable_paise: 1000000,
      tax_liability_paise: 180000, itc_claimed_paise: 100000, net_tax_paise: 80000, cash_payable_paise: 80000 };
    // `second`: a second approved return (the month before) is listed too, and the dialog is left closed for the scenario to open.
    const rows = second ? [row, { ...row, id: id.replace("-1", "-0"), period: "082026" }] : [row];
    stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: tab === "gstr1" ? rows : [], gstr3b: tab === "gstr3b" ? rows : [] }) });
    for (const r of rows) stub.route({ method: "PATCH", re: new RegExp(`gst-workspace\\/${route}\\/${r.id}\\/status$`), reply: gstStatusReply(label, r.period === "092026" ? "2026-09-30" : "2026-08-31") });
    await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: label, exact: true }).click();
    if (second) { await page.getByRole("button", { name: "Mark as filed", exact: true }).nth(1).waitFor(); return; }
    await page.getByRole("button", { name: "Mark as filed", exact: true }).click();
    await page.getByLabel("ARN from the portal", { exact: true }).fill("AA2710260000003");
    await page.locator("#gst-mark-filed-date").waitFor();
    await stub.quiet();
    stub.forgetWrites();
  };
}

/** The client's GSTR-3B tab with "Compute from Books" open on a period: the optional "Date filed" box (it adds the section 50 interest). */
export async function openClientGstr3bCompute(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: [], gstr3b: [] }) });
  stub.route({ method: "POST", re: /api\/gst\/gstr3b\/from-books$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr3b_from_books,
    period: JSON.parse(raw).period, gstin: GSTIN_OF_THE_CLIENT, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN_OF_THE_CLIENT, ret_period: JSON.parse(raw).period } }) });
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GSTR-3B", exact: true }).click();
  await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();   // the header's; the empty list offers one too
  await page.getByLabel("GSTR-3B return period to compute (MMYYYY)", { exact: true }).fill("092026");
}

const TDS_BEFORE_QUARTER_SENTENCE = "A statement for Q2 FY 2026-27 cannot have been filed before the quarter ended on 30 Sep 2026. Check the date on the receipt.";

/** TDS > Returns with the client chosen on Q2 and its compute (built and kept in one request), approval and filing answered: nothing pressed yet. */
export async function atTdsReturns(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "write", "approve", "compute"] } }) });
  stub.route({ method: "POST", re: /api\/tds-workspace\/returns\/build$/, reply: (_req, raw) => ok({
    form: "26Q", tan: "MUMA12345B", deductor_name: "Acme Traders Pvt Ltd", financial_year: JSON.parse(raw).financial_year, quarter: JSON.parse(raw).quarter,
    quarter_end_date: "2026-09-30", total_tds_deducted_paise: 1000000, total_tds_deposited_paise: 1000000, deductee_count: 1,
    deductees: [], challans: [], validation_errors: [], warnings: [], saved: { id: "tr-1", status: "pending" } }) });
  // The route's own refusal of a date earlier than the end of the quarter the statement reports on (routers/tds_workspace.py).
  stub.route({ method: "PATCH", re: /api\/tds-workspace\/returns\/tr-1\/status$/, reply: (_req, raw) => {
    const b = JSON.parse(raw);
    if (b.status === "filed" && b.filing_date < "2026-09-30") return refusal(TDS_BEFORE_QUARTER_SENTENCE);
    return ok({ id: "tr-1", status: b.status });
  } });
  await page.goto(`${env.base}/tds/returns/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  // Q2 of FY 2026-27 has ended at the pinned 8 October 2026; the page's default quarter (Q3) has not, and the route refuses to approve it.
  await page.getByLabel("Quarter", { exact: true }).selectOption("Q2");
}

/** TDS > Returns computed for a client and quarter, approved, with "Mark as Filed" open on a PRN: only the date is left. */
export async function openTdsReturnMarkFiled(env) {
  const { page, stub } = env;
  await atTdsReturns(env);
  await page.getByRole("button", { name: "Compute 26Q", exact: true }).click();
  await page.getByRole("button", { name: "CA Approve", exact: true }).click();
  await page.getByRole("button", { name: "Mark as Filed", exact: true }).click();
  await page.getByLabel("PRN (Provisional Receipt Number)", { exact: true }).fill("PRN0000000001");
  await page.locator("#tds-filing-date").waitFor();
  await stub.quiet();
  stub.forgetWrites();
}

/** Tax > Computation for an individual on the old regime, the Run Computation section open: the "Loan sanctioned on" claim date (it alone decides section 80EE or 80EEA). */
/** Who the person is, which the computation asks and starts on no answer for (POST-A-998). */
export async function sayWhoIsTaxed(page) {
  await page.getByLabel("Resident in India in the year").selectOption("yes");
  await page.getByLabel("Age in the year").selectOption("under_60");
}
async function openComputationLoanDate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "approve", "compute"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, entity_type: "Individual" }]);
  stub.route({ method: "GET", re: /api\/income-tax\/financial-years$/, reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }], current_fy: "2026-27" }) });
  stub.route({ method: "GET", re: /api\/income-tax\/assessee-kind\?/, reply: () => ok({ kind: "individual", refusal: null, implies_business_income: false, unavailable_reliefs: [], basis_note: null, asks_about_members: false }) });
  // The engine is the server's: the request is the thing under test, and the answer is a refusal the page shows.
  stub.route({ method: "POST", re: /api\/income-tax\/compute$/, ...refuse("The computation is not run in this drive.") });
  await page.goto(env.at("/tax/computation/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Run Computation" }).click();
  await page.getByLabel("Tax regime", { exact: true }).selectOption("old");
  await sayWhoIsTaxed(page);
  await page.locator("#computation-loan-sanctioned-on").waitFor();
}

/** Year-end > Checklist for a finished year whose gratuity is not answered (POST-B-163), the form open on an actuary's figure with the figure and the name typed. */
/** Payroll > Leave > Record a leave, with somebody and a kind chosen. */
const openRecordLeave = async (env) => {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /payroll\/leave\/requests$/, reply: () => ok({ id: "r-1" }) });
  await openLeaveTab(env, { requests: [] });
  await page.getByRole("button", { name: "Record a leave", exact: true }).click();
  const form = page.getByRole("group", { name: "Record the leave" });
  await form.getByLabel("Employee").selectOption("emp-1");
  await form.getByLabel("Kind of leave").selectOption("k-el");
};

/** Payroll > Claims > Record a claim, with everything but its day. */
const openRecordClaim = async (env) => {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /payroll\/claims$/, reply: () => ok({ id: "c-9", status: "asked" }) });
  await openClaimsTab(env, { claims: [] });
  await page.getByRole("button", { name: "Record a claim", exact: true }).click();
  const form = page.getByRole("group", { name: "Record the claim" });
  await form.getByLabel("Employee").selectOption("emp-1");
  await form.getByLabel("Kind of claim").selectOption("k-phone");
  await form.getByLabel("Amount (₹)").fill("500");
  await form.getByLabel("What it was for").fill("Phone bill");
};

/** Payroll > Claims > Give a flexible benefit, with somebody and the sum. */
const openGiveFlexible = async (env) => {
  const { page, stub } = env;
  stub.route({ method: "PUT", re: /payroll\/claims\/flexible$/, reply: () => ok({ id: "p-1" }) });
  await openClaimsTab(env, { claims: [] });
  await page.getByRole("button", { name: "Give a flexible benefit", exact: true }).click();
  const form = page.getByRole("group", { name: "Give a flexible benefit for 2026-27" });
  await form.getByLabel("Employee").selectOption("emp-1");
  await form.getByLabel("For the whole year (₹)").fill("10,000");
};

/** Payroll > Setup > Leave rules, with a holiday half typed. */
const openLeaveHoliday = async (env) => {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /payroll\/leave\/setup/, reply: () => ok(leaveSetup()) });
  stub.route({ method: "PUT", re: /payroll\/leave\/holidays$/, reply: () => ok({ saved: 1, approved_on_new_holidays: 0 }) });
  await page.goto(env.at("/payroll/?tab=setup"), { waitUntil: "networkidle" });
  await page.getByRole("region", { name: "Holidays" }).getByLabel("Holiday", { exact: true }).fill("Diwali");
};

export const openGratuityProvision = async (env, { put, said = true } = {}) => {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { year_end: ["read", "write", "approve"], payroll: ["read", "write"], accounting: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/year-end\/engagements\/eng-1$/, reply: () => ok({ id: "eng-1", client_id: CLIENT_ID, financial_year: "2025-26", status: "draft", version: 1, created_at: "2026-04-05T00:00:00Z", updated_at: "2026-04-05T00:00:00Z" }) });
  stub.route({ method: "GET", re: /api\/year-end\/eng-1\/checklist$/, reply: () => ok([{ id: "c1", category: "Payroll", item_label: "Payroll reconciled", status: "pending", notes: null, completed_by: null, completed_at: null }]) });
  stub.route({ method: "GET", re: /api\/year-end\/eng-1\/gratuity-provision$/, reply: () => ok({
    state: "open", said: "Gratuity is not provided for in FY 2025-26: 2 people were on the payroll on 31 Mar 2026. Work it out, type an actuary's figure, or say why none is provided.",
    people: 2, answer: null, ledger_paise: 0, ledger_name: "Provision for Gratuity", ledger_gap: null,
    notes: { formula: "This is what each person has earned so far. It is not an actuary's valuation.", tax: "The provision is not deducted.", short_term: "The whole figure is shown under long-term provisions." } }) });
  stub.route({ method: "PUT", re: /api\/year-end\/eng-1\/gratuity-provision$/, ...(put ?? { reply: (_req, raw) => ok({ id: "gp-1", ...JSON.parse(raw) }) }) });
  await page.goto(env.at("/year-end/eng-1/?tab=checklist"), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: "Gratuity owed to the staff", exact: true });
  await panel.getByRole("button", { name: "Answer it", exact: true }).click();
  if (!said) return panel;
  await panel.getByLabel("What this year's accounts carry", { exact: true }).selectOption("actuary");
  await panel.getByLabel("Gratuity owed at the year end (₹)", { exact: true }).fill("5,00,000");
  await panel.getByLabel("Valued by", { exact: true }).fill("A Rao, FIAI");
  return panel;
};

const YEAR_END_DEBIT = "00000000-0000-4000-8000-0000000000a1";
const YEAR_END_CREDIT = "00000000-0000-4000-8000-0000000000a2";

/** Year-end > Adjustments for an engagement of the given FY, "New Adjustment" open with the description, accounts and amount typed: the adjusting entry's date is left. */
const openYearEndAdjustment = (fy) => async (env) => {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { year_end: ["read", "write", "approve"], accounting: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/year-end\/engagements\/eng-1$/, reply: () => ok({ id: "eng-1", client_id: CLIENT_ID, financial_year: fy, status: "draft", version: 1, created_at: "2026-04-05T00:00:00Z", updated_at: "2026-04-05T00:00:00Z" }) });
  stub.setTable("year_end_adjustments", []);
  stub.setTable("chart_of_accounts", [
    { id: YEAR_END_DEBIT, account_code: "5010", account_name: "Rent expense", account_type: "Expense", is_active: true, client_id: null },
    { id: YEAR_END_CREDIT, account_code: "2010", account_name: "Rent payable", account_type: "Liability", is_active: true, client_id: CLIENT_ID },
  ]);
  // The route answers the CREATED row, which the page puts at the end of its list.
  stub.route({ method: "POST", re: /api\/year-end\/eng-1\/adjustments$/, reply: (_req, raw) => ok({
    id: "adj-1", engagement_id: "eng-1", reference_no: null, status: "draft", created_at: "2026-10-08T08:00:00Z", ...JSON.parse(raw) }) });
  await page.goto(env.at("/year-end/eng-1/?tab=adjustments"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Adjustment" }).first().click();
  await page.getByLabel("Description", { exact: true }).fill("Accrual for outstanding rent - March");
  // The two account columns hold a ledger account's id (uuid, migration 293), so the form PICKS an account from the client's chart (its own and the
  // firm-level ones: what migration 570 accepts) and sends the id.
  await pick(page, page.locator('button[aria-label="Debit Account"]'), "Rent expense");
  await pick(page, page.locator('button[aria-label="Credit Account"]'), "Rent payable");
  await page.getByLabel("Amount (₹)", { exact: true }).fill("125000");
};

const RECURRING_JOURNAL = {
  id: "rjt-1", client_id: CLIENT_ID, name: "Monthly office rent", frequency: "monthly", day_of_month: 1, narration: null,
  start_date: "2026-11-01", end_date: "2027-10-31", next_run_date: "2026-11-01", status: "active",
  lines: [
    { id: "rjl-1", template_id: "rjt-1", account_id: "ca-1", debit_paise: 12500000, credit_paise: 0, narration: null, sort_order: 0 },
    { id: "rjl-2", template_id: "rjt-1", account_id: "ca-2", debit_paise: 0, credit_paise: 12500000, narration: null, sort_order: 1 },
  ],
};

/** Accounting > Recurring journals with one template that stops on 31/10/2027, "Edit" open on it: the stop date is the box to clear. */
export async function openEditRecurringJournal(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/recurring-journals(\?|$)/, reply: () => ok([RECURRING_JOURNAL]) });
  stub.route({ method: "PATCH", re: /api\/recurring-journals\/rjt-1$/, reply: () => ok(RECURRING_JOURNAL) });
  stub.setTable("chart_of_accounts", [
    { id: "ca-1", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, account_code: "5010", account_name: "Rent expense", account_type: "Expense", is_active: true },
    { id: "ca-2", firm_id: "00000000-0000-4000-8000-0000000000f1", client_id: CLIENT_ID, account_code: "2010", account_name: "Rent payable", account_type: "Liability", is_active: true },
  ]);
  await page.goto(`${env.base}/accounting/recurring/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Edit", exact: true }).first().click();
  await page.locator("#rj-end").waitFor();
}

export const RECURRING_BILL = {
  id: "rb-1", client_id: CLIENT_ID, vendor_id: "ven-1", title: "Office rent", description: null, frequency: "monthly",
  start_date: "2026-11-01", end_date: "2027-10-31", next_run_date: "2026-11-01", notes: null, is_inter_state: false, is_reverse_charge: false, status: "active",
  lines: [{ id: "rbl-1", service_catalogue_id: ITEM.id, description: "Consulting", hsn_sac: null, unit: null, quantity: 1, rate_paise: 5000000,
    gst_rate_bps: 1800, is_service: true, itc_eligible: true, blocked_credit_reason: null, tds_applicable: false, expense_account_id: null }],
};

/** Purchases > Recurring bills with one template that stops on 31/10/2027, "Edit" open on it. */
export async function openEditRecurringBill(env, onTheLine = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/recurring-purchase-bills\?/, reply: () => ok([{ ...RECURRING_BILL, lines: RECURRING_BILL.lines.map((l) => ({ ...l, ...onTheLine })) }]) });
  stub.route({ method: "PUT", re: /api\/recurring-purchase-bills\/rb-1$/, reply: () => ok(RECURRING_BILL) });
  stub.setTable("service_catalogue", [{ ...ITEM, kind: "service" }]);
  await page.goto(env.at("/purchases/?tab=recurring"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Edit", exact: true }).first().click();
  await page.locator("#rec-bill-end").waitFor();
}

/** Purchases > Recurring bills with "New Template" open on a vendor, a name and one product line, so only the dates are left. */
export async function openRecurringBillTemplate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/recurring-purchase-bills\?/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /api\/recurring-purchase-bills$/, reply: () => ok({ id: "rb-1" }) });
  stub.setTable("service_catalogue", [{ ...ITEM, kind: "service" }]);
  await page.goto(env.at("/purchases/?tab=recurring"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Template" }).first().click();
  await pick(page, page.locator('button[aria-label="Vendor"]'), "Gamma Supplies");
  await page.getByLabel("Name", { exact: true }).fill("Office rent");
  await pick(page, page.locator('button[aria-label="Product or service for line 1"]'), "Consulting");
  await page.getByLabel("Rate (₹)", { exact: true }).fill("50000");
}

export const RECURRING_INVOICE = {
  id: "ri-1", client_id: CLIENT_ID, customer_id: CUSTOMER.id, title: "Monthly bookkeeping", description: null, frequency: "monthly",
  start_date: "2026-11-01", end_date: "2027-10-31", next_run_date: "2026-11-01", notes: null, is_inter_state: false, status: "active",
  supply_type: "taxable", invoice_type: "Regular", is_reverse_charge: false,
  lines: [{ service_catalogue_id: ITEM.id, description: "Consulting", hsn_sac: "998313", quantity: 1, rate_paise: 5000000, gst_rate_bps: 1800, is_service: true }],
};

/** Sales > Recurring with "New Template" open on a customer, a title and one product line, so only the dates are left. */
export async function openRecurringInvoiceTemplate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"], sales: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/recurring-invoices\?/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /api\/recurring-invoices$/, reply: () => ok({ id: "ri-1" }) });
  stub.setTable("service_catalogue", [{ ...ITEM, kind: "service" }]);
  await page.goto(env.at("/sales/?tab=recurring"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Template" }).first().click();
  await pick(page, page.locator('button[aria-label="Customer"]'), "Beta Stores");
  await page.getByLabel("Title", { exact: true }).fill("Monthly bookkeeping");
  await pick(page, page.locator('button[aria-label="Line 1 product or service"]'), "Consulting");
  await page.getByLabel("Line 1 rate (₹)", { exact: true }).fill("50000");
}

/** Sales > Recurring with one template that stops on 31/10/2027, "Edit" open on it: the stop date is the box to clear. */
export async function openEditRecurringInvoice(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"], sales: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/recurring-invoices\?/, reply: () => ok([RECURRING_INVOICE]) });
  stub.route({ method: "PUT", re: /api\/recurring-invoices\/ri-1$/, reply: () => ok(RECURRING_INVOICE) });
  stub.setTable("service_catalogue", [{ ...ITEM, kind: "service" }]);
  await page.goto(env.at("/sales/?tab=recurring"), { waitUntil: "networkidle" });
  await page.locator('button[title="Edit"]').first().click();
  await page.locator("#rec-inv-end").waitFor();
}

/** Accounting > Trial balance import taken to its Review step with a small balanced CSV and a client chosen, so only the opening date is left. */
async function openTrialBalanceImport(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  // The real service echoes the date it posted as (the typed one, or the client's financial year start for a blank box) and reports the lines it wrote.
  stub.route({ method: "POST", re: /api\/accounting\/trial-balance\/import$/, reply: (_req, raw) => ok({
    posted: true, journal_entry_id: "j-tb", opening_date: JSON.parse(raw).opening_date ?? "2026-04-01", accounts: 2, adjustment_lines: 2,
    total_debit_paise: 10000000, total_credit_paise: 10000000 }) });
  // A client's Accounting > Opening Balances, where the importer lives since POST-A-678 (it was a firm page with a client picker).
  await page.goto(env.at("/accounting/?tab=opening-balances"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Import a trial balance", exact: true }).click();
  await page.locator('input[aria-label="Trial balance CSV file to upload"]').setInputFiles({
    name: "tb.csv", mimeType: "text/csv", buffer: Buffer.from("Account name,Debit,Credit\nCash at bank,100000,\nShare capital,,100000\n") });
  await page.getByRole("button", { name: "Next: Review", exact: true }).click();
  await page.getByRole("button", { name: /^Import \d+ Accounts$/ }).waitFor();
}

/** Purchases > Payments with "Record Payment" open on a vendor and an amount, so only the date is left. */
export async function openVendorPayment(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  stub.route({ method: "POST", re: /api\/purchase-payments\/?$/, reply: () => ok({ id: "pp-1" }) });
  await page.goto(env.at("/purchases/?tab=payments"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record Payment" }).first().click();
  await pick(page, page.locator('button[aria-label="Vendor"]'), "Gamma Supplies");
  await page.getByLabel("Amount (₹)", { exact: true }).fill("25000");
  await choose(page, "cash");
}

/** Purchases > Payments > Apply on a payment made in dollars before its bill (POST-A-957): the dialog, with the whole of it typed against the one bill it can go to. */
export async function openForeignAdvance(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"] } }) });
  stub.setTable("purchase_payments", [{ id: "pp-usd", client_id: "c1", vendor_id: "v1", payment_no: "VPMT-2627-0009", payment_date: "2026-09-10", amount_paise: 8400000, unallocated_paise: 8400000,
    payment_mode: "bank", txn_currency: "USD", exchange_rate: 84, txn_amount: 100000, is_reversed: false, vendors: { name: "Gamma Supplies" } }]);
  const said = { currency: "USD", minor_unit: 2, applied_on: "2026-10-05", left: 100000, left_after: 0, carried_paise: 8400000, carried_after_paise: 0, difference_paise: -400000, lines: [],
    why: "The bills were booked at ₹80,000.00 and this part of the advance is carried at ₹84,000.00. The ₹4,000.00 between them is an exchange loss on 5 Oct 2026." };
  stub.route({ method: "POST", re: /api\/foreign-advances\/payment\/pp-usd\/(preview|apply)$/, reply: () => ok(said) });
  stub.route({ method: "GET", re: /api\/foreign-advances\/payment\/pp-usd$/, reply: () => ok({ kind: "payment", paid_no: "VPMT-2627-0009", paid_on: "2026-09-10", currency: "USD", minor_unit: 2,
    left: 100000, carried_paise: 8400000, documents: [{ document_id: "b-usd", document_no: "US-77", document_date: "2026-09-20", left: 100000, exchange_rate: "80" }] }) });
  await page.goto(env.at("/purchases/?tab=payments"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Apply", exact: true }).first().click();
  await page.getByRole("button", { name: "All", exact: true }).click();
}

/** The page of a client that is an LLP (POST-A-614), on its Partners tab with nobody recorded, or on Form 11 with one offence compounded in the year waiting for its day. */
export function openLlp(where) {
  return async (env) => {
    const { page, stub } = env;
    const partner = { id: "lp-1", kind: "individual", name: "Asha Kulkarni", designated: true, identifier_kind: "DPIN", identifier: "00012345", appointed_on: "2020-04-01", ceased_on: null,
      obligation_paise: 50000000, received_paise: 50000000, resident_in_india: true };
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { mca: ["read", "write", "approve"] } }) });
    stub.route({ method: "GET", re: /api\/llp\/[^/]+\/partners$/, reply: () => ok({ partners: where === "partner" ? [] : [partner], llpin: "AAA-1234" }) });
    stub.route({ method: "POST", re: /api\/llp\/[^/]+\/partners$/, reply: () => ok(partner) });
    const form = { client: { name: "Alpha LLP", llpin: "AAA-1234", pan: null }, financial_year: "2025-26", from: "2025-04-01", to: "2026-03-31", due_date: "2026-05-30", small: true, steps: [], before: "",
      form_version: "", gaps: [], cost: { filed_on: "2026-05-01", days_late: 0, normal_fee_paise: 10000, late_fee_paise: 0, total_paise: 10000, why: null, note: "" }, penalty: null, partners: [partner],
      partner_count: 1, designated_count: 1, obligation_paise: 50000000, received_paise: 50000000, turnover_paise: 0, turnover_above_five_crore: false, certified_by: { who: null, words: "", rule: "" },
      summary: [], answers: {} };
    stub.route({ method: "GET", re: /api\/llp\/[^/]+\/form-11\?/, reply: () => ok(form) });
    stub.route({ method: "PUT", re: /api\/llp\/[^/]+\/form-11\?/, reply: () => ok(form) });
    stub.setTable("clients", [{ ...CLIENT_ROW, entity_type: "LLP" }]);
    await page.goto(`${env.base}/clients/${CLIENT_ID}/compliance/mca/`, { waitUntil: "networkidle" });
    if (where === "partner") {
      await page.getByRole("button", { name: "Add a partner", exact: true }).first().click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel(/^Name/).first().fill("Asha Kulkarni");
      await dialog.getByLabel("Designated partner", { exact: true }).selectOption("yes");
      await dialog.getByText("A change of designation or name, and notes").click();
    } else {
      await page.getByRole("button", { name: "Form 11", exact: true }).click();
      await page.getByRole("button", { name: "Add an offence compounded", exact: true }).click();
      await page.getByLabel("Compounding 1, section", { exact: true }).fill("34(5)");
      await page.getByLabel("Compounding 1, offence", { exact: true }).fill("Form 8 filed late");
    }
  };
}

/** TDS > Property, rent and large payments (POST-A-592): the form with a first instalment of a house, or a worked-out draft with the dialog that records it filed. */
export function openOwnStatements(where, { change = (row) => row, post } = {}) {
  return async (env) => {
    const { page, stub } = env;
    const prepared = { label: "Land or a building bought", section: "section 393(1) [Table: Sl. No. 3(i)] of the Income-tax Act 2025", form: "Form 141", schedule: "Schedule B", year: "2026-27", refused: null,
      payees: [{ name: "Asha Rao", base_paise: 800000000, rate_bps: 100, tax_paise: 8000000, why: "1%", asks: [], ways: [] }], tax_paise: 8000000, asks: [], notes: [], due_date: "2026-10-30",
      certificate: { form: "Form 132", due_date: "2026-11-14" }, late: { parts: [], interest_paise: 0, fee_paise: 0, to: "2026-10-08", running: true } };
    const row = { id: "os-1", kind: "property", event_on: "2026-09-15", deducted_on: "2026-09-15", status: "draft", acknowledgement_no: null, filed_on: null, paid_on: null, bsr_code: null, challan_serial: null,
      facts: { mode: "lumpsum", client_share_bps: 10000, other_payers: [] }, payees: [{ name: "Asha Rao", pan_state: "valid", pan: "ABCPR1234K", share_bps: 10000, paid_paise: 800000000 }], prepared, boxes: [] };
    const shown = change(structuredClone(row));
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "compute", "approve"] } }) });
    stub.route({ method: "GET", re: /api\/tds\/challan-statements\/[^/]+$/, reply: () => ok({ payer: { name: "Alpha", pan: null, entity_type: "Individual" }, is_a_person_or_huf: true, statements: where === "form" ? [] : [shown] }) });
    stub.route({ method: "POST", re: /api\/tds\/challan-statements\/[^/]+$/, ...(post ?? { reply: () => ok(row) }) });
    stub.route({ method: "POST", re: /api\/tds\/challan-statements\/[^/]+\/os-1\/filed$/, reply: () => ok({ statement: { ...row, status: "filed" }, calendar: { closed: true, message: "Closed." } }) });
    await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Property, rent and large payments", exact: true }).click();
    if (where === "form") {
      await page.getByRole("button", { name: "Record a payment", exact: true }).first().click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel(/^Name/).first().fill("Asha Rao");
      await dialog.getByLabel("PAN number", { exact: true }).first().fill("ABCPR1234K");
      await dialog.getByLabel(/^Paid to them now/).fill("80,00,000");
      await dialog.locator("#own-event").fill("15/09/2026");
      return;
    }
    await page.getByRole("button", { name: "Open the statement for Asha Rao", exact: true }).click();
    if (where === "opened") return;
    await page.getByRole("button", { name: "The client has filed it", exact: true }).click();
    await page.getByLabel(/^Acknowledgement number/).fill("AK12345");
    if (where === "filed") await page.locator("#own-paid-on").fill("20/09/2026"); else await page.locator("#own-filed-on").fill("20/09/2026");
  };
}

/** The sales invoice's product picker opened to its pinned "+ Add Product/Service" row, which opens the Products & Services panel (a slide-over). `how` is "new" (its New Product/Service dialog, filled with
 *  a name, the kind Product and an opening quantity, so the box for the day that quantity is on hand as of is drawn) or "import" (its Import button, which asks for the one day an opening-stock file is as of). */
function openCatalogue(how) {
  return async (env) => {
    const { page, stub } = env;
    stub.route({ method: "POST", re: /api\/service-catalogue\/?$/, reply: () => ok({ ...ITEM, id: "sc-new", name: "Copier paper", kind: "good" }) });
    stub.route({ method: "POST", re: /api\/service-catalogue\/bulk$/, reply: () => ok({ created: [{ id: "sc-9", name: "Copier paper" }], duplicates: [], errors: [] }) });
    await page.goto(env.at("/sales/invoices/new/edit/"), { waitUntil: "networkidle" });
    await page.click('button[aria-label="Line 1 product or service"]');
    await page.locator("[role=listbox] [role=option]", { hasText: "Add Product/Service" }).first().click();
    if (how === "import") {
      await page.getByRole("button", { name: "Import", exact: true }).click();
      await page.locator("#catalogue-import-opening-date").waitFor({ timeout: 10000 });
      return;
    }
    await page.getByRole("button", { name: "New Product/Service" }).click();
    const dialog = page.getByRole("dialog").last();
    await dialog.getByPlaceholder("e.g. Statutory Audit, Steel Rod").fill("Copier paper");
    await dialog.getByLabel("Kind").selectOption("good");
    await dialog.getByLabel("Opening quantity (optional)").fill("10");
    await page.locator('input[aria-label="Opening balance as of"]').waitFor({ timeout: 10000 });
  };
}

/** Settings > Multi-currency with the firm entitled, so the Exchange rates panel under the register is drawn; a rate typed, only its date left. */
async function openFxRates(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { settings: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/currencies\/entitlement$/, reply: () => ok({ platform: { on: true }, firm: { on: true } }) });
  stub.route({ method: "GET", re: /api\/currencies\/rate-types$/, reply: () => ok({ rate_types: ["booking", "gst_notified", "customs", "closing"].map((code) => ({ code, meaning: `The ${code} rate.` })) }) });   // the four codes the fx_rates CHECK admits
  stub.route({ method: "GET", re: /api\/currencies\/rates\?/, reply: () => ok({ rates: [] }) });
  stub.route({ method: "PUT", re: /api\/currencies\/rates$/, reply: () => ok({ rate: "83.42", replaced: false }) });
  await page.goto(`${env.base}/settings/multi-currency/`, { waitUntil: "networkidle" });
  await page.locator("#fx-base").fill("USD");
  await page.locator("#fx-type").selectOption("booking");
  await page.locator("#fx-rate").fill("83.42");
}

/** The Overdue Interest tab with one customer that owes interest, so "Prepare draft invoice" is offered; only the as-at date is left to type. */
async function openOverdueInterest(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { sales: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/late-interest\/preview\?/, reply: () => ok({
    as_of: "2026-10-08", convention: { statement: "stub", day_count: "stub", as_of: "2026-10-08" },
    statutory_reading: { section: "stub", grade: "S", text: "stub" }, caveats: [], gaps: [],
    totals: { interest_paise: 1_200_00, parties_with_interest: 1, parties_without_terms: 0, overdue_outstanding_paise: 50_000_00 },
    parties: [{ customer_id: "c-beta", customer_name: "Beta Stores", terms_set: true, terms: { rate_bps: 1800, grace_days: 0, basis: "simple" },
      overdue_outstanding_paise: 50_000_00, interest_paise: 1_200_00, documents: [] }] }) });
  stub.route({ method: "GET", re: /api\/late-interest\/terms\?/, reply: () => ok({ customers: [] }) });
  stub.route({ method: "POST", re: /api\/late-interest\/drafts$/, reply: () => ok({ drafts: [], not_drafted: [], failed: [], caveats: [] }) });
  await page.goto(env.at("/sales/?tab=interest"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Prepare draft invoice" }).first().waitFor();
}

/** Inventory with the cost formula panel above the register, its "Record" form open on a formula; only the effective date is left. */
async function openCostFormula(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { inventory: ["read", "write"], accounting: ["read", "write"] } }) });
  const policy = { client_id: CLIENT_ID, method: "moving_average", label: "Moving average", is_recorded: false, unrecorded_means: "Not recorded.",
    methods: [{ value: "moving_average", label: "Moving average" }, { value: "fifo", label: "First in, first out" }],
    standard_cost_refused: "Standard cost is not offered.", as5_disclosure: "stub", earliest_date_a_change_can_take_effect: null, methods_used: [] };
  stub.route({ method: "GET", re: /api\/inventory\/costing-policy\?/, reply: () => ok(policy) });
  stub.route({ method: "PUT", re: /api\/inventory\/costing-policy$/, reply: () => ok({ ...policy, is_recorded: true }) });
  await page.goto(env.at("/inventory/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record", exact: true }).first().click();
  await page.locator("#cost-formula-from").waitFor();
}

/** Payroll > Inputs with one salary structure and one employee, "Apply to employees" open with the employee ticked and a gross typed; only the date is left. */
export async function openApplyStructure(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
  stub.route({ method: "GET", re: /api\/payroll\/employees\?/, reply: () => ok([{
    id: "emp-1", name: "Asha Rao", designation: "Accountant", basic_paise: 40_000_00, hra_percent: 40, pf_applicable: true, esi_applicable: false, pt_applicable: true, status: "active" }]) });
  stub.route({ method: "GET", re: /api\/payroll\/salary-structures\?/, reply: () => ok([{
    id: "st-1", name: "Grade A", basic_percent: 50, hra_percent: 40, pf_applicable: true, esi_applicable: false }]) });
  stub.route({ method: "POST", re: /salary-structures\/st-1\/apply$/, reply: () => ok({ applied: 0, preview: true, employees: [], notes: [] }) });
  await page.goto(env.at("/payroll/?tab=inputs"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Apply to employees" }).first().click();
  await page.getByLabel("Apply to Asha Rao").check();
  await page.getByLabel("Gross salary (₹) — Asha Rao").fill("80000");
}

/** Payroll > Opening with one employee, "Record" under Other employers open and everything but its three dates filled in. */
async function openOtherEmployerSalary(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
  stub.route({ method: "GET", re: /api\/payroll\/other-employer-salary\?/, reply: () => ok({
    financial_year: "2026-27", form: "Form 122", rule: "rule 204 of the Income-tax Rules 2026", section: "section 392(4) of the Income-tax Act 2025",
    which_figure: "stub", carries: "stub", does_not_carry: "stub", open_reading: null, rows: [],
    employees: [{ employee_id: "emp-1", employee_name: "Asha Rao", joining_date: "2026-10-01" }] }) });
  stub.route({ method: "POST", re: /api\/payroll\/other-employer-salary$/, reply: () => ok({ id: "oe-1" }) });
  await page.goto(env.at("/payroll/?tab=opening"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record", exact: true }).click();
  await page.locator("#oe-employee").selectOption("emp-1");
  await page.locator("#oe-name").fill("Earlier Employer Pvt Ltd");
  await page.locator("#oe-salary").fill("900000");
  await page.locator("#oe-tds").fill("45000");
  await page.locator("#oe-pt").fill("0");
}

/** Payroll > Bonus with one employee, the dismissal form open and everything but its date chosen. */
export async function openBonusDismissal(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
  stub.route({ method: "GET", re: /payroll\/bonus-register\?/, reply: () => ok(BONUS_REGISTER) });
  stub.route({ method: "PUT", re: /payroll\/bonus-disqualification$/, reply: () => ok({ recorded: true }) });
  await page.goto(env.at("/payroll/?tab=bonus"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add a dismissal", exact: true }).click();
  await page.getByLabel("Employee", { exact: true }).selectOption("emp-1");
  await page.getByLabel("Dismissed for", { exact: true }).selectOption("fraud");
}

/** Payroll > Outputs with one released month, "Declare a month" open and everything but the portal's date chosen. */
export async function openDeclaredMonth(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
  stub.route({ method: "GET", re: /payroll\/runs\?/, reply: () => ok([{ id: "run-1", month: "2026-09", status: "finalized" }]) });
  stub.route({ method: "GET", re: /ecr-sequence$/, reply: () => ok(EPFO_ORDER) });
  stub.route({ method: "POST", re: /ecr-months$/, reply: () => ok({ recorded: true }) });
  await page.goto(env.at("/payroll/?tab=outputs"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Declare a month" }).click();
  await page.getByLabel("What happened", { exact: true }).selectOption("run_elsewhere");
  await page.getByLabel("Is it done?", { exact: true }).selectOption("done");
}

/** The bonus register of the year with two laws, and EPFO's order with one month nobody recorded: the server's shapes, for the two above and payrollDecisions.mjs. */
export const BONUS_REGISTER = {
  accounting_year: "2025-26", rate_bps: 833, rate_is_the_statutory_minimum: true, rate_question: null, minimum_wage_monthly_paise: 700000,
  scheduled_employment: null, eligible_count: 0, excluded_count: 0, waiting_count: 1, due_date: "2026-11-30", declaration: null, governing_law: null,
  laws: [{ value: "payment_of_bonus_act_1965", label: "Payment of Bonus Act 1965" }, { value: "code_on_wages_2019", label: "Code on Wages 2019" }],
  law_question: "Which law does the employer follow for the bonus of 2025-26?", disqualified: [],
  section_9_grounds: [{ value: "fraud", label: "Fraud" }, { value: "conviction_for_sexual_harassment", label: "Conviction for sexual harassment" }],
  employees: [{ employee_id: "emp-1", employee_name: "Asha Rao", eligible: true, months_worked: 12, working_days: 290, monthly_salary_paise: 700000,
    calculation_base_monthly_paise: null, wages_counted_paise: null, minimum_paise: null, payable_paise: null, maximum_paise: null,
    law: null, other_law: null, other_payable_paise: null, reasons: [], gaps: [],
    questions: ["₹7,000.00 under the Code on Wages, ₹4,998.00 under the Payment of Bonus Act 1965 (the law before 21-11-2025). Record on the bonus register which law this employer follows for the year."] }],
  total_payable_paise: null, total_minimum_paise: null, total_maximum_paise: null, notes: ["Nothing is posted from this screen."], gaps: ["Record which law the employer follows."],
};
export const EPFO_ORDER = {
  outstanding: ["2026-09"], months_known_from: "2026-07", unknown_between: ["2026-08"],
  note: "EPFO is waiting for 1 wage month, and blocks them out of order: 2026-09. File 2026-09 first. Nothing is recorded for 2026-08.",
  filings: [{ id: "f-1", wage_month: "2026-07", description: "2026-07 declared: run on paper or with another provider, return filed and approved", declared_kind: "run_elsewhere" },
    { id: "f-2", wage_month: "2026-06", description: "2026-06 regular (approved)", declared_kind: null }],
  declared_kinds: [{ value: "run_elsewhere", label: "Run on paper or with another provider", done: "Return filed and approved", pending: "Return not filed yet", takes_return_file_id: true },
    { value: "no_employees", label: "No employees that month", done: "Administrative charge paid (Direct Challan Entry)", pending: "Administrative charge not paid yet", takes_return_file_id: false }],
};

/** Opens a form on a 1440 by 720 screen, a smaller laptop's, so that a dialog taller than 720 pixels must scroll to keep its Save in reach. */
const onAShortScreen = (open) => async (env) => {
  await env.page.setViewportSize({ width: 1440, height: 720 });
  await open(env);
};

/**
 * The Deadlines screen with one obligation that is ready to file and the "Mark as Filed" prompt open on it. The prompt is the
 * one shared by Deadlines (single and bulk), a client's Compliance tab and Practice → Compliance, so this one row drives all of them.
 */
async function openMarkFiled(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { compliance: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /compliance\/reopenable-types$/, reply: () => ok({ obligation_types: [], max_reason_chars: 500 }) });
  stub.route({
    method: "GET", re: /compliance\/obligations(\?|$)/,
    reply: () => ok({ obligations: [{
      id: "ob-1", client_id: CLIENT_ID, compliance_type: "GSTR-3B", obligation_type: "GSTR3B", status: "Ready To File",
      period_start: "2026-09-01", period_end: "2026-09-30", due_date: "2026-10-20", filed_date: null, acknowledgement_no: null,
      notes: null, period_label: "GSTR-3B September 2026",
    }], total: 1 }),
  });
  stub.route({ method: "POST", re: /compliance\/obligations\/ob-1\/mark-filed$/, ...answersAnEarlyFilingDate({
    door: "422", dateKey: "filed_date", endOf: () => "2026-09-30", sentence: (e) => GSTR_BEFORE_PERIOD_SENTENCE(e.filed, e.end), okBody: ok({ id: "ob-1", status: "Filed" }) }) });
  await page.goto(`${env.base}/deadlines/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Mark Filed", exact: true }).first().click();
  await modalOf(page).getByRole("button", { name: "Confirm Filed", exact: true }).waitFor();
}

/** Prepare returns with one client's GSTR-1 approved, and the box that records its filing open (POST-B-328). */
async function openReturnsDeskRecord(env) {
  const { page, stub } = env;
  stub.route({ method: "PATCH", re: /api\/gst-workspace\/gstr1\/r1\/status$/, ...answersAnEarlyFilingDate({
    door: "422", dateKey: "filed_date", endOf: () => "2026-09-30", sentence: (e) => GSTR_BEFORE_PERIOD_SENTENCE(e.filed, e.end), okBody: ok({ id: "r1", status: "submitted" }) }) });
  await atTheDesk(env, () => [deskRow(1, "Asha Traders", "approved")]);
  await page.getByRole("button", { name: "Record the return of Asha Traders as filed" }).click();
  await page.locator("#desk-filed-on").waitFor();
}

/** The expiring e-way bills panel on Deadlines: the one date box that records a fact the CA took on the NIC portal (an extension). */
async function openEwayExtension(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "compute", "approve"], compliance: ["read", "write", "approve"] } }) });
  stub.route({
    method: "GET", re: /eway-bill\/expiring/,
    reply: () => ok({
      as_of: "2026-10-08", horizon_days: 2, expired: 0, expires_today: 0, expiring: 1, undeterminable: 0, caveats: [],
      bills: [{ record_id: "ew-9", client_id: CLIENT_ID, invoice_number: "INV-0007", ewb_number: "141000000009",
        valid_upto: "2026-10-09", source: "recorded", days_left: 1, state: "expiring", gap: null }],
    }),
  });
  stub.route({ method: "POST", re: /eway-bill\/records\/ew-9\/extend$/, reply: () => ok({ id: "ew-9" }) });
  await page.goto(`${env.base}/deadlines/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record extension", exact: true }).click();
  await page.getByPlaceholder("Reason recorded on the portal").fill("Vehicle breakdown on the road");
}

async function openInvoicePayment(env) {
  const drawer = await openInvoiceDrawer(env, "issued");
  env.stub.route({ method: "POST", re: /receipts\/$/, reply: () => ok({ id: "r1" }) });
  await drawer.getByRole("button", { name: "Record Payment" }).first().click();
  await modalOf(env.page).getByRole("button", { name: "Record Payment", exact: true }).waitFor();
  await choose(modalOf(env.page), "cash");
}
async function openBillPayment(env) {
  const drawer = await openBillDrawer(env, "received");
  env.stub.route({ method: "POST", re: /purchase-payments$/, reply: () => ok({ id: "pp1" }) });
  await drawer.getByRole("button", { name: "Record Payment" }).first().click();
  await modalOf(env.page).getByRole("button", { name: "Record Payment", exact: true }).waitFor();
  await choose(modalOf(env.page), "cash");
}
/** The invoice drawer for an issued invoice that has a DRAFT e-invoice record and a DRAFT e-way bill record, which is when it offers Record. */
const IRN_RECORD = { id: "ei-1", sales_invoice_id: "inv-9", status: "draft", irn: null, created_at: "2026-10-01T00:00:00Z" };
const EWAY_RECORD = { id: "ew-1", sales_invoice_id: "inv-9", status: "draft", ewb_number: null, created_at: "2026-10-01T00:00:00Z" };
const recordsWindow = (rows) => ok({ records: rows, returned: rows.length, has_more: false, limit: 100, max_limit: 500 });
async function openInvoiceWithDraftRecords(env) {
  env.stub.route({ method: "GET", re: /einvoice\/records\?/, reply: () => recordsWindow([IRN_RECORD]) });
  env.stub.route({ method: "GET", re: /eway-bill\/records\?/, reply: () => recordsWindow([EWAY_RECORD]) });
  env.stub.route({
    method: "GET", re: /eway-bill\/records\/ew-1\/validity/,
    reply: () => ok({ valid_upto: null, days: null, slab_km: null, source: null, caveat: null, gap: null }),
  });
  return openInvoiceDrawer(env, "issued");
}
async function openRecordIrn(env) {
  env.stub.route({ method: "POST", re: /einvoice\/records\/ei-1\/irn-generated$/, reply: () => ok({ id: "ei-1" }) });
  const drawer = await openInvoiceWithDraftRecords(env);
  await drawer.getByRole("button", { name: "Record IRN", exact: true }).click();
  const modal = modalOf(env.page);
  await modal.getByRole("button", { name: "Record IRN", exact: true }).waitFor();
  await modal.getByPlaceholder("64-char IRN").fill("a".repeat(64));
  await modal.locator("label:has-text('Acknowledgement no.') input").fill("112600000001");
}
async function openRecordEway(env) {
  env.stub.route({ method: "POST", re: /eway-bill\/records\/ew-1\/generated$/, reply: () => ok({ id: "ew-1" }) });
  const drawer = await openInvoiceWithDraftRecords(env);
  await drawer.getByRole("button", { name: "Record E-Way Bill", exact: true }).click();
  const modal = modalOf(env.page);
  await modal.getByRole("button", { name: "Record E-Way Bill", exact: true }).waitFor();
  await modal.getByPlaceholder("EWB no. (12 digits; 14 from 1 Jan 2027)").fill("141000000001");
}
/** The e-way bill form over an issued invoice that has no record yet (POST-B-116 put the transport date in it). */
async function openPrepareEway(env) {
  env.stub.route({ method: "POST", re: /eway-bill\/records$/, reply: () => ok({ id: "ew-2" }) });
  const drawer = await openInvoiceDrawer(env, "issued");
  await drawer.getByRole("button", { name: "Prepare E-Way Bill", exact: true }).click();
  const modal = modalOf(env.page);
  await modal.getByRole("button", { name: "Prepare record", exact: true }).waitFor();
  await modal.getByLabel("Dispatch from (state)").fill("27");
  await modal.getByLabel("Ship to (state)").fill("29");
}
/** A "Create … Note" modal over an issued invoice (sales) or a received bill (purchase). */
function openNoteModal(side, opener) {
  return async (env) => {
    const drawer = side === "sales"
      ? await openInvoiceDrawer(env, "issued")
      : await openBillDrawer(env, "received");
    await drawer.getByRole("button", { name: opener.action, exact: true }).first().click();
    await modalOf(env.page).getByRole("button", { name: opener.submit, exact: true }).waitFor();
    env.stub.route({ method: "POST", re: opener.write, reply: () => ok({ id: "n1" }) });
  };
}

/**
 * The editors. `fields[0]` is the PRIMARY date: the one whose anchor is today, so `15/1` resolves against the
 * pinned financial year. A later field is anchored to the first (a due date to its invoice date) and is held to
 * the claims that do not depend on the anchor.
 */
/** What the capital-gains estimator answers: every key the register's preview and the calculator's panel read. A figure here is a stub's, not a tax claim. */
export const CG_RESULT = {
  holding_months: 20, is_long_term: false, gain_type: "STCG", gain_paise: 1_000_00, indexed_cost_paise: 0, gain_with_indexation_paise: 0,
  tax_rate_percent: 20, tax_with_indexation_percent: null, tax_without_indexation_paise: 200_00, tax_with_indexation_paise: null,
  tax_liability_paise: 200_00, section_ref: "stub", note: "", is_at_slab_rate: false, questions: [], gaps: [], caveats: [],
};

/** The capital-gains screen on its Register tab with a client chosen (the screen opens on the calculator, and the register is a client's). */
export async function openCapitalGainsRegisterTab(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/clients$/, reply: () => ok({ clients: [CLIENT_ROW], total: 1 }) });
  await page.goto(`${env.base}/income-tax/capital-gains/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Register", exact: true }).click();
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders");
  await page.waitForLoadState("networkidle");
}

/** The capital-gains screen's Register tab with the Add Transaction dialog open and everything but the two dates filled. */
export async function openCapitalGainsRegister(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/income-tax\/capital-gains\?/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /api\/income-tax\/capital-gains\/compute$/, reply: () => ok(CG_RESULT) });
  stub.route({ method: "POST", re: /api\/income-tax\/capital-gains$/, reply: () => ok({ id: "cg-1" }) });
  await openCapitalGainsRegisterTab(env);
  await page.getByRole("button", { name: "Add Transaction" }).first().click();
  await page.getByLabel("Asset Description").fill("Equity shares of Alpha Ltd");
  await page.getByLabel("Purchase Cost (₹)").fill("100000");
  await page.getByLabel("Sale Value (₹)").fill("150000");
}

/** The reinvestment-claim panel of one register row, with what was bought filled. */
export async function openReinvestmentClaim(env) {
  const { page, stub } = env;
  const record = {
    id: "cg-1", client_id: CLIENT_ID, asset_description: "Flat 402", asset_type: "property", purchase_date: "2019-04-01", sale_date: "2026-05-10",
    purchase_cost_paise: 50_00_000_00, improvement_cost_paise: 0, sale_value_paise: 90_00_000_00, indexed_cost_paise: null, gain_type: "LTCG",
    tax_rate_percent: 12.5, transferred_asset_nature: null, is_listed_security: null, fmv_31_01_2018_paise: null, created_at: "2026-10-31T00:00:00Z",
  };
  stub.route({ method: "GET", re: /api\/income-tax\/capital-gains\?/, reply: () => ok([record]) });
  stub.route({ method: "GET", re: /api\/income-tax\/capital-gains\/sections$/, reply: () => ok({ sections: [], asset_natures: [], acquisition_kinds: [] }) });
  stub.route({ method: "GET", re: /api\/income-tax\/capital-gains\/cg-1\/exemption$/, reply: () => ok({
    gain_paise: 40_00_000_00, total_exemption_paise: 0, taxable_gain_paise: 40_00_000_00, claims: env.claims ?? [], gaps: [], caveats: [] }) });
  stub.route({ method: "POST", re: /api\/income-tax\/capital-gains\/cg-1\/reinvestments$/, reply: () => ok({ id: "ri-1" }) });
  await openCapitalGainsRegisterTab(env);
  await page.getByRole("button", { name: "Exemption", exact: true }).first().click();
  await page.getByLabel("What was bought").waitFor();
  await page.getByLabel("What was bought").fill("Flat 90, Kalyani Heights");
}


// ── POST-A-386: the date boxes of the practice's own records, which report their state to their screen and refuse in their own sentence ──

const dscOverlay = (page, heading) => page.locator("div.fixed").filter({ has: page.getByText(heading, { exact: true }) }).last();
const DSC_RECORD = {
  id: "dsc-1", firm_id: "f1", holder_name: "Asha Rao", pan: "ABCPR1234K", dsc_type: "Class 3", purpose: "All", issued_by: "eMudhra",
  issued_date: "2026-05-01", expiry_date: "2027-04-30", notes: null, created_at: "2026-05-01T05:00:00Z",
};
async function atDscTracker(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/dsc$/, reply: () => ok({ dsc_records: [DSC_RECORD], total: 1 }) });
  stub.route({ method: "POST", re: /api\/dsc(\/dsc-1\/renew)?$/, reply: () => ok({ dsc_record: DSC_RECORD }) });
  stub.route({ method: "PATCH", re: /api\/dsc\/dsc-1$/, reply: () => ok({ dsc_record: DSC_RECORD }) });
  await page.goto(`${env.base}/settings/dsc-tracker/`, { waitUntil: "networkidle" });
  await page.getByText("Asha Rao").first().waitFor();
}
export async function openDscRenew(env) {
  await atDscTracker(env);
  await env.page.getByRole("button", { name: "Renew", exact: true }).first().click();
  await dscOverlay(env.page, "Renew this DSC").waitFor();
}
export async function openDscCorrect(env) {
  await atDscTracker(env);
  await env.page.getByRole("button", { name: "Correct", exact: true }).first().click();
  await dscOverlay(env.page, "Correct this record").waitFor();
}
export async function openDscAdd(env) {
  await atDscTracker(env);
  await env.page.getByRole("button", { name: "Add DSC", exact: true }).first().click();
  const add = dscOverlay(env.page, "Add DSC Record");
  await add.getByLabel("Full Name", { exact: true }).fill("Ravi Menon");
  await add.getByLabel("Type", { exact: true }).selectOption("Class 3");
  await add.getByLabel("Purpose", { exact: true }).selectOption({ index: 1 });
  await add.getByLabel("Issuing CA").selectOption("eMudhra");
}

export async function openAddLead(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/lifecycle\/leads\?/, reply: () => ok({ leads: [], returned: 0, has_more: false, limit: 500, max_limit: 500 }) });
  stub.route({ method: "POST", re: /api\/lifecycle\/leads$/, reply: (req, body) => ok({ id: "lead-1", stage: "Lead", ...JSON.parse(body) }) });
  await page.goto(`${env.base}/pipeline/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Add Lead", exact: true }).first().click();
  await page.getByLabel("Contact Name", { exact: true }).fill("Meera Iyer");
  await page.getByLabel("Phone", { exact: true }).fill("9820012345");
  await page.getByLabel("Business Name", { exact: true }).fill("Iyer Textiles");
  await choose(page.getByRole("dialog").last(), "Proprietorship");   // what kind of client it would be is asked (POST-A-998)
}
const leadDates = (b) => { try { return JSON.parse(b.notes); } catch { return {}; } };

const TASK_ROW = {
  id: "t-1", firm_id: "f1", client_id: CLIENT_ID, title: "File GSTR-3B for September", description: null, status: "todo", priority: "medium",
  due_date: "2026-10-20", assignee_id: null, assigned_to: null, created_at: "2026-10-01T05:00:00Z", updated_at: "2026-10-01T05:00:00Z", deleted_at: null,
  clients: { client_name: CLIENT_ROW.client_name },
};
export async function openEditTask(env) {
  const { page, stub } = env;
  stub.setTable("tasks", [TASK_ROW]);
  stub.route({ method: "PATCH", re: /api\/tasks\/t-1$/, reply: () => ok({ task: TASK_ROW }) });
  await page.goto(`${env.base}/tasks/`, { waitUntil: "networkidle" });
  await page.getByText("File GSTR-3B for September").first().click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
}
async function openNewTask(env) {
  const { page, stub } = env;
  stub.setTable("tasks", []);
  stub.route({ method: "POST", re: /api\/tasks$/, reply: () => ok({ task: TASK_ROW }) });
  await page.goto(`${env.base}/tasks/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "New Task", exact: true }).first().click();
  await pick(page, page.locator('form button[aria-label="Client"]').first(), CLIENT_ROW.client_name);
  await pick(page, page.locator('form button[aria-label="Task type"]').first(), "Collect Documents");
}
export async function openTaskFromTemplate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/task-templates$/, reply: () => ok({ templates: [{ id: "tt-1", name: "Monthly GST return", description: "GSTR-1 and GSTR-3B", default_priority: "medium", checklist: [] }], total: 1 }) });
  stub.route({ method: "POST", re: /api\/task-templates\/tt-1\/instantiate$/, reply: () => ok({ task: TASK_ROW }) });
  await page.goto(`${env.base}/tasks/templates/`, { waitUntil: "networkidle" });
  await page.getByTitle("Create task from template").first().click();
  await pick(page, page.locator('button[aria-label="Client"]').last(), CLIENT_ROW.client_name);
}

export async function openUploadDocument(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/client-documents\?/, reply: () => ok({ documents: [], returned: 0, has_more: false }) });
  stub.route({ method: "POST", re: /api\/client-documents\/upload$/, reply: () => ok({ document: { id: "d-1" } }) });
  await page.goto(`${env.base}/clients/documents/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Upload Document" }).first().click();
  await page.getByLabel("Document Name", { exact: true }).fill("PAN card");
  await page.getByLabel("Category", { exact: true }).last().selectOption({ index: 1 });
  await page.locator('div.fixed input[type="file"]').setInputFiles({ name: "pan.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n") });
}
/** The value of one field of a multipart body, as the browser wrote it. */
const multipartField = (name) => (w) => {
  const m = new RegExp(`name="${name}"\\r\\n\\r\\n([^\\r]*)\\r\\n`).exec(w.body);
  return { [name]: m ? m[1] : undefined };
};

const HEALTH_SCORE = {
  client_id: CLIENT_ID, overall_score: 72, grade: "B", health_grade: "B", dimensions: {}, last_calculated_at: "2026-10-08T00:30:00Z",
  is_critical: false, is_at_risk: false, hard_override: null, hard_override_reason: null,
};
export async function openHealthOverride(env, path) {
  const { page, stub } = env;
  stub.setTable("health_scores", [HEALTH_SCORE]);
  stub.route({ method: "POST", re: new RegExp(`api\\/health\\/scores\\/${CLIENT_ID}\\/override$`), reply: () => ok({ id: "ov-1" }) });
  await page.goto(path, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Add Override/ }).first().click();
  await page.getByLabel("Override Score (0–100)", { exact: true }).fill("70");
  await page.getByLabel("Reason", { exact: true }).fill("The notice was answered in person");
}

export async function openAddRenewal(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/lifecycle\/renewals$/, reply: () => ok({ id: "rn-1" }) });
  await page.goto(env.at("/lifecycle/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Add Renewal/ }).first().click();
  await page.getByLabel("Service Type", { exact: true }).fill("GST Filing");
  await page.getByLabel("Financial Year", { exact: true }).fill("2026-27");
}

export async function openPortalRequest(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /api\/portal\/document-requests$/, reply: () => ok({ id: "dr-1" }) });
  await page.goto(`${env.base}/client-portal/?client=${CLIENT_ID}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /New Request/ }).first().click();
  await page.getByLabel("Title", { exact: true }).fill("Upload the September bank statement");
}


/** The NRV review sheet on a client's Inventory tab, worked out for one item at ₹200 a unit, so Post is offered and only the date is left. */
async function openNrvReview(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([STOCK_ITEM]) });
  stub.route({ method: "POST", re: /api\/inventory\/nrv-review\/preview$/, reply: (req, body) => {
    const asked = (JSON.parse(body).lines ?? [])[0];
    const nrv = asked ? asked.nrv_per_unit_paise : null;
    return ok({
      items: [{ service_catalogue_id: "sc1", name: "Copier paper", unit: "NOS", quantity_units: "40.000", carrying_value_paise: 1000000, average_cost_paise: 25000,
        nrv_per_unit_paise: nrv, write_down_paise: nrv === null ? null : 1000000 - nrv * 40, new_value_paise: nrv === null ? null : nrv * 40,
        status: nrv === null ? "not_entered" : "write_down" }],
      item_count: 1, entered_count: nrv === null ? 0 : 1, write_down_count: nrv === null ? 0 : 1, carrying_value_paise: 1000000,
      write_down_paise: nrv === null ? 0 : 1000000 - nrv * 40, measured_now: "Measured on the stock held now.", no_nrv_of_our_own: "The value is the one you enter.",
    });
  } });
  stub.route({ method: "POST", re: /api\/inventory\/nrv-review\/post$/, reply: () => ok({
    reference_no: "NRV-1", writedown_date: "2026-10-08", posted: [], not_needed: [], failed: [], posted_count: 0, not_needed_count: 0, failed_count: 0, write_down_paise: 0, message: "Posted.",
  }) });
  await page.goto(env.at("/inventory/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "NRV review", exact: true }).first().click();
  await page.getByLabel("Net realisable value per unit for Copier paper").fill("200");
  await page.getByRole("button", { name: "Work out the write-downs", exact: true }).click();
  await until(async () => !(await page.getByRole("button", { name: "Post write-downs", exact: true }).isDisabled()), "Post write-downs to be offered once the sheet is worked out");
}

// POST-B-009: the data-protection registers. Every date is one the firm records; the server holds the rules.
const DP_REQUEST = {
  id: "dpr-1", kind: "access", client_id: null, requester_name: "R. Person", requester_contact: null, about: "their payslips",
  received_on: "2026-10-01", respond_by: null, status: "open", outcome: null, closed_on: null,
  created_at: "2026-10-01T05:00:00Z", updated_at: "2026-10-01T05:00:00Z",
};
const DP_BREACH = {
  id: "dpb-1", client_id: null, discovered_at: "2026-10-01T05:00:00Z", what_happened: "a laptop was lost", data_affected: null,
  people_affected: null, notes: null, board_intimated_at: null, people_intimated_at: null, certin_reported_at: null, status: "open",
  closed_on: null, created_at: "2026-10-01T05:00:00Z", updated_at: "2026-10-01T05:00:00Z",
};
const dpPage = (rows) => ({ rows, total: rows.length, returned: rows.length, offset: 0, limit: 50 });
async function atDataProtection(env, { request = null, breach = null } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/data-protection\/requests\?/, reply: () => ok(dpPage(request ? [request] : [])) });
  stub.route({ method: "GET", re: /api\/data-protection\/breaches\?/, reply: () => ok(dpPage(breach ? [breach] : [])) });
  stub.route({ method: "POST", re: /api\/data-protection\/requests$/, reply: (req, body) => ok({ ...DP_REQUEST, ...JSON.parse(body) }) });
  stub.route({ method: "PATCH", re: /api\/data-protection\/requests\/dpr-1$/, reply: (req, body) => ok({ ...DP_REQUEST, ...JSON.parse(body) }) });
  stub.route({ method: "PATCH", re: /api\/data-protection\/breaches\/dpb-1$/, reply: (req, body) => ok({ ...DP_BREACH, ...JSON.parse(body) }) });
  await page.goto(`${env.base}/settings/data-protection/`, { waitUntil: "networkidle" });
}
/** The dated rates of one code, with a rate typed; the day it began is typed first because the form needs one. */
export async function openRecordedRate(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /firm-hsn-library\/?(\?|$)/, reply: () => ok({ codes: [{ id: "lib-1", hsn_code: "3401", description: "Soap", hsn_type: "goods", gst_rate_pct: 18, is_active: true }],
    has_more: false, limit: 200, max_limit: 200 }) });
  stub.route({ method: "GET", re: /firm-hsn-rate-history\/?\?/, reply: () => ok([]) });
  stub.route({ method: "POST", re: /firm-hsn-rate-history\/$/, reply: () => ok({ id: "r1" }) });
  await page.goto(`${env.base}/settings/firm-hsn-library/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GST rates for 3401 by date" }).click();
  await page.getByLabel("GST rate (%)").fill("5");
  await page.getByLabel("The supply is").selectOption("taxable");
  await typeAndLeave(page.locator("#recorded-rate-from"), "01/09/2025");
}
export async function openDataProtectionRequest(env) {
  await atDataProtection(env);
  await env.page.getByLabel("Who asked", { exact: true }).fill("R. Person");
  await env.page.getByLabel("What it is about", { exact: true }).fill("their payslips");
  await choose(env.page, "access");   // what they asked for is asked (POST-A-998)
}
export async function openDataProtectionCloseRequest(env) {
  await atDataProtection(env, { request: DP_REQUEST });
  await env.page.getByRole("button", { name: "Close…", exact: true }).first().click();
  await env.page.getByLabel("How it ended", { exact: true }).selectOption("answered");
  await env.page.getByLabel("What the answer was, or why it was refused", { exact: true }).fill("sent a copy");
}
export async function openDataProtectionCloseBreach(env) {
  await atDataProtection(env, { breach: DP_BREACH });
  await env.page.getByRole("button", { name: "Record who was told, or close…", exact: true }).first().click();
  await env.page.getByLabel("Close the breach on", { exact: true }).check();
}

// POST-A-724: the register of no-deduction declarations on a client's TDS screen. The received day is typed first because the
// form needs it; each field's scenario then types its own date over it.
export async function openNoDeductionDeclaration(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "compute", "write"] } }) });
  stub.route({ method: "GET", re: /tds-workspace\/declarations\?/, reply: () => ok({ financial_year: "2026-27", forms: ["121"], declarations: [],
    number_format_note: "The number's format is not held here.", reporting_note: "Reported on the quarter's statement." }) });
  stub.route({ method: "POST", re: /tds-workspace\/declarations$/, reply: () => ok({ id: "nd-1" }) });
  await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "15G / 15H / 121", exact: true }).click();
  await page.getByRole("button", { name: "+ Record declaration" }).click();
  await page.getByLabel("Declarant", { exact: true }).fill("Asha Rao");
  await page.getByLabel("Declarant's PAN").fill("ABCDE1234F");
  await typeAndLeave(page.locator("#ndd-received"), "10/06/2026");
}
// POST-B-324's form for a due-date extension is gone (POST-A-653): an extension is recorded in the product's code, so the
// platform panel has no date box left to drive.

const EDITORS = [
  {
    id: "no-deduction-declaration", title: "TDS > 15G / 15H / 121 > Record declaration: the day it was received and the day its copy was delivered",
    open: openNoDeductionDeclaration, eachField: true,
    fields: [
      { box: (p) => p.locator("#ndd-received"), label: "Received on", key: "received_on", full: "10/06/2026", iso: "2026-06-10" },
      { box: (p) => p.locator("#ndd-copy"), label: "Copy delivered on", key: "copy_delivered_on", full: "15/07/2026", iso: "2026-07-15" },
    ],
    save: (p) => p.getByRole("button", { name: "Save declaration", exact: true }), write: /tds-workspace\/declarations$/,
  },
  // POST-B-200: the firm's own dated GST rates for one HSN code.
  {
    // A rate already typed from 01/09/2025: the short form is read near it, so 15/1 is in that year.
    id: "recorded-gst-rate", shortForm: "15/01/2026", title: "Settings > Firm HSN/SAC Library > a code's GST rates by date: From and Until", open: openRecordedRate, eachField: true,
    fields: [
      { box: (p) => p.locator("#recorded-rate-from"), label: "From", key: "effective_from", full: "22/09/2025", iso: "2025-09-22" },
      { box: (p) => p.locator("#recorded-rate-until"), label: "Until", key: "effective_to", full: "31/03/2026", iso: "2026-03-31" },
    ],
    save: (p) => p.getByRole("button", { name: "Record rate", exact: true }), write: /firm-hsn-rate-history\/$/,
  },
  // POST-A-934: when the Labour Welfare Fund Act began to reach the client.
  {
    id: "welfare-fund-since", title: "A client's Payroll > Setup > Labour Welfare Fund: since when the Act reaches them", open: openWelfareFund,
    fields: [
      { box: (p) => p.getByLabel("Since (blank if from the start), Maharashtra", { exact: true }), label: "Since", key: "since", full: "01/04/2026", iso: "2026-04-01" },
    ],
    save: (p) => p.getByRole("button", { name: "Save the answer", exact: true }), write: /payroll\/labour-welfare-fund$/,
  },
  // POST-B-009: the data-protection registers.
  {
    id: "dp-request", title: "Data protection: record a request (the received and answer-by days)", open: openDataProtectionRequest, eachField: true,
    fields: [
      { box: (p) => p.getByLabel("Received on", { exact: true }), label: "Received on", key: "received_on", full: "01/10/2026", iso: "2026-10-01" },
      { box: (p) => p.getByLabel("Answer by", { exact: true }), label: "Answer by", key: "respond_by", full: "30/10/2026", iso: "2026-10-30" },
    ],
    save: (p) => p.getByRole("button", { name: "Record the request", exact: true }), write: /api\/data-protection\/requests$/,
  },
  {
    id: "dp-close-request", title: "Data protection: close a request (the closing day)", open: openDataProtectionCloseRequest, eachField: true,
    fields: [
      { box: (p) => p.getByLabel("Closed on", { exact: true }), label: "Closed on", key: "closed_on", full: "02/10/2026", iso: "2026-10-02" },
    ],
    save: (p) => p.getByRole("button", { name: "Close the request", exact: true }), write: /api\/data-protection\/requests\/dpr-1$/,
  },
  {
    id: "dp-close-breach", title: "Data protection: close a breach (the closing day)", open: openDataProtectionCloseBreach, eachField: true,
    fields: [
      { box: (p) => p.getByLabel("Closed on", { exact: true }), label: "Closed on", key: "closed_on", full: "03/10/2026", iso: "2026-10-03" },
    ],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/data-protection\/breaches\/dpb-1$/,
  },
  {
    id: "journal", title: "journal editor", open: openJournal,
    fields: [{ box: (p) => p.locator("#je-date"), label: "Date", key: "entry_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Post Entry" }), write: /accounting\/journal$/,
  },
  {
    id: "sales-invoice", title: "sales invoice editor", open: openInvoice,
    fields: [
      { box: (p) => p.locator("#inv-date"), label: "Invoice date", key: "invoice_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#inv-due-date"), label: "Due date", key: "due_date", full: "14/08/2026", iso: "2026-08-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /sales-invoices\/$/,
  },
  {
    id: "purchase-bill", title: "purchase bill editor", open: openBill,
    fields: [
      { box: (p) => p.locator("#bill-date"), label: "Bill date", key: "bill_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#bill-due-date"), label: "Due date", key: "due_date", full: "14/08/2026", iso: "2026-08-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /purchase-bills\/$/,
  },
  // POST-A-964: a bill that came late. The first date is the supplier's and the second is the day in the books, which the server keeps as `bill_date`.
  {
    id: "purchase-bill-booked-late", title: "purchase bill editor: a bill that came late", open: openBill,
    fields: [
      { box: (p) => p.locator("#bill-date"), label: "Bill date", key: "supplier_invoice_date", full: "15/06/2026", iso: "2026-06-15" },
      { box: (p) => p.locator("#bill-booked-on"), label: "Date in our books", key: "bill_date", full: "15/07/2026", iso: "2026-07-15" },
    ],
    save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /purchase-bills\/$/,
  },
  {
    id: "sales-record-payment", title: "Record Payment on an invoice", open: openInvoicePayment,
    fields: [{ box: (p) => modalOf(p).locator('input[aria-label="Payment date"]'), label: "Payment date", key: "receipt_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Record Payment", exact: true }), write: /receipts\/$/,
  },
  {
    id: "purchase-record-payment", title: "Record Payment on a bill", open: openBillPayment,
    fields: [{ box: (p) => modalOf(p).locator('input[aria-label="Payment date"]'), label: "Payment date", key: "payment_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Record Payment", exact: true }), write: /purchase-payments$/,
  },
  {
    id: "record-irn", shortForm: "15/01/2026", title: "Record IRN on an issued invoice", open: openRecordIrn,
    fields: [{ box: (p) => modalOf(p).locator('input[aria-label="Acknowledgement date"]'), label: "Acknowledgement date", key: "ack_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Record IRN", exact: true }), write: /einvoice\/records\/ei-1\/irn-generated$/,
  },
  {
    id: "prepare-eway-bill", shortForm: "15/01/2026", title: "Prepare E-Way Bill on an issued invoice: the transport date", open: openPrepareEway,
    fields: [{ box: (p) => modalOf(p).locator('input[aria-label="Transport date"]'), label: "Transport date", key: "transport_doc_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Prepare record", exact: true }), write: /eway-bill\/records$/,
  },
  {
    id: "record-eway-bill", shortForm: "15/01/2026", title: "Record E-Way Bill on an issued invoice", open: openRecordEway,
    fields: [
      { box: (p) => modalOf(p).locator('input[aria-label="EWB date"]'), label: "EWB date", key: "ewb_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => modalOf(p).locator('input[aria-label="Valid upto"]'), label: "Valid upto", key: "ewb_valid_upto", full: "16/07/2026", iso: "2026-07-16" },
    ],
    save: (p) => modalOf(p).getByRole("button", { name: "Record E-Way Bill", exact: true }), write: /eway-bill\/records\/ew-1\/generated$/,
  },
  {
    id: "bill-form-15ca", shortForm: "15/01/2026", title: "purchase bill editor (a payment to a non-resident): the day Form 15CA was filed", open: openBill15ca,
    fields: [{ box: (p) => p.locator("#bill-15ca-date"), label: "Form 15CA filed on", key: "form_15ca_filed_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /purchase-bills\/$/,
  },
  {
    id: "tds-deduction", title: "TDS deduction form",
    open: openTdsDeductionFormOnASection,
    fields: [{ box: (p) => p.locator("#tds-payment-date"), label: "Payment date", key: "transaction_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.locator("div.fixed").getByRole("button", { name: "Add Deduction", exact: true }), write: /tds-workspace\/deductions$/,
  },
  {
    id: "tds-challan", shortForm: "15/01/2026", title: "TDS challan form",
    open: onAShortScreen(openTdsChallanForm), saveInView: true, cleared: "Challan date: enter the date on the challan.",
    fields: [{ box: (p) => p.locator("#tds-challan-date"), label: "Challan date", key: "challan_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.locator("div.fixed").getByRole("button", { name: "Add", exact: true }), write: /tds-workspace\/challans$/,
  },
  {
    id: "advance-tax-register", shortForm: "15/01/2026", title: "advance-tax register",
    open: openAdvanceTaxRegister,
    fields: [{
      box: (p) => p.getByLabel("Instalment 1 paid on"), label: "Instalment 1 paid on", key: "installments[0].paid_date",
      read: (b) => b.installments?.[0]?.paid_date, full: "15/07/2026", iso: "2026-07-15",
    }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/income-tax\/advance-tax(\?|$)/,
  },
  {
    id: "self-assessment-challan", shortForm: "15/01/2026", title: "§140A challan form",
    open: openSelfAssessmentChallan,
    fields: [{ box: (p) => p.locator("#sa-deposit-date"), label: "Deposited on", key: "deposit_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Record challan" }), write: /api\/income-tax\/self-assessment$/,
  },
  {
    id: "eway-extension", title: "expiring e-way bills: the new valid upto an extension recorded on the portal", open: openEwayExtension,
    fields: [{ box: (p) => p.getByLabel("New valid upto"), label: "New valid upto", key: "new_valid_upto", full: "15/10/2026", iso: "2026-10-15" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /eway-bill\/records\/ew-9\/extend$/,
  },
  {
    id: "mark-as-filed", shortForm: "15/01/2026", title: "Mark as Filed prompt (Deadlines)", open: openMarkFiled, heldWhileUnreadable: true,
    fields: [{ box: (p) => modalOf(p).locator("#mark-filed-date"), label: "Filed on", key: "filed_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Confirm Filed", exact: true }), write: /compliance\/obligations\/ob-1\/mark-filed$/,
  },
  {
    id: "returns-desk-record-filed", shortForm: "15/01/2026", title: "Prepare returns > Record as filed: the day one client's return was filed", open: openReturnsDeskRecord, heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#desk-filed-on"), label: "Filed on", key: "filed_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Record as filed", exact: true }), write: /api\/gst-workspace\/gstr1\/r1\/status$/,
  },
  {
    id: "assignment-last-day", title: "Team > Client Assignments: the last day a member has a client", open: openLastDay,
    fields: [{ box: (p) => p.locator("#assignment-last-day"), label: "Last day", key: "ends_on", full: "31/12/2026", iso: "2026-12-31" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Save", exact: true }), write: /api\/assignments\/last-day$/,
  },
  {
    id: "ask-for-a-client-until", title: "Clients > Ask for a client: the day it is needed until", open: async (env) => {
      const page = await openAsk(env);
      await page.getByRole("dialog").getByLabel("Client's name").fill("Beta Traders");
    },
    fields: [{ box: (p) => p.locator("#ask-client-until"), label: "Until", key: "until", full: "31/12/2026", iso: "2026-12-31" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Send the request" }), write: /api\/approvals\/client-requests$/,
  },
  {
    id: "give-a-client-until", title: "Approvals > Give a client: the last day of it", open: openGive,
    fields: [{ box: (p) => p.locator("#give-client-until"), label: "Last day", key: "ends_on", full: "30/11/2026", iso: "2026-11-30" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Give the client" }), write: /api\/approvals\/apr-1\/approve$/,
  },
  {
    id: "give-a-team-a-client-until", title: "Teams > Give a client: the last day the team has it", open: openGiveATeam,
    fields: [{ box: (p) => p.locator("#team-client-until"), label: "Last day", key: "ends_on", full: "30/11/2026", iso: "2026-11-30" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Give the client" }), write: /api\/staff-teams\/t-1\/clients$/,
  },
  // THE TWO FEE FORMS ARE NOT DRIVEN SINCE 21-11-2026. The fee engagement and fee receipt forms were on the earlier Fee Billing
  // screen, which became a record that day (POST-B-193: the firm bills from My practice, and every control that writes on the
  // earlier screen is withheld from everybody). Nobody can open either form, so the two rows that opened them failed in every
  // zone. Their date boxes are named as not driven, with this reason, in `the-money-editors-are-driven-in-a-browser.test.ts`.
  {
    id: "add-asset", title: "Add Asset drawer (purchase date)", open: openAddAsset,
    fields: [{ box: (p) => p.getByLabel("Purchase date"), label: "Purchase date", key: "purchase_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Add Asset", exact: true }).last(), write: /api\/fixed-assets$/,
  },
  {
    id: "asset-disposal", title: "asset disposal form (Disposal tab)", open: openDisposal,
    fields: [{ box: (p) => p.getByLabel("Disposal date"), label: "Disposal date", key: "disposal_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Confirm Disposal", exact: true }), write: /api\/fixed-assets\/fa-9\/dispose$/,
  },
  {
    id: "retainer", title: "retainer form (next invoice due)", open: openRetainer,
    fields: [{ box: (p) => p.locator("#retainer-next"), label: "Next invoice due", key: "next_run_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save Retainer", exact: true }), write: /billing\/schedules$/,
  },
  {
    id: "payroll-disbursement", title: "payroll disbursement prompt (Record payment)", open: openDisbursement,
    fields: [{ box: (p) => p.locator("#disburse-date"), label: "Payment date", key: "payment_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Confirm Payment", exact: true }), write: /payroll\/runs\/run1\/disburse$/,
  },
  {
    id: "opening-document", title: "opening invoice form (Opening Balances)", open: openOpeningDocument,
    fields: [
      { box: (p) => p.locator("#opening-doc-date"), label: "Document date", key: "document_date", full: "15/07/2025", iso: "2025-07-15" },
      { box: (p) => p.locator("#opening-doc-due"), label: "Due date", key: "due_date", full: "14/08/2025", iso: "2025-08-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Record", exact: true }), write: /api\/opening-documents$/,
  },
  {
    id: "bill-of-entry", title: "Bill of Entry form (Purchases)", open: openBillOfEntry,
    fields: [{ box: (p) => p.locator("#boe-date"), label: "Bill of Entry date", key: "be_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/bills-of-entry$/,
  },
  {
    id: "bill-of-entry-returned", shortForm: "15/01/2026", title: "Bill of Entry form: the day it was returned for payment, where the duty is deferred", open: openDeferredBillOfEntry(null),
    fields: [{ box: (p) => p.locator("#boe-returned-on"), label: "Returned for payment on", key: "returned_for_payment_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/bills-of-entry$/,
  },
  {
    id: "bill-of-entry-due", title: "Bill of Entry form: the due date of a deferred duty from before March 2026", open: openDeferredBillOfEntry("16/02/2026"),
    fields: [{ box: (p) => p.locator("#boe-due-on"), label: "Duty due on", key: "duty_due_on", full: "02/03/2026", iso: "2026-03-02" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/bills-of-entry$/,
  },
  {
    id: "bill-of-entry-duty-paid", shortForm: "15/01/2026", title: "Bill of Entry: the day a deferred duty was paid", open: async (env) => {
      await openBillOfEntryRecord(env);
      await pick(env.page, env.page.locator("#boe-duty-paid-from"), "Current account");
    },
    heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#boe-duty-paid-on"), label: "Paid on", key: "paid_on", full: "01/07/2026", iso: "2026-07-01" }],
    save: (p) => p.getByRole("button", { name: "Record the payment", exact: true }), write: /be-1\/duty-payment\?/,
    afterSave: (p) => p.getByRole("alertdialog").getByRole("button", { name: "Record it", exact: true }).click(),
  },
  {
    id: "bill-of-entry-refund-claim", shortForm: "15/01/2026", title: "Bill of Entry: a refund claim's two dates", open: async (env) => {
      await openBillOfEntryRecord(env);
      const { page } = env;
      await page.getByRole("button", { name: "Record a claim", exact: true }).click();
      await page.getByLabel("Amount claimed (₹)").fill("1000");
      await page.getByLabel("Why it is refundable").selectOption("appeal");
      await page.getByLabel("Reason", { exact: true }).fill("Wrong rate");
    },
    heldWhileUnreadable: true,
    fields: [
      { box: (p) => p.locator("#boe-refund-applied-on"), label: "Applied on", key: "applied_on", full: "10/07/2026", iso: "2026-07-10" },
      { box: (p) => p.locator("#boe-refund-basis-date"), label: "Date of the order", key: "basis_date", full: "05/07/2026", iso: "2026-07-05" },
    ],
    save: (p) => p.getByRole("button", { name: "Save the claim", exact: true }), write: /be-1\/refunds\?/,
  },
  {
    id: "bill-of-entry-refund-outcome", shortForm: "15/01/2026", title: "Bill of Entry: how a refund claim ended", open: async (env) => {
      await openBillOfEntryRecord(env);
      await env.page.getByRole("button", { name: "Record how it ended", exact: true }).click();
    },
    heldWhileUnreadable: true,
    fields: [
      { box: (p) => p.locator("#boe-refund-decided-on"), label: "Customs decided on", key: "decided_on", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#boe-refund-received-on"), label: "Money received on", key: "received_on", full: "16/07/2026", iso: "2026-07-16" },
    ],
    save: (p) => p.getByRole("button", { name: "Record the outcome", exact: true }), write: /refunds\/rf-1\/outcome\?/,
  },
  {
    id: "cwip-project", title: "new project under construction (Work in Progress)", open: openCwipProject,
    fields: [
      { box: (p) => modalOf(p).locator('input[aria-label="Started on"]'), label: "Started on", key: "started_on", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => modalOf(p).locator('input[aria-label="Approved completion date"]'), label: "Approved completion date", key: "approved_completion_date", full: "14/08/2026", iso: "2026-08-14" },
      { box: (p) => modalOf(p).locator('input[aria-label="Now expected to complete on"]'), label: "Now expected to complete on", key: "expected_completion_date", full: "20/08/2026", iso: "2026-08-20" },
    ],
    save: (p) => modalOf(p).getByRole("button", { name: "Create", exact: true }), write: /api\/cwip$/,
  },
  {
    id: "cwip-cost", title: "cost on a project (Work in Progress)", open: openCwipCost,
    fields: [{ box: (p) => modalOf(p).locator('input[aria-label="Incurred on"]'), label: "Incurred on", key: "incurred_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Record", exact: true }), write: /api\/cwip\/p1\/costs$/,
  },
  {
    id: "cwip-capitalise", title: "capitalise a project (Work in Progress)", open: openCwipCapitalise,
    fields: [{ box: (p) => modalOf(p).locator('input[aria-label="Ready for use on"]'), label: "Ready for use on", key: "put_to_use_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Capitalise", exact: true }), write: /api\/cwip\/p1\/capitalise$/,
  },
  {
    id: "purchase-order", title: "purchase order form (Orders & Goods Receipts)", open: openPurchaseCycleForm("orders"),
    fields: [
      { box: (p) => p.locator("#po-date"), label: "Order date", key: "document_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#po-expected"), label: "Expected by", key: "expected_date", full: "14/08/2026", iso: "2026-08-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/purchase-cycle\/orders$/,
  },
  {
    id: "goods-receipt", title: "goods receipt form (Orders & Goods Receipts)", open: openPurchaseCycleForm("receipts"),
    fields: [{ box: (p) => p.locator("#grn-received"), label: "Goods arrived on", key: "received_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/purchase-cycle\/receipts$/,
  },
  {
    id: "sales-quotation", title: "quotation form (Quotes, Orders & Challans)", open: openSalesCycleForm("Quotations & Proforma", "QT/2026-27/0001"),
    fields: [
      { box: (p) => p.locator("#sc-date"), label: "Date", key: "document_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#sc-valid-until"), label: "Valid until", key: "valid_until", full: "14/08/2026", iso: "2026-08-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/sales-cycle\/quotations$/,
  },
  {
    id: "sales-order", title: "sales order form (Quotes, Orders & Challans)", open: openSalesCycleForm("Sales Orders", "SO/2026-27/0001"),
    fields: [
      { box: (p) => p.locator("#sc-date"), label: "Date", key: "document_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#sc-expected-delivery"), label: "Expected delivery", key: "expected_delivery_date", full: "14/08/2026", iso: "2026-08-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/sales-cycle\/orders$/,
  },
  {
    id: "delivery-challan", title: "delivery challan form (Quotes, Orders & Challans)", open: openSalesCycleForm("Delivery Challans", "DC/2026-27/0001"),
    fields: [{ box: (p) => p.locator("#sc-date"), label: "Date", key: "document_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/sales-cycle\/challans$/,
  },
  {
    id: "customer-receipt", title: "customer receipt form (Receipts tab)", open: openCustomerReceipt,
    fields: [{ box: (p) => p.locator("#receipt-date"), label: "Receipt date", key: "receipt_date", full: "15/07/2026", iso: "2026-07-15" }],
    // The form's own button: the empty receipts list below the form offers a "Record Receipt" of its own to a member who may write the books,
    // so the last one on the page is the empty state's, not the form's.
    save: (p) => p.locator("div.rounded-xl", { has: p.locator("#receipt-date") }).last().getByRole("button", { name: "Record Receipt", exact: true }), write: /api\/receipts\/$/,
  },
  ...[
    { id: "sales-credit-note-editor", title: "sales credit note editor", path: "/sales/credit-notes/new/edit/", party: { label: "Customer", name: "Beta Stores" },
      box: "#sales-cn-date", label: "Credit note date", key: "credit_note_date", write: /\/api\/credit-notes\/$/ },
    { id: "sales-debit-note-editor", title: "sales debit note editor", path: "/sales/debit-notes/new/edit/", party: { label: "Customer", name: "Beta Stores" },
      box: "#sales-dn-date", label: "Debit note date", key: "debit_note_date", write: /\/api\/sales-debit-notes\/$/ },
    { id: "purchase-debit-note-editor", title: "purchase debit note editor", path: "/purchases/debit-notes/new/edit/", party: { label: "Vendor", name: "Gamma Supplies" },
      box: "#purchase-dn-date", label: "Debit note date", key: "debit_note_date", write: /\/api\/debit-notes\/$/ },
    { id: "purchase-credit-note-editor", title: "purchase credit note editor", path: "/purchases/credit-notes/new/edit/", party: { label: "Vendor", name: "Gamma Supplies" },
      box: "#purchase-cn-date", label: "Credit note date", key: "credit_note_date", write: /\/api\/purchase-credit-notes\/$/ },
  ].map((n) => ({
    id: n.id, title: n.title, open: openNoteEditor(n),
    fields: [{ box: (p) => p.locator(n.box), label: n.label, key: n.key, full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save Draft", exact: true }), write: n.write,
  })),
  {
    id: "client-gst-registration", title: "Add Client: the day the GST registration took effect", open: openClientForm,
    fields: [{ box: (p) => p.locator("#client-gst-registration-date"), label: "GST registration effective from",
               key: "gst_registration_date", full: "01/10/2025", iso: "2025-10-01" }],
    save: (p) => p.getByRole("button", { name: "Add Client", exact: true }).last(), write: /api\/clients$/,
  },
  {
    id: "client-gst-registration-ended", title: "Edit client: the day the GST registration ended", open: openClientEditForm,
    fields: [{ box: (p) => p.locator("#client-gst-registration-end-date"), label: "GST registration ended on",
               key: "gst_registration_end_date", full: "31/08/2026", iso: "2026-08-31" }],
    save: (p) => p.getByRole("button", { name: "Save Changes", exact: true }), write: new RegExp(`api/clients/${CLIENT_ID}$`),
  },
  {
    id: "iff-furnished-on", shortForm: "15/01/2026", title: "GST > GSTR-1, Invoice Furnishing Facility: the day a month was furnished on the portal", open: openIffFurnished,
    cleared: "Enter the day it was furnished on the portal.",
    fields: [{ box: (p) => p.locator("#iff-furnished-on-072026"), label: "Furnished on", key: "furnished_on", full: "12/08/2026", iso: "2026-08-12" }],
    save: (p) => p.getByRole("button", { name: "Record 1 as furnished", exact: true }), write: /gst-workspace\/iff\/furnished$/,
  },
  {
    id: "distributor-documents-dated", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-6: the date of the month's documents", open: openDistributor("issue"),
    cleared: "Enter the date of the documents.",
    fields: [{ box: (p) => p.getByLabel("Date of the documents", { exact: true }), label: "Date of the documents", key: "dated", full: "28/09/2026", iso: "2026-09-28" }],
    save: (p) => p.getByRole("button", { name: "Issue the documents", exact: true }), write: /api\/isd\/issue$/,
  },
  {
    id: "distributor-credit-passed-dated", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-6: the date of the document that passes reverse-charge credit over", open: openDistributor("pass"),
    cleared: "Enter the date of the document.",
    fields: [{ box: (p) => p.getByLabel("Date of the document", { exact: true }), label: "Date of the document", key: "dated", full: "28/09/2026", iso: "2026-09-28" }],
    save: (p) => p.getByRole("button", { name: "Pass the credit of ADV/4 to the distributor", exact: true }), write: /api\/isd\/transfers$/,
  },
  {
    id: "distributor-correction-dated", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-6: the date of a correction to a filed month", open: openDistributor("right"),
    cleared: "Enter the date of the documents.",
    fields: [{ box: (p) => p.getByLabel("Date of the correction", { exact: true }), label: "Date of the correction", key: "dated", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Issue the correction", exact: true }), write: /api\/isd\/put-right$/,
  },
  {
    id: "distributor-gstr6-filed-on", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-6: the day it was filed on the portal", open: openDistributor("filed"),
    cleared: "Enter the day it was filed on the portal.",
    fields: [{ box: (p) => p.getByLabel("Filed on", { exact: true }), label: "Filed on", key: "filed_on", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record as filed", exact: true }), write: /api\/isd\/filed$/,
  },
  {
    id: "distributor-credit-received-dated", shortForm: "15/01/2026", title: "GST > Registrations, Credit from an Input Service Distributor: the date on the document received", open: openDistributor("received"),
    cleared: "Enter the date on the document.",
    fields: [{ box: (p) => p.getByLabel("Date on it", { exact: true }), label: "Date on it", key: "document_date", full: "28/09/2026", iso: "2026-09-28" }],
    save: (p) => p.getByRole("group", { name: "A document from a distributor kept elsewhere" }).getByRole("button", { name: "Save", exact: true }), write: /api\/isd\/received$/,
  },
  {
    id: "gst-deducted-on", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-7: the day tax was deducted from a bill", open: openDeducted("bill"),
    cleared: "Enter the day the tax was deducted.",
    fields: [{ box: (p) => p.getByRole("group", { name: "Deduct the tax" }).getByLabel("Deducted on", { exact: true }), label: "Deducted on", key: "deducted_on", full: "12/09/2026", iso: "2026-09-12" }],
    save: (p) => p.getByRole("group", { name: "Deduct the tax" }).getByRole("button", { name: "Deduct", exact: true }), write: /api\/gst-tds\/deductions\/bill$/,
  },
  {
    id: "gst-deducted-document", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-7: the dates of a document typed in", open: openDeducted("typed"),
    cleared: "Enter the document's date and the day the tax was deducted.",
    fields: [{ box: (p) => p.getByLabel("Document date", { exact: true }), label: "Document date", key: "document_date", full: "02/09/2026", iso: "2026-09-02" },
      { box: (p) => p.getByLabel("Deducted on", { exact: true }), label: "Deducted on", key: "deducted_on", full: "12/09/2026", iso: "2026-09-12" }],
    save: (p) => p.getByRole("group", { name: "A document not in the books" }).getByRole("button", { name: "Deduct", exact: true }), write: /api\/gst-tds\/deductions\/document$/,
  },
  {
    id: "gst-deducted-corrected-on", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-7: the day a row of an earlier return was corrected", open: openDeducted("correct"),
    cleared: "Enter the document's date and the day the tax was deducted.",
    fields: [{ box: (p) => p.getByLabel("Corrected on", { exact: true }), label: "Corrected on", key: "deducted_on", full: "12/09/2026", iso: "2026-09-12" }],
    save: (p) => p.getByRole("button", { name: "Save the correction", exact: true }), write: /api\/gst-tds\/deductions\/correct$/,
  },
  {
    id: "gst-deducted-gstr7-filed-on", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-7: the day it was filed on the portal", open: openDeducted("filed"),
    cleared: "Enter the day it was filed on the portal.",
    fields: [{ box: (p) => p.getByLabel("Filed on", { exact: true }), label: "Filed on", key: "filed_on", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record as filed", exact: true }), write: /api\/gst-tds\/filed$/,
  },
  {
    id: "gstr5-filed-on", shortForm: "15/01/2026", title: "GST > Registrations, GSTR-5: the day it was filed on the portal", open: openVisitorsFiling,
    cleared: "Enter the day it was filed on the portal.",
    fields: [{ box: (p) => p.getByLabel("Filed on", { exact: true }), label: "Filed on", key: "filed_on", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record as filed", exact: true }), write: /api\/gstr5\/filed$/,
  },
  {
    id: "gst-taken-by-a-customer", shortForm: "15/01/2026", title: "GST > Registrations, GST customers deducted: the day it was taken and the day it was accepted", open: openDeducted("taken"),
    cleared: "Enter the day the tax was taken.", clearedFields: [0],
    fields: [{ box: (p) => p.locator("#gst-taken-on"), label: "Taken on", key: "taken_on", full: "20/09/2026", iso: "2026-09-20" },
      { box: (p) => p.locator("#gst-taken-accepted-new"), label: "Accepted on the portal on", key: "accepted_on", full: "02/10/2026", iso: "2026-10-02" }],
    save: (p) => p.getByRole("group", { name: "Tax a customer deducted" }).getByRole("button", { name: "Save", exact: true }), write: /api\/gst-tds\/credits$/,
  },
  {
    id: "gst-taken-accepted-on", shortForm: "15/01/2026", title: "GST > Registrations, GST customers deducted: the day one was accepted on the portal", open: openDeducted("accepted"),
    cleared: "Enter the day it was accepted on the portal.",
    fields: [{ box: (p) => p.getByLabel("Day GTC/26-27/0001 was accepted", { exact: true }), label: "Accepted on", key: "accepted_on", full: "02/10/2026", iso: "2026-10-02" }],
    save: (p) => p.getByRole("region", { name: "Tax customers deducted" }).getByRole("button", { name: "Save", exact: true }), write: /credits\/c-1\/accepted$/,
  },
  {
    id: "gstr1a-filed-on", shortForm: "15/01/2026", title: "GST > Amendments, GSTR-1A: the day it was filed on the portal", open: openGstr1a,
    cleared: "Enter the day it was filed on the portal.",
    fields: [{ box: (p) => p.locator("#gstr1a-filed-on-082026"), label: "Filed on", key: "filed_on", full: "15/09/2026", iso: "2026-09-15" }],
    save: (p) => p.getByRole("button", { name: "Record the GSTR-1A as filed", exact: true }), write: /gst-workspace\/gstr1a\/filed$/,
  },
  {
    id: "bill-tds-rate-day", shortForm: "15/01/2026", title: "purchase bill editor (a foreign supplier): the day of the exchange rate the tax is worked at", open: openForeignBillTdsRate,
    fields: [{ box: (p) => p.locator("#pb-tds-rate-day"), label: "Day of the rate for the TDS", key: "tds_exchange_rate_date", full: "30/06/2026", iso: "2026-06-30" }],
    save: (p) => p.getByRole("button", { name: "Save Draft", exact: true }), write: /purchase-bills\/$/,
  },
  {
    id: "loan", title: "loan form (Loans & Fixed Deposits)", open: openLoanOrDeposit("loan"),
    fields: [
      { box: (p) => p.getByLabel("Disbursement date"), label: "Disbursement date", key: "disbursement_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.getByLabel("Loan maturity date"), label: "Maturity date", key: "maturity_date", full: "14/07/2029", iso: "2029-07-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Add Loan", exact: true }).last(), write: /api\/accounting\/loans$/,
  },
  {
    id: "fixed-deposit", title: "fixed deposit form (Loans & Fixed Deposits)", open: openLoanOrDeposit("fd"),
    fields: [
      { box: (p) => p.getByLabel("Fixed deposit start date"), label: "Start date", key: "start_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.getByLabel("Fixed deposit maturity date"), label: "Maturity date", key: "maturity_date", full: "14/07/2027", iso: "2027-07-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Add FD", exact: true }).last(), write: /api\/accounting\/fixed-deposits$/,
  },
  {
    id: "stock-adjustment", title: "stock adjustment form (Inventory)", open: openStockForm("adjust"),
    fields: [{ box: (p) => p.locator("#stock-adjust-date"), label: "Date", key: "adjustment_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save Adjustment", exact: true }), write: /api\/inventory\/items\/sc1\/adjust$/,
  },
  {
    id: "stock-writedown", title: "NRV write-down form (Inventory)", open: openStockForm("writedown"),
    fields: [{ box: (p) => p.locator("#writedown-date"), label: "Date", key: "writedown_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save Write-down", exact: true }), write: /api\/inventory\/items\/sc1\/writedown$/,
  },
  {
    id: "employee-form", title: "employee form (payroll Inputs)", saveInView: true,
    // The box for a fixed-term contract's end (POST-A-526) is shown only for an employee ticked as fixed-term, so the row ticks it: a row of its
    // own would add a run to every night's drive, which has no room for one (scripts/the-nightly-drive-fits-its-allowance-...).
    // The box for the ESI disability relief (POST-A-746) is shown only for an insured employee recorded as a person with a disability
    // (POST-B-145), so the row says both, for the same reason.
    open: onAShortScreen(async (env) => {
      await openEmployeeForm(env);
      await env.page.locator("#fixed-term").check();
      await env.page.getByLabel(/^ESI \*/).selectOption("yes");
      await env.page.getByLabel(/^A person with a disability/).selectOption("yes");
    }),
    fields: [
      { box: (p) => p.locator("#employee-joining-date"), label: "Joining date", key: "joining_date", full: "15/07/2025", iso: "2025-07-15" },
      { box: (p) => p.locator("#date-of-birth"), label: "Date of Birth", key: "date_of_birth", full: "20/03/1990", iso: "1990-03-20" },
      { box: (p) => p.locator("#fixed-term-end"), label: "Contract end date", key: "fixed_term_end_date", full: "15/07/2027", iso: "2027-07-15" },
      { box: (p) => p.locator("#esi-disability-relief-from"), label: "Employer's ESI share not payable from", key: "esi_disability_relief_from",
        full: "01/10/2026", iso: "2026-10-01" },
    ],
    save: (p) => modalOf(p).getByRole("button", { name: "Add Employee", exact: true }), write: /api\/payroll\/employees$/,
  },
  {
    id: "employee-pf-election", title: "employee form: PF on actual wages takes effect from (payroll Inputs)", saveInView: true,
    open: onAShortScreen(async (env) => {
      await openEmployeeForm(env);
      const { page } = env;
      await page.getByLabel(/^Provident fund \(PF\)/).selectOption("yes");
      await page.getByLabel(/^Member of the Employees' Pension Scheme/).selectOption("yes");
      await page.locator("#pf-actual").check();
    }),
    fields: [{ box: (p) => p.locator("#pf-actual-from"), label: "PF on actual wages takes effect from", key: "pf_on_actual_wages_from", full: "15/07/2025", iso: "2025-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: "Add Employee", exact: true }), write: /api\/payroll\/employees$/,
  },
  {
    id: "post-dated-cheque", title: "post-dated cheque form", open: openPostDatedCheque, cleared: "Cheque date: enter the date written on the cheque.",
    fields: [{ box: (p) => p.locator("#cheque-date"), label: "Cheque date", key: "cheque_date", full: "15/11/2026", iso: "2026-11-15" }],
    save: (p) => p.getByRole("button", { name: "Record cheque", exact: true }), write: /post-dated-cheques$/,
  },
  ...[
    { side: "sales", name: "sales credit note", action: "Credit Note", submit: "Create Credit Note", label: "Credit note date", key: "credit_note_date", write: /\/api\/credit-notes\/$/ },
    { side: "sales", name: "sales debit note", action: "Debit Note", submit: "Create Debit Note", label: "Debit note date", key: "debit_note_date", write: /\/api\/sales-debit-notes\/$/ },
    { side: "purchase", name: "purchase debit note", action: "Debit Note", submit: "Create Debit Note", label: "Debit note date", key: "debit_note_date", write: /\/api\/debit-notes\/$/ },
    { side: "purchase", name: "purchase credit note", action: "Credit Note", submit: "Create Credit Note", label: "Credit note date", key: "credit_note_date", write: /\/api\/purchase-credit-notes\/$/ },
  ].map((n) => ({
    id: n.name.replace(/ /g, "-"), title: `${n.name} modal`, open: openNoteModal(n.side, n),
    fields: [{ box: (p) => modalOf(p).locator(`input[aria-label="${n.label}"]`), label: n.label, key: n.key, full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => modalOf(p).getByRole("button", { name: n.submit, exact: true }), write: n.write,
  })),
  // The fifth slice (4-11-2026).
  {
    id: "capital-gains-register", title: "capital gains register: Add Transaction", open: onAShortScreen(openCapitalGainsRegister), saveInView: true,
    fields: [
      { box: (p) => p.locator("#cg-reg-purchase-date"), label: "Purchase date", key: "purchase_date", full: "15/07/2024", iso: "2024-07-15" },
      { box: (p) => p.locator("#cg-reg-sale-date"), label: "Sale date", key: "sale_date", full: "20/03/2026", iso: "2026-03-20" },
    ],
    save: (p) => p.getByRole("button", { name: "Save Transaction", exact: true }), write: /api\/income-tax\/capital-gains$/,
  },
  {
    id: "capital-gains-reinvestment-claim", title: "capital gains register: record a reinvestment claim", open: onAShortScreen(openReinvestmentClaim), saveInView: true,
    fields: [
      { box: (p) => p.getByLabel("Acquisition date"), label: "Acquisition date", key: "acquisition_date", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.getByLabel("CGAS deposit date"), label: "CGAS deposit date", key: "cgas_deposit_date", full: "20/08/2026", iso: "2026-08-20" },
    ],
    save: (p) => p.getByRole("button", { name: "Record claim", exact: true }), write: /api\/income-tax\/capital-gains\/cg-1\/reinvestments$/,
  },
  // The sixth slice (4-11-2026): an employee's drawer.
  {
    id: "employee-drawer-joining-date", title: "employee drawer, Profile: joining date", open: openEmployeeDrawer(null),
    fields: [{ box: (p) => p.locator("#drawer-joining-date"), label: "Joining date", key: "joining_date", full: "15/07/2025", iso: "2025-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/payroll\/employees\/emp-1$/,
  },
  {
    id: "employee-drawer-salary-revision", title: "employee drawer, Salary revisions: effective from", open: async (env) => {
      await openEmployeeDrawer("Salary revisions")(env);
      await env.page.getByLabel("Basic", { exact: true }).fill("45000");
    },
    heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#drawer-revision-effective-from"), label: "Effective from", key: "effective_from", full: "01/04/2026", iso: "2026-04-01" }],
    save: (p) => p.getByRole("button", { name: "Record revision", exact: true }), write: /employees\/emp-1\/salary-revisions$/,
  },
  {
    id: "employee-drawer-loan", title: "employee drawer, Loans & advances: started on", open: async (env) => {
      await openEmployeeDrawer("Loans & advances")(env);
      await env.page.getByLabel("Principal", { exact: true }).fill("50000");
      await env.page.getByLabel("Monthly instalment", { exact: true }).fill("5000");
      await env.page.getByLabel(/^Interest rate %/).fill("0");   // asked since POST-A-998: an interest-free loan is a taxed benefit
    },
    fields: [{ box: (p) => p.locator("#drawer-loan-started-on"), label: "Started on", key: "started_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Record loan", exact: true }), write: /employees\/emp-1\/loans$/,
  },
  {
    id: "employee-drawer-settlement-payment-date", shortForm: "15/01/2026", title: "employee drawer, Full & final: the date the settlement is paid (the confirming click)", open: async (env) => {
      const { page, stub } = env;
      await openEmployeeDrawer("Full & final")(env);
      stub.route({ method: "POST", re: /employees\/emp-1\/settlement\/record$/, reply: () => ok({
        employee_id: "emp-1", components: [], deductions: [], totals: { gross_paise: 0, taxable_paise: 0, net_payable_paise: 0 }, gaps: [], problems: [], settlement_id: "s-1" }) });
      // The payment date may fall either side of the last working day, so it says `near` it (POST-A-126): a day and month typed with no year are
      // read in the year nearest 30/06/2026, and 15/1 is 15/01/2026 (166 days before it) and not 15/01/2027 (199 after): the row's `shortForm`.
      await typeAndLeave(page.locator("#drawer-last-working-day"), "30/06/2026");
      await page.getByRole("button", { name: "Compute", exact: true }).click();
      await page.locator("#settlement-payment-date").waitFor();
      await page.getByLabel(/^Recorded as/).selectOption("resigned");
      await page.getByRole("button", { name: "Record settlement", exact: true }).click();
    },
    fields: [{ box: (p) => p.locator("#settlement-payment-date"), label: "Payment date", key: "payment_date", full: "05/07/2026", iso: "2026-07-05" }],
    save: (p) => p.getByRole("button", { name: "Yes, record it", exact: true }), write: /employees\/emp-1\/settlement\/record$/,
  },
  {
    id: "employee-drawer-last-working-day", title: "employee drawer, Full & final: last working day", open: openEmployeeDrawer("Full & final"),
    heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#drawer-last-working-day"), label: "Last working day", key: "leaving_date", full: "31/03/2026", iso: "2026-03-31" }],
    save: (p) => p.getByRole("button", { name: "Compute", exact: true }), write: /employees\/emp-1\/settlement$/,
  },
  {
    id: "employee-drawer-paid-after-leaving", title: "employee drawer, Full & final: a payment to somebody who has already left",
    open: openEmployeeDrawer("Full & final", { status: "resigned" }), heldWhileUnreadable: true,
    fields: [
      { box: (p) => p.locator("#after-leaving-paid-on"), label: "Paid on", key: "paid_on", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#after-leaving-left-on"), label: "Last working day", key: "leaving_date", full: "30/04/2026", iso: "2026-04-30" },
    ],
    save: (p) => p.getByRole("button", { name: "Work out the tax", exact: true }), write: /employees\/emp-1\/after-leaving$/,
  },
  // The seventh slice (4-11-2026): single-purpose panels.
  {
    id: "exchange-rate", title: "Settings > Multi-currency: record an exchange rate", open: openFxRates,
    fields: [{ box: (p) => p.locator("#fx-date"), label: "For the date", key: "rate_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Record rate", exact: true }), write: /api\/currencies\/rates$/,
  },
  {
    id: "overdue-interest", title: "Sales > Overdue Interest: the as-at date a draft interest invoice is prepared for", open: openOverdueInterest,
    fields: [{ box: (p) => p.locator("#overdue-as-at"), label: "As at", key: "as_of_date", full: "15/09/2026", iso: "2026-09-15" }],
    save: (p) => p.getByRole("button", { name: "Prepare draft invoice" }).first(), write: /api\/late-interest\/drafts$/,
  },
  {
    id: "cost-formula", title: "Inventory: the date a cost formula takes effect", open: openCostFormula,
    fields: [{ box: (p) => p.locator("#cost-formula-from"), label: "Takes effect from", key: "effective_from", full: "01/04/2027", iso: "2027-04-01" }],
    save: (p) => p.getByRole("button", { name: "Record", exact: true }).last(), write: /api\/inventory\/costing-policy$/,
  },
  {
    id: "statutory-handoff-esi-remittance", shortForm: "15/01/2026", title: "Payroll > File: the date an ESI payment was made (the portal's challan)", open: openStatutoryHandoff("esic"), cleared: "Date: enter the date of the payment or filing.",
    fields: [{ box: (p) => p.getByLabel("Date of the payment or filing"), label: "Date", key: "paid_on", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record it", exact: true }), write: /payroll\/clients\/[^/]+\/remittances$/,
  },
  {
    id: "statutory-handoff-epf-ecr", shortForm: "15/01/2026", title: "Payroll > File: the date an EPF return was filed (the ECR record)", open: openStatutoryHandoff("epf"), cleared: "Date: enter the date of the payment or filing.",
    fields: [{ box: (p) => p.getByLabel("Date of the payment or filing"), label: "Date", key: "submitted_on", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record it", exact: true }), write: /payroll\/runs\/run1\/ecr\/filed$/,
  },
  {
    id: "house-property-worksheet", title: "Income tax > Computation > house-property worksheet: the loan and completion dates", open: openHousePropertyWorksheet, eachField: true,
    fields: [
      { box: (p) => p.getByLabel("Loan taken on"), label: "Loan taken on", key: "loan_taken_on", full: "12/05/2019", iso: "2019-05-12", read: (b) => b.payload.properties[0].loan_taken_on },
      { box: (p) => p.getByLabel("House completed on"), label: "House completed on", key: "completed_on", full: "30/06/2021", iso: "2021-06-30", read: (b) => b.payload.properties[0].completed_on },
    ],
    // the salary worksheet below it has a button of the same name; the house-property one is the first on the screen
    save: (p) => p.getByRole("button", { name: "Save and work out", exact: true }).first(), write: /income-tax\/worksheets\/house_property$/,
  },
  {
    id: "unsold-house-certificate", title: "Income tax > Computation > house-property worksheet: the day a builder's completion certificate was obtained", open: openUnsoldHouse,
    fields: [{ box: (p) => p.getByLabel("Completion certificate obtained on"), label: "Completion certificate obtained on", key: "completion_certificate_on", full: "10/06/2023", iso: "2023-06-10",
      read: (b) => b.payload.properties[0].completion_certificate_on }],
    save: (p) => p.getByRole("button", { name: "Save and work out", exact: true }).first(), write: /income-tax\/worksheets\/house_property$/,
  },
  {
    id: "salary-worksheet-retired-on", title: "Income tax > Computation > salary worksheet: the day of retirement of a leave encashment", open: openSalaryWorksheet,
    fields: [{ box: (p) => p.getByLabel("Retired on"), label: "Retired on", key: "retired_on", full: "30/06/2025", iso: "2025-06-30",
      read: (b) => b.payload.employers[0].retirement_benefits[0].retired_on }],
    // Several worksheets on the screen have a button of this name: the innermost box that holds both this date and one is this worksheet.
    save: (p) => p.locator("div").filter({ has: p.getByLabel("Retired on") }).filter({ has: p.getByRole("button", { name: "Save and work out", exact: true }) }).last()
      .getByRole("button", { name: "Save and work out", exact: true }), write: /income-tax\/worksheets\/salary$/,
  },
  {
    id: "foreign-tax-credit", title: "Income tax > Computation > tax paid abroad: the day it was paid and the day a dispute was settled", open: openForeignTaxCredit, eachField: true,
    fields: [
      { box: (p) => p.getByLabel("Paid or deducted on"), label: "Paid or deducted on", key: "paid_on", full: "12/05/2026", iso: "2026-05-12", read: (b) => b.payload.incomes[0].paid_on },
      { box: (p) => p.getByLabel("Dispute settled on"), label: "Dispute settled on", key: "settled_on", full: "30/06/2026", iso: "2026-06-30", read: (b) => b.payload.incomes[0].settled_on },
    ],
    // The house-property worksheet above it has a button of the same name, and the salary one between them is not offered for a client with no year read.
    save: (p) => p.locator("div").filter({ has: p.getByLabel("Paid or deducted on") }).filter({ has: p.getByRole("button", { name: "Save and work out", exact: true }) }).last()
      .getByRole("button", { name: "Save and work out", exact: true }), write: /income-tax\/worksheets\/foreign_tax_credit$/,
  },
  {
    id: "foreign-assets", shortForm: "15/01/2022", title: "Income tax > Computation > foreign assets: the day an account was opened", open: openForeignAssets,
    fields: [{ box: (p) => p.getByLabel("Opened on"), label: "Opened on", key: "AccOpenDate", full: "12/05/2019", iso: "2019-05-12", read: (b) => b.payload.rows[0].values.AccOpenDate }],
    save: (p) => p.getByRole("button", { name: "Save the register", exact: true }), write: /income-tax\/worksheets\/foreign_assets$/,
  },
  {
    id: "itc04-lot", shortForm: "15/01/2026", title: "Sales > Challans > FORM GST ITC-04: the date a lot came back and the job worker's challan date", open: openItc04Lot, eachField: true, cleared: "Give the date the goods came back.",
    fields: [
      { box: (p) => p.locator("#itc04-came-back-on"), label: "Came back on", key: "returned_on", full: "12/09/2026", iso: "2026-09-12" },
      { box: (p) => p.locator("#itc04-challan-date"), label: "Job worker's challan date", key: "job_worker_challan_date", full: "10/09/2026", iso: "2026-09-10" },
    ],
    save: (p) => p.getByRole("button", { name: "Record this lot", exact: true }), write: /sales-cycle\/challans\/ch-1\/returns$/,
  },
  {
    id: "itc04-sold", shortForm: "15/01/2026", title: "Sales > Challans > FORM GST ITC-04: the client's invoice for goods sold from the job worker's premises", open: openItc04Sold,
    fields: [{ box: (p) => p.locator("#itc04-invoice-date"), label: "Client's invoice date", key: "supply_invoice_date", full: "11/09/2026", iso: "2026-09-11" }],
    save: (p) => p.getByRole("button", { name: "Record this lot", exact: true }), write: /sales-cycle\/challans\/ch-1\/returns$/,
  },
  {
    id: "rule42-true-up-paid-on", title: "GST > GSTR-3B > Rule 42, year-end true-up: the day the reversal is paid, for the interest (optional)",
    open: openRule42TrueUp,
    fields: [{ box: (p) => p.locator("#rule42-paid-on"), label: "Paid on", key: "paid_on", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Work out the true-up", exact: true }), write: /gst-workspace\/itc\/rule-42\/year$/,
  },
  {
    id: "gstr9c-furnished-on", shortForm: "15/01/2026", title: "GST > GSTR-9 > Prepare FORM GSTR-9C, Table 17: the day the GSTR-9C was furnished (optional)",
    open: openGstr9cTable17,
    fields: [{ box: (p) => p.locator("#gstr9c-furnished-on"), label: "Day the GSTR-9C was furnished", key: "gstr9c_furnished_on", full: "15/09/2026", iso: "2026-09-15" }],
    save: (p) => p.getByRole("button", { name: "Save reconciliation", exact: true }), write: /api\/gstr9c\/reconciliation$/,
  },
  {
    id: "team-appraisal-increment-from", title: "Team > Performance > Appraise: the day an increment takes effect (optional)",
    open: openTeamAppraisal,
    fields: [{ box: (p) => p.locator("#appraisal-increment-from"), label: "Takes effect from", key: "increment_effective_from", full: "01/04/2027", iso: "2027-04-01" }],
    save: (p) => p.getByRole("button", { name: "Save appraisal", exact: true }), write: /api\/team\/appraisals\/u-asha\?/,
  },
  {
    id: "itr-mark-filed", shortForm: "15/01/2026", title: "Income Tax > ITR tracker: the date a return was filed (Mark ITR as Filed)", open: openItrTracker("single"), cleared: "Filing date is required",
    fields: [{ box: (p) => p.locator("#itr-filed-modal-date"), label: "Date of filing", key: "filed_date", full: "28/07/2026", iso: "2026-07-28" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), write: /compliance\/calendar\/itr-1\/filed$/,
  },
  {
    id: "itr-batch-mark-filed", shortForm: "15/01/2026", title: "Income Tax > ITR tracker: the one date a batch of returns was filed on", open: openItrTracker("batch"), heldWhileUnreadable: true, cleared: "held",
    fields: [{ box: (p) => p.locator("#itr-batch-filed-date"), label: "Date of filing", key: "filed_date", full: "28/07/2026", iso: "2026-07-28" }],
    save: (p) => p.getByRole("button", { name: /^Confirm Filing \(/ }), write: /compliance\/calendar\/itr-1\/filed$/,
  },
  {
    id: "itr-add-deadline", title: "Income Tax > ITR tracker: the due date of a new ITR deadline", open: openItrTracker("add"), cleared: "No due date yet — pick a client so the due date can be computed.",
    fields: [{ box: (p) => p.locator("#itr-add-due-date"), label: "Due date", key: "due_date", full: "05/08/2026", iso: "2026-08-05" }],
    save: (p) => p.getByRole("button", { name: "Add Deadline", exact: true }), write: /\/api\/compliance\/calendar$/,
  },
  {
    id: "gst-mark-filed", shortForm: "15/01/2026", title: "GST > filing tracker: the date a return was filed (Mark as Filed)", open: openGstTracker("single"), cleared: "Filing date is required",
    fields: [{ box: (p) => p.locator("#gst-filed-modal-date"), label: "Date of filing", key: "filed_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), write: /compliance\/calendar\/gst-1\/filed$/,
  },
  {
    id: "gst-batch-mark-filed", shortForm: "15/01/2026", title: "GST > filing tracker: the one date a batch of returns was filed on", open: openGstTracker("batch"), heldWhileUnreadable: true, cleared: "held",
    fields: [{ box: (p) => p.locator("#gst-batch-filed-date"), label: "Date of filing", key: "filed_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: /^Confirm \d+ Filings?$/ }), write: /compliance\/calendar\/gst-1\/filed$/,
  },
  {
    id: "gst-add-filing", title: "GST > filing tracker: the due date of a new filing", open: openGstTracker("add"), cleared: "Due date: enter the date this return is due.",
    fields: [{ box: (p) => p.locator("#gst-add-filing-due-date"), label: "Due date", key: "due_date", full: "05/11/2026", iso: "2026-11-05" }],
    save: (p) => p.getByRole("button", { name: "Save Filing", exact: true }), write: /\/api\/compliance\/calendar$/,
  },
  {
    // A filing added as Filed used to be recorded as filed TODAY, with no date box and no question (the period lock quotes the date).
    id: "gst-add-filing-filed-on", shortForm: "15/01/2026", title: "GST > filing tracker > Add GST Filing recorded as Filed: the day it was filed on the portal", open: openGstTracker("add-filed"),
    cleared: "Filed on: enter the date this return was filed on the portal.",
    fields: [{ box: (p) => p.locator("#gst-add-filing-filed-on"), label: "Filed on", key: "filed_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Save Filing", exact: true }), write: /compliance\/calendar\/gst-new\/filed$/,
    // Two requests: the filing is made, then marked filed; the drive's refusal meets the second, so the dialog closes with the record made.
    reopenAfterRefusal: true
  },
  {
    id: "mca-filed-modal-date", shortForm: "15/01/2026", title: "MCA > Filings > Mark Filed: the day a form was filed on MCA21", open: openMcaTracker("single"), cleared: "Filing date is required",
    fields: [{ box: (p) => p.locator("#mca-filed-modal-date"), label: "Date of filing", key: "filing_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), write: /mca-workspace\/filings\/m-1\/status$/,
  },
  {
    id: "mca-batch-filed-date", shortForm: "15/01/2026", title: "MCA > Filings > Mark Filed (several): the one day a batch of forms was filed on MCA21", open: openMcaTracker("batch"), heldWhileUnreadable: true, cleared: "held",
    fields: [{ box: (p) => p.locator("#mca-batch-filed-date"), label: "Date of filing", key: "filing_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: /^Confirm \d+ Filings?$/ }), write: /mca-workspace\/filings\/m-1\/status$/,
  },
  {
    id: "mca-add-filing-filed-on", shortForm: "15/01/2026", title: "MCA > Filings > Add Filing recorded as Filed: the day it was filed on MCA21", open: openMcaTracker("add-filed"),
    cleared: "A filing marked Filed needs its SRN and the date it was filed on MCA21.",
    fields: [{ box: (p) => p.locator("#mca-filed-on"), label: "Filed on MCA21 on", key: "filing_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Add Filing", exact: true }).last(), write: /mca-workspace\/filings\/m-new\/status$/,
    // Two requests: the filing is made, then marked filed; the drive's refusal meets the second, so the dialog closes with the record made.
    reopenAfterRefusal: true
  },
  {
    id: "mca-add-filing-due-date", title: "MCA > Filings > Add Filing: the date a form is due", open: openMcaTracker("add"), cleared: "Client, CIN and Due Date are required.",
    fields: [{ box: (p) => p.locator("#mca-due-date"), label: "Due date", key: "due_date", full: "30/10/2026", iso: "2026-10-30" }],
    save: (p) => p.getByRole("button", { name: "Add Filing", exact: true }).last(), write: /\/api\/mca-workspace\/filings$/,
  },
  {
    id: "mca-confirm-filing-date", shortForm: "15/01/2026", title: "A client's MCA filings > Mark Filed (CA): the day the form was filed on MCA21", open: openClientMcaConfirm, cleared: "Filing date is required",
    fields: [{ box: (p) => p.locator("#mca-confirm-filing-date"), label: "Filing date", key: "filing_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), write: /mca-workspace\/filings\/mf-1\/status$/,
  },
  // The fourteenth slice (5-11-2026): the three forms on a client's compliance tabs that took a date as plain typed text and closed as though they had saved.
  {
    id: "client-mca-company-incorporated", shortForm: "15/01/2026", title: "A client's MCA > Company Master > Add Company: the day the company was incorporated", open: openClientMcaCompany,
    fields: [{ box: (p) => p.locator("#mca-company-incorporated"), label: "Incorporation date", key: "incorporation_date", full: "12/06/2019", iso: "2019-06-12" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /mca-workspace\/companies$/,
  },
  {
    id: "client-mca-company-dates", title: "A client's MCA > Company Master > Record AGM or correct dates: the last AGM and the incorporation date",
    open: openClientMcaCompanyDates,
    fields: [
      { box: (p) => p.locator("#mca-company-agm"), label: "Last AGM held on", key: "last_agm_date", full: "25/09/2026", iso: "2026-09-25" },
      { box: (p) => p.locator("#mca-company-incorporated-fix"), label: "Incorporated on", key: "incorporation_date", full: "01/10/2025", iso: "2025-10-01" },
    ],
    save: (p) => p.getByRole("button", { name: "Save dates", exact: true }), write: /mca-workspace\/companies\/mc-1$/,
  },
  {
    id: "client-mca-new-filing-due-date", title: "A client's MCA > Annual Filings > New Filing: the date a form is due", open: openClientMcaNewFiling,
    cleared: "Due date: enter the date this form is due.",
    fields: [{ box: (p) => p.locator("#mca-new-filing-due-date"), label: "Due date", key: "due_date", full: "30/10/2026", iso: "2026-10-30" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /mca-workspace\/filings$/,
  },
  {
    id: "client-mca-director-appointment", title: "A client's MCA > Directors > Add Director: the date of appointment", open: openClientMcaDirector,
    fields: [{ box: (p) => p.locator("#mca-director-appointment"), label: "Date of appointment", key: "date_of_appointment", full: "01/04/2025", iso: "2025-04-01" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /mca-workspace\/directors$/,
  },
  // POST-A-735 (17-12-2026): a director's next DIR-3 KYC due date is the CA's, recorded on Add Director or on the director's row.
  {
    id: "client-mca-director-kyc-due", title: "A client's MCA > Directors > Add Director: the next DIR-3 KYC due date", open: openClientMcaDirector,
    fields: [{ box: (p) => p.locator("#mca-director-kyc-due"), label: "Next DIR-3 KYC due on", key: "kyc_due_date", full: "30/06/2029", iso: "2029-06-30" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /mca-workspace\/directors$/,
  },
  {
    id: "client-mca-director-kyc-due-fix", title: "A client's MCA > Directors > Record KYC due date: the next DIR-3 KYC due date", open: openClientMcaDirectorKycDate,
    cleared: "Enter the date the director's next DIR-3 KYC is due.",
    fields: [{ box: (p) => p.locator("#mca-director-kyc-due-fix"), label: "Next DIR-3 KYC due on", key: "kyc_due_date", full: "30/06/2029", iso: "2029-06-30" }],
    save: (p) => p.getByRole("button", { name: "Save date", exact: true }), write: /mca-workspace\/directors\/md-1$/,
  },
  {
    id: "client-tds-challan-date", shortForm: "15/01/2026", title: "A client's TDS > Challans > New Challan: the date on the challan", open: openClientTdsChallan,
    cleared: "Challan date: enter the date on the challan.",
    fields: [{ box: (p) => p.locator("#tds-client-challan-date"), label: "Challan date", key: "challan_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/tds-workspace\/challans$/,
  },
  // The fifteenth slice (6-11-2026): the statutory values screen, the engagement letter form and the stock transfer and lot forms.
  {
    id: "statutory-values-pt-notification", title: "Settings > Statutory values > Record a notification: when a professional-tax notice takes effect and when it was issued",
    open: openStatutoryValues, saveInView: true, eachField: true,
    cleared: "The notification reference, its date and the effective-from date are all required", clearedFields: [1],
    fields: [
      { box: (p) => p.locator("#sv-effective-from"), label: "Effective from", key: "effective_from", full: "01/04/2026", iso: "2026-04-01" },
      { box: (p) => p.locator("#sv-notified-on"), label: "Notification date", key: "notification_date", full: "10/03/2026", iso: "2026-03-10" },
    ],
    save: (p) => p.getByRole("button", { name: "Record", exact: true }), write: /api\/payroll\/statutory-values\/pt$/,
  },
  {
    id: "labour-welfare-fund-amounts", title: "Settings > Statutory values > Record a State's Labour Welfare Fund: when its amounts began and when they were notified",
    open: openLabourWelfareFund, saveInView: true, eachField: true,
    fields: [
      { box: (p) => p.locator("#lwf-from"), label: "These amounts began on", key: "effective_from", full: "01/02/2026", iso: "2026-02-01" },
      { box: (p) => p.locator("#lwf-notified"), label: "Its date", key: "notification_date", full: "10/01/2026", iso: "2026-01-10" },
    ],
    save: (p) => p.getByRole("button", { name: "Record these amounts", exact: true }), write: /labour-welfare-fund\/amounts$/,
  },
  {
    id: "new-engagement-letter-dates", title: "Engagements > New Engagement: when a letter starts and when it lapses", open: openNewEngagementLetter, eachField: true,
    fields: [
      { box: (p) => engagementDialog(p).getByLabel("Start date", { exact: true }), label: "Start date", key: "start_date", full: "01/04/2026", iso: "2026-04-01" },
      { box: (p) => engagementDialog(p).getByLabel("Expiry date", { exact: true }), label: "Expiry date", key: "expiry_date", full: "31/03/2027", iso: "2027-03-31" },
    ],
    save: (p) => engagementDialog(p).getByRole("button", { name: "Create Engagement", exact: true }), write: /api\/engagement-letters$/,
  },
  {
    id: "stock-transfer-date", title: "Inventory > Locations > Move stock between godowns: the day the stock moved", open: openStockLocations("transfer"),
    cleared: "Date: enter the date the stock moved.",
    fields: [{ box: (p) => p.getByLabel("Date the stock moved", { exact: true }), label: "Date", key: "movement_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Move stock", exact: true }), write: /api\/inventory\/transfer$/,
  },
  {
    id: "stock-lot-dates", title: "Inventory > Locations > New lot: when a lot was manufactured and when it expires", open: openStockLocations("lot"), eachField: true, shortForm: "15/01/2026",
    fields: [
      { box: (p) => p.getByLabel("Manufactured (optional)"), label: "Manufactured", key: "manufactured_on", full: "01/09/2026", iso: "2026-09-01" },
      { box: (p) => p.getByLabel("Expires (optional)"), label: "Expires", key: "expiry_date", full: "31/08/2028", iso: "2028-08-31" },
    ],
    save: (p) => p.locator("div.fixed").getByRole("button", { name: "Create", exact: true }), write: /api\/inventory\/batches$/,
  },
  {
    id: "production-run-date", title: "Inventory > Production runs > New run: the date the goods were made", open: openProductionRun, shortForm: "15/01/2026",
    fields: [{ box: (p) => p.getByLabel("Date made", { exact: true }), label: "Date made", key: "production_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => productionDialog(p).getByRole("button", { name: "Save as draft", exact: true }), write: /api\/production-runs$/,
  },
  {
    id: "gst-registration-add", title: "GST > Registrations: the date a registration took effect (Add a registration)", open: openGstRegistrations("add"),
    fields: [{ box: (p) => p.locator("#gst-reg-registered-from"), label: "Registered from", key: "effective_from", full: "01/07/2017", iso: "2017-07-01" }],
    save: (p) => p.getByRole("button", { name: "Add", exact: true }), write: /api\/client-gst-registrations$/,
  },
  {
    id: "gst-registration-cancelled", title: "GST > Registrations: the date a registration was cancelled or surrendered", open: openGstRegistrations("close"), cleared: "Enter the date the registration was cancelled or surrendered.",
    fields: [{ box: (p) => p.getByLabel(/was cancelled or surrendered/), label: "Date cancelled or surrendered", key: "effective_to", full: "31/03/2026", iso: "2026-03-31" }],
    // the registration table's own Record: the turnover panel above it has a button of the same name
    save: (p) => p.getByRole("table").getByRole("button", { name: "Record", exact: true }), write: /client-gst-registrations\/reg-2\/close$/,
  },
  {
    id: "bank-account-opening-date", title: "Bank > Accounts > Add Bank Account: the date the opening balance is as at", open: openBankAccountForm,
    cleared: "An opening balance needs the date it is the balance as at",
    fields: [{ box: (p) => p.locator("#bank-opening-date"), label: "Opening balance date", key: "opening_balance_date", full: "01/04/2025", iso: "2025-04-01" }],
    save: (p) => p.getByRole("button", { name: "Add Account", exact: true }).last(), write: /api\/banking\/accounts$/,
  },
  {
    id: "bank-reconciliation-statement-dates", title: "Bank > Reconcile > New Reconciliation: the statement's start and end dates", open: openNewReconciliation, eachField: true, cleared: "Bank account and statement dates are required.", clearedFields: [1],
    fields: [
      { box: (p) => p.locator("#recon-start"), label: "Statement start", key: "statement_start_date", full: "01/09/2026", iso: "2026-09-01" },
      { box: (p) => p.locator("#recon-end"), label: "Statement end", key: "statement_end_date", full: "30/09/2026", iso: "2026-09-30" },
    ],
    save: (p) => p.getByRole("button", { name: "Open Reconciliation", exact: true }), write: /api\/banking\/reconciliations$/,
  },
  {
    id: "cheque-presented-on", title: "Sales > Post-dated cheques: the day a due cheque was presented (Convert to receipt posts a receipt on it)", open: openChequeToConvert,
    fields: [{ box: (p) => p.locator("#cheque-presented-on"), label: "Presented on", key: "presented_on", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Convert to receipt", exact: true }), write: /post-dated-cheques\/pdc-9\/convert$/,
    afterSave: (p) => p.getByRole("alertdialog").or(p.getByRole("dialog")).getByRole("button", { name: "Convert to receipt", exact: true }).click(),
  },
  {
    id: "itr-filing-acknowledgement", shortForm: "15/01/2026", title: "Income Tax > Filing: the date on the acknowledgement (Record as Filed)", open: openRecordItrAcknowledgement, heldWhileUnreadable: true, cleared: "held",
    fields: [{ box: (p) => p.locator("#itr-ack-filing-date"), label: "Filing date", key: "filing_date", full: "24/07/2026", iso: "2026-07-24" }],
    save: (p) => p.getByRole("button", { name: "Record as Filed", exact: true }), write: /api\/itr\/filings\/itr-f1\/acknowledge$/,
  },
  {
    id: "itr-verification", shortForm: "15/01/2026", title: "Income Tax > Filing: the day a filed return was e-verified", open: openRecordItrVerification, heldWhileUnreadable: true, cleared: "held",
    fields: [{ box: (p) => p.locator("#itr-verified-on"), label: "The day it was e-verified", key: "verified_on", full: "24/07/2026", iso: "2026-07-24" }],
    save: (p) => p.getByRole("button", { name: "Record verification", exact: true }), write: /api\/itr\/filings\/itr-f1\/verification$/,
  },
  {
    id: "itr-papers-in-hand", shortForm: "15/01/2026", title: "Income Tax > Filing season: the day a client's papers were in hand", open: openPapersInHand, heldWhileUnreadable: true, cleared: "held",
    fields: [{ box: (p) => p.locator("#papers-in-hand-on"), label: "Papers in hand on", key: "received_on", full: "24/07/2026", iso: "2026-07-24" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Save", exact: true }), write: /api\/itr\/season\/papers$/,
  },
  {
    id: "tax-audit-dates", title: "Income Tax > Tax Audit > Add Audit: the audit date and the filing date", open: openAddTaxAudit, eachField: true,
    fields: [
      { box: (p) => p.locator("#tax-audit-date"), label: "Audit date", key: "audit_date", full: "30/09/2026", iso: "2026-09-30" },
      { box: (p) => p.locator("#tax-audit-filing-date"), label: "Filing date", key: "filing_date", full: "07/10/2026", iso: "2026-10-07" },
    ],
    save: (p) => p.getByRole("button", { name: "Add Audit", exact: true }).last(), write: /api\/income-tax\/tax-audits$/,
  },
  {
    id: "itr-new-revised-return", shortForm: "15/01/2026", title: "Income Tax > Filing > New Filing (revised): the earlier return's filing date", open: openNewRevisedReturn, cleared: "Earlier return's filing date: enter the date on the earlier return's receipt.",
    fields: [{ box: (p) => p.locator("#itr-original-filing-date"), label: "Earlier return's filing date", key: "original_filing_date", full: "20/07/2026", iso: "2026-07-20" }],
    save: (p) => p.getByRole("button", { name: "Create", exact: true }), write: /api\/itr\/filings$/,
  },
  {
    id: "income-tax-notice-dates", title: "Income Tax > Notices > Add Notice: the date received and the response due date", open: openAddIncomeTaxNotice, eachField: true,
    cleared: "Client and date received are required",
    fields: [
      { box: (p) => p.locator("#notice-date-received"), label: "Date received", key: "received_on", full: "03/10/2026", iso: "2026-10-03" },
      { box: (p) => p.locator("#notice-response-due"), label: "Response due date", key: "response_due_date", full: "02/11/2026", iso: "2026-11-02" },
    ],
    save: (p) => p.getByRole("button", { name: "Add Notice", exact: true }).last(), write: /api\/income-tax\/notices$/,
  },
  {
    id: "notice-reading-correction-dates", title: "Compliance > a government notice > Correct the reading: the date it was issued and the response due date", open: openCorrectNoticeReading,
    heldWhileUnreadable: true, eachField: true,
    fields: [
      { box: (p) => p.locator("#notice-issued"), label: "Issued on", key: "issue_date", full: "22/09/2026", iso: "2026-09-22" },
      { box: (p) => p.locator("#notice-due"), label: "Response due on", key: "response_due_date", full: "21/10/2026", iso: "2026-10-21" },
    ],
    save: (p) => modalOf(p).getByRole("button", { name: "Save correction", exact: true }), write: /document-intelligence-v2\/notices\/gn-1\/reading$/,
  },
  {
    id: "tds-lower-deduction-certificate", title: "TDS > §197 Certificates > Record Certificate: the validity period (valid from and to)", open: openRecordLowerDeductionCertificate, eachField: true, clearedFields: [1],
    cleared: "Enter the validity period.",
    fields: [
      { box: (p) => p.getByLabel("Valid from", { exact: true }), label: "Valid from", key: "valid_from", full: "01/04/2025", iso: "2025-04-01" },
      { box: (p) => p.getByLabel("Valid to", { exact: true }), label: "Valid to", key: "valid_to", full: "31/03/2026", iso: "2026-03-31" },
    ],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }).last(), write: /tds-workspace\/lower-deduction-certificates$/,
  },
  {
    id: "recurring-journal-template", title: "Accounting > Recurring journals > New template: the start and end dates (it raises a draft journal every month)", open: openRecurringJournalTemplate,
    eachField: true, cleared: "Start date is required",
    fields: [
      { box: (p) => p.locator("#rj-start"), label: "Start date", key: "start_date", full: "01/11/2026", iso: "2026-11-01" },
      { box: (p) => p.locator("#rj-end"), label: "End date", key: "end_date", full: "31/10/2027", iso: "2027-10-31" },
    ],
    save: (p) => p.getByRole("button", { name: "Save template", exact: true }), write: /api\/recurring-journals$/,
  },
  {
    id: "recurring-bill-template", title: "Purchases > Recurring bills > New Template: the first bill's date and the date to stop after", open: openRecurringBillTemplate,
    eachField: true, cleared: "First bill on: enter the date of the first bill.",
    fields: [
      { box: (p) => p.locator("#rec-bill-start"), label: "First bill on", key: "start_date", full: "01/11/2026", iso: "2026-11-01" },
      { box: (p) => p.locator("#rec-bill-end"), label: "Stop after", key: "end_date", full: "31/10/2027", iso: "2027-10-31" },
    ],
    save: (p) => p.getByRole("button", { name: "Create template", exact: true }), write: /api\/recurring-purchase-bills$/,
  },
  // The eighteenth slice: four more write forms get a row (the files that still hold undriven date boxes are a ledger item, POST-A-386). A template's window is a PLAN (neither end is bounded by
  // today); the shipping bill's date and a foreign supplier's no-PE declaration date are days that have happened; an opening-stock date dates what the file or form holds.
  {
    id: "recurring-invoice-template", title: "Sales > Recurring > New Template: the first invoice's date and the date to stop after", open: openRecurringInvoiceTemplate,
    eachField: true, cleared: "Start date: enter the date of the first invoice.",
    fields: [
      { box: (p) => p.locator("#rec-inv-start"), label: "Start date", key: "start_date", full: "01/11/2026", iso: "2026-11-01" },
      { box: (p) => p.locator("#rec-inv-end"), label: "End date", key: "end_date", full: "31/10/2027", iso: "2027-10-31" },
    ],
    save: (p) => p.getByRole("button", { name: "Create template", exact: true }), write: /api\/recurring-invoices$/,
  },
  {
    id: "sales-invoice-shipping-bill", shortForm: "15/01/2026", title: "Sales > invoice editor (a zero-rated supply): the day customs issued the shipping bill", open: openExportInvoice,
    fields: [{ box: (p) => p.locator("#inv-sb-date"), label: "Shipping bill date", key: "shipping_bill_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /sales-invoices\/$/,
  },
  {
    id: "catalogue-opening-stock-date", title: "Sales > invoice > Add Product/Service > New Product/Service: the day an opening quantity is on hand as of (it dates the opening stock)", open: openCatalogue("new"),
    fields: [{ box: (p) => p.locator('input[aria-label="Opening balance as of"]'), label: "Opening balance as of", key: "opening_balance_date", full: "01/04/2026", iso: "2026-04-01" }],
    save: (p) => p.getByRole("dialog").last().getByRole("button", { name: "Create", exact: true }), write: /api\/service-catalogue\/?$/,
  },
  {
    id: "vendor-no-pe-declaration", shortForm: "15/01/2026", title: "Purchases > Vendors > Add Vendor (a non-resident supplier): the day the no-PE declaration is dated", open: openVendorDeclaration,
    fields: [{ box: (p) => p.locator("#no-pe-on"), label: "Declaration dated", key: "no_pe_declaration_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => vendorForm(p).getByRole("button", { name: "Add Vendor", exact: true }), write: /api\/vendors\/$/,
  },
  {
    id: "vendor-pan-inoperative-from", shortForm: "15/01/2026", title: "Purchases > Vendors > Add Vendor with the PAN found inoperative: the day it was found so (TDS deducts as for no PAN from it)", open: openVendorPanInoperative,
    fields: [{ box: (p) => p.locator("#pan-inoperative-from"), label: "Found inoperative from", key: "pan_inoperative_from", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => vendorForm(p).getByRole("button", { name: "Add Vendor", exact: true }), write: /api\/vendors\/$/,
  },
  {
    id: "vendor-gst-registration-ended-on", shortForm: "15/01/2026", title: "Purchases > Vendors > Add Vendor: the day the supplier's GST registration ended", open: openVendorGstEnded,
    fields: [{ box: (p) => p.locator("#gst-registration-ended-on"), label: "GST registration ended on", key: "gst_registration_ended_on", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => vendorForm(p).getByRole("button", { name: "Add Vendor", exact: true }), write: /api\/vendors\/$/,
  },
  {
    id: "vendor-opening-balance-day", title: "Purchases > Vendors > Add Vendor: the day the opening balance is as at", open: openPartyOpening("Add Vendor", "/purchases/?tab=vendors", /api\/vendors\/$/),
    fields: [{ box: (p) => p.locator("#vendor-opening-date"), label: "Opening balance as at", key: "opening_balance_date", full: "01/07/2026", iso: "2026-07-01" }],
    save: (p) => vendorForm(p).getByRole("button", { name: "Add Vendor", exact: true }), write: /api\/vendors\/$/,
  },
  {
    id: "customer-opening-balance-day", title: "Sales > Customers > Add Customer: the day the opening balance is as at", open: openPartyOpening("Add Customer", "/sales/?tab=customers", /api\/customers\/$/),
    fields: [{ box: (p) => p.locator("#customer-opening-date"), label: "Opening balance as at", key: "opening_balance_date", full: "01/07/2026", iso: "2026-07-01" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Add Customer", exact: true }), write: /api\/customers\/$/,
  },
  {
    id: "self-invoice-date-of-issue", shortForm: "15/01/2026", title: "A client's Purchases > a self-invoice to issue: the day it is issued", open: openSelfInvoiceDate,
    fields: [{ box: (p) => p.locator("#rcm-document-date"), label: "Date of issue", key: "document_date", full: "15/07/2026", iso: "2026-07-15" }],
    save: (p) => p.getByRole("button", { name: "Issue", exact: true }), write: /api\/rcm-documents$/,
  },
  {
    id: "trial-balance-import-opening-date", title: "A client's Accounting > Opening Balances > Import a trial balance: the opening date the balances are posted as at", open: openTrialBalanceImport,
    fields: [{ box: (p) => p.locator("#tb-opening-date"), label: "Trial balance as at", key: "opening_date", full: "01/04/2026", iso: "2026-04-01" }],
    save: (p) => p.getByRole("button", { name: /^Import \d+ Accounts$/ }), write: /api\/accounting\/trial-balance\/import$/,
  },
  {
    id: "foreign-advance-applied-on", shortForm: "15/01/2026", title: "Purchases > Payments > Apply, on a payment made in dollars before its bill: the day it is applied (its exchange difference is dated by it)", open: openForeignAdvance,
    // Apply waits for the server's own working of the day, so it is held while there is no day to ask about.
    heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#advance-applied-on"), label: "Applied on", key: "applied_on", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Apply", exact: true }), write: /api\/foreign-advances\/payment\/pp-usd\/apply$/,
  },
  {
    id: "credit-refund-date", shortForm: "15/01/2026", title: "A customer's statement > Pay it back: the day the bank moved it", open: openPayBack,
    // Recording waits for the server's own working of the day, so it is held while there is no day to ask about.
    heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#refund-date"), label: "Date", key: "refund_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Record the refund", exact: true }), write: /api\/credits-held\/customer\/cu1\/refund$/,
  },
  {
    id: "llp-partner-days", title: "A client that is an LLP > Partners > Add a partner: the day they became one, the day they left and the day their designation changed", open: openLlp("partner"), eachField: true,
    fields: [
      { box: (p) => p.locator("#llp-partner-appointed"), label: "Became a partner on", key: "appointed_on", full: "10/06/2026", iso: "2026-06-10" },
      { box: (p) => p.locator("#llp-partner-ceased"), label: "Left on", key: "ceased_on", full: "15/07/2026", iso: "2026-07-15" },
      { box: (p) => p.locator("#llp-partner-changed"), label: "Designation changed on", key: "designation_changed_on", full: "20/06/2026", iso: "2026-06-20" },
    ],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Save", exact: true }), write: /api\/llp\/[^/]+\/partners$/,
  },
  {
    id: "own-statement-days", title: "TDS > Property, rent and large payments > Record a payment: the day it was paid, of the agreement and of its registration", open: openOwnStatements("form"), eachField: true,
    fields: [
      { box: (p) => p.locator("#own-event"), label: "Day the price was credited or paid, whichever came first", key: "event_on", full: "14/09/2026", iso: "2026-09-14", read: (b) => b.statement.event_on },
      { box: (p) => p.locator("#own-agreement_date"), label: "Date of agreement", key: "agreement_date", full: "01/09/2026", iso: "2026-09-01", read: (b) => b.statement.facts.agreement_date },
      { box: (p) => p.locator("#own-registration_date"), label: "Date of registration", key: "registration_date", full: "14/09/2026", iso: "2026-09-14", read: (b) => b.statement.facts.registration_date },
    ],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Save and work it out", exact: true }), write: /api\/tds\/challan-statements\/[^/]+$/,
  },
  {
    id: "own-statement-deducted-on", shortForm: "15/01/2026", title: "TDS > Property, rent and large payments > Record a payment: the day the tax was deducted", open: openOwnStatements("form"),
    fields: [{ box: (p) => p.locator("#own-deducted"), label: "Day the tax was deducted", key: "deducted_on", full: "16/09/2026", iso: "2026-09-16", read: (b) => b.statement.deducted_on }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Save and work it out", exact: true }), write: /api\/tds\/challan-statements\/[^/]+$/,
  },
  {
    id: "own-statement-filed-on", shortForm: "15/01/2026", title: "TDS > Property, rent and large payments > The client has filed it: the day it was filed", open: openOwnStatements("filed"),
    fields: [{ box: (p) => p.locator("#own-filed-on"), label: "Filed on", key: "filed_on", full: "20/09/2026", iso: "2026-09-20" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Record as filed", exact: true }), write: /api\/tds\/challan-statements\/[^/]+\/os-1\/filed$/,
  },
  {
    id: "own-statement-paid-on", shortForm: "15/01/2026", title: "TDS > Property, rent and large payments > The client has filed it: the day the tax was paid", open: openOwnStatements("paid"),
    fields: [{ box: (p) => p.locator("#own-paid-on"), label: "Tax paid on", key: "paid_on", full: "20/09/2026", iso: "2026-09-20" }],
    save: (p) => p.getByRole("dialog").getByRole("button", { name: "Record as filed", exact: true }), write: /api\/tds\/challan-statements\/[^/]+\/os-1\/filed$/,
  },
  {
    id: "llp-form-11-compounded-on", title: "A client that is an LLP > Form 11: the day an offence was compounded", open: openLlp("form-11"),
    fields: [{ box: (p) => p.getByLabel("Compounding 1, date", { exact: true }), label: "Compounding 1, date", key: "compounded_on", full: "15/07/2026", iso: "2026-07-15", read: (b) => b.compounding[0].compounded_on }],
    save: (p) => p.getByRole("button", { name: "Save Form 11", exact: true }), write: /api\/llp\/[^/]+\/form-11\?/,
  },
  {
    id: "vendor-payment-date", title: "Purchases > Payments > Record Payment: the date a payment to a vendor was made (it posts to the books)", open: openVendorPayment,
    cleared: "Date: enter the date the payment was made.",
    fields: [{ box: (p) => p.locator("#vendor-payment-date"), label: "Payment date", key: "payment_date", full: "05/10/2026", iso: "2026-10-05" }],
    save: (p) => p.getByRole("button", { name: "Record Payment", exact: true }).first(), write: /api\/purchase-payments\/?$/,   // the form's own button comes first; the filter bar's and the empty state's only open the form
  },
  {
    id: "gstr1-mark-filed", title: "GST > GSTR-1 > Mark as Filed: the date the return was filed on the portal (recording it locks the period)", open: openGstr1MarkFiled,
    heldWhileUnreadable: true, cleared: { serverSays: "Say the date this GSTR-1 was filed on the portal." },
    shortForm: "15/01/2026",
    fields: [{ box: (p) => p.locator("#gstr1-filed-date"), label: "Date filed", key: "filed_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filed", exact: true }), write: /gst-workspace\/gstr1\/g1-1\/status$/,
  },
  {
    id: "gstr3b-mark-filed", title: "GST > GSTR-3B > Mark as Filed: the date the return was filed on the portal (recording it locks the period)", open: openGstr3bMarkFiled,
    heldWhileUnreadable: true, cleared: { serverSays: "Say the date this GSTR-3B was filed on the portal." },
    shortForm: "15/01/2026",
    fields: [{ box: (p) => p.locator("#gstr3b-filed-date"), label: "Date filed", key: "filed_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filed", exact: true }), write: /gst-workspace\/gstr3b\/g3-1\/status$/,
  },
  {
    id: "client-gstr1-record-filing", title: "Client GST > GSTR-1 > Mark as filed: the date filed on the portal (recording it locks the period; it starts empty)", open: openClientGstFiling("gstr1"),
    heldWhileUnreadable: true, cleared: "held",
    shortForm: "15/01/2026",
    fields: [{ box: (p) => p.locator("#gst-mark-filed-date"), label: "Date filed", key: "filed_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record as filed", exact: true }), write: /gst-workspace\/gstr1\/g1-1\/status$/,
  },
  {
    id: "client-gstr3b-record-filing", title: "Client GST > GSTR-3B > Mark as filed: the date filed on the portal (recording it locks the period; it starts empty)", open: openClientGstFiling("gstr3b"),
    heldWhileUnreadable: true, cleared: "held",
    shortForm: "15/01/2026",
    fields: [{ box: (p) => p.locator("#gst-mark-filed-date"), label: "Date filed", key: "filed_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Record as filed", exact: true }), write: /gst-workspace\/gstr3b\/g3-1\/status$/,
  },
  {
    id: "client-gstr3b-compute-date-filed", title: "Client GST > GSTR-3B > Compute from Books: the optional date filed (it adds the section 50 interest to the working)", open: openClientGstr3bCompute,
    fields: [{ box: (p) => p.locator("#gstr3b-compute-filed-on"), label: "Date filed", key: "filed_on", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Compute", exact: true }), write: /api\/gst\/gstr3b\/from-books$/,
  },
  {
    id: "tds-return-mark-filed", title: "TDS > Returns > Mark as Filed: the date the statement was filed on the portal", open: openTdsReturnMarkFiled,
    heldWhileUnreadable: true, cleared: "held",
    shortForm: "15/01/2026",
    fields: [{ box: (p) => p.locator("#tds-filing-date"), label: "Date filed", key: "filing_date", full: "07/10/2026", iso: "2026-10-07" }],
    save: (p) => p.getByRole("button", { name: "Confirm Filed", exact: true }), write: /api\/tds-workspace\/returns\/tr-1\/status$/,
  },
  {
    id: "computation-loan-sanctioned-on", title: "Tax > Computation: the date the housing loan was sanctioned (it decides section 80EE or 80EEA; blank claims nothing)", open: openComputationLoanDate,
    fields: [{ box: (p) => p.locator("#computation-loan-sanctioned-on"), label: "Loan sanctioned on", key: "housing_loan_sanctioned_on", full: "15/03/2019", iso: "2019-03-15", read: (b) => b.chapter_vi_a.housing_loan_sanctioned_on }],
    save: (p) => p.getByRole("button", { name: "Compute & Save Snapshot", exact: true }), write: /api\/income-tax\/compute$/,
  },
  {
    id: "goods-objection", shortForm: "15/01/2026", title: "Purchases > Orders & Goods Receipts > a delivery: the day it was objected to in writing", open: (env) => openTheDelivery(env),
    fields: [{ box: (p) => p.locator("#grn-objection"), label: "Objected on", key: "objection_raised_on", full: "25/09/2026", iso: "2026-09-25" }],
    save: (p) => p.getByRole("button", { name: "Record an objection in writing", exact: true }), write: /purchase-cycle\/receipts\/grn-1\?/,
  },
  {
    id: "value-change", shortForm: "15/01/2026", title: "Fixed assets > Value Changes: the day the assets were valued on, and the day the rest of the class is by", open: openValueChange,
    fields: [
      { box: (p) => p.locator("#value-change-on"), label: "As on", key: "valued_on", full: "30/09/2026", iso: "2026-09-30" },
      { box: (p) => p.locator("#value-change-rest-by"), label: "The rest will have been revalued by", key: "rest_by", full: "31/12/2026", iso: "2026-12-31" },
    ],
    save: (p) => p.getByRole("button", { name: "Show me first", exact: true }), write: /fixed-assets\/valuations\/preview$/,
  },
  {
    id: "goods-not-billed", shortForm: "15/01/2026", title: "Purchases > Orders & Goods Receipts > Received, not billed: the day it is as at", open: (env) => openNotBilled(env),
    fields: [{ box: (p) => p.locator("#gnb-as-at"), label: "As at", key: "as_at", full: "31/08/2026", iso: "2026-08-31" }],
    save: (p) => p.getByRole("button", { name: /^Record / }), write: /purchase-cycle\/received-not-billed\?/,
  },
  {
    id: "loan-first-due", title: "Loans > Schedule > Work it out: the day the next instalment is due", open: (env) => openLoanSchedule(env),
    fields: [{ box: (p) => p.getByLabel("Next instalment due"), label: "Next instalment due", key: "first_due_on", full: "05/11/2026", iso: "2026-11-05" }],
    save: (p) => p.getByRole("button", { name: "Work it out and keep it", exact: true }), write: /loans\/loan-1\/schedule$/,
  },
  {
    id: "leave-days", title: "Payroll > Leave > Record a leave: the first and the last day", open: openRecordLeave,
    fields: [
      { box: (p) => p.locator("#leave-first-day"), label: "First day", key: "first_day", full: "12/10/2026", iso: "2026-10-12" },
      { box: (p) => p.locator("#leave-last-day"), label: "Last day", key: "last_day", full: "14/10/2026", iso: "2026-10-14" },
    ],
    save: (p) => p.getByRole("button", { name: "Record the leave", exact: true }), write: /payroll\/leave\/requests$/,
  },
  {
    id: "claim-spent-on", shortForm: "15/01/2026", title: "Payroll > Claims > Record a claim: the day the money was spent (sent in a multipart form)", open: openRecordClaim,
    parse: multipartField("spent_on"),
    fields: [{ box: (p) => p.locator("#claim-spent-on"), label: "Day it was spent", key: "spent_on", full: "02/10/2026", iso: "2026-10-02" }],
    save: (p) => p.getByRole("button", { name: "Record the claim", exact: true }), write: /payroll\/claims$/,
  },
  {
    id: "flexible-choose-by", title: "Payroll > Claims > Give a flexible benefit: the last day they may divide it", open: openGiveFlexible,
    fields: [{ box: (p) => p.locator("#flexible-choose-by"), label: "Last day they may divide it", key: "choose_by", full: "31/12/2026", iso: "2026-12-31" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /payroll\/claims\/flexible$/,
  },
  {
    id: "leave-holiday", title: "Payroll > Setup > Leave rules: the day of a holiday", open: openLeaveHoliday,
    fields: [{ box: (p) => p.locator("#leave-holiday-on"), label: "Day of the holiday", key: "on_date", full: "08/11/2026", iso: "2026-11-08", read: (body) => body.days[0].on_date }],
    save: (p) => p.getByRole("button", { name: "Add the holiday", exact: true }), write: /payroll\/leave\/holidays$/,
  },
  {
    id: "gratuity-valued-on", shortForm: "15/01/2026", title: "Year-end > Checklist > Gratuity owed to the staff: the day an actuary valued it", open: openGratuityProvision,
    fields: [{ box: (p) => p.locator("#gratuity-valued-on"), label: "Date of the valuation", key: "valued_on", full: "31/03/2026", iso: "2026-03-31" }],
    save: (p) => p.getByRole("button", { name: "Record it and prepare the entry", exact: true }), write: /api\/year-end\/eng-1\/gratuity-provision$/,
  },
  {
    id: "year-end-adjustment-date", title: "Year-end > Adjustments > New Adjustment: the date an adjusting entry is posted at (it posts to the audited books)", open: openYearEndAdjustment("2026-27"),
    cleared: "Date is required",
    fields: [{ box: (p) => p.getByLabel("Adjustment date", { exact: true }), label: "Date", key: "adjustment_date", full: "31/03/2027", iso: "2027-03-31" }],
    save: (p) => p.getByRole("button", { name: "Create Adjustment", exact: true }), write: /api\/year-end\/eng-1\/adjustments$/,
  },
  {
    id: "apply-salary-structure", title: "Payroll > Inputs: the date a salary structure is applied from", open: openApplyStructure, heldWhileUnreadable: true,
    fields: [{ box: (p) => p.locator("#apply-structure-effective-from"), label: "Effective from", key: "effective_from", full: "01/10/2026", iso: "2026-10-01" }],
    save: (p) => p.getByRole("button", { name: "Preview", exact: true }), write: /salary-structures\/st-1\/apply$/,
  },
  {
    id: "other-employer-salary-dates", title: "Payroll > Opening > Other employers: the day the particulars were furnished and the period of the other employment",
    open: openOtherEmployerSalary, eachField: true, clearedFields: [1, 2],
    cleared: "Not saved: enter all three dates (furnished on, employed there from, employed there to).",
    fields: [
      { box: (p) => p.locator("#oe-furnished"), label: "Furnished on", key: "furnished_on", full: "12/10/2026", iso: "2026-10-12" },
      { box: (p) => p.locator("#oe-from"), label: "Employed there from", key: "period_from", full: "01/04/2026", iso: "2026-04-01" },
      { box: (p) => p.locator("#oe-to"), label: "Employed there to", key: "period_to", full: "30/09/2026", iso: "2026-09-30" },
    ],
    save: (p) => p.getByRole("button", { name: "Save record", exact: true }), write: /api\/payroll\/other-employer-salary$/,
  },
  {
    id: "bonus-dismissal-date", title: "Payroll > Bonus: the date of a dismissal that forfeits the bonus", open: openBonusDismissal,
    fields: [{ box: (p) => p.locator("#bonus-dismissed-on"), label: "Date of dismissal", key: "dismissed_on", full: "15/01/2026", iso: "2026-01-15" }],
    save: (p) => p.getByRole("button", { name: "Record dismissal", exact: true }), write: /payroll\/bonus-disqualification$/,
  },
  {
    id: "declared-pf-month-date", title: "Payroll > Outputs: the portal's date for a PF month run elsewhere", open: openDeclaredMonth,
    fields: [{ box: (p) => p.locator("#declared-on"), label: "Date on the portal", key: "done_on", full: "12/09/2026", iso: "2026-09-12" }],
    save: (p) => p.getByRole("button", { name: "Declare", exact: true }), write: /ecr-months$/,
  },
  {
    id: "nrv-review-date", title: "a client's Inventory > NRV review: the date the write-downs are posted on", open: openNrvReview,
    fields: [{ box: (p) => p.locator("#nrv-review-date"), label: "Date", key: "writedown_date", full: "31/03/2027", iso: "2027-03-31" }],
    save: (p) => p.getByRole("button", { name: "Post write-downs", exact: true }).first(), write: /api\/inventory\/nrv-review\/post$/,
    afterSave: async (p) => { await p.getByRole("alertdialog").getByRole("button", { name: "Post write-downs", exact: true }).click(); },
  },
  // POST-A-386: the practice's own records.
  {
    id: "dsc-renew", title: "DSC tracker: Renew (the new expiry and the new issue date)", open: openDscRenew, eachField: true,
    fields: [
      { box: (p) => dscOverlay(p, "Renew this DSC").getByLabel("New expiry date", { exact: true }), label: "New expiry date", key: "new_expiry_date", full: "30/04/2028", iso: "2028-04-30" },
      { box: (p) => dscOverlay(p, "Renew this DSC").getByLabel("New issue date", { exact: true }), label: "New issue date", key: "new_issued_date", full: "01/05/2026", iso: "2026-05-01" },
    ],
    save: (p) => p.getByRole("button", { name: "Record the renewal", exact: true }), write: /api\/dsc\/dsc-1\/renew$/,
  },
  {
    id: "dsc-correct", title: "DSC tracker: Correct (the issue and expiry dates)", open: openDscCorrect, eachField: true,
    fields: [
      { box: (p) => dscOverlay(p, "Correct this record").getByLabel("Issue date", { exact: true }), label: "Issue date", key: "issued_date", full: "02/05/2026", iso: "2026-05-02" },
      { box: (p) => dscOverlay(p, "Correct this record").getByLabel("Expiry date", { exact: true }), label: "Expiry date", key: "expiry_date", full: "01/05/2028", iso: "2028-05-01" },
    ],
    save: (p) => p.getByRole("button", { name: "Save the correction", exact: true }), write: /api\/dsc\/dsc-1$/,
  },
  {
    id: "dsc-add", title: "DSC tracker: Add DSC (the issue and expiry dates)", open: openDscAdd, eachField: true,
    fields: [
      { box: (p) => dscOverlay(p, "Add DSC Record").getByLabel("Issue date", { exact: true }), label: "Issue date", key: "issued_date", full: "01/06/2026", iso: "2026-06-01" },
      { box: (p) => dscOverlay(p, "Add DSC Record").getByLabel("Expiry date", { exact: true }), label: "Expiry date", key: "expiry_date", full: "31/05/2028", iso: "2028-05-31" },
    ],
    save: (p) => dscOverlay(p, "Add DSC Record").getByRole("button", { name: "Add DSC", exact: true }), write: /api\/dsc$/,
  },
  {
    id: "pipeline-add-lead", title: "prospect pipeline: Add Lead (the last contact and next follow-up dates)", open: openAddLead, eachField: true,
    fields: [
      { box: (p) => p.getByLabel("Last contact date", { exact: true }), label: "Last contact date", key: "lastContactDate", read: (b) => leadDates(b).lastContactDate, full: "05/10/2026", iso: "2026-10-05" },
      { box: (p) => p.getByLabel("Next follow-up date", { exact: true }), label: "Next follow-up date", key: "nextFollowUpDate", read: (b) => leadDates(b).nextFollowUpDate, full: "15/10/2026", iso: "2026-10-15" },
    ],
    save: (p) => p.locator("form").getByRole("button", { name: "Add Lead", exact: true }), write: /api\/lifecycle\/leads$/,
  },
  {
    id: "task-edit-due", title: "a task's detail panel: Edit, the due date", open: openEditTask,
    fields: [{ box: (p) => p.getByLabel("Due date", { exact: true }), label: "Due date", key: "due_date", full: "25/10/2026", iso: "2026-10-25" }],
    save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/tasks\/t-1$/,
  },
  {
    id: "task-new-due", title: "New Task: the due date", open: openNewTask,
    fields: [{ box: (p) => p.getByLabel("Due date", { exact: true }), label: "Due date", key: "due_date", full: "25/10/2026", iso: "2026-10-25" }],
    save: (p) => p.getByRole("button", { name: "Create Task", exact: true }), write: /api\/tasks$/,
  },
  {
    id: "task-template-due", title: "a task template's Create Task: the due date", open: openTaskFromTemplate,
    fields: [{ box: (p) => p.getByLabel("Due date", { exact: true }), label: "Due date", key: "due_date", full: "25/10/2026", iso: "2026-10-25" }],
    save: (p) => p.getByRole("button", { name: "Create Task", exact: true }), write: /api\/task-templates\/tt-1\/instantiate$/,
  },
  {
    id: "document-expiry", title: "a client's documents: Upload Document, the optional expiry date (sent in a multipart form)", open: openUploadDocument,
    parse: multipartField("expiry_date"),
    fields: [{ box: (p) => p.getByLabel("Expiry date (optional)", { exact: true }), label: "Expiry date", key: "expiry_date", full: "31/03/2028", iso: "2028-03-31" }],
    save: (p) => p.locator("div.fixed").getByRole("button", { name: /^Upload/ }).last(), write: /api\/client-documents\/upload$/,
  },
  {
    id: "health-override-expiry", title: "the health detail screen: Add Override, the optional expiry", open: (env) => openHealthOverride(env, `${env.base}/health/${CLIENT_ID}/`),
    fields: [{ box: (p) => p.getByLabel("Expires at (optional)", { exact: true }), label: "Expires at", key: "expires_at", full: "31/12/2026", iso: "2026-12-31" }],
    save: (p) => p.getByRole("button", { name: /^(Add Override|Save Override|Save)$/ }).last(), write: new RegExp(`api\\/health\\/scores\\/${CLIENT_ID}\\/override$`),
  },
  {
    id: "client-health-override-expiry", title: "a client's Health tab: Add Override, the optional expiry", open: (env) => openHealthOverride(env, env.at("/health/")),
    fields: [{ box: (p) => p.getByLabel("Expires at (optional)", { exact: true }), label: "Expires at", key: "expires_at", full: "31/12/2026", iso: "2026-12-31" }],
    save: (p) => p.getByRole("button", { name: "Add Override", exact: true }).last(), write: new RegExp(`api\\/health\\/scores\\/${CLIENT_ID}\\/override$`),
  },
  {
    id: "renewal-date", title: "a client's Lifecycle tab: Add Renewal, the renewal date", open: openAddRenewal,
    fields: [{ box: (p) => p.getByLabel("Renewal date", { exact: true }), label: "Renewal date", key: "renewal_date", full: "31/03/2027", iso: "2027-03-31" }],
    save: (p) => p.getByRole("button", { name: /^(Add Renewal|Save Renewal|Save)$/ }).last(), write: /api\/lifecycle\/renewals$/,
  },
  {
    id: "portal-request-needed-by", title: "Client Portal: New Document Request, the needed-by date", open: openPortalRequest,
    fields: [{ box: (p) => p.getByLabel("Needed by", { exact: true }), label: "Needed by", key: "due_date", full: "20/10/2026", iso: "2026-10-20" }],
    save: (p) => p.getByRole("button", { name: "Create Request", exact: true }), write: /api\/portal\/document-requests$/,
  },
];

async function driveEditor(env, spec) {
  const { page, stub } = env;
  await spec.open(env);

  // 0. A dialog's save control can be brought onto the screen. A hand-built overlay taller than the screen has no scroll, so
  //    its heading and its Save button were out of reach (the Add Employee dialog, found by driving it); the shared dialog limits its height,
  //    scrolls its body and keeps its buttons in view. Opt-in per row (`saveInView`): the rows of dialogs that hold it.
  if (spec.saveInView || process.env.PROBE_DIALOG_FIT) {
    // REACHABLE, not merely visible: a dialog or page that scrolls brings its Save into view (the browser does it for a person who
    // tabs or scrolls), so the control is scrolled to first. One that cannot scroll leaves it where it was, below the bottom.
    await spec.save(page).scrollIntoViewIfNeeded({ timeout: 2000 }).catch(() => undefined);
    const box = await spec.save(page).boundingBox();
    const height = page.viewportSize()?.height ?? 0;
    const fits = !!box && box.y >= 0 && box.y + box.height <= height;
    if (process.env.PROBE_DIALOG_FIT) { console.log(`FIT ${fits ? "yes" : "NO "} ${spec.id}  save at y=${box ? Math.round(box.y) : "?"}..${box ? Math.round(box.y + box.height) : "?"} of ${height}`); return; }
    assert.ok(fits, `${spec.title}: the Save button cannot be brought onto the screen (it is at ${box ? Math.round(box.y) + ".." + Math.round(box.y + box.height) : "nowhere"} of a ${height}-pixel screen)`);
  }

  // 1. No native date input anywhere on the screen.
  assert.equal(await page.locator('input[type="date"]').count(), 0,
    `${spec.title}: a native <input type="date"> is on the screen (it is drawn in the browser's locale)`);

  const primary = spec.fields[0].box(page);
  // 2. The short form is read inside the financial year the field is in.
  await typeAndLeave(primary, "15/1");
  // A box whose date can never be later than today (the day a return was filed) reads a short form as the last such day, not the next one: `shortForm`.
  const short = spec.shortForm ?? "15/01/2027";
  assert.equal(await primary.inputValue(), short, `${spec.title}: 15/1 is ${short}`);
  await typeAndLeave(primary, "150326");
  assert.equal(await primary.inputValue(), "15/03/2026", `${spec.title}: 150326 is 15/03/2026`);
  assert.notEqual(await primary.getAttribute("aria-invalid"), "true", `${spec.title}: a readable date is marked invalid`);

  // 3. A day that does not exist is refused, in words, at the field.
  for (const field of spec.fields) {
    const box = field.box(page);
    await typeAndLeave(box, "31/02/2026");
    assert.equal(await box.getAttribute("aria-invalid"), "true", `${spec.title} / ${field.label}: 31/02/2026 is not marked invalid`);
    const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
    assert.ok(alerts.includes(FEB_SENTENCE), `${spec.title} / ${field.label}: the field's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
    await typeAndLeave(box, "15/03/2026"); // put it right again, so the next field is judged alone
  }

  // 4. Save over unreadable text sends nothing and names the field. A prompt may instead HOLD its button while the text is unreadable
  //    (`heldWhileUnreadable`): then the button is disabled, which is the same refusal said by the control and the field's own sentence stays.
  const first = spec.fields[0];
  await typeAndLeave(primary, "31/02/2026");
  if (spec.heldWhileUnreadable) {
    assert.equal(await spec.save(page).isDisabled(), true, `${spec.title}: the button was live over an unreadable date`);
    await page.getByText(FEB_SENTENCE).first().waitFor({ timeout: 4000 }).catch(() => {
      throw new Error(`${spec.title}: the field did not say "${FEB_SENTENCE}" beside the held button`);
    });
  } else {
    await spec.save(page).click();
    await page.getByText(`${first.label}: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
      throw new Error(`${spec.title}: Save over an unreadable date did not say "${first.label}: ${FEB_SENTENCE}"`);
    });
  }
  await stub.quiet();
  assert.equal(stub.writesTo(spec.write).length, 0, `${spec.title}: Save over an unreadable date SENT A WRITE`);

  // 4a. The form's sentence goes the moment the date is put right, before any Save (POST-A-381): a sentence that stayed said the date was
  //     wrong about a date that was right, and the person pressed Save again for nothing.
  if (!spec.heldWhileUnreadable) {
    await typeAndLeave(primary, "15/03/2026");
    await until(async () => (await page.getByText(`${first.label}: ${FEB_SENTENCE}`).count()) === 0,
      `${spec.title}: the form to stop saying "${first.label}: ${FEB_SENTENCE}" once the date was put right`, 4000);
  }

  // 4b. A CLEARED box is not an unreadable one and reports no problem; what it does is the row's `cleared` sentence (or, `cleared: "held"`, a held
  //     button) and sends nothing. A row whose date is optional leaves `cleared` out; the rows of earlier slices have not been given this step.
  if (spec.cleared) {
    await typeAndLeave(primary, "");
    if (spec.cleared === "held") {
      assert.equal(await spec.save(page).isDisabled(), true, `${spec.title}: the button was live over a cleared date`);
    } else if (typeof spec.cleared === "object") {
      // `cleared: { serverSays }`: the screen leaves a blank date to the server, which answers it in words (the stub speaks the route's own
      // sentence). ONE request goes out carrying "", the sentence is shown in the dialog, and the form is still open for the date.
      await spec.save(page).click();
      assert.ok(!spec.clearedFields, `${spec.title}: cleared { serverSays } cannot be combined with clearedFields`);
      await shownInTheDialog(page, spec.cleared.serverSays, `${spec.title}: the server's answer to a cleared date was not shown`);
      await stub.quiet();
      const sent = stub.writesTo(spec.write);
      assert.equal(sent.length, 1, `${spec.title}: a cleared date should send ONE request for the server to answer, saw ${sent.length}`);
      assert.equal(JSON.parse(sent[0].body)[spec.fields[0].key], "", `${spec.title}: a cleared date should reach the server as "", was ${JSON.stringify(JSON.parse(sent[0].body)[spec.fields[0].key])}`);
      stub.forgetWrites();
    } else {
      await spec.save(page).click();
      await page.getByText(spec.cleared).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`${spec.title}: Save over a cleared date did not say "${spec.cleared}"`);
      });
    }
    await stub.quiet();
    if (typeof spec.cleared !== "object") assert.equal(stub.writesTo(spec.write).length, 0, `${spec.title}: Save over a cleared date SENT A WRITE`);
  }
  // 4b'. Where a form needs more than one date, each of the others is cleared in turn with the rest valid (`clearedFields`: indexes into `fields`).
  for (const k of spec.clearedFields ?? []) {
    const field = spec.fields[k];
    for (const other of spec.fields) await typeAndLeave(other.box(page), "15/03/2026");
    await typeAndLeave(field.box(page), "");
    await spec.save(page).click();
    await page.getByText(spec.cleared).first().waitFor({ timeout: 4000 }).catch(() => {
      throw new Error(`${spec.title} / ${field.label}: Save over this box cleared did not say "${spec.cleared}"`);
    });
    await stub.quiet();
    assert.equal(stub.writesTo(spec.write).length, 0, `${spec.title} / ${field.label}: Save over this box cleared SENT A WRITE`);
  }

  // 4c. A form with more than one date refuses an unreadable text in ANY of them, not only the first: each box has its own key and label.
  if (spec.eachField) {
    for (const field of spec.fields.slice(1)) {
      await typeAndLeave(primary, "15/03/2026");
      await typeAndLeave(field.box(page), "31/02/2026");
      if (spec.heldWhileUnreadable) {
        assert.equal(await spec.save(page).isDisabled(), true, `${spec.title} / ${field.label}: the button was live over an unreadable date in this box`);
        await page.getByText(FEB_SENTENCE).first().waitFor({ timeout: 4000 }).catch(() => {
          throw new Error(`${spec.title} / ${field.label}: the box did not say "${FEB_SENTENCE}" beside the held button`);
        });
      } else {
        await spec.save(page).click();
        await page.getByText(`${field.label}: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
          throw new Error(`${spec.title} / ${field.label}: Save over an unreadable date in this box did not say "${field.label}: ${FEB_SENTENCE}"`);
        });
      }
      await stub.quiet();
      assert.equal(stub.writesTo(spec.write).length, 0, `${spec.title} / ${field.label}: Save over an unreadable date in this box SENT A WRITE`);
      await typeAndLeave(field.box(page), "15/03/2026");
    }
  }

  // 4z. A SAVE THE SERVER REFUSES IS SAID IN WORDS, NEVER SILENCE (POST-A-650). With every date valid, the server refuses this one save in a
  //     sentence of its own; the screen shows that sentence where the person can see it, and the form stays for the next try, which step 5
  //     makes for real. The owner asked whether the walk would catch a button that does not work, as the tester caught the password screen.
  //     A row whose screen answers a refusal some other way says so in `refusalSaidAs`, with why.
  for (const field of spec.fields) await typeAndLeave(field.box(page), field.full);
  stub.refuseNextWrite(spec.write, DRIVE_REFUSAL);
  await spec.save(page).click();
  if (spec.afterSave) await spec.afterSave(page);
  const said = spec.refusalSaidAs ?? DRIVE_REFUSAL;
  await page.getByText(said).first().waitFor({ timeout: 4000 }).catch(() => {
    throw new Error(`${spec.title}: the server refused the save in words ("${DRIVE_REFUSAL}") and the screen said nothing`);
  });
  await stub.quiet();
  stub.forgetWrites();
  // A save made of two requests (make the record, then mark it filed) is refused at the second: the record stands, the dialog closes
  // and the list says why. `reopenAfterRefusal` opens the form again for step 5.
  if (spec.reopenAfterRefusal) { await spec.open(env); stub.forgetWrites(); }

  // 5. The date typed in full is the ISO date the server receives.
  for (const field of spec.fields) await typeAndLeave(field.box(page), field.full);
  for (const field of spec.fields) {
    assert.equal(await field.box(page).inputValue(), field.full, `${spec.title} / ${field.label}: ${field.full} did not stay as typed`);
  }
  await spec.save(page).click();
  if (spec.afterSave) await spec.afterSave(page); // a confirmation the screen asks between the click and the write
  await stub.quiet();
  const writes = stub.writesTo(spec.write);
  assert.equal(writes.length, 1, `${spec.title}: expected one write, saw ${writes.length} (${stub.allWrites().map((w) => w.method + " " + w.path).join(", ") || "none"})`);
  // A multipart write (a document's upload) is read by the row's own `parse`.
  const body = spec.parse ? spec.parse(writes[0]) : JSON.parse(writes[0].body);
  for (const field of spec.fields) {
    const got = field.read ? field.read(body) : body[field.key];
    assert.equal(got, field.iso, `${spec.title}: ${field.key} should reach the server as ${field.iso}, was ${JSON.stringify(got)}`);
  }
}

/** A sentence the person can SEE and REACH: waited for, then asked of the browser with a trial click, which fails if an overlay covers it (a message
 *  line drawn behind a dialog is "visible" to a locator and unseen by the person). For an answer a dialog says about itself. */
async function shownInTheDialog(page, sentence, what) {
  const loc = page.getByText(sentence).first();
  await loc.waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${what}: "${sentence}"`); });
  await loc.click({ trial: true, timeout: 1500 }).catch((e) => {
    throw new Error(`${what} where the person can reach it: "${sentence}" is drawn behind something (${String(e.message).split("\n")[0].slice(0, 120)})`);
  });
}

/** The four forms on a client's compliance tabs (fourteenth slice): three used to take a date as plain text and ignore the answer, and the fourth (a director) had been
 *  fixed for that but kept its typed values through Cancel. `refusal` is the sentence the door gives when its insert fails (`_could_not` in
 *  routers/mca_workspace.py, naming the door's action, `_could_not` in routers/tds_workspace.py), `httpRefusal` the 404 `assert_client_access` raises for a client the caller is not assigned to;
 *  tests/test_the_drives_filing_sentences_are_the_servers.py holds all three to the routers. `listShows` is text the saved record puts in its list; `optionalDate` is
 *  whether a blank date is allowed (and then sent as null), which the database decides: `mca_companies.incorp_date` and `mca_directors.date_of_appointment` are
 *  nullable, `mca_filings.due_date` and `tds_challans.payment_date` are NOT NULL. */
const CLIENT_COMPLIANCE_FORMS = [
  { id: "client-mca-company", name: "A client's MCA > Company Master > Add Company", open: openClientMcaCompany, add: "+ Add Company", write: /mca-workspace\/companies$/,
    dateBox: "#mca-company-incorporated", dateKey: "incorporation_date", typedDate: "12/06/2019", typedLabel: "Company Name", typedValue: "Acme Traders Pvt Ltd", listShows: "Acme Traders Pvt Ltd", optionalDate: true,
    refusal: MCA_COULD_NOT_SENTENCE("save the company"), httpRefusal: CLIENT_NOT_FOUND_SENTENCE },
  { id: "client-mca-director", name: "A client's MCA > Directors > Add Director", open: openClientMcaDirector, add: "+ Add Director", write: /mca-workspace\/directors$/,
    dateBox: "#mca-director-appointment", dateKey: "date_of_appointment", typedDate: "01/04/2025", typedLabel: "Full Name", typedValue: "Asha Rao", listShows: "Asha Rao", optionalDate: true,
    refusal: MCA_DUPLICATE_DIN_SENTENCE, httpRefusal: CLIENT_NOT_FOUND_SENTENCE },
  { id: "client-mca-new-filing", name: "A client's MCA > Annual Filings > New Filing", open: openClientMcaNewFiling, add: "+ New Filing", write: /mca-workspace\/filings$/,
    dateBox: "#mca-new-filing-due-date", dateKey: "due_date", typedDate: "30/10/2026", typedLabel: "Financial year (for example 2025-26)", typedValue: "2025-26", listShows: "30 Oct 2026", optionalDate: false,
    askedFor: "Due date: enter the date this form is due.",
    refusal: MCA_COULD_NOT_SENTENCE("save the filing"), httpRefusal: CLIENT_NOT_FOUND_SENTENCE },
  { id: "client-tds-challan", name: "A client's TDS > Challans > New Challan", open: openClientTdsChallan, add: "+ New Challan", write: /api\/tds-workspace\/challans$/,
    dateBox: "#tds-client-challan-date", dateKey: "challan_date", typedDate: "07/10/2026", typedLabel: "Challan No.", typedValue: "00123", listShows: "00123", optionalDate: false,
    askedFor: "Challan date: enter the date on the challan.",
    refusal: TDS_COULD_NOT_CHALLAN_SENTENCE, httpRefusal: CLIENT_NOT_FOUND_SENTENCE },
];


/**
 * A WINDOW OR A FILTER is a date box that chooses what a screen READS and writes nothing (POST-A-386). Its claims are the ones of a form, with
 * the read standing where Save does: no native date input; 31/02/2026 is refused in the field's own sentence; a date typed in full reaches the
 * server as the ISO date typed, in any locale and zone; and text that is not a date is NEVER sent as one (it reads as no bound, and the box says so).
 * `reads` is the list of query-string reads the screen made, recorded by the route's own reply.
 */
async function driveWindow(env, spec) {
  const { page } = env;
  const reads = [];
  await spec.open(env, reads);
  assert.equal(await page.locator('input[type="date"]').count(), 0, `${spec.title}: a native <input type="date"> is on the screen`);
  // A window's own read, where the screen asks for it on a button (`spec.read`) rather than when a box commits.
  const enter = async (box, text) => { await typeAndLeave(box, text); if (spec.read) await spec.read(page); };
  // The short form is read inside the financial year the box is in (FY 2026-27 at the pinned clock), on the first box: the others are
  // anchored on it. A box that cannot be later than today reads it as the last such day (`shortForm`).
  const primary = spec.fields[0].box(page);
  await primary.waitFor();
  await typeAndLeave(primary, "15/1");
  const short = spec.shortForm ?? "15/01/2027";
  assert.equal(await primary.inputValue(), short, `${spec.title}: 15/1 is ${short}`);
  await typeAndLeave(primary, "150326");
  assert.equal(await primary.inputValue(), "15/03/2026", `${spec.title}: 150326 is 15/03/2026`);
  await typeAndLeave(primary, "");
  for (const field of spec.fields) {
    const box = field.box(page);
    await box.waitFor();
    await enter(box, "31/02/2026");
    assert.equal(await box.getAttribute("aria-invalid"), "true", `${spec.title} / ${field.label}: 31/02/2026 is not marked invalid`);
    const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
    assert.ok(alerts.includes(FEB_SENTENCE), `${spec.title} / ${field.label}: the field's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
    await env.stub.quiet();
    if (spec.shows) {
      // A filter over rows already read (the shared table's date range): unreadable text is no bound, so every row is shown.
      await until(async () => JSON.stringify(await spec.shows(page)) === JSON.stringify(field.unbounded), `${spec.title} / ${field.label}: an unreadable bound to read as none, leaving ${JSON.stringify(field.unbounded)} (rows: ${JSON.stringify(await spec.shows(page))})`);
    }
    for (const r of reads) {
      assert.notEqual(r[field.param], "31/02/2026", `${spec.title} / ${field.label}: unreadable text was sent as a date`);
      assert.ok(!r[field.param] || /^\d{4}-\d{2}-\d{2}$/.test(r[field.param]), `${spec.title} / ${field.label}: ${r[field.param]} is not an ISO date`);
    }
    await enter(box, field.full);
    assert.equal(await box.inputValue(), field.full, `${spec.title} / ${field.label}: ${field.full} did not stay as typed`);
    if (spec.shows) {
      await until(async () => JSON.stringify(await spec.shows(page)) === JSON.stringify(field.leaves), `${spec.title} / ${field.label}: ${field.full} to leave ${JSON.stringify(field.leaves)} (rows: ${JSON.stringify(await spec.shows(page))})`);
    } else {
      await until(() => reads.some((r) => r[field.param] === field.iso), `${spec.title} / ${field.label}: a read asked for ${field.iso} (reads: ${JSON.stringify(reads)})`);
    }
    assert.ok(!reads.some((r) => r[field.param] && !/^\d{4}-\d{2}-\d{2}$/.test(r[field.param])), `${spec.title}: a read carried a date that is not ISO`);
  }
}

/** The query strings of the API reads whose path matches `re`, recorded into `reads` by the route's own reply. */
function recordApiReads(env, re, reads, answer) {
  env.stub.route({ method: "GET", re, reply: (req, body, url) => { reads.push(Object.fromEntries(url.searchParams)); return answer; } });
}

/** A screen that reads a table over PostgREST in the browser: each read of `table`, its filters as `column.op` -> value (`invoice_date.gte`). */
function recordPostgrestReads(page, table, reads) {
  page.on("request", (req) => {
    if (req.method() !== "GET") return;
    const u = new URL(req.url());
    if (!u.pathname.endsWith(`/rest/v1/${table}`)) return;
    const r = {};
    for (const [k, v] of u.searchParams) {
      const m = /^(gte|lte|gt|lt|eq)\.(.*)$/.exec(v);
      if (m) r[`${k}.${m[1]}`] = m[2];
    }
    reads.push(r);
  });
}

/** What a window's read is answered with where the screen's rendering of an answer is not the claim: the house refusal, which every one of
 *  these screens shows in words, so the request (the claim) is made and nothing is drawn from a made-up payload. */
const NOT_READ_HERE = { success: false, data: null, error: "Not read in this drive." };

const BANK_ACCOUNT = { id: "ba-1", bank_name: "HDFC Bank", account_no: "50100012345678", account_number: "50100012345678", account_number_masked: "XXXX5678", is_active: true, currency: "INR" };

/** The match finder over an entry on the bank screen (the entry is bank-dialogs' fixture). */
async function openFindMatch(env, reads) {
  const { page, stub } = env;
  const { entry } = await atTheEntry(env);
  recordApiReads(env, /api\/banking\/transactions\/e-1\/candidate-search/, reads, ok({ results: [], total: 0, allowed_types: [], truncated: false }));
  await entry.getByRole("button", { name: /Find the invoice/ }).first().click();
  await page.getByRole("dialog", { name: "Find other matches" }).waitFor();
  void stub;
}

/** Two invoices on a client's Sales list, one either side of 1 July, for the shared table's date filter. */
const SALES_TWO = [
  { ...invoiceRow("issued", "inv-6"), invoice_no: "INV-0006", invoice_date: "2026-06-10", due_date: "2026-07-10" },
  { ...invoiceRow("issued", "inv-7"), invoice_no: "INV-0007", invoice_date: "2026-07-20", due_date: "2026-08-19" },
];
const salesNumbersShown = async (page) => (await page.locator("tr[data-row-clickable]").allInnerTexts()).map((t) => /INV-\d+/.exec(t)?.[0]).filter(Boolean).sort();

const WINDOWS = [
  {
    id: "audit-log-window", title: "audit log: the From and To dates",
    open: async (env, reads) => {
      env.stub.route({ method: "GET", re: /api\/audit(\?|$)/, reply: (req, body, url) => { reads.push(Object.fromEntries(url.searchParams)); return ok({ entries: [], next_cursor: null }); } });
      await env.page.goto(`${env.base}/settings/audit-log/`, { waitUntil: "networkidle" });
    },
    fields: [
      { box: (p) => p.getByLabel("Audit log from date"), label: "From date", param: "date_from", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("Audit log to date"), label: "To date", param: "date_to", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "ledger-window", title: "an account's ledger: the From and To dates",
    open: async (env, reads) => {
      env.stub.setTable("chart_of_accounts", [{ id: "acc-cash", account_code: "1001", account_name: "Cash in hand", account_type: "Asset", account_subtype: "Cash", is_active: true, client_id: CLIENT_ID }]);
      recordApiReads(env, /api\/accounting\/ledger\?/, reads, ok({ account_id: "acc-cash", account_name: "Cash in hand", opening_balance_paise: 0, opening_is_debit: true, closing_balance_paise: 0, closing_is_debit: true, lines: [], total: 0 }));
      await env.page.goto(env.at("/accounting/?tab=coa"), { waitUntil: "networkidle" });
      await env.page.locator("tr[data-row-clickable]").filter({ hasText: "Cash in hand" }).first().click();
    },
    fields: [
      { box: (p) => p.getByLabel("Ledger from"), label: "From", param: "start_date", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("Ledger to"), label: "To", param: "end_date", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "worth-a-look-window", title: "the bank's Worth a look list: the From and To dates",
    open: async (env, reads) => {
      recordApiReads(env, /api\/banking\/worth-a-look\?/, reads, NOT_READ_HERE);
      await env.page.goto(env.at("/bank/?tab=worth-a-look"), { waitUntil: "networkidle" });
    },
    fields: [
      { box: (p) => p.locator("#wal-from"), label: "From", param: "from_date", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.locator("#wal-to"), label: "To", param: "to_date", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "vendor-statement-window", title: "a vendor's statement: the From and To dates, read on Generate",
    open: async (env, reads) => {
      env.stub.setTable("vendors", [{ id: VENDOR.id, name: VENDOR.name }]);
      recordApiReads(env, /api\/vendors\/[^/]+\/statement\?/, reads, NOT_READ_HERE);
      await env.page.goto(env.at("/reports/?report=supplier-statements"), { waitUntil: "networkidle" });
      await env.page.locator("#vs-vendor").selectOption(VENDOR.id);
    },
    read: async (page) => { await page.getByRole("button", { name: /Generate/ }).first().click(); await page.waitForTimeout(200); },
    fields: [
      { box: (p) => p.locator("#vs-start"), label: "From", param: "start_date", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.locator("#vs-end"), label: "To", param: "end_date", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "bank-book-window", title: "the Bank Book report: the From and To dates",
    open: async (env, reads) => {
      env.stub.route({ method: "GET", re: /api\/banking\/accounts\?/, reply: () => ok([BANK_ACCOUNT]) });
      recordApiReads(env, /api\/banking\/register\?/, reads, NOT_READ_HERE);
      await env.page.goto(env.at("/reports/bank-book/"), { waitUntil: "networkidle" });
    },
    fields: [
      { box: (p) => p.getByLabel("Bank book from"), label: "From", param: "date_from", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("Bank book to"), label: "To", param: "date_to", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "find-match-window", title: "the bank's match finder: the Dated from and to filters, read on Search",
    open: openFindMatch,
    read: async (page) => { await page.getByRole("dialog", { name: "Find other matches" }).getByRole("button", { name: "Search", exact: true }).click(); await page.waitForTimeout(200); },
    fields: [
      { box: (p) => p.getByLabel("Dated from"), label: "Dated from", param: "date_from", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("Dated to"), label: "Dated to", param: "date_to", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "period-picker-custom-range", title: "the shared period picker's custom range, on a client's Sales list (read over PostgREST)",
    open: async (env, reads) => {
      env.stub.setTable("client_sales_invoices", []);
      recordPostgrestReads(env.page, "client_sales_invoices", reads);
      await env.page.goto(env.at("/sales/"), { waitUntil: "networkidle" });
      await env.page.getByLabel("Date range", { exact: true }).selectOption({ label: "Custom Range" });
    },
    fields: [
      { box: (p) => p.getByLabel("From date", { exact: true }), label: "From date", param: "invoice_date.gte", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("To date", { exact: true }), label: "To date", param: "invoice_date.lte", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    // The shared table's date range filters rows ALREADY read, so its "read" is the rows left on the screen: `everyRow` is the list unfiltered.
    id: "table-date-filter", title: "the shared table's date-range filter, on a client's Sales list (Invoice date from and to)",
    open: async (env) => {
      env.stub.setTable("client_sales_invoices", SALES_TWO);
      await env.page.goto(env.at("/sales/"), { waitUntil: "networkidle" });
      await env.page.locator("tr[data-row-clickable]").first().waitFor();
    },
    shows: salesNumbersShown,
    fields: [
      { box: (p) => p.getByLabel("Invoice date from", { exact: true }), label: "Invoice date from", full: "01/07/2026", unbounded: ["INV-0006", "INV-0007"], leaves: ["INV-0007"] },
      // The From bound typed above stays, so an unreadable To leaves what From alone leaves.
      { box: (p) => p.getByLabel("Invoice date to", { exact: true }), label: "Invoice date to", full: "15/07/2026", unbounded: ["INV-0007"], leaves: [] },
    ],
  },
  {
    // Also driven in datesAreJudgedOnIndiasDay.mjs (India's day as the start, a cleared box asks for nothing); here, the window family's claims.
    id: "ageing-as-at-window", title: "a client's ageing schedules: the As at date",
    open: async (env, reads) => {
      recordApiReads(env, /api\/accounting\/schedule-iii\/ageing\?/, reads, NOT_READ_HERE);
      await env.page.goto(env.at("/reports/ageing/"), { waitUntil: "networkidle" });
    },
    fields: [{ box: (p) => p.locator("#ageing-as-at"), label: "As at", param: "as_of", full: "30/09/2026", iso: "2026-09-30" }],
  },
  {
    id: "portal-statement-window", title: "the client portal's Statement: the From and To dates, read on Apply",
    open: async (env, reads) => {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/portal\/memberships$/, reply: () => ok({ memberships: [{ client_id: CLIENT_ID, name: CLIENT_ROW.client_name }] }) });
      stub.route({ method: "GET", re: /api\/portal\/dashboard$/, reply: () => ok({ client_id: CLIENT_ID, contact: { email: null, name: "Asha" }, sections: [{ key: "statements", label: "Statement" }] }) });
      stub.route({ method: "GET", re: /api\/portal\/dues$/, reply: () => ok({ dues: [], total_outstanding_paise: 0, overdue_paise: 0, overdue_count: 0, available: true }) });
      recordApiReads(env, /api\/portal\/self\/statement(\?|$)/, reads, NOT_READ_HERE);
      await page.goto(`${env.base}/portal/dashboard/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Statement" }).first().click();
    },
    read: async (page) => { await page.getByRole("button", { name: "Apply", exact: true }).click(); await page.waitForTimeout(200); },
    fields: [
      { box: (p) => p.getByLabel("Statement from", { exact: true }), label: "From", param: "start", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("Statement to", { exact: true }), label: "To", param: "end", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
  {
    id: "time-export-window", title: "Time Tracking's export: the From and To dates, read on CSV",
    open: async (env, reads) => {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/time-entries\/export\?/, file: { body: Buffer.from("date,minutes\n"), type: "text/csv", headers: { "content-disposition": 'attachment; filename="time-entries.csv"' } },
        reply: (req, body, url) => { reads.push(Object.fromEntries(url.searchParams)); return {}; } });
      await page.goto(`${env.base}/time/`, { waitUntil: "networkidle" });
    },
    read: async (page) => { await page.getByRole("button", { name: /CSV/ }).first().click(); await page.waitForTimeout(300); },
    fields: [
      { box: (p) => p.getByLabel("Export from", { exact: true }), label: "From", param: "date_from", full: "01/07/2026", iso: "2026-07-01" },
      { box: (p) => p.getByLabel("Export to", { exact: true }), label: "To", param: "date_to", full: "31/07/2026", iso: "2026-07-31" },
    ],
  },
];

export const scenarios = [
  ...WINDOWS.map((spec) => ({
    id: spec.id,
    title: `${spec.title}: typed dates are read by the one rule and reach the read as ISO, and unreadable text is never sent`,
    contexts: TZ_MATRIX,
    run: (env) => driveWindow(env, spec),
  })),
  ...EDITORS.map((spec) => ({
    id: spec.id,
    title: `${spec.title}: typed dates are read by the one rule and reach the server as ISO`,
    contexts: TZ_MATRIX,
    run: (env) => driveEditor(env, spec),
  })),
  // The firm Reports page's P&L (POST-A-386): its window bounds the server's read, and a box that is unreadable or blank is refused on Generate
  // in its own sentence and nothing is read. It used to read every row and cut them in the browser, so an unreadable To drew a P&L of nil.
  {
    id: "reports-pl-window",
    title: "Reports > P&L Statement: an unreadable From or To is refused on Generate in its own sentence and nothing is read; the dates typed bound the server's read",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      const reads = [];
      // The P&L's sums are the server's since POST-A-469 (GET /api/reports/party-totals): the screen reads them in the window typed and adds nothing.
      recordApiReads(env, /api\/reports\/party-totals(\?|$)/, reads, ok({
        revenue: [{ party_id: "cu1", party_name: "Beta Stores", total_paise: 1000000, documents: 1 }], expenses: [],
        revenue_total_paise: 1000000, expense_total_paise: 0, net_paise: 1000000, sales_documents: 1, purchase_documents: 0,
      }));
      await page.goto(`${env.base}/reports/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /P&L Statement/ }).first().click();
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      const from = page.getByLabel("Report from", { exact: true });
      const to = page.getByLabel("Report to", { exact: true });
      const generate = page.getByRole("button", { name: "Generate Report", exact: true });
      await typeAndLeave(from, "15/1");
      assert.equal(await from.inputValue(), "15/01/2027", "15/1 is 15 January 2027");
      await typeAndLeave(from, "150326");
      assert.equal(await from.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      for (const [box, label] of [[from, "From"], [to, "To"]]) {
        await typeAndLeave(from, "01/07/2026");
        await typeAndLeave(to, "31/07/2026");
        await typeAndLeave(box, "31/02/2026");
        assert.equal(await box.getAttribute("aria-invalid"), "true", `${label}: 31/02/2026 is not marked invalid`);
        await generate.click();
        await page.getByText(`${label}: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
          throw new Error(`Generate over an unreadable ${label} did not say "${label}: ${FEB_SENTENCE}"`);
        });
        await env.stub.quiet();
        assert.equal(reads.length, 0, `Generate over an unreadable ${label} READ the statement: ${JSON.stringify(reads)}`);
        assert.equal(await page.getByText("Total Revenue").count(), 0, `a P&L was drawn over an unreadable ${label}`);
      }
      // A blank box is not "no bound": the statement says the dates it covers, so both are asked for.
      await typeAndLeave(to, "");
      await generate.click();
      await page.getByText("Choose the From and To dates the statement covers.").first().waitFor({ timeout: 4000 });
      await env.stub.quiet();
      assert.equal(reads.length, 0, "Generate over a blank To read the transactions");
      await typeAndLeave(to, "31/07/2026");
      await generate.click();
      await until(() => reads.length === 1, "Generate over two dates to read the transactions once");
      assert.deepEqual([reads[0].date_from, reads[0].date_to], ["2026-07-01", "2026-07-31"], `the window did not reach the read as ISO days: ${JSON.stringify(reads[0])}`);
      await page.getByText(/01 Jul 2026.*31 Jul 2026/).first().waitFor({ timeout: 4000 });
      await page.getByText("Beta Stores").first().waitFor({ timeout: 4000 });
    },
  },
  // Time Tracking's "Your hours for: A range of days" (POST-A-386): Show hours is HELD while a box is unreadable (an unreadable box hands up "",
  // and the button needs both days), the box says why, and the days typed reach the summary as ISO. myTime.mjs drives the figures and refusals.
  {
    id: "time-hours-range",
    title: "Time Tracking > Your hours for a range of days: Show hours is held over an unreadable day, which says why, and the days typed reach the read as ISO",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      const reads = [];
      recordApiReads(env, /api\/time-entries\/summary\/me\?/, reads, ok({ period: "week", date_from: "2026-10-05", date_to: "2026-10-11", total_minutes: 0, billable_minutes: 0, non_billable_minutes: 0, entries_count: 0, running: 0 }));
      await page.goto(`${env.base}/time/`, { waitUntil: "networkidle" });
      await page.getByLabel("Your hours for").selectOption("range");
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      const from = page.getByLabel("Hours from", { exact: true });
      const to = page.getByLabel("Hours to", { exact: true });
      const show = page.getByRole("button", { name: "Show hours", exact: true });
      await typeAndLeave(from, "15/1");
      assert.equal(await from.inputValue(), "15/01/2027", "15/1 is 15 January 2027");
      await typeAndLeave(from, "150326");
      assert.equal(await from.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      for (const box of [from, to]) {
        await typeAndLeave(from, "01/10/2026");
        await typeAndLeave(to, "07/10/2026");
        await typeAndLeave(box, "31/02/2026");
        assert.equal(await box.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
        assert.ok((await page.locator("[role=alert]").allInnerTexts()).join(" | ").includes(FEB_SENTENCE), "the box's own sentence is missing");
        assert.equal(await show.isDisabled(), true, "Show hours was live over an unreadable day");
      }
      const before = reads.filter((r) => r.period === "range").length;
      assert.equal(before, 0, `a range was read before Show hours: ${JSON.stringify(reads)}`);
      await typeAndLeave(from, "01/10/2026");
      await typeAndLeave(to, "07/10/2026");
      await show.click();
      await until(() => reads.some((r) => r.period === "range"), "Show hours to read the range");
      const asked = reads.find((r) => r.period === "range");
      assert.deepEqual([asked.date_from, asked.date_to], ["2026-10-01", "2026-10-07"], `the days did not reach the read as ISO: ${JSON.stringify(asked)}`);
    },
  },
  // POST-A-126: a date that may fall either side of ANOTHER date says `near`, and a day and month typed with no year are read in the year nearest
  // to it, within half a year. A notice received on 01/03/2026 (FY 2025-26) was given a response date of 15/06/2025 for `15/6`.
  // No `contexts`: this scenario sets no clock and reads no "today", so the browser's zone cannot change what it reads and it runs once, not under the
  // three zones. (Putting it under all three took the whole matrix to 97.2 minutes of the 97 its deadline leaves; the whole-matrix guard failed on it.)
  {
    id: "a-short-date-is-read-in-the-year-nearest-the-date-beside-it",
    title: "a notice's response date is read in the year nearest its received date, a 29/2 a year from it is refused as before, and a bare day is read beside the date just typed next door",
    async run(env) {
      const { page } = env;
      await openAddIncomeTaxNotice(env);
      await typeAndLeave(page.locator("#notice-date-received"), "01/03/2026");
      const due = page.locator("#notice-response-due");
      await typeAndLeave(due, "15/6");
      assert.equal(await due.inputValue(), "15/06/2026", "15/6 beside a notice received on 01/03/2026 is 15/06/2026, not the June before it");
      await typeAndLeave(due, "20/2");
      assert.equal(await due.inputValue(), "20/02/2026", "a response date already past when the notice arrived is still read before it");
      // The nearest 29 February to a notice received on 01/03/2025 is 366 days before it: not near, so the usual refusal stands.
      await typeAndLeave(page.locator("#notice-date-received"), "01/03/2025");
      await typeAndLeave(due, "29/2");
      assert.equal(await due.getAttribute("aria-invalid"), "true", "29/2 beside a notice of 01/03/2025 was read as a date a year away");
      const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
      assert.match(alerts, /Feb 2025 has only 28 days\..*Type the year in full/, `the 29/2 refusal is not the usual sentence: ${alerts.slice(0, 200)}`);
      // The two boxes are left and entered in ONE movement, as Firefox does it for the Tab key: the script's own focus() raises both events with nothing drawn
      // between them, in every browser. A box that copied its neighbour's date as it took the focus copied the one before (POST-A-755).
      await due.fill("");
      const received = page.locator("#notice-date-received");
      await received.fill("");
      await received.pressSequentially("10/07/2025");
      await due.evaluate((el) => el.focus());
      await due.pressSequentially("25");
      await due.press("Tab");
      await until(async () => (await due.inputValue()) === "25/07/2025", `25 typed beside a notice of 10/07/2025 to be 25/07/2025, not ${await due.inputValue()}`);
    },
  },
  // No `contexts`: this scenario sets no clock and reads no "today", so the browser's zone cannot change what it reads and it runs once, not under the
  // three zones. (Putting it under all three took the whole matrix to 97.2 minutes of the 97 its deadline leaves; the whole-matrix guard failed on it.)
  {
    id: "form-15ca-short-date-is-read-near-the-bill-not-the-date-on-file",
    title: "Form 15CA on file as 15/06/2023 on a bill of 01/06/2026, retyped 15/6, is 15/06/2026 (the year nearest the bill, not near the old date)",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("vendors", [{ ...VENDOR, tds_applicable: true, tds_section: "195", tds_rate_bps: 2000 }]);
      stub.route({ method: "POST", re: /purchase-bills\/tds-preview/, reply: () => ok(TDS_195_PREVIEW) });
      const bill = { ...billRow("draft", "b9"), bill_date: "2026-06-01", due_date: "2026-07-01", form_15ca_ack_no: "ACK-0042", form_15ca_filed_on: "2023-06-15", form_15cb_udin: null };
      stub.route({ method: "GET", re: /purchase-bills\/b9$/, reply: () => ok(bill) });
      await page.goto(env.at("/purchases/bills/b9/edit/"), { waitUntil: "networkidle" });
      const box = page.locator("#bill-15ca-date");
      await box.waitFor({ timeout: 10000 });
      assert.equal(await box.inputValue(), "15/06/2023", "the date on file is not shown as it was");
      await typeAndLeave(box, "15/6");
      assert.equal(await box.inputValue(), "15/06/2026", "15/6 beside a bill of 01/06/2026 is 15/06/2026");
    },
  },
  // An expiry or a needed-by beside TODAY takes no `near` (POST-A-126 review): it is nearly always ahead, and nearest-to-today read `15/3` typed in
  // June as the March gone, so the document was shown as already expired and a health override as ignored.
  {
    id: "an-expiry-typed-in-june-for-march-is-the-march-to-come",
    title: "a document's expiry typed 15/3 on 17 June and a health override's expiry typed 31/3 on 15 September are read in the March to come",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, context } = env;
      await context.clock.setFixedTime(new Date("2026-06-17T06:00:00Z"));
      await openUploadDocument(env);
      const expiry = page.getByLabel("Expiry date (optional)", { exact: true });
      await typeAndLeave(expiry, "15/3");
      assert.equal(await expiry.inputValue(), "15/03/2027", "15/3 typed on 17/06/2026 is 15/03/2027, not three months gone");
      await context.clock.setFixedTime(new Date("2026-09-15T06:00:00Z"));
      await openHealthOverride(env, env.at("/health/"));
      const override = page.getByLabel("Expires at (optional)", { exact: true });
      await typeAndLeave(override, "31/3");
      assert.equal(await override.inputValue(), "31/03/2027", "31/3 typed on 15/09/2026 is 31/03/2027, not six months gone");
    },
  },
  // The two Record modals hand the write's promise back to the shared Button, which is what holds the second click of a double click.
  ...[
    { id: "record-irn", open: openRecordIrn, name: "Record IRN", write: /einvoice\/records\/ei-1\/irn-generated$/ },
    { id: "record-eway-bill", open: openRecordEway, name: "Record E-Way Bill", write: /eway-bill\/records\/ew-1\/generated$/ },
  ].map((m) => ({
    id: `${m.id}-sends-one-request-for-two-clicks-in-the-same-moment`,
    title: `${m.name}: a same-tick double click on the modal's button sends ONE request`,
    async run(env) {
      await m.open(env);
      await sameTickDouble(modalOf(env.page).getByRole("button", { name: m.name, exact: true }));
      await expectWrites(env.stub, m.write, 1, `two same-tick clicks on ${m.name}`);
    },
  })),
  // The capital-gains CALCULATOR has no Save: it asks the server for an estimate by itself, a moment after the last keystroke, so its
  // "write" is the estimate request. The claims are the same ones, with that request standing where Save does: over an unreadable date it
  // is NOT asked, and over the dates typed in full it is asked with the ISO dates.
  {
    id: "capital-gains-calculator",
    title: "capital gains calculator: typed dates are read by the one rule, no estimate is asked over an unreadable one, and the ISO dates reach the server",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /api\/income-tax\/capital-gains\/compute$/, reply: () => ok(CG_RESULT) });
      await page.goto(`${env.base}/income-tax/capital-gains/`, { waitUntil: "networkidle" });
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      await page.getByLabel("Asset Type", { exact: true }).selectOption("gold");   // what was sold is asked first (POST-A-998)
      const purchase = page.locator("#cg-calc-purchase-date");
      const sale = page.locator("#cg-calc-sale-date");
      await typeAndLeave(purchase, "15/1");
      assert.equal(await purchase.inputValue(), "15/01/2027", "15/1 in FY 2026-27 is 15 January 2027");
      await typeAndLeave(purchase, "150326");
      assert.equal(await purchase.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      for (const [box, label] of [[purchase, "Purchase date"], [sale, "Sale date"]]) {
        await typeAndLeave(box, "31/02/2026");
        assert.equal(await box.getAttribute("aria-invalid"), "true", `${label}: 31/02/2026 is not marked invalid`);
        const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
        assert.ok(alerts.includes(FEB_SENTENCE), `${label}: the field's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
        await typeAndLeave(box, "15/03/2026");
      }
      // Over an unreadable date, with everything else in place, the estimate is not asked for and the screen says why.
      await typeAndLeave(purchase, "31/02/2026");
      await page.getByLabel("Purchase Price (₹)").fill("100000");
      await page.getByLabel("Sale Price (₹)").fill("150000");
      await page.getByText(`Purchase date: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`the calculator did not say "Purchase date: ${FEB_SENTENCE}" over an unreadable date`);
      });
      await stub.quiet();
      assert.equal(stub.writesTo(/capital-gains\/compute$/).length, 0, "the estimate was asked for over an unreadable date");
      // Typed in full, the dates are asked for as the ISO dates typed.
      await typeAndLeave(purchase, "15/07/2024");
      await typeAndLeave(sale, "20/03/2026");
      await until(() => stub.writesTo(/capital-gains\/compute$/).some((w) => JSON.parse(w.body).sale_date === "2026-03-20"), "an estimate asked for the dates typed");
      const last = JSON.parse(stub.writesTo(/capital-gains\/compute$/).at(-1).body);
      assert.equal(last.purchase_date, "2024-07-15", `purchase_date reached the server as ${JSON.stringify(last.purchase_date)}`);
      assert.equal(last.sale_date, "2026-03-20", `sale_date reached the server as ${JSON.stringify(last.sale_date)}`);
    },
  },
  // The customer STATEMENT window. Its two boxes fed Generate, the PDF and the Email modal's Send, which posted start_date and end_date as typed
  // (an outward mail): a window that was not two dates went out as "" and the server refused it in words about a field the person never saw. And
  // the Email and the PDF read the customer picker and the boxes as they were NOW, so after Generate for one customer, choosing another and pressing
  // Email mailed the second customer's statement to the first one's address (found by two independent reads of the seventh and eighth slices). Now
  // Generate refuses a window that is not two dates in order, in the field's own sentence, the picker clears the statement, and the Email and the
  // PDF send the statement SHOWN. The dates are typed on the page and Send is pressed in the modal that covers the boxes.
  {
    id: "customer-statement-email-window",
    title: "Sales > Statements: Generate refuses a window that is not two dates in order, the Email sends the statement shown (its customer and its ISO period) whatever the boxes say",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { sales: ["read", "write"], accounting: ["read", "write"] } }) });
      stub.route({ method: "GET", re: /api\/customers\/\?/, reply: () => ok([
        { id: "c-beta", name: "Beta Stores", email: "accounts@beta.example.invalid" },
        { id: "c-gamma", name: "Gamma Traders", email: "accounts@gamma.example.invalid" }]) });
      let statementsAsked = 0;   // the stub's log holds writes only, so a refused Generate is shown by a statement that was never asked for
      stub.route({ method: "GET", re: /api\/customer-statements\?/, reply: () => { statementsAsked += 1; return ok({
        customer: { id: "c-beta", name: "Beta Stores", email: "accounts@beta.example.invalid", gstin: null },
        period: { start_date: "2026-04-01", end_date: "2026-09-30" }, opening_balance_paise: 0, closing_balance_paise: 0, transactions: [],
        totals: { invoiced_paise: 0, received_paise: 0, credited_paise: 0, transaction_count: 0 } }); } });
      stub.route({ method: "POST", re: /api\/customer-statements\/email$/, reply: () => ok({ sent: true }) });
      await page.goto(env.at("/reports/?report=customer-statements"), { waitUntil: "networkidle" });
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      const from = page.locator("#statement-from");
      const to = page.locator("#statement-to");
      const generate = page.getByRole("button", { name: "Generate", exact: true });
      const email = page.getByRole("button", { name: "Email", exact: true });
      const refusedWith = async (sentence, what) => {
        await generate.click();
        await page.getByText(sentence).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${what} did not say "${sentence}"`); });
        assert.equal(statementsAsked, 0, `${what} still asked the server for a statement`);
      };
      await pick(page, page.locator('button[aria-label="Customer"]'), "Beta Stores");
      await typeAndLeave(from, "15/1");
      assert.equal(await from.inputValue(), "15/01/2027", "15/1 in a box holding a date of FY 2026-27 is 15 January 2027");
      for (const [box, label] of [[from, "Statement from"], [to, "Statement to"]]) {
        await typeAndLeave(box, "31/02/2026");
        assert.equal(await box.getAttribute("aria-invalid"), "true", `${label}: 31/02/2026 is not marked invalid`);
        const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
        assert.ok(alerts.includes(FEB_SENTENCE), `${label}: the field's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
        await typeAndLeave(box, box === from ? "01/04/2026" : "30/09/2026");
      }
      // Generate over a window that is not two dates in order says so, in words, and asks for nothing.
      await typeAndLeave(from, "31/02/2026");
      await refusedWith(`Statement from: ${FEB_SENTENCE}`, "Generate over an unreadable window");
      await typeAndLeave(from, "");
      await refusedWith("Statement period: enter both dates.", "Generate over a cleared start");
      await typeAndLeave(from, "01/10/2026");
      // A reversed window: the To box says so itself ("30 Sep 2026 is before 01 Oct 2026."), and Generate asks for nothing.
      await refusedWith(/is before/, "Generate over a reversed window");
      // A good window, and the statement shown.
      await typeAndLeave(from, "01/04/2026");
      await generate.click();
      await email.waitFor();
      // Choosing another customer takes the statement off the screen, so nothing of the first customer's can be mailed under the second's name.
      await pick(page, page.locator('button[aria-label="Customer"]'), "Gamma Traders");
      assert.equal(await email.count(), 0, "the Email button stayed on the screen after another customer was chosen");
      await pick(page, page.locator('button[aria-label="Customer"]'), "Beta Stores");
      await generate.click();
      await email.waitFor();
      // The window spoilt after Generate, then a valid different one: the mail is still for the statement shown.
      const modal = page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "Email statement to customer" }) });
      const send = async () => {
        await email.click();
        await modal.getByRole("button", { name: "Send", exact: true }).click();
        await stub.quiet();
      };
      await typeAndLeave(to, "31/02/2026");
      await send();
      await typeAndLeave(to, "31/08/2026");
      await email.waitFor();
      await send();
      const writes = stub.writesTo(/customer-statements\/email$/);
      assert.equal(writes.length, 2, `expected two mails, saw ${writes.length}`);
      for (const w of writes) {
        const body = JSON.parse(w.body);
        assert.equal(body.customer_id, "c-beta", `customer_id was ${JSON.stringify(body.customer_id)}`);
        assert.equal(body.start_date, "2026-04-01", `start_date was ${JSON.stringify(body.start_date)}: the mail must be for the period SHOWN`);
        assert.equal(body.end_date, "2026-09-30", `end_date was ${JSON.stringify(body.end_date)}: the mail must be for the period SHOWN, not what the box says now`);
      }
    },
  },
  // The fixed-asset register's "Reclassify as at" (accumulated amortisation moved to its own ledger). Its Prepare is a READ (the preview), and the
  // post that follows sends the PREVIEW's own date, never the box, so the claims are about the preview request: not asked over a date that is not a
  // date or over a blank one, and asked with the ISO date typed otherwise.
  {
    id: "amortisation-reclassification-as-at",
    title: "Fixed assets > Reclassify as at: the preview is not asked for over a date that is not a date, and the ISO date is what it is asked for",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      const asked = [];
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"], fixed_assets: ["read", "write"] } }) });
      stub.route({ method: "GET", re: /amortisation-reclassification\/summary\?/, reply: () => ok({
        unmoved: 1, moved: 0, unfinished: 0, excluded: 0, moved_assets: [], refusal: null, own_ledger: null }) });
      stub.route({ method: "GET", re: /amortisation-reclassification\?/, reply: (_req, _body, url) => { asked.push(String(url?.search ?? url)); return ok({
        as_at: "2026-09-30", ready: false, refusals: [], assets: [], excluded: [], reclassified: [], carried_over_candidates: [], entry_dates: [], later_dates: [],
        financial_years: [], total_to_move_paise: 0, journals_to_post: 0, pointed_only_count: 0, moves_count: 0 }); } });
      await page.goto(env.at("/fixed-assets/?tab=depreciation"), { waitUntil: "networkidle" });
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      const box = page.getByLabel("Reclassify as at");
      await box.waitFor();
      const prepare = page.getByRole("button", { name: "Prepare the reclassification", exact: true });
      await typeAndLeave(box, "15/1");
      assert.equal(await box.inputValue(), "15/01/2027", "15/1 in FY 2026-27 is 15 January 2027");
      await typeAndLeave(box, "150326");
      assert.equal(await box.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      await typeAndLeave(box, "31/02/2026");
      assert.equal(await box.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
      const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
      assert.ok(alerts.includes(FEB_SENTENCE), `the field's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
      await prepare.click();
      await page.getByText(`As-at date: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`Prepare over an unreadable date did not say "As-at date: ${FEB_SENTENCE}"`);
      });
      await typeAndLeave(box, "");
      await prepare.click();
      await page.getByText("Say the date the reclassification is as at: a month end.").first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error("Prepare over a cleared date did not say its own sentence");
      });
      await stub.quiet();
      assert.deepEqual(asked, [], "the preview was asked for over a date that is not a date");
      await typeAndLeave(box, "30/09/2026");
      await prepare.click();
      await until(() => asked.length >= 1, "a preview asked for the date typed");
      assert.match(asked.at(-1), /as_at=2026-09-30/, `the preview was asked for ${asked.at(-1)}`);
    },
  },
  // The interest panel's refusal of a CLEARED As at has a sentence of its own (the row above it types an impossible date, which takes the other
  // refusal): a cleared box reads as blank with no problem to report, so only the second line of prepare() stops it.
  {
    id: "overdue-interest-a-cleared-as-at-is-refused-in-a-sentence-and-sends-nothing",
    title: "Sales > Overdue Interest: a cleared As at is refused in its own sentence and nothing is sent",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openOverdueInterest(env);
      await typeAndLeave(page.locator("#overdue-as-at"), "");
      await page.getByRole("button", { name: "Prepare draft invoice" }).first().click();
      await page.getByText("As at: enter the date the interest is worked out to.").first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error("Prepare draft invoice over a cleared As at did not say \"As at: enter the date the interest is worked out to.\"");
      });
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/late-interest\/drafts$/).length, 0, "Prepare draft invoice over a cleared As at SENT A WRITE");
    },
  },
  // A date that belongs AFTER another is read after it. The anchor's financial year decides the year of a short form, so a valid-upto typed `2/4`
  // beside a bill dated 31/03/2026 (the last day of FY 2025-26) came out as 02/04/2025, a year BEFORE the bill, and the field showed it without a word. (The bill is dated in the
  // past: since the sixteenth slice its own date may not be after today, so the last day of the year that has just ended is the one that can be driven.)
  {
    id: "record-eway-bill-a-short-valid-upto-is-read-after-the-bill-date",
    title: "Record E-Way Bill: a short valid-upto beside a bill dated on the last day of the financial year is read in the NEXT year (the year that has just ended: a bill dated in the future is refused), and a typed year is left alone",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openRecordEway(env);
      const bill = modalOf(page).locator('input[aria-label="EWB date"]');
      const valid = modalOf(page).locator('input[aria-label="Valid upto"]');
      await typeAndLeave(bill, "31/03/2026");
      await typeAndLeave(valid, "2/4");
      assert.equal(await valid.inputValue(), "02/04/2026", "2/4 beside a bill of 31/03/2026 was read before the bill");
      await typeAndLeave(valid, "0204");
      assert.equal(await valid.inputValue(), "02/04/2026", "the four-digit short form moved differently");
      await typeAndLeave(valid, "2/4/2025");
      assert.equal(await valid.inputValue(), "02/04/2025", "a year the person typed was moved");
      await modalOf(page).getByText(/is before 31 Mar 2026/).waitFor({ timeout: 4000 }).catch(() => {
        throw new Error("a valid-upto typed in full before the bill's date was shown no hint");
      });
      await typeAndLeave(valid, "2/4");
      await modalOf(page).getByRole("button", { name: "Record E-Way Bill", exact: true }).click();
      await stub.quiet();
      const writes = stub.writesTo(/eway-bill\/records\/ew-1\/generated$/);
      assert.equal(writes.length, 1, `expected one write, saw ${writes.length}`);
      const body = JSON.parse(writes[0].body);
      assert.equal(body.ewb_date, "2026-03-31");
      assert.equal(body.ewb_valid_upto, "2026-04-02", "the valid-upto that reached the server is the one before the bill");
    },
  },
  // A required date that is CLEARED reports "empty", not a problem, so a gate over unreadable text alone sends a blank (the server takes it into a
  // timestamp column and answers with a database error). The Record modals refuse it in a sentence of their own and send nothing.
  ...[
    { id: "record-irn-ack-date", open: openRecordIrn, name: "Record IRN", write: /einvoice\/records\/ei-1\/irn-generated$/,
      box: (p) => modalOf(p).locator('input[aria-label="Acknowledgement date"]'), sentence: "Acknowledgement date: enter the date from the IRP portal." },
    { id: "record-eway-bill-ewb-date", open: openRecordEway, name: "Record E-Way Bill", write: /eway-bill\/records\/ew-1\/generated$/,
      box: (p) => modalOf(p).locator('input[aria-label="EWB date"]'), sentence: "EWB date: enter the date from the NIC portal." },
    { id: "record-eway-bill-valid-upto", open: openRecordEway, name: "Record E-Way Bill", write: /eway-bill\/records\/ew-1\/generated$/,
      box: (p) => modalOf(p).locator('input[aria-label="Valid upto"]'), sentence: "Valid upto: enter the date from the NIC portal." },
  ].map((c) => ({
    id: `${c.id}-cleared-is-refused-in-a-sentence-and-sends-nothing`,
    title: `${c.name}: a cleared ${c.sentence.split(":")[0]} is refused in its own sentence and nothing is sent`,
    async run(env) {
      const { page, stub } = env;
      await c.open(env);
      await typeAndLeave(c.box(page), "");
      await modalOf(page).getByRole("button", { name: c.name, exact: true }).click();
      await page.getByText(c.sentence).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`${c.name} over a cleared date did not say "${c.sentence}"`);
      });
      await stub.quiet();
      assert.equal(stub.writesTo(c.write).length, 0, `${c.name} over a cleared date SENT A WRITE`);
    },
  })),
  // The §234C(1) proviso's "Date the income arose" (advance-tax screen). It has no Save: the working is a stateless estimate the server is asked
  // for a moment after the last keystroke, and the figure it returns is shown, never stored. So the claims are about that request: it is NOT
  // asked over a date that is not a date (or a blank one), the date's own sentence is what the screen says instead, and over the date typed
  // in full it is asked with the ISO date. The stub answers any date; the real engine refuses one outside the year the screen is on with a sentence
  // (so the 15/03/2026 passed through on the way to the final date is answered OK here and is not asserted).
  {
    id: "unforeseen-income-date-arose",
    title: "Advance tax > income that arose after an instalment: the estimate is not asked for over a date that is not a date, and the ISO date is what it is asked for",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /api\/income-tax\/advance-tax\/compute$/, reply: () => ok({
        fy: "2026-27", estimated_tax_paise: 10000000, total_interest_paise: 0, section_ref: "Section 234C(1)(a)", is_presumptive_44ad_44ada: false,
        basis: "stub", installments: [], unforeseen_income: [], caveats: [] }) });
      await page.goto(`${env.base}/income-tax/advance-tax/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      await page.getByPlaceholder("Enter tax amount").fill("100000");
      await page.getByRole("button", { name: "Interest", exact: true }).click();   // the panel is in the screen's second part
      await page.getByRole("button", { name: "Add an income", exact: true }).click();
      await page.getByLabel("Tax on the income (₹)").fill("109375");
      const box = page.getByLabel("Date the income arose");
      await box.waitFor();
      await typeAndLeave(box, "15/1");
      assert.equal(await box.inputValue(), "15/01/2027", "15/1 in FY 2026-27 is 15 January 2027");
      await typeAndLeave(box, "150326");
      assert.equal(await box.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      assert.notEqual(await box.getAttribute("aria-invalid"), "true", "a readable date is marked invalid");
      await typeAndLeave(box, "31/02/2026");
      assert.equal(await box.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
      const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
      assert.ok(alerts.includes(FEB_SENTENCE), `the field's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
      // The estimate is asked for a moment after the last keystroke: give any request already on its way time to arrive, then count.
      await stub.quiet();
      const before = stub.writesTo(/advance-tax\/compute$/).length;
      await typeAndLeave(box, "31/02/2026");
      await page.getByText(`Date the income arose: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`the working over an unreadable date did not say "Date the income arose: ${FEB_SENTENCE}"`);
      });
      await stub.quiet();
      assert.equal(stub.writesTo(/advance-tax\/compute$/).length, before, "the estimate was asked for over a date that is not a date");
      await typeAndLeave(box, "");
      await page.getByText("Every income needs the date it arose.").first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error("a cleared date did not say \"Every income needs the date it arose.\"");
      });
      await stub.quiet();
      assert.equal(stub.writesTo(/advance-tax\/compute$/).length, before, "the estimate was asked for over a cleared date");
      await typeAndLeave(box, "12/09/2026");
      await until(() => stub.writesTo(/advance-tax\/compute$/).some((w) => {
        try { return JSON.parse(w.body).unforeseen_income?.[0]?.arose_on === "2026-09-12"; } catch { return false; }
      }), "an estimate asked for with the date typed in full");
      const last = JSON.parse(stub.writesTo(/advance-tax\/compute$/).at(-1).body);
      assert.equal(last.unforeseen_income[0].arose_on, "2026-09-12", `arose_on was ${JSON.stringify(last.unforeseen_income[0].arose_on)}`);
      assert.equal(last.unforeseen_income[0].tax_paise, 10937500, `tax_paise was ${JSON.stringify(last.unforeseen_income[0].tax_paise)}`);
    },
  },
  // The Add ITR Deadline prompt kept its refusal through Cancel, so it opened again showing the last sentence over a box that no longer held it.
  {
    id: "itr-add-deadline-a-refusal-does-not-outlive-the-prompt",
    title: "Income Tax > Add ITR Deadline: a refusal said in the prompt is gone when the prompt is opened again",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openItrTracker("add")(env);
      await typeAndLeave(page.locator("#itr-add-due-date"), "31/02/2026");
      await page.getByRole("button", { name: "Add Deadline", exact: true }).click();
      await page.getByText(`Due date: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`Add Deadline over an unreadable date did not say "Due date: ${FEB_SENTENCE}"`);
      });
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await page.getByRole("button", { name: /Add ITR Deadline/ }).first().click();
      await page.locator("#itr-add-due-date").waitFor();
      assert.equal(await page.getByText(`Due date: ${FEB_SENTENCE}`).count(), 0, "the prompt opened again with the last refusal still on it");
    },
  },
  // A form that keeps state through Cancel kept its last refusal too: the bank reconciliation, the new-return and the §197 certificate forms each showed an old
  // "<box>: Feb 2026 has only 28 days." over boxes that no longer held it. Opening the form again starts it clean.
  ...[
    { id: "bank-reconciliation", name: "Bank > Reconcile > New Reconciliation", open: openNewReconciliation, box: "#recon-start", label: "Statement start",
      save: (p) => p.getByRole("button", { name: "Open Reconciliation", exact: true }),
      close: (p) => p.getByRole("button", { name: "Cancel", exact: true }), reopen: (p) => p.getByRole("button", { name: "New Reconciliation", exact: true }) },
    { id: "new-itr-return", name: "Income Tax > Filing > New Filing (revised)", open: openNewRevisedReturn, box: "#itr-original-filing-date", label: "Earlier return's filing date",
      save: (p) => p.getByRole("button", { name: "Create", exact: true }),
      close: (p) => p.getByRole("button", { name: "Cancel", exact: true }), reopen: (p) => p.getByRole("button", { name: "New Filing" }) },
    { id: "vendor-payment", name: "Purchases > Payments > Record Payment", open: openVendorPayment, box: "#vendor-payment-date", label: "Payment date",
      save: (p) => p.getByRole("button", { name: "Record Payment", exact: true }).first(),
      close: (p) => p.getByRole("button", { name: "Cancel", exact: true }), reopen: (p) => p.getByRole("button", { name: "Record Payment", exact: true }) },   // with the form closed, the first is the toolbar's
    { id: "lower-deduction-certificate", name: "TDS > §197 Certificates > Record Certificate", open: openRecordLowerDeductionCertificate, box: "Valid from", label: "Valid from",
      save: (p) => p.getByRole("button", { name: "Save", exact: true }).last(),
      close: (p) => p.getByRole("button", { name: "Cancel", exact: true }), reopen: (p) => p.getByRole("button", { name: "+ Record Certificate" }) },
  ].map((f) => ({
    id: `${f.id}-a-refusal-does-not-outlive-the-form`,
    title: `${f.name}: a refusal said in the form is gone when the form is opened again`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await f.open(env);
      const box = f.box.startsWith("#") ? page.locator(f.box) : page.getByLabel(f.box, { exact: true });
      await typeAndLeave(box, "31/02/2026");
      await f.save(page).click();
      await page.getByText(`${f.label}: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`Save over an unreadable date did not say "${f.label}: ${FEB_SENTENCE}"`);
      });
      await f.close(page).first().click();
      await f.reopen(page).first().click();
      await page.waitForTimeout(300);
      assert.equal(await page.getByText(`${f.label}: ${FEB_SENTENCE}`).count(), 0, "the form opened again with the last refusal still on it");
    },
  })),
  // The two GST filing prompts leave a blank date to the server and show its sentence inside the dialog. Closing the dialog starts it clean: the
  // sentence, the ARN and any date are gone when "Mark as Filed" is pressed again (a person must not meet an old refusal over a form that no longer holds it).
  ...[
    { id: "gstr1", name: "GST > GSTR-1 > Mark as Filed", open: openGstr1MarkFiled, box: "#gstr1-filed-date", form: "GSTR-1" },
    { id: "gstr3b", name: "GST > GSTR-3B > Mark as Filed", open: openGstr3bMarkFiled, box: "#gstr3b-filed-date", form: "GSTR-3B" },
  ].map((f) => ({
    id: `${f.id}-mark-filed-a-refusal-does-not-outlive-the-dialog`,
    title: `${f.name}: the server's answer to a blank date is gone, with the ARN and the date, when the dialog is opened again`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await f.open(env);
      const sentence = `Say the date this ${f.form} was filed on the portal.`;
      await page.getByRole("button", { name: "Confirm Filed", exact: true }).click();
      await shownInTheDialog(page, sentence, `${f.name}: a blank date was not answered`);
      // A date typed AFTER the refusal is still in the box when the dialog is closed: the reset has to clear it (a cleared box would pass without one).
      await typeAndLeave(page.locator(f.box), "07/10/2026");
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await page.getByRole("button", { name: "Mark as Filed", exact: true }).click();
      await page.locator(f.box).waitFor();
      assert.equal(await page.getByText(sentence).count(), 0, `${f.name}: the dialog opened again with the last refusal still on it`);
      assert.equal(await page.getByLabel("ARN (Application Reference Number)", { exact: true }).inputValue(), "", `${f.name}: the ARN typed for the last attempt was still in the box`);
      assert.equal(await page.locator(f.box).inputValue(), "", `${f.name}: a date was still in the box`);
    },
  })),
  // The per-client "Mark as filed" dialog offered today's date, filled in: the date a return was filed on the portal is the CA's statement and is what
  // the period lock quotes, and a filing recorded days late (the usual case) was stamped with the day the button was pressed unless the CA noticed.
  // It starts empty, holds its button until a date is typed, and a typed date is what is sent.
  ...["gstr1", "gstr3b"].map((tab) => ({
    id: `client-${tab}-record-filing-starts-with-no-date`,
    title: `Client GST > ${tab === "gstr1" ? "GSTR-1" : "GSTR-3B"} > Mark as filed: the date box starts empty and the button waits for a date`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openClientGstFiling(tab)(env);
      assert.equal(await page.locator("#gst-mark-filed-date").inputValue(), "", "the dialog offered a date the CA had not stated");
      assert.equal(await page.getByRole("button", { name: "Record as filed", exact: true }).isDisabled(), true, "the button was live with no date");
      await typeAndLeave(page.locator("#gst-mark-filed-date"), "07/10/2026");
      assert.equal(await page.getByRole("button", { name: "Record as filed", exact: true }).isDisabled(), false, "the button stayed held over a typed date");
    },
  })),
  // The optional date on Compute from Books: left blank it is not sent at all (an empty string would be refused by the server), and an unreadable one is refused first.
  {
    id: "client-gstr3b-compute-a-blank-date-filed-is-not-sent",
    title: "Client GST > GSTR-3B > Compute from Books: with no date filed the request carries none",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openClientGstr3bCompute(env);
      await page.getByRole("button", { name: "Compute", exact: true }).click();
      await stub.quiet();
      const writes = stub.writesTo(/api\/gst\/gstr3b\/from-books$/);
      assert.equal(writes.length, 1, `expected one compute request, saw ${writes.length}`);
      const body = JSON.parse(writes[0].body);
      assert.equal("filed_on" in body, false, `a blank optional date was sent as ${JSON.stringify(body.filed_on)}`);
    },
  },
  // The loan's sanctioned-on date is a CLAIM and optional: left blank it is sent as null (no section is claimed and the server names the gap), never as "".
  {
    id: "computation-loan-sanctioned-on-a-blank-claims-nothing",
    title: "Tax > Computation: with no sanction date the claim goes as null",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openComputationLoanDate(env);
      await page.getByRole("button", { name: "Compute & Save Snapshot", exact: true }).click();
      await stub.quiet();
      const writes = stub.writesTo(/api\/income-tax\/compute$/);
      assert.equal(writes.length, 1, `expected one compute request, saw ${writes.length}`);
      assert.equal(JSON.parse(writes[0].body).chapter_vi_a.housing_loan_sanctioned_on, null, "a blank sanction date did not go as null");
    },
  },
  // A year-end stage is about ONE engagement's year, which is usually not the current one: a short date typed there is read inside THAT year (POST-A-126).
  {
    id: "year-end-adjustment-a-short-date-is-read-inside-the-engagements-year",
    title: "Year-end > Adjustments: in an engagement of the previous year, 15/1 and 15/3 are January and March of that year's books",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openYearEndAdjustment("2025-26")(env);
      const box = page.getByLabel("Adjustment date", { exact: true });
      await typeAndLeave(box, "15/1");
      assert.equal(await box.inputValue(), "15/01/2026", "15/1 in an FY 2025-26 engagement is 15 January 2026");
      await typeAndLeave(box, "15/3");
      assert.equal(await box.inputValue(), "15/03/2026", "15/3 in an FY 2025-26 engagement is 15 March 2026");
    },
  },
  // A year-end engagement is worked after its year has closed, so a date offered from the clock was in the NEXT year's books. The adjusting entry's date starts empty.
  {
    id: "year-end-adjustment-starts-with-no-date",
    title: "Year-end > Adjustments > New Adjustment: the date starts empty, and saving without one is refused in a sentence",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openYearEndAdjustment("2025-26")(env);
      assert.equal(await page.getByLabel("Adjustment date", { exact: true }).inputValue(), "", "the form offered a date the CA had not stated");
      await page.getByRole("button", { name: "Create Adjustment", exact: true }).click();
      await page.getByText("Date is required").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error('saving with no date did not say "Date is required"'); });
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/year-end\/eng-1\/adjustments$/).length, 0, "an adjustment with no date was sent");
    },
  },
  // The four filing prompts: the date a return was filed on the portal can never be later than today and cannot precede the period it declares. A date after
  // today was only HINTED at by the box (the server's own wording for it, "filed_date cannot be in the future", names a column), so it is refused in a
  // sentence before anything is sent; a date before the period ended is the server's to refuse and its sentence is shown INSIDE the dialog.
  ...[
    { id: "gstr1", name: "GST > GSTR-1 > Mark as Filed", open: openGstr1MarkFiled, box: "#gstr1-filed-date", save: "Confirm Filed", held: true,
      write: /gst-workspace\/gstr1\/g1-1\/status$/, before: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") + GSTR1_EARLIER_ONLY_FOR },
    { id: "gstr3b", name: "GST > GSTR-3B > Mark as Filed", open: openGstr3bMarkFiled, box: "#gstr3b-filed-date", save: "Confirm Filed", held: true,
      write: /gst-workspace\/gstr3b\/g3-1\/status$/, before: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") },
    { id: "client-gstr1", name: "Client GST > GSTR-1 > Mark as filed", open: openClientGstFiling("gstr1"), box: "#gst-mark-filed-date", save: "Record as filed", held: true,
      write: /gst-workspace\/gstr1\/g1-1\/status$/, before: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") + GSTR1_EARLIER_ONLY_FOR },
    { id: "client-gstr3b", name: "Client GST > GSTR-3B > Mark as filed", open: openClientGstFiling("gstr3b"), box: "#gst-mark-filed-date", save: "Record as filed", held: true,
      write: /gst-workspace\/gstr3b\/g3-1\/status$/, before: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") },
    { id: "tds-return", name: "TDS > Returns > Mark as Filed", open: openTdsReturnMarkFiled, box: "#tds-filing-date", save: "Confirm Filed", held: false,
      write: /api\/tds-workspace\/returns\/tr-1\/status$/, before: TDS_BEFORE_QUARTER_SENTENCE },
  ].map((f) => ({
    id: `${f.id}-filing-date-after-today-is-refused-and-before-the-period-is-answered`,
    title: `${f.name}: a date after today is refused in a sentence and sends nothing; one before the period ended gets the server's sentence inside the dialog`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      const box = page.locator(f.box);
      const save = page.getByRole("button", { name: f.save, exact: true });
      // After today (the clock is pinned at 8 October 2026).
      await typeAndLeave(box, "15/10/2026");
      const after = "15 Oct 2026 is after today's date in India, 08 Oct 2026.";
      if (f.held) {
        assert.equal(await save.isDisabled(), true, `${f.name}: the button was live over a date after today`);
        await page.getByText(after).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${f.name}: the box did not say "${after}"`); });
      } else {
        await save.click();
        await shownInTheDialog(page, `Date filed: ${after}`, `${f.name}: a date after today was not refused in a sentence`);
      }
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a date after today SENT A WRITE`);
      // Before the period it declares ended: the server's to refuse, said inside the dialog.
      await typeAndLeave(box, "15/09/2026");
      await save.click();
      await shownInTheDialog(page, f.before, `${f.name}: the server's answer to a date before the period ended was not shown`);
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 1, `${f.name}: a date before the period ended should send ONE request for the server to answer`);
    },
  })),
  // The per-client dialog is about ONE return. Opened on a second one it kept the first one's ARN and date, so "Record as filed" recorded the FIRST
  // return's date against the SECOND (and locked its period on it).
  ...["gstr1", "gstr3b"].map((tab) => ({
    id: `client-${tab}-record-filing-a-second-return-does-not-inherit-the-firsts-answers`,
    title: `Client GST > ${tab === "gstr1" ? "GSTR-1" : "GSTR-3B"}: opening the dialog on another return starts it empty`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openClientGstFiling(tab, { second: true })(env);
      const mark = page.getByRole("button", { name: "Mark as filed", exact: true });
      await mark.nth(0).click();
      await page.getByText("Record the filing of 092026").waitFor({ timeout: 4000 });
      await page.getByLabel("ARN from the portal", { exact: true }).fill("AA2710260000009");
      await typeAndLeave(page.locator("#gst-mark-filed-date"), "07/10/2026");
      await mark.nth(1).click();
      await page.getByText("Record the filing of 082026").waitFor({ timeout: 4000 }).catch(() => { throw new Error("the dialog did not name the second return"); });
      assert.equal(await page.getByLabel("ARN from the portal", { exact: true }).inputValue(), "", "the first return's ARN was still in the box for the second");
      assert.equal(await page.locator("#gst-mark-filed-date").inputValue(), "", "the first return's date was still in the box for the second");
    },
  })),
  // The optional "Date filed" of Compute from Books belongs to the period it was typed for: it survived Cancel and a saved draft and was sent with the next compute.
  ...[
    { id: "cancel", name: "Cancel", leave: async (page) => { await page.getByRole("button", { name: "Cancel", exact: true }).click(); } },
    { id: "save-as-draft", name: "Save as Draft", leave: async (page) => { await page.getByRole("button", { name: "Save as Draft", exact: true }).click(); } },
  ].map((c) => ({
    id: `client-gstr3b-compute-date-filed-does-not-outlive-the-panel-after-${c.id}`,
    title: `Client GST > GSTR-3B > Compute from Books: after ${c.name}, the date filed is empty when the panel is opened again`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openClientGstr3bCompute(env);
      await typeAndLeave(page.locator("#gstr3b-compute-filed-on"), "07/10/2026");
      if (c.id === "save-as-draft") await page.getByRole("button", { name: "Compute", exact: true }).click();
      if (c.id === "save-as-draft") await page.getByRole("button", { name: "Save as Draft", exact: true }).waitFor({ timeout: 6000 });
      await c.leave(page);
      // The panel closes when the draft is saved (the write is held for a moment by the stub): reopening before it has closed would read the old box.
      await page.locator("#gstr3b-compute-filed-on").waitFor({ state: "detached", timeout: 8000 });
      await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();
      await page.locator("#gstr3b-compute-filed-on").waitFor();
      assert.equal(await page.locator("#gstr3b-compute-filed-on").inputValue(), "", `the date filed typed for the last period was still in the box after ${c.name}`);
    },
  })),
  // A computed statement belongs to the form, year and quarter it was computed for: a changed selector left the 26Q return approved and ready to be marked
  // filed under a "Mark 24Q as Filed" heading.
  {
    id: "tds-return-a-changed-form-clears-the-computed-statement",
    title: "TDS > Returns: changing the return type after a compute clears the statement, so nothing can be recorded as filed under another form",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openTdsReturnMarkFiled(env);
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      assert.equal(await page.getByRole("button", { name: "Mark as Filed", exact: true }).count(), 1, "the approved statement should offer Mark as Filed before the change");
      await page.getByLabel("Return Type", { exact: true }).selectOption("24Q");
      await until(async () => (await page.getByRole("button", { name: "Mark as Filed", exact: true }).count()) === 0, "the 26Q statement cleared by the changed return type");
      assert.equal(await page.getByRole("button", { name: "CA Approve", exact: true }).count(), 0, "an approval was still offered for the statement computed under the other form");
    },
  },
  // The adjustment's two accounts are PICKED from the client's chart and sent as ids (the columns are uuids; the form used to take free text that the
  // database refuses), and the list names them.
  {
    id: "year-end-adjustment-accounts-are-picked-and-sent-as-ids",
    title: "Year-end > Adjustments > New Adjustment: the debit and credit accounts are chosen from the chart, reach the server as ids and are named in the list",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openYearEndAdjustment("2025-26")(env);
      await typeAndLeave(page.getByLabel("Adjustment date", { exact: true }), "31/03/2026");
      await page.getByRole("button", { name: "Create Adjustment", exact: true }).click();
      await stub.quiet();
      const writes = stub.writesTo(/api\/year-end\/eng-1\/adjustments$/);
      assert.equal(writes.length, 1, `expected one write, saw ${writes.length}`);
      const body = JSON.parse(writes[0].body);
      assert.equal(body.debit_account_id, YEAR_END_DEBIT, `debit_account_id reached the server as ${JSON.stringify(body.debit_account_id)}`);
      assert.equal(body.credit_account_id, YEAR_END_CREDIT, `credit_account_id reached the server as ${JSON.stringify(body.credit_account_id)}`);
      await page.getByText("5010 Rent expense").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the list did not name the debit account"); });
      await page.getByText("2010 Rent payable").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the list did not name the credit account"); });
    },
  },
  // A date outside the engagement's own year is HINTED at (the box says so) and not refused: an entry dated just outside it, a reversal on 1 April, is
  // a thing a CA does, and the choice is theirs (PRE-A-019). It posts into that other year's books, so the screen says so where the date is typed.
  {
    id: "year-end-adjustment-a-date-outside-the-engagements-year-is-hinted-not-refused",
    title: "Year-end > Adjustments > New Adjustment: a date after the engagement's year says so in the box and is still sent",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openYearEndAdjustment("2025-26")(env);
      await typeAndLeave(page.getByLabel("Adjustment date", { exact: true }), "01/04/2026");
      await page.getByText("01 Apr 2026 is after 31 Mar 2026.").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the box did not say the date is outside the engagement's year"); });
      await page.getByRole("button", { name: "Create Adjustment", exact: true }).click();
      await stub.quiet();
      const writes = stub.writesTo(/api\/year-end\/eng-1\/adjustments$/);
      assert.equal(writes.length, 1, "a hint must not stop the save");
      assert.equal(JSON.parse(writes[0].body).adjustment_date, "2026-04-01");
    },
  },
  // The reconciliation's end box only HINTS when it is before the start; the window reached the server reversed and was refused there in schema words.
  {
    id: "bank-reconciliation-a-reversed-window-is-refused-in-a-sentence",
    title: "Bank > Reconcile > New Reconciliation: an end before the start is refused in a sentence and nothing is sent",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openNewReconciliation(env);
      await typeAndLeave(page.locator("#recon-start"), "30/09/2026");
      await typeAndLeave(page.locator("#recon-end"), "01/09/2026");
      await page.getByRole("button", { name: "Open Reconciliation", exact: true }).click();
      await page.getByText("Statement end: it is before the statement start.").first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error("a reversed statement window did not say \"Statement end: it is before the statement start.\"");
      });
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/banking\/reconciliations$/).length, 0, "a reversed window SENT A WRITE");
    },
  },
  // The recurring templates' stop date is OPTIONAL, and clearing it on an edit saved "successfully" and changed nothing: the journal service dropped the
  // null and the bill screen left the key out. The request now says so, and the stored stop date goes.
  ...[
    { id: "recurring-journal", name: "Accounting > Recurring journals > Edit", open: openEditRecurringJournal, box: "#rj-end", write: /api\/recurring-journals\/rjt-1$/,
      save: (p) => p.getByRole("button", { name: "Save template", exact: true }) },
    { id: "recurring-bill", name: "Purchases > Recurring bills > Edit", open: openEditRecurringBill, box: "#rec-bill-end", write: /api\/recurring-purchase-bills\/rb-1$/,
      save: (p) => p.getByRole("button", { name: "Save changes", exact: true }) },
    { id: "recurring-invoice", name: "Sales > Recurring > Edit", open: openEditRecurringInvoice, box: "#rec-inv-end", write: /api\/recurring-invoices\/ri-1$/,
      save: (p) => p.getByRole("button", { name: "Save changes", exact: true }) },
  ].map((f) => ({
    id: `${f.id}-edit-an-untouched-stop-date-is-sent-back`,
    title: `${f.name}: an edit that leaves the stop date alone sends the stored date back`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      const box = page.locator(f.box);
      assert.equal(await box.inputValue(), "31/10/2027", "the stored stop date was not shown in the box");
      // Left alone, the stored date goes back as it was.
      await f.save(page).click();
      await stub.quiet();
      const writes = stub.writesTo(f.write);
      assert.equal(writes.length, 1, `${f.name}: expected one write for the untouched edit, saw ${writes.length}`);
      assert.equal(JSON.parse(writes[0].body).end_date, "2027-10-31", "an edit that left the stop date alone did not send it back");
    },
  })),
  ...[
    { id: "recurring-journal", name: "Accounting > Recurring journals > Edit", open: openEditRecurringJournal, box: "#rj-end", write: /api\/recurring-journals\/rjt-1$/,
      save: (p) => p.getByRole("button", { name: "Save template", exact: true }) },
    { id: "recurring-bill", name: "Purchases > Recurring bills > Edit", open: openEditRecurringBill, box: "#rec-bill-end", write: /api\/recurring-purchase-bills\/rb-1$/,
      save: (p) => p.getByRole("button", { name: "Save changes", exact: true }) },
    { id: "recurring-invoice", name: "Sales > Recurring > Edit", open: openEditRecurringInvoice, box: "#rec-inv-end", write: /api\/recurring-invoices\/ri-1$/,
      save: (p) => p.getByRole("button", { name: "Save changes", exact: true }) },
  ].map((f) => ({
    id: `${f.id}-edit-a-cleared-stop-date-clears-it`,
    title: `${f.name}: the stop date, cleared, reaches the server as null`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      await typeAndLeave(page.locator(f.box), "");
      await f.save(page).click();
      await stub.quiet();
      const writes = stub.writesTo(f.write);
      assert.equal(writes.length, 1, `${f.name}: expected one write for the cleared stop date, saw ${writes.length}`);
      const body = JSON.parse(writes[0].body);
      assert.ok("end_date" in body && body.end_date === null, `${f.name}: a cleared stop date must reach the server as null, saw ${JSON.stringify(body.end_date)} (key present: ${"end_date" in body})`);
    },
  })),
  // The end box of both templates only HINTS when it is before the start. The bill form refused it in its own words; the journal form let it reach the server.
  ...[
    { id: "recurring-journal", name: "Accounting > Recurring journals > New template", open: openRecurringJournalTemplate, start: "#rj-start", end: "#rj-end",
      sentence: "End date: it is before the start date.", goesWhenRight: "31/12/2026", write: /api\/recurring-journals$/, save: (p) => p.getByRole("button", { name: "Save template", exact: true }) },
    { id: "recurring-bill", name: "Purchases > Recurring bills > New Template", open: openRecurringBillTemplate, start: "#rec-bill-start", end: "#rec-bill-end",
      sentence: "The end date cannot be before the start date.", goesWhenRight: "31/12/2026", write: /api\/recurring-purchase-bills$/, save: (p) => p.getByRole("button", { name: "Create template", exact: true }) },
    { id: "recurring-invoice", name: "Sales > Recurring > New Template", open: openRecurringInvoiceTemplate, start: "#rec-inv-start", end: "#rec-inv-end",
      sentence: "End date cannot be before start date", goesWhenRight: "31/12/2026", write: /api\/recurring-invoices$/, save: (p) => p.getByRole("button", { name: "Create template", exact: true }) },
  ].map((f) => ({
    id: `${f.id}-a-reversed-window-is-refused-in-a-sentence`,
    title: `${f.name}: a stop date before the first date is refused in a sentence and nothing is sent${f.goesWhenRight ? ", and the sentence goes when the window is put in order" : ""}`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      await typeAndLeave(page.locator(f.start), "01/11/2026");
      await typeAndLeave(page.locator(f.end), "01/10/2026");
      await f.save(page).click();
      await page.getByText(f.sentence).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`${f.name}: a reversed window did not say "${f.sentence}"`);
      });
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a reversed window SENT A WRITE`);
      // A sentence about what two boxes hold goes when they are put in order (copied into the form's own error it stayed until the next press). The invoice
      // template derives it and latches it; the journal and bill templates take theirs back with `useTakenBackWhenFixed` (POST-A-381).
      if (f.goesWhenRight) {
        await typeAndLeave(page.locator(f.end), f.goesWhenRight);
        await until(async () => (await page.getByText(f.sentence).count()) === 0, `${f.name}: the order sentence stayed on the form after the window was put in order`, 5000);
      }
    },
  })),
  // A screen that is about ONE financial year says so to its date boxes. Every row above leaves the screen on the current year, where
  // "the year of today" and "the year of the screen" are the same year and a box that forgot to be told would still pass.
  {
    id: "a-short-date-is-read-inside-the-year-the-screen-is-about",
    title: "on the advance-tax register set to the previous year, 15/3 in a paid-on box is 15 March of THAT year",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/income-tax/advance-tax/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
      // The year picker is the one select that offers the previous year; the clock is pinned in FY 2026-27, so 2025-26 is the previous.
      await page.locator("select").filter({ has: page.locator('option[value="2025-26"]') }).first().selectOption("2025-26");
      await page.getByPlaceholder("Enter tax amount").fill("100000");
      const box = page.getByLabel("Instalment 1 paid on");
      await box.waitFor();
      await typeAndLeave(box, "15/3");
      assert.equal(await box.inputValue(), "15/03/2026", "15/3 on the 2025-26 screen was read inside the year of today, not the screen's year");
    },
  },

  // ── THE REST OF THE "I FILED IT / I PAID IT AT THE PORTAL" PROMPTS (thirteenth slice) ───────────────────────────────────────────────────
  // Each started with TODAY's date in the box (one never asked at all: the GST tracker's Add Filing form sent today's date for a filing recorded as Filed).
  // The day a return was filed is the CA's statement, so the box starts empty; and it can never be later than today, so a day after it is refused in a sentence
  // before anything is sent (a bare `max` only hinted at it, and one reached the server, which words it with a column name).
  //   box     : the date box;  label : the field's name in a sentence;  save : the control that records it
  //   empty   : "held" (the control is disabled over no date) or the sentence a click on it says
  //   after   : "held" (the control is disabled over a date after today), "sentence" (a click says `${label}: ${AFTER_TODAY_SENTENCE}`) or "toast" (the sentence is a toast)
  //   server  : [route regex, the refusal it answers, where it shows] for a date before the period or year: the server's to refuse, said INSIDE the dialog
  ...[
    { id: "deadlines-mark-filed", name: "Deadlines > Mark as Filed", open: openMarkFiled, box: (p) => modalOf(p).locator("#mark-filed-date"), label: "Filed on",
      save: (p) => modalOf(p).getByRole("button", { name: "Confirm Filed", exact: true }), empty: "held", after: "held", write: /compliance\/obligations\/ob-1\/mark-filed$/,
      server: { sentence: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") } },
    { id: "itr-single", name: "Income Tax > ITR tracker > Mark Filed", open: openItrTracker("single"), box: (p) => p.locator("#itr-filed-modal-date"), label: "Date of filing",
      save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), empty: "Filing date is required", after: "sentence", write: /compliance\/calendar\/itr-1\/filed$/ },
    { id: "itr-batch", name: "Income Tax > ITR tracker > Mark Filed (several)", open: openItrTracker("batch"), box: (p) => p.locator("#itr-batch-filed-date"), label: "Date of filing",
      save: (p) => p.getByRole("button", { name: /^Confirm Filing \(/ }), empty: "held", after: "sentence", write: /compliance\/calendar\/itr-1\/filed$/ },
    { id: "gst-single", name: "GST > filing tracker > Mark as Filed", open: openGstTracker("single"), box: (p) => p.locator("#gst-filed-modal-date"), label: "Date of filing",
      save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), empty: "Filing date is required", after: "sentence", write: /compliance\/calendar\/gst-1\/filed$/,
      server: { sentence: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") } },
    { id: "gst-batch", name: "GST > filing tracker > Mark Filed (several)", open: openGstTracker("batch"), box: (p) => p.locator("#gst-batch-filed-date"), label: "Date of filing",
      save: (p) => p.getByRole("button", { name: /^Confirm \d+ Filings?$/ }), empty: "held", after: "sentence", write: /compliance\/calendar\/gst-1\/filed$/,
      server: { sentence: GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30") } },
    { id: "gst-add-filed", name: "GST > filing tracker > Add GST Filing recorded as Filed", open: openGstTracker("add-filed"), box: (p) => p.locator("#gst-add-filing-filed-on"), label: "Filed on",
      save: (p) => p.getByRole("button", { name: "Save Filing", exact: true }), empty: "Filed on: enter the date this return was filed on the portal.", after: "sentence",
      write: /compliance\/calendar\/gst-new\/filed$/, insert: /\/api\/compliance\/calendar$/ },
    { id: "mca-single", name: "MCA > Filings > Mark Filed", open: openMcaTracker("single"), box: (p) => p.locator("#mca-filed-modal-date"), label: "Date of filing",
      save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), empty: "Filing date is required", after: "sentence", write: /mca-workspace\/filings\/m-1\/status$/,
      server: { sentence: MCA_BEFORE_YEAR_SENTENCE, typed: "15/01/2026" } },
    { id: "mca-batch", name: "MCA > Filings > Mark Filed (several)", open: openMcaTracker("batch"), box: (p) => p.locator("#mca-batch-filed-date"), label: "Date of filing",
      save: (p) => p.getByRole("button", { name: /^Confirm \d+ Filings?$/ }), empty: "held", after: "held", write: /mca-workspace\/filings\/m-1\/status$/,
      server: { sentence: MCA_BEFORE_YEAR_SENTENCE, typed: "15/01/2026" } },
    { id: "mca-add-filed", name: "MCA > Filings > Add Filing recorded as Filed", open: openMcaTracker("add-filed"), box: (p) => p.locator("#mca-filed-on"), label: "Filed on MCA21 on",
      save: (p) => p.getByRole("button", { name: "Add Filing", exact: true }).last(), empty: "A filing marked Filed needs its SRN and the date it was filed on MCA21.", after: "sentence",
      write: /mca-workspace\/filings\/m-new\/status$/, insert: /\/api\/mca-workspace\/filings$/ },
    { id: "client-mca-confirm", name: "A client's MCA filings > Mark Filed (CA)", open: openClientMcaConfirm, box: (p) => p.locator("#mca-confirm-filing-date"), label: "Filing date",
      save: (p) => p.getByRole("button", { name: "Confirm Filing", exact: true }), empty: "Filing date is required", after: "sentence", write: /mca-workspace\/filings\/mf-1\/status$/,
      server: { sentence: MCA_BEFORE_YEAR_SENTENCE, typed: "15/01/2026" } },
    { id: "payroll-esi", name: "Payroll > File > record an ESI payment", open: openStatutoryHandoff("esic"), box: (p) => p.getByLabel("Date of the payment or filing"), label: "Date",
      save: (p) => p.getByRole("button", { name: "Record it", exact: true }), empty: "Date: enter the date of the payment or filing.", after: "sentence", write: /payroll\/clients\/[^/]+\/remittances$/ },
    { id: "payroll-epf", name: "Payroll > File > record an EPF return", open: openStatutoryHandoff("epf"), box: (p) => p.getByLabel("Date of the payment or filing"), label: "Date",
      save: (p) => p.getByRole("button", { name: "Record it", exact: true }), empty: "Date: enter the date of the payment or filing.", after: "sentence", write: /payroll\/runs\/run1\/ecr\/filed$/ },
    { id: "itr-acknowledgement", name: "Income Tax > Filing > Record as Filed", open: openRecordItrAcknowledgement, box: (p) => p.locator("#itr-ack-filing-date"), label: "Filing date",
      save: (p) => p.getByRole("button", { name: "Record as Filed", exact: true }), empty: "held", after: "toast", write: /api\/itr\/filings\/itr-f1\/acknowledge$/ },
    { id: "itr-earlier-return", name: "Income Tax > Filing > New Filing (revised): the earlier return's filing date", open: openNewRevisedReturn, box: (p) => p.locator("#itr-original-filing-date"),
      label: "Earlier return's filing date", save: (p) => p.getByRole("button", { name: "Create", exact: true }),
      empty: "Earlier return's filing date: enter the date on the earlier return's receipt.", after: "sentence", write: /api\/itr\/filings$/ },
  ].flatMap((f) => [
    {
      id: `${f.id}-starts-with-no-date`,
      title: `${f.name}: the date box starts empty, and the control waits for a date or says it is needed`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        assert.equal(await f.box(page).inputValue(), "", `${f.name}: the box offered a date the CA had not stated`);
        if (f.empty === "held") {
          assert.equal(await f.save(page).isDisabled(), true, `${f.name}: the control was live over no date`);
        } else {
          await f.save(page).click();
          await shownInTheDialog(page, f.empty, `${f.name}: no date was not answered in a sentence`);
        }
        await stub.quiet();
        assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: no date SENT A WRITE`);
        // An Add form inserts its row BEFORE it records the filing, so "nothing is sent" has to cover the insert too: a row inserted and then refused is an orphan.
        if (f.insert) assert.equal(stub.writesTo(f.insert, "POST").length, 0, `${f.name}: no date INSERTED A ROW`);
      },
    },
    {
      id: `${f.id}-a-date-after-today-is-refused`,
      title: `${f.name}: a date after today is refused in a sentence and nothing is sent`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        // After today (the clock is pinned at 8 October 2026).
        await typeAndLeave(f.box(page), "15/10/2026");
        await page.getByText(AFTER_TODAY_SENTENCE).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${f.name}: the box did not say "${AFTER_TODAY_SENTENCE}"`); });
        // POST-A-384: the box the refusal is about is marked invalid (red, `aria-invalid`), so a screen reader can tell WHICH box the sentence was about.
        assert.equal(await f.box(page).getAttribute("aria-invalid"), "true", `${f.name}: a date after today is refused but its box is not marked invalid`);
        if (f.after === "held") {
          assert.equal(await f.save(page).isDisabled(), true, `${f.name}: the control was live over a date after today`);
        } else {
          await f.save(page).click();
          const said = `${f.label}: ${AFTER_TODAY_SENTENCE}`;
          if (f.after === "toast") {
            await page.getByText(said).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${f.name}: a date after today was not refused in a toast saying "${said}"`); });
          } else {
            await shownInTheDialog(page, said, `${f.name}: a date after today was not refused in a sentence`);
          }
        }
        await stub.quiet();
        assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a date after today SENT A WRITE`);
        if (f.insert) assert.equal(stub.writesTo(f.insert, "POST").length, 0, `${f.name}: a date after today INSERTED A ROW`);
      },
    },
    ...(f.server ? [{
      id: `${f.id}-the-servers-answer-to-an-early-date-is-shown-inside`,
      title: `${f.name}: the server's refusal of a date before the period or year ended is shown inside the dialog`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        // The opener's stub is the real door's rule: it refuses a date before the period or year ended, in the door's own words.
        await typeAndLeave(f.box(page), f.server.typed ?? "15/09/2026");
        await f.save(page).click();
        await shownInTheDialog(page, f.server.sentence, `${f.name}: the server's answer to an early date was not shown`);
        await stub.quiet();
        assert.equal(stub.writesTo(f.write).length, 1, `${f.name}: an early date should send ONE request for the server to answer`);
      },
    }] : []),
  ]),
  // A filing recorded as Filed on the GST tracker is added as a row first and recorded second. If the server declines the second step (a date before the
  // period ended is its to refuse), the row exists as pending; the dialog used to stay open over it, and the next Save inserted it again.
  {
    id: "gst-add-filed-a-refusal-keeps-the-row-and-closes-the-dialog",
    title: "GST > filing tracker > Add GST Filing recorded as Filed: when the server declines the date, the row is kept as pending, the sentence is said, and a second Save is not possible",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openGstTracker("add-filed")(env);   // the September return: the door refuses a date before 30 September
      await typeAndLeave(page.locator("#gst-add-filing-filed-on"), "15/09/2026");
      await page.getByRole("button", { name: "Save Filing", exact: true }).click();
      await page.getByText("Filing added, but not marked filed").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the refusal was not said as 'Filing added, but not marked filed'"); });
      await page.getByText(GSTR_BEFORE_PERIOD_SENTENCE("2026-09-15", "2026-09-30")).first().waitFor({ timeout: 4000 });
      await page.locator("#gst-add-filing-filed-on").waitFor({ state: "detached", timeout: 4000 }).catch(() => { throw new Error("the dialog stayed open over a row that now exists"); });
      await stub.quiet();
      assert.equal(stub.writesTo(/\/api\/compliance\/calendar$/, "POST").length, 1, "the row should have been inserted once");
    },
  },
  // The MCA Add Filing form inserts a row and then records it as filed. A date the door refuses (HTTP 200 with success false) or a caller the door refuses (HTTP 403,
  // which the API client RAISES) both leave a pending row: it is kept, the reason is said, and the dialog closes instead of staying open over a row that exists.
  ...[
    { id: "a-date-the-door-refuses", name: "a date before the year ended", answer: null, typed: "15/01/2026", sentence: MCA_BEFORE_YEAR_SENTENCE },
    { id: "a-caller-the-door-refuses", name: "a caller who may not approve MCA filings", answer: refuse("Only someone who may approve MCA filings can mark filings as filed", 403), typed: "05/10/2026",
      sentence: "Only someone who may approve MCA filings can mark filings as filed" },
  ].map((c) => ({
    id: `mca-add-filed-${c.id}-keeps-the-row-and-closes-the-dialog`,
    title: `MCA > Filings > Add Filing recorded as Filed, ${c.name}: the row is kept as pending, the reason is said and the dialog closes`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openMcaTracker("add-filed")(env);
      if (c.answer) stub.route({ method: "PATCH", re: /mca-workspace\/filings\/m-new\/status$/, ...c.answer });   // after the opener's own, so it answers first
      await typeAndLeave(page.locator("#mca-filed-on"), c.typed);
      await page.getByRole("button", { name: "Add Filing", exact: true }).last().click();
      await page.getByText("Filing added, but not marked filed").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the refusal was not said as 'Filing added, but not marked filed'"); });
      await page.getByText(c.sentence).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`the reason was not said: "${c.sentence}"`); });
      await page.locator("#mca-filed-on").waitFor({ state: "detached", timeout: 4000 }).catch(() => { throw new Error("the dialog stayed open over a row that now exists"); });
      await stub.quiet();
      assert.equal(stub.writesTo(/\/api\/mca-workspace\/filings$/, "POST").length, 1, "the row should have been inserted once");
    },
  })),
  // ── STATE THAT OUTLIVED ITS SUBJECT, found by an independent read of the thirteenth slice ─────────────────────────────────────────────────────────────────────
  // The ITR acknowledgement panel is about ONE return. Its number and date were still in it after Cancel, after a record and when another return was picked (and the
  // panel then sat under the other return, so "Record as Filed" sent the first return's number and date for it).
  {
    id: "itr-acknowledgement-opens-empty-every-time-and-belongs-to-its-return",
    title: "Income Tax > Filing > Record Acknowledgement: after Cancel and after another return is picked the panel is empty",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openAcknowledgementOfTwoReturns(env);
      const number = page.getByLabel("Acknowledgement Number", { exact: true });
      const date = page.locator("#itr-ack-filing-date");
      const record = page.getByRole("button", { name: "Record Acknowledgement", exact: true });
      await number.fill("123456789012345");
      await typeAndLeave(date, "05/10/2026");
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await record.click();
      assert.equal(await number.inputValue(), "", "the number typed before Cancel was still in the panel");
      assert.equal(await date.inputValue(), "", "the date typed before Cancel was still in the panel");
      // Unreadable text too: the box does not reset what it could not read unless it is remounted.
      await typeAndLeave(date, "31/02/2026");
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await record.click();
      assert.equal(await date.inputValue(), "", "unreadable text typed before Cancel was still in the box");
      assert.equal(await page.getByText(FEB_SENTENCE).count(), 0, "the sentence about text typed before Cancel was still on the panel");
      // Another return picked while the panel is open: the panel goes, and opens empty on the other return.
      await number.fill("999999999999999");
      await typeAndLeave(date, "06/10/2026");
      await page.getByRole("button", { name: /ITR-4/ }).first().click();
      assert.equal(await page.getByText("Record Filing Acknowledgement").count(), 0, "the panel of the first return stayed open under the second");
      await page.getByRole("button", { name: "Record Acknowledgement", exact: true }).click();
      assert.equal(await number.inputValue(), "", "the first return's number was in the second return's panel");
      assert.equal(await date.inputValue(), "", "the first return's date was in the second return's panel");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/itr\/filings\/itr-f[12]\/acknowledge$/).length, 0, "nothing should have been recorded");
    },
  },
  // The new-filing form's earlier-receipt boxes show only for a revised or updated return. Their text was still in the state when the kind was changed back to an
  // original return, and was sent (and judged by the server, in a sentence about a box that was not on the screen); Cancel kept it too.
  {
    id: "itr-new-filing-sends-the-earlier-receipt-only-where-the-kind-needs-it-and-opens-empty",
    title: "Income Tax > Filing > New Filing: a receipt typed for a revised return is not sent for an original one, and the form opens empty",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openNewRevisedReturn(env);   // kind revised, the earlier return's number typed
      await typeAndLeave(page.locator("#itr-original-filing-date"), "20/07/2026");
      await page.getByLabel("Kind of return", { exact: true }).selectOption("original");
      await page.getByRole("button", { name: "Create", exact: true }).click();
      await stub.quiet();
      const writes = stub.writesTo(/api\/itr\/filings$/);
      assert.equal(writes.length, 1, `expected one create request, saw ${writes.length}`);
      const body = JSON.parse(writes[0].body);
      assert.equal(body.original_filing_date, null, `an original return sent the earlier return's date: ${JSON.stringify(body.original_filing_date)}`);
      assert.equal(body.original_acknowledgement_number, null, `an original return sent the earlier return's number: ${JSON.stringify(body.original_acknowledgement_number)}`);
      // Cancel and open again: nothing typed before is in the boxes.
      stub.forgetWrites();
      await page.getByRole("button", { name: "New Filing" }).first().click();
      await page.getByLabel("Kind of return", { exact: true }).selectOption("revised");
      await typeAndLeave(page.locator("#itr-original-filing-date"), "31/02/2026");
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await page.getByRole("button", { name: "New Filing" }).first().click();
      await page.getByLabel("Kind of return", { exact: true }).selectOption("revised");
      assert.equal(await page.locator("#itr-original-filing-date").inputValue(), "", "unreadable text typed before Cancel was still in the box");
      assert.equal(await page.getByLabel("Earlier return's acknowledgement number").inputValue(), "", "the number typed before Cancel was still in the box");
    },
  },
  // The File tab keys a card by the obligation ("epf", "esic", "professional_tax:<state>"), the same in every month, so a card is one instance for every month: what was typed
  // for September (the challan, the date, the amount) was offered for August and "Record it" saved it there.
  {
    id: "payroll-file-a-card-does-not-carry-another-months-answers",
    title: "Payroll > File: choosing another month starts its card empty (the challan, the date and the amount typed for the first)",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStatutoryHandoff("esic", { twoMonths: true })(env);
      await page.getByLabel("Challan number", { exact: true }).fill("CH-SEP-1");
      await typeAndLeave(page.getByLabel("Date of the payment or filing"), "05/10/2026");
      await page.getByLabel("Amount paid (₹)", { exact: true }).fill("1234");
      await page.getByLabel("Month", { exact: true }).selectOption("run0");
      await page.getByText("ESIC · August 2026").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("August's card never arrived"); });
      assert.equal(await page.getByLabel("Challan number", { exact: true }).inputValue(), "", "September's challan number was in August's card");
      assert.equal(await page.getByLabel("Date of the payment or filing").inputValue(), "", "September's date was in August's card");
      assert.equal(await page.getByLabel("Amount paid (₹)", { exact: true }).inputValue(), "", "September's amount was in August's card");
      await stub.quiet();
      assert.equal(stub.writesTo(/payroll\/clients\/[^/]+\/remittances$/).length, 0, "nothing should have been recorded");
    },
  },
  // A box shown again over a value its parent kept: the Add forms keep the filed-on state while the Status is not Filed. The date typed before (a date after today, with its
  // sentence) came back with no sentence, and Save sent it.
  ...[
    { id: "gst", name: "GST > filing tracker > Add GST Filing", open: openGstTracker("add-filed"), box: "#gst-add-filing-filed-on", select: "select[aria-label='Status']",
      insert: /\/api\/compliance\/calendar$/, write: /compliance\/calendar\/gst-new\/filed$/, needs: "Acknowledgement number (ARN): enter the number on the portal's receipt." },
    { id: "mca", name: "MCA > Filings > Add Filing", open: openMcaTracker("add-filed"), box: "#mca-filed-on", select: "select[aria-label='Status']",
      insert: /\/api\/mca-workspace\/filings$/, write: /mca-workspace\/filings\/m-new\/status$/, needs: "A filing marked Filed needs its SRN and the date it was filed on MCA21." },
  ].map((f) => ({
    id: `${f.id}-add-filed-a-date-does-not-come-back-after-the-status-is-changed`,
    title: `${f.name}: a date typed for Filed (after today) is gone when Status is changed away and back, and nothing is sent`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      await typeAndLeave(page.locator(f.box), "15/10/2026");
      await page.getByText(AFTER_TODAY_SENTENCE).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${f.name}: the box did not say "${AFTER_TODAY_SENTENCE}"`); });
      const status = page.locator(f.select).last();
      await status.selectOption("Pending");
      await status.selectOption("Filed");
      await page.locator(f.box).waitFor();
      assert.equal(await page.locator(f.box).inputValue(), "", `${f.name}: the date typed before the box was hidden came back`);
      await page.getByRole("button", { name: /^(Save Filing|Add Filing)$/ }).last().click();
      await stub.quiet();
      assert.equal(stub.writesTo(f.insert, "POST").length, 0, `${f.name}: a filing recorded as Filed with no date INSERTED A ROW`);
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a filing recorded as Filed with no date SENT A WRITE`);
    },
  })),
  // The GST tracker's own prompts refuse a filing recorded without the portal's receipt (the ARN); the Add form skipped it and, with its new Filed-on box, looked like
  // a complete record.
  {
    id: "gst-add-filed-without-the-acknowledgement-number-is-refused-in-a-sentence",
    title: "GST > filing tracker > Add GST Filing recorded as Filed: with no ARN it is refused in a sentence and nothing is inserted",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openGstTracker("add-filed")(env);
      await page.getByLabel("Acknowledgement number (ARN)", { exact: true }).fill("");
      await typeAndLeave(page.locator("#gst-add-filing-filed-on"), "05/10/2026");
      await page.getByRole("button", { name: "Save Filing", exact: true }).click();
      await shownInTheDialog(page, "Acknowledgement number (ARN): enter the number on the portal's receipt.", "a filing recorded as Filed without its ARN was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/\/api\/compliance\/calendar$/, "POST").length, 0, "a filing recorded as Filed with no ARN INSERTED A ROW");
      assert.equal(stub.writesTo(/compliance\/calendar\/gst-new\/filed$/).length, 0, "a filing recorded as Filed with no ARN SENT A WRITE");
    },
  },
  // A client's MCA confirmation panel is one panel for every row. Text the box could not read, typed for the first filing, was still in it when the second filing's panel
  // was opened without cancelling (the box does not reset unreadable text unless it is remounted).
  {
    id: "client-mca-confirm-unreadable-text-does-not-carry-to-another-filing",
    title: "A client's MCA filings > Mark Filed (CA): opening it on a second filing starts the date box empty, with no sentence about the first one's text",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      await openClientMcaConfirm(env, { two: true });
      const box = page.locator("#mca-confirm-filing-date");
      await typeAndLeave(box, "31/02/2026");
      await page.getByText(FEB_SENTENCE).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the box did not say " + FEB_SENTENCE); });
      await page.getByRole("button", { name: "Mark Filed (CA)", exact: true }).nth(1).click();
      await page.waitForTimeout(300);
      assert.equal(await box.inputValue(), "", "text typed for the first filing was still in the box for the second");
      assert.equal(await page.getByText(FEB_SENTENCE).count(), 0, "the sentence about the first filing's text was still on the second filing's panel");
    },
  },
  // ── the four forms on a client's compliance tabs (fourteenth slice) ────────────────────────────────────────────────────────────────────────
  // Three took their date as plain typed text, sent whatever it held ("" for a box left empty, which a DATE column cannot take), ignored the server's answer and closed as
  // though they had saved. A company or a filing typed with no date, and a challan with a mistyped one, was not created and nothing said so; a form left open for a second
  // record still held the first. (The first fix sent null for a blank filing date; the column is NOT NULL, so the date is required and the form asks for it.)
  ...CLIENT_COMPLIANCE_FORMS.flatMap((f) => [
    {
      id: `${f.id}-a-refusal-is-said-inside-the-form-and-keeps-what-was-typed`,
      title: `${f.name}: when the server refuses, its sentence is shown in the form and the form stays open with what was typed`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        for (const how of ["answers success false", "refuses with a status"]) {
          stub.route({ method: "POST", re: f.write, ...(how === "refuses with a status" ? refuse(f.httpRefusal, 404) : { reply: () => ({ success: false, data: null, error: f.refusal }) }) });
          stub.forgetWrites();
          await typeAndLeave(page.locator(f.dateBox), f.typedDate);
          await page.getByRole("button", { name: "Save", exact: true }).click();
          await shownInTheDialog(page, how === "refuses with a status" ? f.httpRefusal : f.refusal, `${f.name}: the server's refusal (it ${how}) was not shown`);
          await stub.quiet();
          assert.equal(stub.writesTo(f.write).length, 1, `${f.name}: expected the one refused request (it ${how})`);
          assert.equal(await page.locator(f.dateBox).count(), 1, `${f.name}: the form closed over a refusal (it ${how}), as though it had saved`);
          assert.equal(await page.getByLabel(f.typedLabel, { exact: true }).inputValue(), f.typedValue, `${f.name}: the form lost ${f.typedLabel} over a refusal (it ${how})`);
          assert.equal(await page.locator(f.dateBox).inputValue(), f.typedDate, `${f.name}: the form lost the date over a refusal (it ${how})`);
        }
      },
    },
    {
      id: `${f.id}-cancel-after-a-refusal-starts-the-next-record-clean`,
      title: `${f.name}: a refusal, Cancel and the form opened again hold nothing of the last record, and not its sentence`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        stub.route({ method: "POST", re: f.write, reply: () => ({ success: false, data: null, error: f.refusal }) });
        await typeAndLeave(page.locator(f.dateBox), f.typedDate);
        await page.getByRole("button", { name: "Save", exact: true }).click();
        await shownInTheDialog(page, f.refusal, `${f.name}: the server's refusal was not shown`);
        await page.getByRole("button", { name: "Cancel", exact: true }).click();
        await page.locator(f.dateBox).waitFor({ state: "detached", timeout: 4000 }).catch(() => { throw new Error(`${f.name}: Cancel did not close the form`); });
        await page.getByRole("button", { name: f.add, exact: true }).click();
        assert.equal(await page.getByText(f.refusal).count(), 0, `${f.name}: the form opened again still said the last record's refusal`);
        assert.equal(await page.getByLabel(f.typedLabel, { exact: true }).inputValue(), "", `${f.name}: ${f.typedLabel} of the cancelled record was still in the form`);
        assert.equal(await page.locator(f.dateBox).inputValue(), "", `${f.name}: the date of the cancelled record was still in the form`);
      },
    },
    {
      id: `${f.id}-reopened-after-a-saved-record-starts-empty-and-the-record-is-in-its-list`,
      title: `${f.name}: after a record is saved the form is closed and the record is in its list, and the form opened again holds nothing of it`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        await typeAndLeave(page.locator(f.dateBox), f.typedDate);
        await page.getByRole("button", { name: "Save", exact: true }).click();
        await page.locator(f.dateBox).waitFor({ state: "detached", timeout: 4000 }).catch(() => { throw new Error(`${f.name}: the form stayed open after the record was saved`); });
        await stub.quiet();
        assert.equal(stub.writesTo(f.write).length, 1, `${f.name}: expected one request`);
        // VISIBLE text only (POST-A-749): the page's print-only header (`PrintHeader`, the first thing in <main> since the top bar of
        // 10-12-2026) carries the client's name, and the stand-in client and company share one name, so `.first()` alone found the
        // hidden header and waited for it to show.
        await page.getByText(f.listShows).filter({ visible: true }).first().waitFor({ timeout: 4000 }).catch(() => { throw new Error(`${f.name}: the saved record (${f.listShows}) is not in the list`); });
        await page.getByRole("button", { name: f.add, exact: true }).click();
        assert.equal(await page.getByLabel(f.typedLabel, { exact: true }).inputValue(), "", `${f.name}: ${f.typedLabel} of the last record was still in the form`);
        assert.equal(await page.locator(f.dateBox).inputValue(), "", `${f.name}: the date of the last record was still in the form`);
      },
    },
    {
      id: `${f.id}-pressing-the-open-button-again-keeps-what-was-typed`,
      title: `${f.name}: the open button stays on screen above the form, and pressing it again keeps what was typed`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page } = env;
        await f.open(env);
        await typeAndLeave(page.locator(f.dateBox), f.typedDate);
        await page.getByRole("button", { name: f.add, exact: true }).click();
        await page.waitForTimeout(300);
        assert.equal(await page.getByLabel(f.typedLabel, { exact: true }).inputValue(), f.typedValue, `${f.name}: pressing the open button again emptied ${f.typedLabel}`);
        assert.equal(await page.locator(f.dateBox).inputValue(), f.typedDate, `${f.name}: pressing the open button again emptied the date`);
      },
    },
    {
      id: `${f.id}-two-clicks-in-the-same-moment-send-one-request`,
      title: `${f.name}: a same-tick double click on Save sends ONE request`,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        await typeAndLeave(page.locator(f.dateBox), f.typedDate);
        await sameTickDouble(page.getByRole("button", { name: "Save", exact: true }));
        await expectWrites(stub, f.write, 1, `two same-tick clicks on Save in ${f.name}`);
      },
    },
    {
      id: `${f.id}-cancel-is-held-while-the-save-is-out`,
      title: `${f.name}: while a Save is out Cancel is held, so a late answer cannot act on a form opened for another record`,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        stub.route({ method: "POST", re: f.write, delay: 1800, reply: () => ({ success: false, data: null, error: f.refusal }) });
        await typeAndLeave(page.locator(f.dateBox), f.typedDate);
        await page.getByRole("button", { name: "Save", exact: true }).click();
        const cancel = page.getByRole("button", { name: "Cancel", exact: true });
        await until(async () => await cancel.isDisabled(), `${f.name}: Cancel stayed live while the Save was out`);
        await shownInTheDialog(page, f.refusal, `${f.name}: the refusal was not shown once the answer came`);
        assert.equal(await cancel.isDisabled(), false, `${f.name}: Cancel stayed held after the answer`);
      },
    },
    ...(f.optionalDate ? [{
      id: `${f.id}-no-date-typed-is-sent-as-no-date`,
      title: `${f.name}: with no date typed the request carries null, never an empty string the database cannot read`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        await page.getByRole("button", { name: "Save", exact: true }).click();
        await stub.quiet();
        const sent = stub.writesTo(f.write);
        assert.equal(sent.length, 1, `${f.name}: expected one request, saw ${sent.length}`);
        assert.equal(JSON.parse(sent[0].body)[f.dateKey], null, `${f.name}: with no date typed ${f.dateKey} reached the server as ${JSON.stringify(JSON.parse(sent[0].body)[f.dateKey])}, not null`);
      },
    }] : [{
      id: `${f.id}-no-date-typed-is-asked-for-and-nothing-is-sent`,
      title: `${f.name}: the date is required (the column is NOT NULL): with none typed the form asks for it in a sentence and sends nothing`,
      contexts: TZ_MATRIX,
      async run(env) {
        const { page, stub } = env;
        await f.open(env);
        await page.getByRole("button", { name: "Save", exact: true }).click();
        await shownInTheDialog(page, f.askedFor, `${f.name}: a blank date was not asked for`);
        await stub.quiet();
        assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a blank date SENT A WRITE (the column is NOT NULL, so the database would refuse it)`);
      },
    }]),
  ]),
  // A company that has a CIN has been incorporated: a day after today is refused in a sentence and nothing is sent.
  {
    id: "client-mca-company-an-incorporation-date-after-today-is-refused",
    title: "A client's MCA > Company Master > Add Company: an incorporation date after today is refused in a sentence and nothing is sent",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openClientMcaCompany(env);
      await typeAndLeave(page.locator("#mca-company-incorporated"), "15/10/2026");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await shownInTheDialog(page, `Incorporation date: ${AFTER_TODAY_SENTENCE}`, "a company incorporated after today was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/mca-workspace\/companies$/).length, 0, "an incorporation date after today SENT A WRITE");
      // …and the sentence is withdrawn the moment the date is right (it was a copy that stayed after the fix).
      await typeAndLeave(page.locator("#mca-company-incorporated"), "08/10/2026");
      await page.waitForTimeout(300);
      assert.equal(await page.getByText(`Incorporation date: ${AFTER_TODAY_SENTENCE}`).count(), 0, "the refusal stayed on the form after the date was put right");
    },
  },
  // The challan is known by its number, its BSR code, its section and its year: a box skipped is asked for, in a sentence, and nothing is sent (a challan with a box skipped was
  // stored as empty text, which the NOT NULL columns accept).
  ...[
    { label: "Challan No.", value: "00123", sentence: "Challan number: enter the serial number printed on the challan." },
    { label: "BSR Code (7 digits)", value: "0510308", sentence: "BSR code: enter the code of the bank branch printed on the challan." },
    { label: "Section (e.g. 194C, or 206C for TCS)", value: "194C", sentence: "TDS section: enter the section this challan pays, for example 194C." },
    { label: "FY (e.g. 2025-26)", value: "2026-27", sentence: "Financial year: enter it as 2026-27." },
  ].map((box) => ({
    id: `client-tds-challan-without-${box.label.split(" ")[0].toLowerCase().replace(/[^a-z]/g, "")}-is-asked-for-and-nothing-is-sent`,
    title: `A client's TDS > Challans > New Challan: with "${box.label}" left empty the form asks for it in a sentence and sends nothing`,
    async run(env) {
      const { page, stub } = env;
      await openClientTdsChallan(env);
      await typeAndLeave(page.locator("#tds-client-challan-date"), "07/10/2026");
      await page.getByLabel(box.label, { exact: true }).fill("");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await shownInTheDialog(page, box.sentence, `a challan with "${box.label}" empty was not asked for it`);
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/tds-workspace\/challans$/).length, 0, `a challan with "${box.label}" empty SENT A WRITE`);
      // …and the sentence is withdrawn the moment the box is filled: it is derived from the box and said through the latch (it was copied into the form's error, where it stayed).
      await page.getByLabel(box.label, { exact: true }).fill(box.value);
      await until(async () => (await page.getByText(box.sentence).count()) === 0, `the sentence about "${box.label}" to go once the box was filled`, 5000);
    },
  })),
  // The firm-level Add Challan 281 modal asks for the same: the server now refuses a challan without its serial number or BSR code for every caller, and a validation list
  // from the server is not a sentence this screen's fetch can show (it came back as "Could not record the challan", with no reason).
  ...[
    { name: "Serial No.", placeholder: "00001", value: "00045", sentence: "Challan number: enter the serial number printed on the challan." },
    { name: "BSR Code", placeholder: "7-digit BSR code", value: "0510001", sentence: "BSR code: enter the code of the bank branch printed on the challan." },
  ].map((box) => ({
    id: `tds-add-challan-281-without-${box.name.split(" ")[0].toLowerCase()}-is-asked-for-and-nothing-is-sent`,
    title: `TDS > Challans > Add Challan 281: with "${box.name}" left empty the modal asks for it in a sentence and sends nothing`,
    async run(env) {
      const { page, stub } = env;
      const form = await openTdsChallanForm(env);
      await typeAndLeave(form.locator("#tds-challan-date"), "07/10/2026");
      await form.getByPlaceholder(box.placeholder).fill("");
      await form.getByRole("button", { name: "Add", exact: true }).click();
      await shownInTheDialog(page, box.sentence, `a challan with "${box.name}" empty was not asked for it`);
      await stub.quiet();
      assert.equal(stub.writesTo(/tds-workspace\/challans$/).length, 0, `a challan with "${box.name}" empty SENT A WRITE`);
      // …and the sentence is withdrawn the moment the box is filled (derived from the box and latched; it was copied into the dialog's error, where it stayed).
      await form.getByPlaceholder(box.placeholder).fill(box.value);
      await until(async () => (await page.getByText(box.sentence).count()) === 0, `the sentence about "${box.name}" to go once the box was filled`, 5000);
    },
  })),
  // The answer to a recorded challan says what became of the month's deposit obligation on the compliance calendar (the server's words); the form used to throw it away.
  {
    id: "client-tds-challan-says-what-became-of-the-monthly-deposit",
    title: "A client's TDS > Challans > New Challan: what the server says about the compliance calendar is shown after the challan is recorded",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openClientTdsChallan(env);
      env.challanAnswer = [{ state: "not_closed", closed: false, month: "2026-09", needs_action: true, message: "A stub message about September 2026's deposit." }];
      await typeAndLeave(page.locator("#tds-client-challan-date"), "07/10/2026");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText("Challan recorded. What became of the monthly deposits on the compliance calendar:").first().waitFor({ timeout: 4000 }).catch(() => { throw new Error("the server's answer about the compliance calendar was not shown"); });
      await page.getByText("A stub message about September 2026's deposit.").first().waitFor({ timeout: 4000 });
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/tds-workspace\/challans$/).length, 1);
    },
  },
  // ── the fifteenth slice (6-11-2026) ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  // The statutory values screen is a full-screen overlay over a page whose message line sits BEHIND it: every sentence its save had (a state code that is not two letters, the
  // required fields, a band amount with a comma, the server's refusal) went to that line, so a CA who pressed Record over a gap saw nothing happen. Only the date's own sentence was
  // said inside.
  {
    id: "statutory-values-every-refusal-is-said-inside-the-dialog",
    title: "Settings > Statutory values > Record a notification: a State nobody chose, a band amount with a comma and the server's refusal are each said inside the dialog",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStatutoryValues(env);
      await typeAndLeave(page.locator("#sv-effective-from"), "01/04/2026");
      await typeAndLeave(page.locator("#sv-notified-on"), "10/03/2026");
      const record = page.getByRole("button", { name: "Record", exact: true });
      await page.getByLabel("State", { exact: true }).selectOption("");
      await record.click();
      await shownInTheDialog(page, PT_STATE_SENTENCE, "a State nobody chose was not refused inside the dialog");
      await page.getByLabel("State", { exact: true }).selectOption("GJ");
      await page.getByLabel("Band 1: tax (₹)", { exact: true }).fill("2,00");
      await record.click();
      await shownInTheDialog(page, PT_BAND_COMMA_SENTENCE, "a band amount with a comma in a place nobody writes one was not refused inside the dialog");
      await stub.quiet();
      assert.equal(stub.writesTo(/statutory-values\/pt$/).length, 0, "a refusal the screen could make itself SENT A WRITE");
      // The server's refusal of a set with a hole in it (the first band does not start at zero) comes back as an HTTP 422 whose detail is the sentence.
      stub.route({ method: "PUT", re: /api\/payroll\/statutory-values\/pt$/, ...refuse(PT_UNCOVERED_SENTENCE, 422) });
      await page.getByLabel("Read against", { exact: true }).selectOption("monthly");
  await page.getByLabel("Band 1: tax (₹)", { exact: true }).fill("200");
      await page.getByLabel("Band 1: from (₹)", { exact: true }).fill("100");
      await record.click();
      await shownInTheDialog(page, PT_UNCOVERED_SENTENCE, "the server's refusal was not said inside the dialog");
      await stub.quiet();
      assert.equal(stub.writesTo(/statutory-values\/pt$/).length, 1, "expected the one refused request");
      assert.equal(await page.getByLabel("State", { exact: true }).inputValue(), "GJ", "the dialog lost what was typed over the server's refusal");
      assert.equal(await page.locator("#sv-effective-from").inputValue(), "01/04/2026", "the dialog lost the effective-from date over the server's refusal");
    },
  },
  // A notification names its source and the two days: with a box empty the dialog says so, and the sentence goes the moment the last box is filled (it was a copy in the form's error
  // that stayed after the fix).
  {
    id: "statutory-values-a-notification-that-names-no-source-or-date-is-refused-and-the-sentence-goes-when-it-is-filled",
    title: "Settings > Statutory values > Record a notification: a notification with a date or the reference missing is refused in a sentence inside the dialog, which goes when the boxes are filled",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStatutoryValues(env);
      const record = page.getByRole("button", { name: "Record", exact: true });
      const sentence = page.getByText(STATUTORY_REQUIRED_SENTENCE);
      await record.click();
      await shownInTheDialog(page, STATUTORY_REQUIRED_SENTENCE, "a notification with no dates was not refused inside the dialog");
      await stub.quiet();
      assert.equal(stub.writesTo(/statutory-values\/pt$/).length, 0, "a notification with no dates SENT A WRITE");
      // One date is not enough: the sentence stays while any box is empty…
      await typeAndLeave(page.locator("#sv-effective-from"), "01/04/2026");
      await page.waitForTimeout(300);
      assert.equal(await sentence.count(), 1, "the sentence went before every box was filled");
      // …and goes the moment the last one is filled.
      await typeAndLeave(page.locator("#sv-notified-on"), "10/03/2026");
      await page.waitForTimeout(300);
      assert.equal(await sentence.count(), 0, "the sentence stayed in the dialog after the boxes were filled");
      // The reference is one of the three: emptied, the sentence comes back on the next Record and goes when it is typed again.
      await page.getByLabel("Notification reference", { exact: true }).fill("");
      await record.click();
      await shownInTheDialog(page, STATUTORY_REQUIRED_SENTENCE, "a notification with no reference was not refused inside the dialog");
      await page.getByLabel("Notification reference", { exact: true }).fill("PFT/2026/12");
      await page.waitForTimeout(300);
      assert.equal(await sentence.count(), 0, "the sentence stayed in the dialog after the reference was typed");
      await stub.quiet();
      assert.equal(stub.writesTo(/statutory-values\/pt$/).length, 0, "a refused notification SENT A WRITE");
    },
  },
  // A notification the CA has read has been issued, so its date cannot be after today; the day it takes effect can be ahead (a notice made now for the next April).
  {
    id: "statutory-values-a-notification-date-after-today-is-refused-and-an-effective-date-ahead-is-sent",
    title: "Settings > Statutory values > Record a notification: a notification date after today is refused in a sentence and nothing is sent, and an effective-from date ahead is sent",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStatutoryValues(env);
      await typeAndLeave(page.locator("#sv-effective-from"), "01/04/2027");
      await typeAndLeave(page.locator("#sv-notified-on"), "15/10/2026");
      const record = page.getByRole("button", { name: "Record", exact: true });
      await record.click();
      await shownInTheDialog(page, `Notification date: ${AFTER_TODAY_SENTENCE}`, "a notification dated after today was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/statutory-values\/pt$/).length, 0, "a notification date after today SENT A WRITE");
      await typeAndLeave(page.locator("#sv-notified-on"), "10/03/2026");
      await record.click();
      await stub.quiet();
      const sent = stub.writesTo(/statutory-values\/pt$/);
      assert.equal(sent.length, 1, `expected one write, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      assert.equal(body.effective_from, "2027-04-01", `an effective-from date ahead should be sent as typed, was ${body.effective_from}`);
      assert.equal(body.notification_date, "2026-03-10");
    },
  },
  // The bound is INDIA's day, which the server judges by: at 20:00 UTC on 8 October it is already 9 October in India and still 8 October in Los Angeles. The day the pinned clock
  // gives every other scenario is the same date in all three zones, so only this one can tell the Indian day from the browser's.
  {
    id: "statutory-values-a-notification-date-is-bounded-by-the-indian-day",
    title: "Settings > Statutory values > Record a notification: at an hour when India is a day ahead of the browser the notification date is bounded by India's day",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, context, stub } = env;
      await context.clock.setFixedTime(new Date("2026-10-08T20:00:00Z"));
      await openStatutoryValues(env);
      await typeAndLeave(page.locator("#sv-effective-from"), "01/04/2027");
      await typeAndLeave(page.locator("#sv-notified-on"), "10/10/2026");
      const record = page.getByRole("button", { name: "Record", exact: true });
      await record.click();
      await shownInTheDialog(page, "Notification date: 10 Oct 2026 is after today's date in India, 09 Oct 2026.", "a day after India's today was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/statutory-values\/pt$/).length, 0, "a notification date after India's today SENT A WRITE");
      await typeAndLeave(page.locator("#sv-notified-on"), "09/10/2026");
      await record.click();
      await stub.quiet();
      const sent = stub.writesTo(/statutory-values\/pt$/);
      assert.equal(sent.length, 1, `India's today was refused or not sent: ${sent.length} writes`);
      assert.equal(JSON.parse(sent[0].body).notification_date, "2026-10-09");
    },
  },
  // While a Record is out the dialog cannot be left: Close and Cancel are held, so a late answer cannot act on a dialog the person has already left, and they are live again after a refusal.
  {
    id: "statutory-values-close-and-cancel-are-held-while-a-record-is-out",
    title: "Settings > Statutory values > Record a notification: while a Record is out Cancel is held and the ×, Escape and a click beside the dialog do not close it; Cancel works again once the answer is a refusal",
    async run(env) {
      const { page, stub } = env;
      await openStatutoryValues(env);
      await typeAndLeave(page.locator("#sv-effective-from"), "01/04/2026");
      await typeAndLeave(page.locator("#sv-notified-on"), "10/03/2026");
      stub.route({ method: "PUT", re: /api\/payroll\/statutory-values\/pt$/, delay: 1800, ...refuse(PT_UNCOVERED_SENTENCE, 422) });
      const dialog = statutoryDialog(page);
      await dialog.getByRole("button", { name: "Record", exact: true }).click();
      // The shared dialog since POST-A-130's sixteenth step: Cancel is greyed out, and the × is not but goes through the same held close as
      // Escape and a click beside the dialog, so each is tried while the Record is out.
      const close = dialog.getByRole("button", { name: "Close dialog", exact: true });
      const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
      await until(async () => await cancel.isDisabled({ timeout: 500 }).catch(() => false), "Cancel to be held while the Record was out");
      await close.click();
      await page.keyboard.press("Escape");
      await page.mouse.click(5, 5);
      assert.equal(await dialog.count(), 1, "the ×, Escape or a click beside it closed the dialog while the Record was out");
      await shownInTheDialog(page, PT_UNCOVERED_SENTENCE, "the refusal was not shown once the answer came");
      assert.equal(await cancel.isDisabled(), false, "Cancel stayed held after the answer");
    },
  },
  // A dialog opened again after a refusal holds nothing of the last one: not its boxes and not its sentence.
  {
    id: "statutory-values-the-form-is-opened-afresh-after-a-refusal",
    title: "Settings > Statutory values > Record a notification: opened again after a refusal and a Cancel it holds none of the last record and none of its sentence",
    async run(env) {
      const { page } = env;
      await openStatutoryValues(env);
      const dialog = statutoryDialog(page);
      await page.getByLabel("State", { exact: true }).selectOption("");
      await dialog.getByRole("button", { name: "Record", exact: true }).click();
      await shownInTheDialog(page, PT_STATE_SENTENCE, "a State nobody chose was not refused inside the dialog");
      await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
      await dialog.waitFor({ state: "detached", timeout: 4000 }).catch(() => { throw new Error("Cancel did not close the dialog"); });
      await page.getByRole("button", { name: "Record a notification" }).click();
      await statutoryDialog(page).waitFor();
      assert.equal(await page.getByLabel("State", { exact: true }).inputValue(), "", "the dialog was opened with the last record's State");
      assert.equal(await page.getByLabel("Notification reference", { exact: true }).inputValue(), "", "the dialog was opened with the last record's reference");
      assert.equal(await page.getByText(PT_STATE_SENTENCE).count(), 0, "the dialog was opened again with the last refusal still on it");
    },
  },
  // The overlay keeps a pointer off the button behind it and not the keyboard: Enter on it ran the opener, which empties the form, in the middle of whatever was typed or sent.
  {
    id: "statutory-values-the-open-button-does-nothing-while-the-form-is-open",
    title: "Settings > Statutory values > Record a notification: Enter on the open button behind the dialog does not empty what was typed",
    async run(env) {
      const { page } = env;
      await openStatutoryValues(env);
      await page.getByRole("button", { name: "Record a notification" }).focus();
      await page.keyboard.press("Enter");
      await page.waitForTimeout(300);
      assert.equal(await page.getByLabel("State", { exact: true }).inputValue(), "GJ", "Enter on the open button behind the dialog emptied the State");
      assert.equal(await page.getByLabel("Notification reference", { exact: true }).inputValue(), "PFT/2026/12", "Enter on the open button behind the dialog emptied the reference");
    },
  },
  // A letter that lapses before it starts is nonsense: the box hinted at it (`notBefore`) and the form sent it. The sentence is true only while the two boxes are out of order.
  {
    id: "new-engagement-letter-an-expiry-before-the-start-is-refused",
    title: "Engagements > New Engagement: an expiry date before the start date is refused in a sentence and nothing is sent, and the sentence goes when the dates are in order",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openNewEngagementLetter(env);
      const dialog = engagementDialog(page);
      await typeAndLeave(dialog.getByLabel("Start date", { exact: true }), "01/04/2026");
      await typeAndLeave(dialog.getByLabel("Expiry date", { exact: true }), "01/03/2026");
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      await shownInTheDialog(page, ENGAGEMENT_ORDER_SENTENCE, "an expiry date before the start date was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/engagement-letters$/).length, 0, "an expiry date before the start date SENT A WRITE");
      await typeAndLeave(dialog.getByLabel("Expiry date", { exact: true }), "31/03/2027");
      await page.waitForTimeout(300);
      assert.equal(await page.getByText(ENGAGEMENT_ORDER_SENTENCE).count(), 0, "the refusal stayed in the dialog after the dates were put in order");
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/engagement-letters$/).length, 1, "the letter was not sent once the dates were in order");
    },
  },
  // An end is read after its start: `15/6` beside a start of 01/03/2026 is 15/06/2026 and not 15/06/2025.
  {
    id: "new-engagement-letter-a-short-expiry-is-read-after-the-start",
    title: "Engagements > New Engagement: a short expiry date typed beside a start in March is read in the year after it, not before",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openNewEngagementLetter(env);
      const dialog = engagementDialog(page);
      await typeAndLeave(dialog.getByLabel("Start date", { exact: true }), "01/03/2026");
      await typeAndLeave(dialog.getByLabel("Expiry date", { exact: true }), "15/6");
      assert.equal(await dialog.getByLabel("Expiry date", { exact: true }).inputValue(), "15/06/2026", "15/6 beside a start of 01/03/2026 should be read as 15/06/2026");
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      await stub.quiet();
      const sent = stub.writesTo(/api\/engagement-letters$/);
      assert.equal(sent.length, 1, `expected one write, saw ${sent.length}`);
      assert.equal(JSON.parse(sent[0].body).expiry_date, "2026-06-15");
    },
  },
  // While a Create is out the dialog cannot be left: Close and Cancel are held, and live again after a refusal.
  {
    id: "new-engagement-letter-close-and-cancel-are-held-while-a-create-is-out",
    title: "Engagements > New Engagement: while a Create is out Cancel is held and the ×, Escape and a click beside the dialog do not close it; both work again once the answer is a refusal",
    async run(env) {
      const { page, stub } = env;
      await openNewEngagementLetter(env);
      const dialog = engagementDialog(page);
      stub.route({ method: "POST", re: /api\/engagement-letters$/, delay: 1800, ...refuse("A stub refusal of the letter.", 422) });
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      // The shared dialog since POST-A-130's fourteenth step: Cancel is greyed out, and the × is not but goes through the same held close
      // as Escape and a click beside the dialog, so each is tried while the Create is out.
      const close = dialog.getByRole("button", { name: "Close dialog", exact: true });
      const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
      await until(async () => await cancel.isDisabled({ timeout: 500 }).catch(() => false), "Cancel to be held while the Create was out");
      await close.click();
      await page.keyboard.press("Escape");
      await page.mouse.click(5, 5);
      assert.equal(await dialog.count(), 1, "the ×, Escape or a click beside it closed the dialog while the Create was out");
      await shownInTheDialog(page, "A stub refusal of the letter.", "the refusal was not shown once the answer came");
      assert.equal(await cancel.isDisabled(), false, "Cancel stayed held after the answer");
      await close.click();
      await until(async () => (await dialog.count()) === 0, "the dialog to close by its × once the answer had come");
    },
  },
  // A dialog opened again after a refusal holds nothing of the last one, whether the sentence came from the boxes (the order of the two dates) or from the server.
  {
    id: "new-engagement-letter-is-opened-afresh-after-a-refusal",
    title: "Engagements > New Engagement: opened again after a refusal and a Cancel it holds none of the last letter and none of its sentence",
    async run(env) {
      const { page, stub } = env;
      await openNewEngagementLetter(env);
      let dialog = engagementDialog(page);
      const reopen = async () => {
        await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
        await dialog.waitFor({ state: "detached", timeout: 4000 }).catch(() => { throw new Error("Cancel did not close the dialog"); });
        await page.getByRole("button", { name: "New Engagement" }).first().click();
        dialog = engagementDialog(page);
        await dialog.waitFor();
      };
      // …a sentence from the server,
      stub.route({ method: "POST", re: /api\/engagement-letters$/, ...refuse("A stub refusal of the letter.", 422) });
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      await shownInTheDialog(page, "A stub refusal of the letter.", "the server's refusal was not shown");
      await reopen();
      // The sentence is asked at once (the reset runs before the first paint, so there is no frame that draws the last one); a BOX is asked for its settled text, because the shared date
      // box takes its text from the parent's reset in an effect after the paint, and one frame of the last day is not what is being asked about here.
      assert.equal(await page.getByText("A stub refusal of the letter.").count(), 0, "the dialog was opened again with the server's last refusal still on it");
      await until(async () => (await dialog.getByLabel("Title", { exact: true }).inputValue()) === "", "the dialog to be opened without the last letter's title in it", 1500);
      // …and one from the boxes.
      await dialog.getByLabel("Title", { exact: true }).fill("Another letter");
      await typeAndLeave(dialog.getByLabel("Start date", { exact: true }), "01/04/2026");
      await typeAndLeave(dialog.getByLabel("Expiry date", { exact: true }), "01/03/2026");
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      await shownInTheDialog(page, ENGAGEMENT_ORDER_SENTENCE, "the order of the dates was not refused");
      await reopen();
      assert.equal(await page.getByText(ENGAGEMENT_ORDER_SENTENCE).count(), 0, "the dialog was opened again with the last order refusal still on it");
      await until(async () => (await dialog.getByLabel("Start date", { exact: true }).inputValue()) === "", "the dialog to be opened without the last letter's start date in it", 1500);
      await until(async () => (await dialog.getByLabel("Expiry date", { exact: true }).inputValue()) === "", "the dialog to be opened without the last letter's expiry date in it", 1500);
    },
  },
  // The card scrolls when the window is short, and the sentence is at its top while the button that raised it is at the bottom: it must be brought into view, or pressing Create
  // looks like a button that does nothing. 440 px is a laptop screen at about 150% zoom; at 520 the same card scrolls less than the sentence's height and the sentence stays in view
  // by luck, so the window is shorter than that on purpose.
  {
    id: "new-engagement-letter-a-refusal-is-in-view-at-a-short-window",
    title: "Engagements > New Engagement: at a short window the refusal raised by Create is in view, not above the fold of the scrolled card",
    async run(env) {
      const { page } = env;
      await page.setViewportSize({ width: 1440, height: 440 });
      await openNewEngagementLetter(env);
      const dialog = engagementDialog(page);
      await typeAndLeave(dialog.getByLabel("Start date", { exact: true }), "01/04/2026");
      await typeAndLeave(dialog.getByLabel("Expiry date", { exact: true }), "01/03/2026");
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      const sentence = page.getByText(ENGAGEMENT_ORDER_SENTENCE).first();
      await sentence.waitFor({ timeout: 4000 });
      await page.waitForTimeout(400);
      const seen = await sentence.evaluate((el) => {
        const r = el.getBoundingClientRect();
        let top = 0, bottom = window.innerHeight;
        for (let p = el.parentElement; p; p = p.parentElement) {
          const s = getComputedStyle(p);
          if (/(auto|scroll)/.test(s.overflowY) && p.scrollHeight > p.clientHeight) { const pr = p.getBoundingClientRect(); top = Math.max(top, pr.top); bottom = Math.min(bottom, pr.bottom); }
          if (s.position === "fixed") break; // a fixed overlay is not clipped by the scrolling ancestors of the place it was rendered
        }
        return { ok: r.top >= top - 1 && r.bottom <= bottom + 1, top: Math.round(r.top), bottom: Math.round(r.bottom), from: Math.round(top), to: Math.round(bottom) };
      });
      assert.ok(seen.ok, `the refusal is drawn outside what the person can see (sentence ${seen.top}-${seen.bottom}, visible ${seen.from}-${seen.to})`);
    },
  },
  // The page words a refusal through the one helper every screen that calls fetch itself is meant to use: a validation error's detail is a LIST of {loc, msg}, which this page's own
  // reading put on screen as "[object Object]".
  {
    id: "new-engagement-letter-a-validation-list-from-the-server-is-said-as-a-sentence",
    title: "Engagements > New Engagement: a 422 whose detail is a list of validation messages is said as their sentence, not as [object Object]",
    async run(env) {
      const { page, stub } = env;
      await openNewEngagementLetter(env);
      const dialog = engagementDialog(page);
      stub.route({ method: "POST", re: /api\/engagement-letters$/, ...refuse([{ type: "value_error", loc: ["body"], msg: "Value error, The expiry date cannot be before the start date.", input: {} }], 422) });
      await dialog.getByRole("button", { name: "Create Engagement", exact: true }).click();
      // The sentence is the server's own, WITHOUT the framework's "Value error, " label in front of it (POST-A-392: `errorMessage` drops it for every screen that reads a refusal through it).
      await shownInTheDialog(page, "The expiry date cannot be before the start date.", "a validation list from the server was not said as its sentence");
      assert.equal(await page.getByText(/Value error/).count(), 0, "the framework's label is on the screen in front of the server's sentence");
      assert.equal(await page.getByText("[object Object]").count(), 0, "a validation list was put on screen as [object Object]");
    },
  },
  // A lot is made before it is recorded, and it cannot lapse before it was made.
  {
    id: "stock-lot-a-manufacture-date-after-today-and-an-expiry-before-it-are-refused",
    title: "Inventory > Locations > New lot: a manufacture date after today and an expiry before the manufacture date are refused in a sentence and nothing is sent, and each sentence goes when the date is right",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("lot")(env);
      const made = page.getByLabel("Manufactured (optional)");
      const expires = page.getByLabel("Expires (optional)");
      const create = lotDialog(page).getByRole("button", { name: "Create", exact: true });
      await typeAndLeave(made, "15/10/2026");
      await create.click();
      await shownInTheDialog(page, `Manufactured: ${AFTER_TODAY_SENTENCE}`, "a lot made after today was not refused in a sentence");
      // …and the sentence is withdrawn the moment the date is right (it was a copy in the form's error that stayed after the fix).
      await typeAndLeave(made, "01/09/2026");
      await page.waitForTimeout(300);
      assert.equal(await page.getByText(`Manufactured: ${AFTER_TODAY_SENTENCE}`).count(), 0, "the refusal stayed in the dialog after the date was put right");
      await typeAndLeave(expires, "01/08/2026");
      await create.click();
      await shownInTheDialog(page, LOT_ORDER_SENTENCE, "a lot that expires before it was made was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/batches$/).length, 0, "a lot with dates out of order SENT A WRITE");
      await typeAndLeave(expires, "31/08/2028");
      await page.waitForTimeout(300);
      assert.equal(await page.getByText(LOT_ORDER_SENTENCE).count(), 0, "the order refusal stayed in the dialog after the dates were put in order");
    },
  },
  // An end is read after its start.
  {
    id: "stock-lot-a-short-expiry-is-read-after-the-manufacture-date",
    title: "Inventory > Locations > New lot: a short expiry date typed beside a manufacture date in March is read in the year after it, not before",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("lot")(env);
      const made = page.getByLabel("Manufactured (optional)");
      const expires = page.getByLabel("Expires (optional)");
      await typeAndLeave(made, "01/03/2026");
      await typeAndLeave(expires, "15/6");
      assert.equal(await expires.inputValue(), "15/06/2026", "15/6 beside a manufacture date of 01/03/2026 should be read as 15/06/2026");
      await lotDialog(page).getByRole("button", { name: "Create", exact: true }).click();
      await stub.quiet();
      const sent = stub.writesTo(/api\/inventory\/batches$/);
      assert.equal(sent.length, 1, `expected one write, saw ${sent.length}`);
      assert.equal(JSON.parse(sent[0].body).expiry_date, "2026-06-15");
    },
  },
  // A lot is made on a day that has come in INDIA: at 20:00 UTC on 8 October it is already 9 October there.
  {
    id: "stock-lot-a-manufacture-date-is-bounded-by-the-indian-day",
    title: "Inventory > Locations > New lot: at an hour when India is a day ahead of the browser the manufacture date is bounded by India's day",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, context, stub } = env;
      await context.clock.setFixedTime(new Date("2026-10-08T20:00:00Z"));
      await openStockLocations("lot")(env);
      const made = page.getByLabel("Manufactured (optional)");
      const create = lotDialog(page).getByRole("button", { name: "Create", exact: true });
      await typeAndLeave(made, "10/10/2026");
      await create.click();
      await shownInTheDialog(page, "Manufactured: 10 Oct 2026 is after today's date in India, 09 Oct 2026.", "a day after India's today was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/batches$/).length, 0, "a manufacture date after India's today SENT A WRITE");
      await typeAndLeave(made, "09/10/2026");
      await create.click();
      await stub.quiet();
      const sent = stub.writesTo(/api\/inventory\/batches$/);
      assert.equal(sent.length, 1, `India's today was refused or not sent: ${sent.length} writes`);
      assert.equal(JSON.parse(sent[0].body).manufactured_on, "2026-10-09");
    },
  },
  // While a lot is being created Cancel is held: a late answer must not act on a dialog the person has already left (a lot created behind a Cancel).
  {
    id: "stock-lot-cancel-is-held-while-the-lot-is-being-created",
    title: "Inventory > Locations > New lot: while a Create is out Cancel is held, and the dialog closes when the answer comes",
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("lot")(env);
      stub.route({ method: "POST", re: /api\/inventory\/batches$/, delay: 1800, reply: () => ok({ id: "b-1" }) });
      const dialog = lotDialog(page);
      await dialog.getByRole("button", { name: "Create", exact: true }).click();
      const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
      await until(async () => await cancel.isDisabled({ timeout: 500 }).catch(() => false), "Cancel to be held while the Create was out");
      await dialog.waitFor({ state: "detached", timeout: 6000 }).catch(() => { throw new Error("the dialog stayed open after the lot was created"); });
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/batches$/).length, 1, "expected exactly one lot to be sent");
    },
  },
  // The same for a godown, which sits on the same screen.
  {
    id: "stock-godown-cancel-is-held-while-the-godown-is-being-created",
    title: "Inventory > Locations > New godown: while a Create is out Cancel is held, and the dialog closes when the answer comes",
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("transfer")(env);
      stub.route({ method: "POST", re: /api\/inventory\/godowns$/, delay: 1800, reply: () => ok({ id: "g3" }) });
      await page.getByRole("button", { name: /Add godown/ }).first().click();
      const dialog = page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "New godown" }) });
      await dialog.waitFor();
      await dialog.locator("input").first().fill("Annexe");
      await dialog.getByRole("button", { name: "Create", exact: true }).click();
      const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
      await until(async () => await cancel.isDisabled({ timeout: 500 }).catch(() => false), "Cancel to be held while the Create was out");
      await dialog.waitFor({ state: "detached", timeout: 6000 }).catch(() => { throw new Error("the dialog stayed open after the godown was created"); });
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/godowns$/).length, 1, "expected exactly one godown to be sent");
    },
  },
  // The Move stock panel defaulted its date to today and let the person clear it: a blank date went to the server as "", which answered in pydantic's words. The date box is found by
  // the word above it here, so the previous product (which left it unnamed) fails on the behaviour and not on a name.
  {
    id: "stock-transfer-a-cleared-date-is-asked-for-and-nothing-is-sent",
    title: "Inventory > Locations > Move stock: with the date cleared the panel asks for it in a sentence and sends nothing, and the sentence goes when a date is typed",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("transfer")(env);
      await typeAndLeave(transferDateBox(page), "");
      await page.getByRole("button", { name: "Move stock", exact: true }).click();
      await shownInTheDialog(page, "Date: enter the date the stock moved.", "a cleared date was not asked for in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/transfer$/).length, 0, "a cleared date SENT A WRITE");
      await typeAndLeave(transferDateBox(page), "05/10/2026");
      await page.waitForTimeout(300);
      assert.equal(await page.getByText("Date: enter the date the stock moved.").count(), 0, "the sentence stayed on the panel after a date was typed");
    },
  },
  // A date that is not a day is refused in its own sentence once a Move was tried, and the sentence goes the moment the date is put right.
  {
    id: "stock-transfer-an-unreadable-date-is-refused-and-the-sentence-goes-when-it-is-put-right",
    title: "Inventory > Locations > Move stock: an unreadable date is refused in a sentence and nothing is sent, and the sentence is withdrawn when the date is right",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("transfer")(env);
      await typeAndLeave(transferDateBox(page), "31/02/2026");
      await page.getByRole("button", { name: "Move stock", exact: true }).click();
      await shownInTheDialog(page, `Date: ${FEB_SENTENCE}`, "a date that is not a day was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/transfer$/).length, 0, "a date that is not a day SENT A WRITE");
      await typeAndLeave(transferDateBox(page), "05/10/2026");
      await page.waitForTimeout(300);
      assert.equal(await page.getByText(`Date: ${FEB_SENTENCE}`).count(), 0, "the refusal stayed on the panel after the date was put right");
    },
  },
  // A quantity the server cannot read ("5 kg", a comma in a wrong place) raised inside the service and came back as a generic failure naming nothing. A quantity grouped
  // properly ("1,500") is READ since POST-A-567 and is sent as the plain digits, because the server refuses a comma.
  {
    id: "stock-transfer-a-quantity-that-is-not-a-number-is-refused-and-nothing-is-sent",
    title: "Inventory > Locations > Move stock: a quantity that is not a number is refused in a sentence and nothing is sent, and a number, grouped or plain, is sent as plain digits",
    async run(env) {
      const { page, stub } = env;
      await openStockLocations("transfer")(env);
      const quantity = transferPanel(page).locator("input[inputmode=decimal]");
      await quantity.fill("15,00");
      await page.getByRole("button", { name: "Move stock", exact: true }).click();
      await shownInTheDialog(page, TRANSFER_QUANTITY_SENTENCE, "a quantity with a comma in a wrong place was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/inventory\/transfer$/).length, 0, "a quantity that is not a number SENT A WRITE");
      await quantity.fill("1,500");
      await page.getByRole("button", { name: "Move stock", exact: true }).click();
      await stub.quiet();
      const sent = stub.writesTo(/api\/inventory\/transfer$/);
      assert.equal(sent.length, 1, `expected one write, saw ${sent.length}`);
      assert.equal(JSON.parse(sent[0].body).quantity, "1500");
    },
  },
  // ── the sixteenth slice (6-11-2026) ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  // A date a BANK or a PORTAL printed has happened by the time it is recorded: an advance-tax instalment's paid-on date, the section 140A challan's deposit date, a Capital Gains Accounts
  // Scheme deposit, the IRP's acknowledgement day, the e-way bill's own date and the day Form 15CA was filed. A day after today in India is a typing mistake; none of the six boxes had any
  // bound, and five of the six reached a server that stored the day (the advance-tax instalment's paid date was already refused there). Each is refused in a sentence before anything is
  // sent, and the sentence goes when the date is right. A second table runs each at an hour when the browser's day is AHEAD of India's, because at the hour every other scenario is pinned to
  // the day is the same in all three zones and only that one can tell India's day from the browser's.
  //   stays : the form copies a date's sentence into its own error, where it stays until the next Save (the purchase bill editor does this for every one of its dates)
  ...[
    { id: "advance-tax-paid-on", name: "Income Tax > Advance tax: an instalment's paid-on date", open: openAdvanceTaxRegister, box: (p) => p.getByLabel("Instalment 1 paid on"), label: "Instalment 1 paid on",
      save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/income-tax\/advance-tax(\?|$)/, saidLive: true },
    { id: "self-assessment-deposit", name: "Income Tax > Advance tax > §140A challan: the day it was deposited", open: openSelfAssessmentChallan, box: (p) => p.locator("#sa-deposit-date"), label: "Deposited on",
      save: (p) => p.getByRole("button", { name: "Record challan" }), write: /api\/income-tax\/self-assessment$/ },
    { id: "cgas-deposit", name: "Income Tax > Capital gains > reinvestment claim: the CGAS deposit date", open: onAShortScreen(openReinvestmentClaim), box: (p) => p.getByLabel("CGAS deposit date"), label: "CGAS deposit date",
      save: (p) => p.getByRole("button", { name: "Record claim", exact: true }), write: /api\/income-tax\/capital-gains\/cg-1\/reinvestments$/ },
    { id: "irn-acknowledgement", name: "Invoice > Record IRN: the acknowledgement date", open: openRecordIrn, box: (p) => modalOf(p).locator('input[aria-label="Acknowledgement date"]'), label: "Acknowledgement date",
      save: (p) => modalOf(p).getByRole("button", { name: "Record IRN", exact: true }), write: /einvoice\/records\/ei-1\/irn-generated$/ },
    { id: "eway-bill-date", name: "Invoice > Record E-Way Bill: the bill's own date", open: openRecordEway, box: (p) => modalOf(p).locator('input[aria-label="EWB date"]'), label: "EWB date",
      save: (p) => modalOf(p).getByRole("button", { name: "Record E-Way Bill", exact: true }), write: /eway-bill\/records\/ew-1\/generated$/ },
    { id: "bill-form-15ca", name: "Purchases > bill editor (a payment to a non-resident): the day Form 15CA was filed", open: openBill15ca, box: (p) => p.locator("#bill-15ca-date"), label: "Form 15CA filed on",
      save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /purchase-bills\/$/, stays: true },
    // The seventeenth slice: the day goods came back and the day the bank took the tax (a challan).
    { id: "itc04-came-back", name: "Sales > Challans > FORM GST ITC-04: the day a lot came back", open: openItc04Lot, box: (p) => p.locator("#itc04-came-back-on"), label: "Came back on",
      save: (p) => p.getByRole("button", { name: "Record this lot", exact: true }), write: /sales-cycle\/challans\/ch-1\/returns$/ },
    { id: "goods-back", name: "Sales > Challans > Mark a whole challan back at once: the day the goods came back", open: openGoodsBack, box: (p) => p.getByLabel("Date the goods came back, challan JW/001"), label: "Date back, JW/001",
      save: (p) => p.getByRole("button", { name: "Record goods back", exact: true }), write: /api\/sales-cycle\/challans\/ch-1(\?|$)/ },
    { id: "firm-tds-challan", name: "TDS > Add Challan: the day on the challan", open: onAShortScreen(openTdsChallanForm), box: (p) => p.locator("#tds-challan-date"), label: "Challan date",
      save: (p) => p.locator("div.fixed").getByRole("button", { name: "Add", exact: true }), write: /tds-workspace\/challans$/ },
    { id: "client-tds-challan", name: "A client's TDS > Challans > New Challan: the day on the challan", open: openClientTdsChallan, box: (p) => p.locator("#tds-client-challan-date"), label: "Challan date",
      save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/tds-workspace\/challans$/ },
    // The eighteenth slice: the day customs issued a shipping bill (the invoice editor copies a date's sentence into its own error, as the bill editor does) and the day a foreign supplier's
    // no-PE declaration is dated.
    { id: "shipping-bill", name: "Sales > invoice editor (a zero-rated supply): the shipping bill date", open: openExportInvoice, box: (p) => p.locator("#inv-sb-date"), label: "Shipping bill date",
      save: (p) => p.getByRole("button", { name: "Save Draft" }), write: /sales-invoices\/$/, stays: true },
    { id: "vendor-no-pe-declaration", name: "Purchases > Vendors > Add Vendor: the no-PE declaration's date", open: openVendorDeclaration, box: (p) => p.locator("#no-pe-on"), label: "Declaration dated",
      save: (p) => vendorForm(p).getByRole("button", { name: "Add Vendor", exact: true }), write: /api\/vendors\/$/ },
  ].flatMap((f) => [{
    id: `${f.id}-a-date-after-today-is-refused`,
    title: `${f.name}: a date after today is refused in a sentence and nothing is sent${f.stays ? "" : ", and the sentence goes when the date is right"}`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      const said = `${f.label}: ${AFTER_TODAY_SENTENCE}`;
      await typeAndLeave(f.box(page), "15/10/2026");
      // The advance-tax page also draws a date's sentence live (it recomputes the estimate 400 ms after a date is left), so the sentence may already be on the page. Elsewhere Save's own
      // refusal is the one that ADDS to it; there (`saidLive`) Save's refusal takes the live line's place, because the page draws one sentence once (POST-A-395), so Save must leave it said.
      await stub.quiet();
      await page.waitForTimeout(700);
      const already = await page.getByText(said).count();
      await f.save(page).click();
      const needed = f.saidLive ? Math.max(already, 1) : already + 1;
      await until(async () => (await page.getByText(said).count()) >= needed, `${f.name}: Save did not say the date's sentence (it was on the page ${already} time(s) before)`, 5000);
      await shownInTheDialog(page, said, `${f.name}: a date after today was not refused in a sentence`);
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a date after today SENT A WRITE`);
      await typeAndLeave(f.box(page), "07/10/2026");
      // The sentence goes when the date is right. (The advance-tax page also shows a live compute error that clears with the next answer, so this polls for a few seconds
      // rather than looking once: a sentence copied into the form's error stays for ever, which is what this tells from.)
      if (!f.stays) await until(async () => (await page.getByText(said).count()) === 0, `${f.name}: the refusal to go once the date was put right`, 5000);
      await f.save(page).click();
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length >= 1, true, `${f.name}: the form did not save once the date was a day that has come`);
    },
  }, {
    // The bound is INDIA's day. At 12:00 UTC it is 8 October in India (and in Los Angeles) and 9 October on Kiritimati: the box there refuses 9 October, the browser's own today, and takes 8.
    id: `${f.id}-the-bound-is-the-indian-day`,
    title: `${f.name}: at an hour when the browser's day is ahead of India's, the day after India's today is refused and India's today is saved`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, context, stub } = env;
      await context.clock.setFixedTime(new Date(AHEAD_OF_INDIA));
      await f.open(env);
      await assertBrowserDay(page, AHEAD_OF_INDIA);
      await typeAndLeave(f.box(page), "09/10/2026");
      await f.save(page).click();
      await shownInTheDialog(page, `${f.label}: 09 Oct 2026 is after today's date in India, 08 Oct 2026.`, `${f.name}: the day after India's today was not refused (on Kiritimati it is the browser's own today)`);
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: the day after India's today SENT A WRITE`);
      await typeAndLeave(f.box(page), "08/10/2026");
      await f.save(page).click();
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length >= 1, true, `${f.name}: India's today was refused or not sent`);
    },
  }, {
    // INDIA'S DAY IS NOT UTC'S EITHER. At 19:00 UTC it is 00:30 on 9 October in India and 09:00 on Kiritimati and still 8 October in UTC and in Los Angeles: the box takes 9 October, India's own
    // today, in all three zones, and refuses 10 October. A bound taken from UTC's day or from a browser behind India refuses 9 October here, and the other two instants cannot tell.
    id: `${f.id}-india-has-moved-on-to-the-next-day`,
    title: `${f.name}: at an hour when India's day is ahead of UTC's and of Los Angeles', India's new day is saved and the day after it is refused`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, context, stub } = env;
      await context.clock.setFixedTime(new Date(INDIA_NEXT_DAY));
      await f.open(env);
      await assertBrowserDay(page, INDIA_NEXT_DAY);
      await typeAndLeave(f.box(page), "10/10/2026");
      await f.save(page).click();
      await shownInTheDialog(page, `${f.label}: 10 Oct 2026 is after today's date in India, 09 Oct 2026.`, `${f.name}: the day after India's new day was not refused`);
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: the day after India's new day SENT A WRITE`);
      await typeAndLeave(f.box(page), "09/10/2026");
      await f.save(page).click();
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length >= 1, true, `${f.name}: India's new day was refused or not sent (a bound taken from UTC's day, or from a browser behind India, refuses it)`);
    },
  }]),
  // The day an e-way bill is valid UPTO is a plan: it may run ahead of today, where its own date may not.
  {
    id: "eway-bill-valid-upto-may-run-ahead",
    title: "Invoice > Record E-Way Bill: the bill's date is today and it is valid upto a day ahead: nothing is refused and both days are sent",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openRecordEway(env);
      await typeAndLeave(modalOf(page).locator('input[aria-label="EWB date"]'), "08/10/2026");
      await typeAndLeave(modalOf(page).locator('input[aria-label="Valid upto"]'), "11/10/2026");
      await modalOf(page).getByRole("button", { name: "Record E-Way Bill", exact: true }).click();
      await stub.quiet();
      const sent = stub.writesTo(/eway-bill\/records\/ew-1\/generated$/);
      assert.equal(sent.length, 1, `expected one write, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      assert.equal(body.ewb_date, "2026-10-08", "today was refused or sent as another day");
      assert.equal(body.ewb_valid_upto, "2026-10-11", "a validity running ahead of today was refused or sent as another day");
    },
  },
  // What the server said to an EARLIER attempt is the form's error, and the next attempt clears it. The three income-tax forms say a date's sentence through the latch, and the error they
  // kept sat hidden under it and came back when the date was put right: a Save that was refused, then tried over a wrong date, then over a right one, must not show the first answer again.
  ...[
    { id: "advance-tax-save", name: "Income Tax > Advance tax: Save", open: openAdvanceTaxRegister, box: (p) => p.getByLabel("Instalment 1 paid on"), label: "Instalment 1 paid on",
      save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/income-tax\/advance-tax(\?|$)/ },
    { id: "self-assessment-challan", name: "Income Tax > Advance tax > §140A challan: Record challan", open: openSelfAssessmentChallan, box: (p) => p.locator("#sa-deposit-date"), label: "Deposited on",
      save: (p) => p.getByRole("button", { name: "Record challan" }), write: /api\/income-tax\/self-assessment$/ },
    { id: "reinvestment-claim", name: "Income Tax > Capital gains > reinvestment claim: Record claim", open: onAShortScreen(openReinvestmentClaim), box: (p) => p.getByLabel("CGAS deposit date"), label: "CGAS deposit date",
      save: (p) => p.getByRole("button", { name: "Record claim", exact: true }), write: /api\/income-tax\/capital-gains\/cg-1\/reinvestments$/ },
    // The seventeenth slice: the same four forms, whose date is REQUIRED, so the first press is made over a date that is right (`validFirst`) and the server refuses it.
    { id: "itc04-record-lot", name: "Sales > Challans > FORM GST ITC-04: Record this lot", open: openItc04Lot, box: (p) => p.locator("#itc04-came-back-on"), label: "Came back on", validFirst: "07/10/2026",
      save: (p) => p.getByRole("button", { name: "Record this lot", exact: true }), write: /sales-cycle\/challans\/ch-1\/returns$/ },
    { id: "goods-back-record", name: "Sales > Challans > Mark a whole challan back at once: Record goods back", open: openGoodsBack, box: (p) => p.getByLabel("Date the goods came back, challan JW/001"), label: "Date back, JW/001", validFirst: "07/10/2026",
      save: (p) => p.getByRole("button", { name: "Record goods back", exact: true }), write: /api\/sales-cycle\/challans\/ch-1(\?|$)/, method: "PATCH" },
    { id: "firm-tds-challan-add", name: "TDS > Add Challan: Add", open: onAShortScreen(openTdsChallanForm), box: (p) => p.locator("#tds-challan-date"), label: "Challan date", validFirst: "07/10/2026",
      save: (p) => p.locator("div.fixed").getByRole("button", { name: "Add", exact: true }), write: /tds-workspace\/challans$/ },
    { id: "client-tds-challan-save", name: "A client's TDS > Challans > New Challan: Save", open: openClientTdsChallan, box: (p) => p.locator("#tds-client-challan-date"), label: "Challan date", validFirst: "07/10/2026",
      save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/tds-workspace\/challans$/ },
    // The eighteenth slice: the supplier form (its date is optional, so the first press is made over a blank one, which the server refuses) and the recurring invoice template (its dates are PLANS, so a
    // day after today is no mistake: the wrong date is one that is not a day, and the right one a first day).
    { id: "vendor-save", name: "Purchases > Vendors > Add Vendor: Add Vendor", open: openVendorDeclaration, box: (p) => p.locator("#no-pe-on"), label: "Declaration dated",
      save: (p) => vendorForm(p).getByRole("button", { name: "Add Vendor", exact: true }), write: /api\/vendors\/$/ },
    { id: "recurring-invoice-save", name: "Sales > Recurring > New Template: Create template", open: openRecurringInvoiceTemplate, box: (p) => p.locator("#rec-inv-start"), label: "Start date",
      wrong: "31/02/2026", wrongSentence: `Start date: ${FEB_SENTENCE}`, goes: FEB_SENTENCE, right: "01/11/2026",
      save: (p) => p.getByRole("button", { name: "Create template", exact: true }), write: /api\/recurring-invoices$/ },
  ].map((f) => ({
    id: `${f.id}-the-answer-to-an-earlier-attempt-does-not-come-back`,
    title: `${f.name}: after a refusal, a wrong date and then a right one, the first answer is not shown again`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      // The wrong date, the sentence it is refused with, the text that must be gone once the date is right, and the right date: a day after today for a fact (the default), what a row says otherwise.
      const wrong = f.wrong ?? "15/10/2026";
      const wrongSentence = f.wrongSentence ?? `${f.label}: ${AFTER_TODAY_SENTENCE}`;
      const goes = f.goes ?? AFTER_TODAY_SENTENCE;
      const right = f.right ?? "07/10/2026";
      await f.open(env);
      if (f.validFirst) await typeAndLeave(f.box(page), f.validFirst);
      const EARLIER = "A stub refusal of the earlier attempt.";
      stub.route({ method: f.method ?? "POST", re: f.write, ...refuse(EARLIER, 422) });
      await f.save(page).click();
      await shownInTheDialog(page, EARLIER, `${f.name}: the first attempt's refusal was not shown`);
      await stub.quiet();
      const tried = stub.writesTo(f.write).length;
      assert.equal(tried, 1, `${f.name}: the first attempt should have sent one write, sent ${tried}`);
      await typeAndLeave(f.box(page), wrong);
      await f.save(page).click();
      await shownInTheDialog(page, wrongSentence, `${f.name}: the wrong date was not refused in a sentence`);
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, tried, `${f.name}: the wrong date SENT A WRITE`);
      await typeAndLeave(f.box(page), right);
      await until(async () => (await page.getByText(goes).count()) === 0, `${f.name}: the date's sentence to go once the date was put right`, 5000);
      assert.equal(await page.getByText(EARLIER).count(), 0, `${f.name}: the answer to the first attempt CAME BACK once the date was put right`);
    },
  })),
  // A sentence about a BLANK box is derived from the box and goes when something is typed (it was copied into the form's error, where it stayed): each of the four forms whose date is REQUIRED is
  // pressed over a blank date, says so beside its button and sends nothing, and the sentence is gone once a date is typed. (The editor table's `cleared` step runs after the latch is already on, so it
  // cannot tell a sentence that goes from one that never came.)
  ...[
    { id: "itc04-record-lot", name: "Sales > Challans > FORM GST ITC-04: Record this lot", open: openItc04Lot, box: (p) => p.locator("#itc04-came-back-on"),
      save: (p) => p.getByRole("button", { name: "Record this lot", exact: true }), write: /sales-cycle\/challans\/ch-1\/returns$/, blank: "Give the date the goods came back." },
    { id: "goods-back-record", name: "Sales > Challans > Mark a whole challan back at once: Record goods back", open: openGoodsBack, box: (p) => p.getByLabel("Date the goods came back, challan JW/001"),
      save: (p) => p.getByRole("button", { name: "Record goods back", exact: true }), write: /api\/sales-cycle\/challans\/ch-1(\?|$)/, blank: "Enter the date the goods on JW/001 came back." },
    { id: "firm-tds-challan-add", name: "TDS > Add Challan: Add", open: onAShortScreen(openTdsChallanForm), box: (p) => p.locator("#tds-challan-date"),
      save: (p) => p.locator("div.fixed").getByRole("button", { name: "Add", exact: true }), write: /tds-workspace\/challans$/, blank: "Challan date: enter the date on the challan." },
    { id: "client-tds-challan-save", name: "A client's TDS > Challans > New Challan: Save", open: openClientTdsChallan, box: (p) => p.locator("#tds-client-challan-date"),
      save: (p) => p.getByRole("button", { name: "Save", exact: true }), write: /api\/tds-workspace\/challans$/, blank: "Challan date: enter the date on the challan." },
    // The eighteenth slice: the recurring invoice template's first day is REQUIRED too, but a new template opens ON India's day, so the box is cleared first (`clear`).
    { id: "recurring-invoice-template", name: "Sales > Recurring > New Template: Create template", open: openRecurringInvoiceTemplate, box: (p) => p.locator("#rec-inv-start"), clear: true,
      save: (p) => p.getByRole("button", { name: "Create template", exact: true }), write: /api\/recurring-invoices$/, blank: "Start date: enter the date of the first invoice." },
  ].map((f) => ({
    id: `${f.id}-a-blank-date-is-asked-for-and-the-sentence-goes-when-one-is-typed`,
    title: `${f.name}: pressed over a blank date it says so beside the button and sends nothing, and the sentence goes once a date is typed`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await f.open(env);
      if (f.clear) await typeAndLeave(f.box(page), "");
      assert.equal(await page.getByText(f.blank).count(), 0, `${f.name}: the sentence about a blank date was on the page before anything was pressed`);
      await f.save(page).click();
      await shownInTheDialog(page, f.blank, `${f.name}: a blank date was not asked for`);
      await stub.quiet();
      assert.equal(stub.writesTo(f.write).length, 0, `${f.name}: a blank date SENT A WRITE`);
      await typeAndLeave(f.box(page), "07/10/2026");
      await until(async () => (await page.getByText(f.blank).count()) === 0, `${f.name}: the sentence about a blank date to go once a date was typed`, 5000);
    },
  })),
  // The lot form's other sentence about its boxes: a quantity that is not a number is said beside the button, nothing is sent, and the sentence goes when the quantity is right.
  {
    id: "itc04-a-quantity-that-is-not-a-quantity-is-asked-for-and-the-sentence-goes-when-it-is-right",
    title: "Sales > Challans > FORM GST ITC-04: a quantity that is not a number is refused in a sentence and nothing is sent, and the sentence goes once it is right",
    async run(env) {
      const { page, stub } = env;
      await openItc04Lot(env);
      const SENTENCE = "The quantity returned is not a quantity (up to three decimals).";
      const quantity = page.locator("label:has-text('Quantity returned') input").first();
      await typeAndLeave(page.locator("#itc04-came-back-on"), "07/10/2026");
      await quantity.fill("1,5");
      await page.getByRole("button", { name: "Record this lot", exact: true }).click();
      await shownInTheDialog(page, SENTENCE, "a quantity with a comma was not refused in a sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/sales-cycle\/challans\/ch-1\/returns$/).length, 0, "a quantity that is not a number SENT A WRITE");
      await quantity.fill("2");
      await until(async () => (await page.getByText(SENTENCE).count()) === 0, "the quantity's sentence to go once the quantity was right", 5000);
      await page.getByRole("button", { name: "Record this lot", exact: true }).click();
      await stub.quiet();
      assert.equal(stub.writesTo(/sales-cycle\/challans\/ch-1\/returns$/).length, 1, "the lot was not recorded once the quantity was right");
    },
  },
  // A lot form opened AGAIN holds nothing of the last: not the server's answer, not the sentence about its boxes. (Closing and opening is one button: "Record a lot".)
  {
    id: "itc04-a-lot-form-opened-again-holds-none-of-the-last-answer-or-sentence",
    title: "Sales > Challans > FORM GST ITC-04: after a refusal and a close, the lot form opened again holds neither the server's answer nor the sentence about its boxes",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openItc04Lot(env);
      const REFUSAL = "A stub refusal of the lot.";
      const BLANK = "Give the date the goods came back.";
      const toggle = page.getByRole("button", { name: "Record a lot", exact: true });
      stub.route({ method: "POST", re: /sales-cycle\/challans\/ch-1\/returns$/, ...refuse(REFUSAL, 422) });
      await typeAndLeave(page.locator("#itc04-came-back-on"), "07/10/2026");
      await page.getByRole("button", { name: "Record this lot", exact: true }).click();
      await shownInTheDialog(page, REFUSAL, "the server's refusal of the lot was not shown beside the button");
      await toggle.click();
      await toggle.click();
      await page.getByText("Quantity returned", { exact: true }).waitFor();
      await until(async () => (await page.getByText(REFUSAL).count()) === 0, "the lot form opened again without the last refusal in it", 2000);
      // …and a sentence about its boxes (the form is blank again, so pressing says so) is gone after a close and an opening.
      await page.getByRole("button", { name: "Record this lot", exact: true }).click();
      await shownInTheDialog(page, BLANK, "a blank lot form was not asked for its date");
      await toggle.click();
      await toggle.click();
      await page.getByText("Quantity returned", { exact: true }).waitFor();
      await until(async () => (await page.getByText(BLANK).count()) === 0, "the lot form opened again without the last sentence about its boxes", 2000);
    },
  },
  // Recording a lot calls the tab's reload, which used to replace the whole tab with "Loading…" and unmount the panel: the success line, the year and window chosen and any other open lot form went with it, and
  // the person saw the list change without being told it had worked (POST-A-385). The tab now stays drawn after its first read, so the line the panel said is still there when the reload has landed.
  {
    id: "itc04-the-last-lot-recorded-keeps-the-panel-drawn-and-its-success-line-is-seen",
    title: "Sales > Challans > FORM GST ITC-04: after the last lot is recorded the tab reloads its lists WITHOUT replacing itself with Loading…, and the panel's \"Recorded. That was the last lot\" line is still on the screen",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      let tabReads = 0;
      stub.route({ method: "GET", re: /sales-cycle\/quotations/, reply: () => { tabReads += 1; return ok([]); } });
      await openItc04Lot(env);
      const SAID = "Recorded. That was the last lot";
      stub.route({ method: "POST", re: /sales-cycle\/challans\/ch-1\/returns$/, reply: () => ok({ id: "ret-1", challan_marked_received_back: true }) });
      await typeAndLeave(page.locator("#itc04-came-back-on"), "07/10/2026");
      const readsBefore = tabReads;
      await page.getByRole("button", { name: "Record this lot", exact: true }).click();
      await shownInTheDialog(page, SAID, "the panel did not say that the last lot was recorded");
      // The tab's reload has been asked for and has landed: it read its lists again, and nothing has been left loading.
      await until(() => tabReads > readsBefore, "the tab to reload its lists after the lot was recorded", 6000);
      await stub.quiet();
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(400);
      assert.equal(await page.getByText("Loading…").count(), 0, "the tab is still loading, or was replaced by Loading… and has not come back");
      assert.ok((await page.getByText(SAID).count()) >= 1, "the success line was lost when the tab reloaded: the panel was unmounted and the person was not told it worked");
    },
  },
  // A request that is out holds what would act on the form it belongs to: the firm dialog's Close and Cancel (a challan recorded after the dialog was closed looks like one that was cancelled)
  // and the ITC-04 panel's "Record a lot" (the panel's `saving` is for any line, and a form opened for another line meanwhile would be closed by this one's success).
  {
    id: "firm-tds-challan-close-and-cancel-are-held-while-add-is-out",
    title: "TDS > Add Challan: while Add is out the dialog cannot be left (Cancel is held, and its Close, Escape and a click outside do nothing), and it can be once the answer is a refusal",
    async run(env) {
      // The dialog is the shared one since POST-A-130's eighth step: its X is the shared dialog's own ("Close dialog"), which is not greyed
      // out but goes through the same close as Escape and the backdrop, and that close is held while Add is out. So the promise is driven
      // as what a person can DO, not as one button's attribute: nothing they press while the request is out leaves the dialog.
      const { page, stub } = env;
      const form = await openTdsChallanForm(env);
      await typeAndLeave(form.locator("#tds-challan-date"), "07/10/2026");
      stub.route({ method: "POST", re: /tds-workspace\/challans$/, delay: 1800, ...refuse("A stub refusal of the challan.", 422) });
      await form.getByRole("button", { name: "Add", exact: true }).click();
      const close = form.getByRole("button", { name: "Close dialog", exact: true });
      const cancel = form.getByRole("button", { name: "Cancel", exact: true });
      await until(async () => cancel.isDisabled({ timeout: 500 }).catch(() => false), "Cancel to be held while Add was out");
      await close.click();
      await page.keyboard.press("Escape");
      await page.mouse.click(12, 500);
      assert.equal(await form.count(), 1, "the dialog was left while Add was out");
      await shownInTheDialog(page, "A stub refusal of the challan.", "the refusal was not shown once the answer came");
      assert.equal(await cancel.isDisabled(), false, "Cancel stayed held after the answer");
      await close.click();
      await form.waitFor({ state: "detached" });
    },
  },
  {
    id: "itc04-record-a-lot-is-held-while-a-lot-is-out",
    title: "Sales > Challans > FORM GST ITC-04: while a lot is being recorded \"Record a lot\" is held, and live again once the answer is a refusal",
    async run(env) {
      const { page, stub } = env;
      await openItc04Lot(env);
      await typeAndLeave(page.locator("#itc04-came-back-on"), "07/10/2026");
      stub.route({ method: "POST", re: /sales-cycle\/challans\/ch-1\/returns$/, delay: 1800, ...refuse("A stub refusal of the lot.", 422) });
      await page.getByRole("button", { name: "Record this lot", exact: true }).click();
      const toggle = page.getByRole("button", { name: "Record a lot", exact: true });
      await until(async () => await toggle.isDisabled({ timeout: 500 }).catch(() => false), "\"Record a lot\" to be held while the lot was out");
      await shownInTheDialog(page, "A stub refusal of the lot.", "the refusal of the lot was not shown beside the button");
      assert.equal(await toggle.isDisabled(), false, "\"Record a lot\" stayed held after the answer");
    },
  },
  // The goods-back sentence is in the ROW of the challan it is about, beside its button (with many open challans the end of the block is out of sight of the button), the server's answer names
  // its challan (the server's sentence names none), and what was said is withdrawn when the tab is left.
  {
    id: "goods-back-the-sentence-is-in-the-row-it-is-about-and-leaves-with-the-tab",
    title: "Sales > Challans > Mark a whole challan back at once: a sentence is said in the row of its own challan, the server's answer names the challan, and both go when the tab is left",
    async run(env) {
      const { page, stub } = env;
      await openGoodsBackTwo(env);
      const BLANK_2 = "Enter the date the goods on JW/002 came back.";
      const REFUSAL = "A stub refusal of the goods back.";
      // A blank box in the SECOND row: said in that row, and not in the first.
      await goodsBackRow(page, "JW/002").getByRole("button", { name: "Record goods back", exact: true }).click();
      await until(async () => (await goodsBackRow(page, "JW/002").getByText(BLANK_2).count()) === 1, "the sentence about a blank box to be said in its own row", 5000);
      assert.equal(await goodsBackRow(page, "JW/001").getByText(/Enter the date the goods on/).count(), 0, "the sentence about the second challan's box was said in the first challan's row");
      // The server's refusal for the FIRST challan: said in the first row with its number, and not in the second.
      stub.route({ method: "PATCH", re: /api\/sales-cycle\/challans\/ch-1(\?|$)/, ...refuse(REFUSAL, 422) });
      await typeAndLeave(page.getByLabel("Date the goods came back, challan JW/001"), "07/10/2026");
      await goodsBackRow(page, "JW/001").getByRole("button", { name: "Record goods back", exact: true }).click();
      await until(async () => (await goodsBackRow(page, "JW/001").getByText(`JW/001: ${REFUSAL}`).count()) === 1, "the server's refusal to be said in its own row, with its challan's number", 5000);
      assert.equal(await goodsBackRow(page, "JW/002").getByText(REFUSAL).count(), 0, "the server's refusal for the first challan was said in the second challan's row");
      assert.equal(await page.getByText(BLANK_2).count(), 0, "the sentence about the second challan's box was still on the page after the first challan was tried");
      // Leaving the tab withdraws what was said.
      await page.getByRole("button", { name: "Sales Orders", exact: true }).click();
      await page.getByRole("button", { name: "Delivery Challans", exact: true }).click();
      await page.getByRole("button", { name: "Record goods back", exact: true }).first().waitFor();
      assert.equal(await page.getByText(REFUSAL).count(), 0, "the server's refusal was still said after the tab was left and come back to");
    },
  },
  // The day an IRP or an e-way bill portal printed is India's, and so is the day the dialog opens on: a browser that is already on the next day (a few hours ahead of India) must not open a box on a
  // date the box itself refuses. At 12:00 UTC it is 8 October in India and 9 October on Kiritimati; nothing is typed, and the day that is sent is India's.
  ...[
    { id: "irn-dialog", name: "Invoice > Record IRN", open: openRecordIrn, button: "Record IRN", write: /einvoice\/records\/ei-1\/irn-generated$/, key: "ack_date" },
    { id: "eway-bill-dialog", name: "Invoice > Record E-Way Bill", open: openRecordEway, button: "Record E-Way Bill", write: /eway-bill\/records\/ew-1\/generated$/, key: "ewb_date" },
  ].map((f) => ({
    id: `${f.id}-opens-on-the-indian-day`,
    title: `${f.name}: at an hour when the browser's day is ahead of India's the dialog opens on India's day and nothing is refused`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, context, stub } = env;
      await context.clock.setFixedTime(new Date(AHEAD_OF_INDIA));
      await f.open(env);
      await assertBrowserDay(page, AHEAD_OF_INDIA);
      await modalOf(page).getByRole("button", { name: f.button, exact: true }).click();
      await stub.quiet();
      const sent = stub.writesTo(f.write);
      assert.equal(sent.length, 1, `${f.name}: expected one write, saw ${sent.length}: the dialog opened on a day it refuses`);
      assert.equal(JSON.parse(sent[0].body)[f.key], "2026-10-08", `${f.name}: the dialog opened on another day than India's`);
    },
  })),
  // The newest answer is the one shown: a claim's delete that the server refuses is said over the sentence of a date that was refused a moment before (the date's sentence is only the answer to the
  // Record that was tried, and a delete is another action; the delete's refusal used to wait, hidden under it, until the date was put right).
  {
    id: "reinvestment-claim-a-refused-delete-is-said-over-an-earlier-date-sentence",
    title: "Income Tax > Capital gains > reinvestment claim: after a CGAS date after today was refused, the server's refusal of a Delete is said, and the date's sentence does not hide it",
    async run(env) {
      const { page, stub } = env;
      env.claims = [{
        id: "ri-0", section: "54F", heading: "Net consideration invested in a residential house", new_asset_description: "Flat 12, Greenfield Towers", allowed: true,
        exemption_paise: 10_00_000_00, amount_considered_paise: 10_00_000_00, deadline: "2028-05-10", within_time: true, working: [], gaps: [], caveats: [],
      }];
      await onAShortScreen(openReinvestmentClaim)(env);
      const DELETE_REFUSAL = "A stub refusal of the delete.";
      stub.route({ method: "DELETE", re: /api\/income-tax\/capital-gains\/cg-1\/reinvestments\/ri-0$/, ...refuse(DELETE_REFUSAL, 409) });
      const said = `CGAS deposit date: ${AFTER_TODAY_SENTENCE}`;
      await typeAndLeave(page.getByLabel("CGAS deposit date"), "15/10/2026");
      await page.getByRole("button", { name: "Record claim", exact: true }).click();
      await shownInTheDialog(page, said, "a CGAS date after today was not refused in a sentence");
      await page.getByRole("button", { name: "Delete this claim" }).click();
      await shownInTheDialog(page, DELETE_REFUSAL, "the server's refusal of the Delete was not said over the date's sentence");
      assert.equal(await page.getByText(said).count(), 0, "the date's sentence stayed on the page beside the refusal of the Delete");
    },
  },
  // ── the eighteenth slice (6-11-2026): the three boxes that write nothing ────────────────────────────────────────────────────────────────────────
  // The day a return was FURNISHED feeds the §234A working and is saved nowhere. It is a what-if as well as a fact (what would filing on a later day cost?), so it is not bounded by today. The
  // working is asked for a moment after the last keystroke; over a date that is not a day it is NOT asked and the working says so in the box's words, and the sentence goes with the date.
  {
    id: "advance-tax-return-furnished-on",
    title: "Income Tax > Advance tax > §234A/§234B working: the day the return was furnished is read by the one rule, a date that is not a day asks for no working, and the ISO day reaches it",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /api\/income-tax\/interest\/234ab$/, reply: () => ok(INTEREST_234AB) });
      await openAdvanceTaxRegister(env);
      // The box is on the tracker's Interest part (the screen shows one part at a time: Instalments, Interest, Self-assessment tax), so the
      // part is opened first, as a CA would (POST-A-757: the nightly walk of 19-12-2026 failed here and nowhere else).
      await page.getByRole("button", { name: "Interest", exact: true }).click();
      const box = page.locator("#at-furnished-on");
      await box.waitFor();
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      const asked = () => stub.writesTo(/interest\/234ab$/);
      await typeAndLeave(box, "15/1");
      assert.equal(await box.inputValue(), "15/01/2027", "15/1 in a box of FY 2026-27 is 15 January 2027");
      await typeAndLeave(box, "150326");
      assert.equal(await box.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      // The estimate alone has already asked the working once (with the return not yet furnished), so only a request that carries the day typed shows the box was read. It leaves a moment after the
      // last keystroke (a debounce), so it is waited FOR, not for the page to go quiet: "quiet" can be over before a request that has not been sent yet.
      await until(() => asked().some((w) => JSON.parse(w.body).return_furnished_on === "2026-03-15"), "the working to be asked for the day typed (15 March 2026)", 6000);
      await stub.quiet();
      const before = asked().length;
      // A date that is not a day.
      await typeAndLeave(box, "31/02/2026");
      assert.equal(await box.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
      await page.getByText(`Return furnished on: ${FEB_SENTENCE}`).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`the working did not say "Return furnished on: ${FEB_SENTENCE}" over a date that is not a day`);
      });
      await stub.quiet();
      assert.equal(asked().length, before, "the working was asked for over a date that is not a day");
      // Typed in full, the ISO day reaches the working and the sentence goes.
      await typeAndLeave(box, "15/07/2026");
      await until(() => asked().some((w) => JSON.parse(w.body).return_furnished_on === "2026-07-15"), "a working asked for the day typed");
      await until(async () => (await page.getByText(`Return furnished on: ${FEB_SENTENCE}`).count()) === 0, "the sentence to go once the date was right", 5000);
      // Cleared, the return is not yet furnished, which is a question of its own and is asked as null.
      await typeAndLeave(box, "");
      await until(() => asked().length > 0 && JSON.parse(asked().at(-1).body).return_furnished_on === null, "a working asked as not yet furnished");
    },
  },
  // The stock register's AS AT day is a filter that writes nothing: a day asks for the closing stock as at it (and the heading says so as a date, not as the ISO text), and a box that is not a day
  // is no filter, which the box says in words, so the register falls back to the CURRENT position and its heading says that.
  {
    id: "stock-register-as-at",
    title: "Inventory > Stock register: the as-at day is read by the one rule, the ISO day reaches the closing-stock read and is printed as a date, and a date that is not a day reads the current position",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      const asked = { summary: [], ledger: [] };
      await openStockRegisterReads(env, asked);
      const box = page.locator("#stock-as-at");
      await box.waitFor();
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      await typeAndLeave(box, "15/1");
      assert.equal(await box.inputValue(), "15/01/2027", "15/1 in a box of FY 2026-27 is 15 January 2027");
      await typeAndLeave(box, "150326");
      assert.equal(await box.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      await typeAndLeave(box, "15/07/2026");
      await until(() => asked.summary.some((s) => s.includes("as_of=2026-07-15")), "the closing-stock read for the day typed");
      await page.getByText("Closing value as at 15 Jul 2026").first().waitFor({ timeout: 5000 }).catch(() => {
        throw new Error("the heading did not print the as-at day as a date (\"Closing value as at 15 Jul 2026\")");
      });
      // A date that is not a day is refused at the box in words, and the register is the current position again, which the heading says.
      await typeAndLeave(box, "31/02/2026");
      assert.equal(await box.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
      const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
      assert.ok(alerts.includes(FEB_SENTENCE), `the box's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
      await page.getByText(/Total value/).first().waitFor({ timeout: 5000 }).catch(() => {
        throw new Error("over a date that is not a day the heading did not say it shows the current position (\"Total value\")");
      });
      assert.equal(await page.getByText(/Closing value as at/).count(), 0, "the heading still said \"Closing value as at\" over a date that is not a day");
      assert.ok(asked.summary.every((s) => /as_of=\d{4}-\d{2}-\d{2}(&|$)/.test(s)), `a closing-stock read was sent with a day that is not one: ${asked.summary.join(" | ")}`);
    },
  },
  // The ledger window is read each time a box changes. An answer to an EARLIER window that arrives after the answer to the window the boxes hold now must not be shown over it (the register above has had
  // the same guard for its as-at day since apex-bank-assets-inventory-06; the ledger's window had none, so the lines under the boxes could belong to another window than the boxes).
  {
    id: "stock-ledger-window-a-late-answer-to-an-earlier-window-is-not-shown",
    title: "Inventory > an item's movement ledger: a slow answer to an earlier window does not land over the window the boxes hold now",
    async run(env) {
      const { page, stub } = env;
      const line = (ref) => ({ id: `l-${ref}`, movement_date: "2026-08-02", movement_type: "purchase", reference_no: ref, quantity_delta: "5", unit_cost_paise: 25000, value_delta_paise: 125000,
        running_qty_units: "45", running_avg_cost_paise: 25000, running_value_paise: 1125000, balance_qty_units: "45", balance_value_paise: 1125000 });
      const answer = (ref) => ({ item: { id: "sc1", name: "Copier paper" }, lines: [line(ref)], opening: { qty_units: "40", value_paise: 1000000, as_at: "2026-06-30" },
        closing: { qty_units: "45", value_paise: 1125000, as_at: "2027-03-31" } });
      await openStockRegisterReads(env, { summary: [], ledger: [] });
      stub.route({ method: "GET", re: /api\/inventory\/items\/sc1\/ledger\?.*start_date=2026-07-01/, delay: 2000, reply: () => ok(answer("OLD-WINDOW")) });
      stub.route({ method: "GET", re: /api\/inventory\/items\/sc1\/ledger\?.*start_date=2026-08-01/, reply: () => ok(answer("NEW-WINDOW")) });
      await page.getByText("Copier paper").first().click();
      const from = page.getByLabel("Stock ledger from");
      await from.waitFor();
      // Two windows in quick succession, the first answered slowly (typeAndLeave would wait for the network to go quiet and so for the slow answer, which is the thing under test).
      for (const day of ["01/07/2026", "01/08/2026"]) {
        await from.fill("");
        await from.pressSequentially(day);
        await from.press("Tab");
      }
      await page.getByText("NEW-WINDOW").first().waitFor({ timeout: 5000 }).catch(() => { throw new Error("the answer to the window on the boxes was not shown"); });
      await page.waitForTimeout(2600);   // the slow answer to the first window lands now
      assert.equal(await page.getByText("OLD-WINDOW").count(), 0, "a slow answer to an earlier window was shown over the window the boxes hold now");
      assert.ok((await page.getByText("NEW-WINDOW").count()) >= 1, "the answer to the window on the boxes went away");
    },
  },
  // The practice's profitability screens can be asked for any two days (POST-A-427). The two boxes start blank on purpose: no day is guessed. Nothing is asked until both are a readable day, in order,
  // and the last no later than today in India; until then the screen says what is missing in place of the figures, and the figures of the window before are not left under the new window's name.
  {
    id: "profitability-custom-window",
    title: "Practice > Profitability > A range of days: the From and To days are read by the one rule, nothing is asked for a blank, unreadable, reversed or future window and the screen says why, and the ISO days reach all three reads",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page } = env;
      const asked = { profit: [], real: [], conc: [] };
      await openProfitability(env, asked);
      const all = () => asked.profit.length + asked.real.length + asked.conc.length;
      await until(() => asked.profit.length >= 1, "the first window (this month) to be read");
      assert.ok(asked.profit[0].includes("period=month"), `the screen did not open on this month: ${asked.profit[0]}`);
      await page.getByText("WINDOW month").first().waitFor({ timeout: 5000 });
      await page.getByLabel("Period").selectOption("custom");
      const from = page.locator("#profitability-from");
      const to = page.locator("#profitability-to");
      await from.waitFor();
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      assert.equal(await page.getByLabel("Profitability from").count(), 1, "the From box is not named to a screen reader");
      assert.equal(await page.getByLabel("Profitability to").count(), 1, "the To box is not named to a screen reader");
      assert.equal(await from.inputValue(), "", "the From box did not start blank: a day was guessed");
      assert.equal(await to.inputValue(), "", "the To box did not start blank: a day was guessed");
      await page.getByText("Choose the first and the last day of the window to see its figures.").waitFor({ timeout: 5000 }).catch(() => {
        throw new Error("a custom window with no days did not say what is missing");
      });
      assert.equal(await page.getByText("WINDOW month").count(), 0, "the window before was left under the new one's name");
      const reads = all();
      // A day that is not a day is no day: the box says so in its own sentence and the screen asks for the day, not for a window.
      await typeAndLeave(from, "31/02/2026");
      assert.equal(await from.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
      assert.ok((await page.locator("[role=alert]").allInnerTexts()).join(" | ").includes(FEB_SENTENCE), "the box's own sentence is missing");
      // Both boxes still hold no readable day, so the screen still asks for both: an unreadable text is no day, and nothing was asked.
      await page.getByText("Choose the first and the last day of the window to see its figures.").waitFor({ timeout: 5000 }).catch(() => {
        throw new Error("an unreadable From day was not treated as no day");
      });
      assert.equal(all(), reads, "a window with an unreadable day was asked for");
      await typeAndLeave(from, "150426");
      assert.equal(await from.inputValue(), "15/04/2026", "150426 is 15/04/2026");
      await page.getByText("Choose the last day of the window.").waitFor({ timeout: 5000 }).catch(() => { throw new Error("a window with only its first day did not say the last is missing"); });
      assert.equal(all(), reads, "a window with one day was asked for");
      // The last day before the first: refused in a sentence, not asked.
      await typeAndLeave(to, "01/04/2026");
      await page.getByText("The To day is before the From day").first().waitFor({ timeout: 5000 }).catch(() => { throw new Error("a window whose To day is before its From day did not say so"); });
      assert.equal(all(), reads, "a window in the wrong order was asked for");
      // After today in India (the clock is pinned at 8 October 2026): refused in a sentence, not asked.
      await typeAndLeave(to, "31/12/2026");
      await page.getByText("The To day is after today in India").first().waitFor({ timeout: 5000 }).catch(() => { throw new Error("a window ending after today did not say so"); });
      assert.equal(all(), reads, "a window ending after today was asked for");
      // Two days in order and none after today: all three reads are made for exactly those days and the screen shows the window it was answered for.
      await typeAndLeave(to, "30/09/2026");
      await until(() => [asked.profit, asked.real, asked.conc].every((a) => a.some((q) => q.includes("period=custom") && q.includes("date_from=2026-04-15") && q.includes("date_to=2026-09-30"))),
        "all three reads for the window 15 April to 30 September 2026");
      await page.getByText("WINDOW 2026-04-15 to 2026-09-30").first().waitFor({ timeout: 5000 }).catch(() => { throw new Error("the screen did not show the window it was answered for"); });
      assert.equal(await page.getByText("Choose the last day of the window.").count(), 0, "a sentence about a missing day stayed over a complete window");
      // The window can be one day, today.
      await typeAndLeave(from, "08/10/2026");
      await typeAndLeave(to, "08/10/2026");
      await until(() => asked.profit.some((q) => q.includes("date_from=2026-10-08") && q.includes("date_to=2026-10-08")), "the read for a window of one day, today");
      // Back to a running window FROM A WINDOW THAT IS STOPPED (so a sentence is on the screen): the boxes and the sentence go and the month is read again.
      await typeAndLeave(to, "01/10/2026");
      await page.getByText("The To day is before the From day").first().waitFor({ timeout: 5000 }).catch(() => { throw new Error("a window whose To day is before its From day did not say so"); });
      const before = asked.profit.length;
      await page.getByLabel("Period").selectOption("month");
      await until(() => asked.profit.length > before && asked.profit[asked.profit.length - 1].includes("period=month"), "this month to be read again");
      assert.equal(await page.locator("#profitability-from").count(), 0, "the boxes stayed after the window was changed back");
      assert.equal(await page.getByText("The To day is").count(), 0, "a sentence about the days stayed after the window was changed back");
    },
  },
  // The window is read each time a box changes. An answer to an EARLIER window that arrives after the answer to the window the boxes hold now must not be shown over it.
  {
    id: "profitability-custom-window-a-late-answer-to-an-earlier-window-is-not-shown",
    title: "Practice > Profitability: a slow answer to an earlier custom window does not land over the window the boxes hold now",
    async run(env) {
      const { page, stub } = env;
      const asked = { profit: [], real: [], conc: [] };
      await openProfitability(env, asked);
      stub.route({ method: "GET", re: /api\/analytics\/profitability\?.*date_to=2026-09-30/, delay: 2000, reply: (req, body, url) => { asked.profit.push(url.search); return ok(profitabilityAnswer(`OLD-WINDOW ${url.searchParams.get("date_to")}`)); } });
      await page.getByLabel("Period").selectOption("custom");
      const from = page.locator("#profitability-from");
      const to = page.locator("#profitability-to");
      await from.waitFor();
      await typeAndLeave(from, "01/04/2026");
      // Two windows in quick succession, the first answered slowly (typeAndLeave would wait for the network to go quiet and so for the slow answer, which is the thing under test).
      for (const day of ["30/09/2026", "30/06/2026"]) {
        await to.fill("");
        await to.pressSequentially(day);
        await tabOut(to);
      }
      await page.getByText("WINDOW 2026-04-01 to 2026-06-30").first().waitFor({ timeout: 5000 }).catch(async () => {
        // What the boxes hold and what was asked, because this failed in one browser alone and "was not shown" could not say which half did.
        const seen = await page.evaluate(() => ({ focus: document.hasFocus(), on: document.activeElement?.id || document.activeElement?.tagName, main: (document.querySelector("main") ?? document.body).innerText.replace(/\s+/g, " ").slice(0, 700) }));
        throw new Error(`the answer to the window on the boxes was not shown: they hold ${await from.inputValue()} to ${await to.inputValue()}, and the windows asked for were ${asked.profit.join(" ")}. `
          + `The page has the keyboard: ${seen.focus}, on ${seen.on}. It says: ${seen.main}`);
      });
      await page.waitForTimeout(2600);   // the slow answer to the first window lands now
      assert.equal(await page.getByText("OLD-WINDOW").count(), 0, "a slow answer to an earlier window was shown over the window the boxes hold now");
      assert.ok(asked.profit.some((q) => q.includes("date_to=2026-09-30")), "the slow request to the earlier window was never sent, so the rule was not exercised");
      assert.ok((await page.getByText("WINDOW 2026-04-01 to 2026-06-30").count()) >= 1, "the answer to the window on the boxes went away");
    },
  },
  // The catalogue importer asks for the ONE day an opening-stock file is as of before it asks for the file. A blank box defaults to the client's financial-year start, so text that is not a date would have
  // dated every opening balance in the file to a day nobody chose: Continue refuses it in the box's words and goes no further, the sentence goes once a date is typed, and the day typed reaches the bulk request as ISO.
  {
    id: "catalogue-import-opening-stock-date",
    title: "Sales > invoice > Add Product/Service > Import: the day an opening-stock file is as of is read by the one rule, Continue refuses a date that is not a day in a sentence that goes with it, and the ISO day reaches the bulk request",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openCatalogue("import")(env);
      const box = page.locator("#catalogue-import-opening-date");
      const dialog = page.getByRole("dialog").last();
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      await typeAndLeave(box, "15/1");
      assert.equal(await box.inputValue(), "15/01/2027", "15/1 in a box of FY 2026-27 is 15 January 2027");
      await typeAndLeave(box, "150326");
      assert.equal(await box.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      await typeAndLeave(box, "31/02/2026");
      assert.equal(await box.getAttribute("aria-invalid"), "true", "31/02/2026 is not marked invalid");
      await dialog.getByRole("button", { name: "Continue", exact: true }).click();
      await shownInTheDialog(page, `Opening balance as of: ${FEB_SENTENCE}`, "Continue over a date that is not a day did not say so in a sentence");
      assert.equal(await page.locator('input[aria-label="CSV or Excel file to import"]').count(), 0, "Continue went on to the file over a date that is not a day");
      await typeAndLeave(box, "01/04/2026");
      await until(async () => (await page.getByText(`Opening balance as of: ${FEB_SENTENCE}`).count()) === 0, "the sentence to go once the date was right", 5000);
      await dialog.getByRole("button", { name: "Continue", exact: true }).click();
      // The importer reads the file's columns by the KEYS of its own template (`name,kind,opening_qty,opening_cost`, lower-cased), so an opening quantity and value are read only under those.
      await page.locator('input[aria-label="CSV or Excel file to import"]').setInputFiles({
        name: "stock.csv", mimeType: "text/csv", buffer: Buffer.from("name,kind,opening_qty,opening_cost\nCopier paper,product,10,1000\n") });
      await page.getByRole("button", { name: /^Import \d+ rows?$/ }).click();
      await stub.quiet();
      const sent = stub.writesTo(/api\/service-catalogue\/bulk$/);
      assert.equal(sent.length, 1, `expected one bulk request, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      assert.equal(body.opening_balance_date, "2026-04-01", `opening_balance_date reached the server as ${JSON.stringify(body.opening_balance_date)}`);
      // …and the file was an opening-stock file: the row carries the quantity and value the date is for.
      const row = (body.services ?? [])[0];
      assert.equal(row?.opening_qty_units, 10, `the row did not carry its opening quantity: ${JSON.stringify(row)}`);
      assert.equal(row?.opening_cost_paise, 100000, `the row did not carry its opening value: ${JSON.stringify(row)}`);
    },
  },
  // An item's movement LEDGER has a window of two days. Its read carries the ISO days typed; a day that is not one is no bound (the box says so); and two days in the wrong order are not read, because
  // the server answered "No stock movements for this item in the selected range. Held 40 throughout…" for a range that cannot exist.
  {
    id: "stock-ledger-window",
    title: "Inventory > Stock register > an item's movement ledger: the From and To days are read by the one rule, the ISO days reach the read, and two days in the wrong order are refused in a sentence and not read",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      const asked = { summary: [], ledger: [] };
      await openStockRegisterReads(env, asked);
      await page.getByText("Copier paper").first().click();
      const from = page.getByLabel("Stock ledger from");
      const to = page.getByLabel("Stock ledger to");
      await from.waitFor();
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      assert.equal(await from.inputValue(), "01/04/2026", "the From box did not open on the first day of the financial year");
      assert.equal(await to.inputValue(), "31/03/2027", "the To box did not open on the last day of the financial year");
      await typeAndLeave(from, "15/1");
      assert.equal(await from.inputValue(), "15/01/2027", "15/1 in a box of FY 2026-27 is 15 January 2027");
      await typeAndLeave(from, "150326");
      assert.equal(await from.inputValue(), "15/03/2026", "150326 is 15/03/2026");
      for (const [box, label] of [[from, "Stock ledger from"], [to, "Stock ledger to"]]) {
        await typeAndLeave(box, "31/02/2026");
        assert.equal(await box.getAttribute("aria-invalid"), "true", `${label}: 31/02/2026 is not marked invalid`);
        const alerts = (await page.locator("[role=alert]").allInnerTexts()).join(" | ");
        assert.ok(alerts.includes(FEB_SENTENCE), `${label}: the box's own sentence is missing (alerts: ${alerts.slice(0, 200)})`);
        await typeAndLeave(box, box === from ? "01/04/2026" : "31/03/2027");
      }
      // Typed in full, the ISO days reach the read.
      await typeAndLeave(from, "01/07/2026");
      await typeAndLeave(to, "30/09/2026");
      await until(() => asked.ledger.some((s) => s.includes("start_date=2026-07-01") && s.includes("end_date=2026-09-30")), "the ledger read for the window typed");
      // Two days in the wrong order are refused in a sentence, and the read is not made for them. The From day stays where it is (1 July) and the To day is moved to before it, so no valid
      // window is passed on the way (moving the From day to 30 September while the To day was still 30 September would itself be a one-day window, and a read).
      await stub.quiet();
      const reads = asked.ledger.length;
      await typeAndLeave(to, "01/06/2026");
      await page.getByText("The To day is before the From day").first().waitFor({ timeout: 5000 }).catch(() => {
        throw new Error("a window whose To day is before its From day did not say so");
      });
      await page.waitForTimeout(500);
      assert.equal(asked.ledger.length, reads, `a window in the wrong order was read: ${asked.ledger.slice(reads).join(" | ")}`);
      assert.equal(await page.getByText(/No stock movements for this item in the selected range/).count(), 0, "a window in the wrong order was answered \"No stock movements…\"");
      assert.equal(await page.getByText(/Held .* throughout/).count(), 0, "a window in the wrong order was answered with a position \"held throughout\"");
      // Put in order again, the read is made for the window the boxes hold and the sentence goes.
      await typeAndLeave(to, "31/10/2026");
      await until(() => asked.ledger.slice(reads).some((s) => s.includes("start_date=2026-07-01") && s.includes("end_date=2026-10-31")), "the ledger read for the window put right");
      await until(async () => (await page.getByText("The To day is before the From day").count()) === 0, "the sentence to go once the window was in order", 5000);
    },
  },
  // What was typed into the shipping bill block while it was drawn and left behind when the supply type was changed back is in boxes nobody can see: none of it may be sent. The server refuses a
  // shipping bill date after today and a port code that is not six characters (the create model, 422), so a value from a box that is gone would refuse the Save for a field not on the screen; and
  // the invoice saves as the domestic invoice it now is. Found by the independent reads of the eighteenth slice: the date by the first, the number and the port code by the second.
  {
    id: "shipping-bill-a-future-date-left-behind-in-a-block-that-is-no-longer-drawn-is-not-sent",
    title: "Sales > invoice editor: a shipping bill number, a date after today and a five-character port code typed while the block was drawn, then the supply changed back to Taxable, are not sent from the boxes that are gone, and the draft saves",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openExportInvoice(env);
      const box = page.locator("#inv-sb-date");
      const number = page.locator("#inv-sb-no");
      const port = page.locator("#inv-port-code");
      await number.fill("SB-0042");
      await typeAndLeave(box, "15/10/2026");
      await port.fill("INMAA");   // five characters: the port code is six
      // While the block is drawn the date is refused (the bound-by-today scenarios drive that); here all three are left behind.
      await page.locator("#inv-supply-type").selectOption("taxable");
      await until(async () => (await box.count()) === 0, "the shipping bill block to go once the supply was no longer an export", 5000);
      // Put back, the block is drawn again over what the person typed: it is still there to be seen, judged and put right.
      await page.locator("#inv-supply-type").selectOption("zero_rated");
      await box.waitFor({ timeout: 5000 });
      assert.equal(await box.inputValue(), "15/10/2026", "the date typed before the block went was lost when the block came back");
      assert.equal(await number.inputValue(), "SB-0042", "the number typed before the block went was lost when the block came back");
      assert.equal(await port.inputValue(), "INMAA", "the port code typed before the block went was lost when the block came back");
      // ...and gone again, which is how the Save finds it.
      await page.locator("#inv-supply-type").selectOption("taxable");
      await until(async () => (await box.count()) === 0, "the shipping bill block to go the second time", 5000);
      await page.getByRole("button", { name: "Save Draft" }).click();
      await until(() => stub.writesTo(/sales-invoices\/$/).length >= 1, "the draft to be sent over a hidden shipping bill block (a value from a box nobody can see refused the Save)", 6000);
      await stub.quiet();
      const sent = stub.writesTo(/sales-invoices\/$/);
      assert.equal(sent.length, 1, `expected one draft, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      for (const key of ["shipping_bill_no", "shipping_bill_date", "port_code"]) {
        assert.equal(key in body, false, `${key} left behind in a hidden box was sent: ${JSON.stringify(body[key])}`);
      }
    },
  },
  // Opening the vendor that is ALREADY on the supplier form is a form opened afresh: neither the form's visibility nor the vendor's id changes, so the answer to the last press stayed on a form that had
  // been reset under it. Found by the independent read of the eighteenth slice.
  {
    id: "vendor-edit-opened-again-holds-none-of-the-last-answer",
    title: "Purchases > Vendors > Edit: a Save over a name taken out says so beside Save, and the same vendor opened again holds neither that sentence nor the empty name",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("vendors", [{ ...VENDOR }]);
      await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
      const step = (what, fn) => fn().catch((e) => { throw new Error(`${what}: ${String(e.message).replace(/\s*\n\s*/g, " | ").slice(0, 900)}`); });
      const edit = async (time) => {
        const actions = page.getByRole("button", { name: "Actions for Gamma Supplies" });
        // The row's menu is drawn under its button at a FIXED position, so a row at the foot of the screen (the form, when it is open, pushes the list down) has its menu below the window:
        // the row is brought to the middle of the window first, as a person would scroll to it.
        await step(`the row's actions button (${time} time)`, async () => {
          await actions.evaluate((el) => el.scrollIntoView({ block: "center" }));
          await actions.click({ timeout: 5000 });
        });
        await step(`the menu's Edit (${time} time)`, () => page.getByRole("button", { name: "Edit", exact: true }).click({ timeout: 5000 }));
      };
      await edit("first");
      const name = page.getByLabel("Name", { exact: true });
      await name.waitFor({ timeout: 8000 });
      assert.equal(await name.inputValue(), "Gamma Supplies", "Edit did not open the vendor's own record");
      await name.fill("");
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await shownInTheDialog(page, "Name is required", "a Save over a name taken out did not say so beside Save");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/vendors\//).length, 0, "a Save over a name taken out SENT A WRITE");
      // The same vendor again: the form is reset to the record, so the last press's sentence goes with the name that was taken out.
      await edit("second");
      await until(async () => (await name.inputValue()) === "Gamma Supplies", "the same vendor opened again to hold the record's name", 4000);
      await until(async () => (await page.getByText("Name is required").count()) === 0, "the last press's sentence to go when the same vendor was opened again", 4000);
    },
  },
  // A date on file is REPLACED and not emptied (POST-A-388). The four edit screens sent an emptied date as nothing (`date || undefined`, the bank account's as `null`), the PATCH routes read their body
  // with `exclude_none`, the stored date stayed, and the screen said it saved. Now pressing Save over a date taken out is refused in a sentence beside the button and sends nothing, text that is not a
  // day keeps the box's own sentence, the sentence goes once a corrected date is typed, and the corrected day is what reaches the server.
  ...[
    { id: "shipping-bill", name: "Sales > an issued export invoice > Edit: the shipping bill date", open: openIssuedExportInvoice, box: (p) => p.locator("#inv-sb-date"),
      save: "Save Changes", writes: /sales-invoices\/inv-9$/, key: "shipping_bill_date", onFile: "15/07/2026", sentence: "The shipping bill date on file can be corrected but not removed: enter the corrected date." },
    { id: "form-15ca", name: "Purchases > a draft bill from a payee under section 195 > Edit: the day Form 15CA was filed", open: openBillWith15caOnFile, box: (p) => p.locator("#bill-15ca-date"),
      save: "Save Changes", writes: /purchase-bills\/b9$/, key: "form_15ca_filed_on", onFile: "15/07/2026", sentence: "The Form 15CA date on file can be corrected but not removed: enter the corrected date." },
    { id: "no-pe-declaration", name: "Purchases > Vendors > Edit a non-resident supplier: the no-PE declaration's date", open: openVendorWithDeclarationOnFile, box: (p) => p.locator("#no-pe-on"),
      save: "Save Changes", writes: /api\/vendors\/v1$/, key: "no_pe_declaration_on", onFile: "15/07/2026",
      sentence: "The no-PE declaration date on file can be corrected but not removed: enter the corrected date, or untick the declaration if there is none." },
    { id: "bank-opening-date", name: "Bank > Accounts > Edit an account with no balance: the date the opening balance is as at", open: openBankAccountWithDateOnFile, box: (p) => p.locator("#bank-opening-date"),
      save: "Save Changes", writes: /api\/banking\/accounts\/ba-1$/, key: "opening_balance_date", onFile: "01/04/2026", sentence: "The opening balance date on file can be corrected but not removed: enter the corrected date." },
    // POST-A-399: the due date of an invoice and of a bill. Not evidence, but every document of the two kinds carries one, so the screen refuses to save over one that was emptied. The corrected day
    // is after the document's own date, which is the earliest the box accepts.
    { id: "invoice-due-date", name: "Sales > an issued invoice > Edit: the due date", open: openIssuedInvoiceWithDueDate, box: (p) => p.locator("#inv-due-date"),
      save: "Save Changes", writes: /sales-invoices\/inv-9$/, key: "due_date", onFile: "31/10/2026", corrected: "15/11/2026", correctedIso: "2026-11-15",
      sentence: "The due date on file can be corrected but not removed: enter the corrected date." },
    { id: "bill-due-date", name: "Purchases > a received bill > Edit: the due date", open: openReceivedBillWithDueDate, box: (p) => p.locator("#bill-due-date"),
      save: "Save Changes", writes: /purchase-bills\/b9$/, key: "due_date", onFile: "01/11/2026", corrected: "16/11/2026", correctedIso: "2026-11-16",
      sentence: "The due date on file can be corrected but not removed: enter the corrected date." },
  ].map((row) => ({
    id: `a-date-on-file-is-replaced-and-not-emptied-${row.id}`,
    title: `${row.name}: emptying the box and pressing Save is refused beside the button and sends nothing, text that is not a day keeps the box's own sentence, the sentence goes once a corrected date is typed, and the corrected day reaches the server as ISO`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await row.open(env);
      const box = row.box(page);
      const save = page.getByRole("button", { name: row.save, exact: true });
      assert.equal(await page.locator('input[type="date"]').count(), 0, "a native <input type=\"date\"> is on the screen");
      assert.equal(await box.inputValue(), row.onFile, "the box did not open on the date on file");
      // Taken out and Save pressed: said beside the button, in the box's words, and nothing is sent. A second press says it again and still sends nothing.
      await typeAndLeave(box, "");
      for (const press of ["first", "second"]) {
        await save.click();
        // On the screen when the press is answered, before anything is scrolled to it: the long editors draw it at the foot of the page, away from the toolbar's Save, and bring it into view.
        await until(async () => {
          const at = await page.getByText(row.sentence).first().boundingBox();
          const height = page.viewportSize()?.height ?? 0;
          return !!at && at.y >= 0 && at.y + at.height <= height;
        }, `the sentence to be inside the window when Save (${press} time) over a date taken out was pressed`, 4000);
        await shownInTheDialog(page, row.sentence, `pressing Save (${press} time) over a date taken out did not say so`);
        await stub.quiet();
        assert.equal(stub.writesTo(row.writes).length, 0, `a Save (${press} time) over a date taken out SENT A WRITE, and the screen would have said it saved`);
      }
      // Text that is not a day is the box's own sentence and not the removal sentence: the box says what it could not read.
      await typeAndLeave(box, "31/02/2026");
      await save.click();
      await shownInTheDialog(page, FEB_SENTENCE, "pressing Save over text that is not a day did not name the box's own sentence");
      assert.equal(await page.getByText(row.sentence).count(), 0, "the removal sentence was said over text that is not a day");
      await stub.quiet();
      assert.equal(stub.writesTo(row.writes).length, 0, "a Save over text that is not a day SENT A WRITE");
      // A corrected date: the sentence goes, and the day typed is what is sent.
      await typeAndLeave(box, row.corrected ?? "16/07/2026");
      await until(async () => (await page.getByText(row.sentence).count()) === 0, "the sentence to go once a corrected date was typed", 5000);
      await save.click();
      await until(() => stub.writesTo(row.writes).length >= 1, "the corrected date to be sent", 6000);
      await stub.quiet();
      const sent = stub.writesTo(row.writes);
      assert.equal(sent.length, 1, `expected one request for the corrected date, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      assert.equal(body[row.key], row.correctedIso ?? "2026-07-16", `${row.key} reached the server as ${JSON.stringify(body[row.key])}`);
    },
  })),
  // The date left alone is sent as it was: the rule does not stand in the way of an edit that keeps the date. All four screens, because the date on file is read from a different place on each (the
  // invoice editor's and the bill editor's snapshot, the supplier form's row, the bank modal's account), and a false refusal of an untouched edit would be the worst way for any of them to be wrong.
  ...[
    { id: "shipping-bill", name: "Sales > an issued export invoice > Edit", open: openIssuedExportInvoice, box: (p) => p.locator("#inv-sb-date"), save: "Save Changes", writes: /sales-invoices\/inv-9$/, key: "shipping_bill_date", onFileIso: "2026-07-15" },
    { id: "form-15ca", name: "Purchases > a draft bill from a payee under section 195 > Edit", open: openBillWith15caOnFile, box: (p) => p.locator("#bill-15ca-date"), save: "Save Changes", writes: /purchase-bills\/b9$/, key: "form_15ca_filed_on", onFileIso: "2026-07-15" },
    { id: "no-pe-declaration", name: "Purchases > Vendors > Edit a non-resident supplier", open: openVendorWithDeclarationOnFile, box: (p) => p.locator("#no-pe-on"), save: "Save Changes", writes: /api\/vendors\/v1$/, key: "no_pe_declaration_on", onFileIso: "2026-07-15" },
    { id: "bank-opening-date", name: "Bank > Accounts > Edit", open: openBankAccountWithDateOnFile, box: (p) => p.locator("#bank-opening-date"), save: "Save Changes", writes: /api\/banking\/accounts\/ba-1$/, key: "opening_balance_date", onFileIso: "2026-04-01" },
    { id: "invoice-due-date", name: "Sales > an issued invoice > Edit", open: openIssuedInvoiceWithDueDate, box: (p) => p.locator("#inv-due-date"), save: "Save Changes", writes: /sales-invoices\/inv-9$/, key: "due_date", onFileIso: "2026-10-31" },
    { id: "bill-due-date", name: "Purchases > a received bill > Edit", open: openReceivedBillWithDueDate, box: (p) => p.locator("#bill-due-date"), save: "Save Changes", writes: /purchase-bills\/b9$/, key: "due_date", onFileIso: "2026-11-01" },
  ].map((row) => ({
    id: `a-date-on-file-left-alone-is-sent-as-it-was-${row.id}`,
    title: `${row.name}: a Save that leaves the date on file alone sends that date, and the removal sentence is not said`,
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await row.open(env);
      await page.getByRole("button", { name: row.save, exact: true }).click();
      await until(() => stub.writesTo(row.writes).length >= 1, "the unchanged date to be sent", 6000);
      await stub.quiet();
      const sent = stub.writesTo(row.writes);
      assert.equal(sent.length, 1, `expected one request, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      assert.equal(body[row.key], row.onFileIso, `the date on file was not sent as it was: ${JSON.stringify(body[row.key])}`);
      assert.equal(await page.getByText(/on file can be corrected but not removed/).count(), 0, "the removal sentence was said over a date left alone");
    },
  })),
  // A form opened AGAIN holds none of the last press's sentence: the supplier form's layout effect clears the latch whenever a vendor is opened, and the sentence is a function of the date on file
  // and the box, so after Cancel and Edit the date is back in the box and nothing is said.
  {
    id: "a-date-on-file-the-supplier-form-opened-again-holds-none-of-the-last-sentence",
    title: "Purchases > Vendors > Edit a non-resident supplier: after a Save over the date taken out is refused, Cancel and Edit again open the form with the date back in the box and the sentence gone",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openVendorWithDeclarationOnFile(env);
      const sentence = "The no-PE declaration date on file can be corrected but not removed: enter the corrected date, or untick the declaration if there is none.";
      const box = page.locator("#no-pe-on");
      await typeAndLeave(box, "");
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await shownInTheDialog(page, sentence, "pressing Save over the declaration date taken out did not say so");
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await box.waitFor({ state: "detached", timeout: 5000 });
      const actions = page.getByRole("button", { name: "Actions for Gamma Supplies" });
      await actions.evaluate((el) => el.scrollIntoView({ block: "center" }));
      await actions.click({ timeout: 5000 });
      await page.getByRole("button", { name: "Edit", exact: true }).click({ timeout: 5000 });
      await box.waitFor({ timeout: 10000 });
      assert.equal(await box.inputValue(), "15/07/2026", "the form opened again did not hold the date on file");
      assert.equal(await page.getByText(sentence).count(), 0, "the form opened again still held the last press's sentence");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/vendors\/v1$/).length, 0, "a refused Save or a Cancel SENT A WRITE");
    },
  },
  // The way out the no-PE sentence promises: unticking the declaration is how a declaration that does not exist is withdrawn. The flag goes to the server as false, the date box is gone from the form
  // with the tick, and nothing is refused.
  {
    id: "a-date-on-file-unticking-the-declaration-is-the-way-out-and-is-sent",
    title: "Purchases > Vendors > Edit a non-resident supplier: unticking the no-PE declaration takes the date box away, nothing is refused, and the save sends the declaration as not on file",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openVendorWithDeclarationOnFile(env);
      await page.getByLabel("No-PE declaration on file").uncheck();
      await page.locator("#no-pe-on").waitFor({ state: "detached", timeout: 5000 });
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(() => stub.writesTo(/api\/vendors\/v1$/).length >= 1, "the save to be sent once the declaration was unticked", 6000);
      await stub.quiet();
      const sent = stub.writesTo(/api\/vendors\/v1$/);
      assert.equal(sent.length, 1, `expected one request, saw ${sent.length}`);
      const body = JSON.parse(sent[0].body);
      assert.equal(body.no_pe_declaration_on_file, false, `the declaration was not sent as withdrawn: ${JSON.stringify(body.no_pe_declaration_on_file)}`);
      assert.equal(await page.getByText(/on file can be corrected but not removed/).count(), 0, "the removal sentence was said over a declaration that was withdrawn");
    },
  },
  // With a balance typed and the date taken out, the older sentence (a balance needs the date it is as at) is the true one and is the only one said: two alerts would say it twice.
  {
    id: "a-date-on-file-the-bank-modal-says-the-balance-sentence-alone-when-a-balance-is-typed",
    title: "Bank > Accounts > Edit an account with no balance: the date taken out says the removal sentence, and once a balance is typed the same press says only that a balance needs its date, with no request",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      await openBankAccountWithDateOnFile(env);
      const removal = "The opening balance date on file can be corrected but not removed: enter the corrected date.";
      const balance = "An opening balance needs the date it is the balance as at";
      await typeAndLeave(page.locator("#bank-opening-date"), "");
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await shownInTheDialog(page, removal, "a zero-balance account's date taken out did not say so");
      await page.getByLabel("Opening Balance (₹)").fill("5000");
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await shownInTheDialog(page, balance, "a balance with no date was not told that it needs one");
      assert.equal(await page.getByText(removal).count(), 0, "both sentences were said at once");
      await stub.quiet();
      assert.equal(stub.writesTo(/api\/banking\/accounts\/ba-1$/).length, 0, "a Save over a balance with no date SENT A WRITE");
    },
  },
  // Marking a WHOLE challan back is a write that changes what the ITC-04 panel below it is derived from. The panel stays drawn through the tab's reload (POST-A-385), so it has to be told to read again:
  // the first version of that fix kept the panel drawn and stale, because the remount that used to re-read it was gone.
  {
    id: "itc04-marking-a-whole-challan-back-reads-the-panel-again",
    title: "Sales > Challans: after \"Record goods back\" on a whole job-work challan the ITC-04 panel under the list reads its statement again and no longer lists that challan's goods as outstanding",
    contexts: TZ_MATRIX,
    async run(env) {
      const { page, stub } = env;
      let marked = false;
      const outstanding = [{
        challan_id: "ch-1", challan_no: "JW/001", challan_date: "2026-06-01", job_worker: { name: "Gamma Works" }, goods_kind: "inputs",
        lines: [{ challan_line_id: "cl-1", description: "Steel sheet", uqc: "KGS", sent: "5", returned: "0", lost_or_wasted: "0", outstanding: "5", taxable_value_at_stake_paise: 100000 }],
        taxable_value_at_stake_paise: 100000,
        clock: { applies: true, due_back_by: "2027-06-01", days_remaining: 236, overdue: false, consequence: "", gaps: [] },
      }];
      stub.route({ method: "GET", re: /api\/customers/, reply: () => ok([{ id: "cu1", name: "Beta Stores" }]) });
      stub.route({ method: "GET", re: /sales-cycle\/vocabulary$/, reply: () => ok({
        quote_kinds: [], quote_statuses: [], order_statuses: [], challan_statuses: [], challan_reasons: [], goods_kinds: [],
        not_a_tax_invoice: "", no_tax_on_a_non_supply: "", job_work_exclusion: "", rule_55_5_steps: [], copies: [], itc_04: { decided: false, readings: [], refusal: "" },
      }) });
      stub.route({ method: "GET", re: /sales-cycle\/itc-04\?/, reply: () => ok({
        client_id: CLIENT_ID, financial_year: "2026-27", as_of: "2026-10-08",
        period: { decided: true, readings: [], refusal: "", preceding_year_aato_paise: null, verified: false },
        readings: [], selected_window: null, table_4: null, table_5a: null,
        table_5b: { derived: false, reason: "" }, table_5c: { derived: false, reason: "" },
        outstanding: marked ? [] : outstanding, gaps: [], nothing_is_filed: true, verified: false, ca_review_required: true,
      }) });
      stub.route({ method: "GET", re: /api\/sales-cycle\/challans\?/, reply: () => ok([{
        id: "ch-1", document_no: "JW/001", document_date: "2026-06-01", reason: "job_work", status: marked ? "received_back" : "issued", goods_kind: "inputs",
        received_back_on: marked ? "2026-10-07" : null, consignee_name: "Gamma Works", taxable_paise: 100000, total_paise: 100000,
        clock: { applies: true, statute: "CGST Act s.143", months: 12, sent_on: "2026-06-01", due_back_by: "2027-06-01", overdue: false, days_remaining: 236, consequence: "", gaps: [] },
      }]) });
      stub.route({ method: "PATCH", re: /api\/sales-cycle\/challans\/ch-1\?/, reply: () => { marked = true; return ok({ id: "ch-1", received_back_on: "2026-10-07", status: "received_back" }); } });
      await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Delivery Challans", exact: true }).click();
      await page.getByText("Steel sheet").first().waitFor({ timeout: 10000 });
      await typeAndLeave(page.getByLabel("Date the goods came back, challan JW/001"), "07/10/2026");
      await page.getByRole("button", { name: "Record goods back", exact: true }).click();
      await until(() => marked, "the whole challan to be marked back", 6000);
      await until(async () => (await page.getByText("Steel sheet").count()) === 0, "the ITC-04 panel to stop listing the goods of the challan that was marked back (it was not told to read again)", 8000);
    },
  },
];
