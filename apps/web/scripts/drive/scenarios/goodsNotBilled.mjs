/**
 * AN ORDER, ITS DELIVERIES AND THE SUPPLIER'S BILL ARE TIED TOGETHER, AND WHAT IS NOT BILLED IS OWED (POST-B-210), driven against a stand-in server.
 *
 *   1. a draft order is approved from its panel, by the button the server named;
 *   2. the bill for an order opens after what the server says to read first, and its line names the order line; "Not for the order" drops the name;
 *   3. a delivery against an order starts with what is still to come, and sends the order's line, what arrived and what was turned back;
 *   4. an objection in writing, and the bill a delivery nobody ordered came on, are recorded from the delivery's panel;
 *   5. at a period end a price typed for a delivery nobody ordered is sent as paise and worked out again before it can be recorded.
 */
import assert from "node:assert/strict";
import { expectWrites, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "goods-not-billed";

const VENDOR = { id: "v1", name: "Gamma Supplies" };
const ORDER = { id: "po-1", document_no: "PO/2026-27/0001", document_date: "2026-08-01", expected_date: null, status: "approved", total_paise: 500_000, vendor_id: "v1" };
const LINE = { order_line_id: "pol-1", description: "Steel rod", ordered_qty: "10.000", received_qty: "4.000", billed_qty: "0.000", unreceived_qty: "6.000", unbilled_qty: "10.000" };
const RECEIPT = { id: "grn-1", document_no: "GRN/2026-27/0001", received_on: "2026-09-20", status: "received", order_id: null, vendor_id: "v1", objection_raised_on: null, objection_removed_on: null,
  billed_on_bill_id: null };
const APPROVE = { status: "approved", label: "Approve", says: "It can then be received against and billed." };
const ORDER_AT = /purchase-cycle\/orders\/po-1\?/;
const RECEIPT_AT = /purchase-cycle\/receipts\/grn-1\?/;
const WORKING = /purchase-cycle\/received-not-billed\/working\?/;
const RECORD = /purchase-cycle\/received-not-billed\?/;

const NOT_SENT = { send_to: null, cannot_print: null, cannot_send: null, moves: [], sends: [] };

/** The Orders & Goods Receipts tab, with one order and one delivery on it. */
export async function atTheCycle(env, { status = "approved", moves = [], receipt = {}, sends = NOT_SENT } = {}) {
  const { page, stub } = env;
  const order = { ...ORDER, status };
  stub.route({ method: "GET", re: /purchase-cycle\/vocabulary/, reply: () => ok({ order_statuses: [], order_open_statuses: ["approved", "partially_received"], grn_statuses: [], posts_nothing: "An order posts nothing.",
    msmed_acceptance: "The days run from acceptance." }) });
  stub.route({ method: "GET", re: /\/api\/vendors/, reply: () => ok([VENDOR]) });
  stub.route({ method: "GET", re: /purchase-cycle\/orders\?/, reply: () => ok([order]) });
  stub.route({ method: "GET", re: /purchase-cycle\/receipts\?/, reply: () => ok([{ ...RECEIPT, ...receipt }]) });
  stub.route({ method: "GET", re: /purchase-cycle\/orders\/po-1\/position\?/, reply: () => ok({ order, moves, lines: [LINE], status_would_be: "partially_received", posts_nothing: "An order posts nothing." }) });
  stub.route({ method: "GET", re: /purchase-cycle\/orders\/po-1\/lines\?/, reply: () => ok([{ id: "pol-1", description: "Steel rod", hsn_sac: "7214", unit: "KGS", service_catalogue_id: "sc9" }]) });
  stub.route({ method: "GET", re: /purchase-cycle\/orders\/po-1\/sends\?/, reply: () => ok(sends) });
  stub.route({ method: "PATCH", re: ORDER_AT, reply: () => ok(order) });
  stub.route({ method: "PATCH", re: RECEIPT_AT, reply: () => ok(RECEIPT) });
  await page.goto(env.at("/purchases/?tab=purchase-cycle"), { waitUntil: "networkidle" });
}

/** The delivery's own panel, as `dates.mjs` opens it for the day of an objection. */
export async function openTheDelivery(env, more) {
  await atTheCycle(env, more);
  await env.page.getByRole("button", { name: "Goods Receipts", exact: true }).click();
  await env.page.getByRole("button", { name: RECEIPT.document_no }).click();
}

const ROW = (price) => ({ key: "grl-1", ordered: false, receipt_id: "grn-1", document_no: RECEIPT.document_no, vendor_name: VENDOR.name, description: "Loose bolts", unit: "KGS", received: "5", billed: "0",
  unbilled: "5", last_received_on: "2026-09-20", rate_paise: price, currency: "INR", exchange_rate: null, amount_paise: price === null ? 0 : price * 5, gap: price === null ? "Loose bolts: nobody ordered it, so type what one costs." : null,
  parts: price === null ? [] : [{ goes_to: "cost", says: "Cost", quantity: "5", value_paise: price * 5, blocked_tax_paise: 0, account_id: null }] });
const READ = (day, price, more = {}) => ({ as_at: day, taken_back_on: "2026-10-01", rows: [ROW(price)], total_paise: price === null ? 0 : price * 5, gaps: price === null ? ["Loose bolts has no price yet."] : [],
  notes: ["It is taken back the next day."], currencies: [], days: [], standing: null, changed: null, ledgers: [{ id: "a5", name: "Purchases", code: "5001" }], ...more });

/** The "Received, not billed" page, answering each day with a priced delivery so that there is a figure to record. */
export async function openNotBilled(env, price = 100_00) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: WORKING, reply: (req, body) => { const asked = JSON.parse(body); return ok(READ(asked.as_at, asked.answers[0]?.rate_paise ?? price)); } });
  stub.route({ method: "POST", re: RECORD, reply: (req, body) => { const asked = JSON.parse(body); return ok(READ(asked.as_at, asked.answers[0]?.rate_paise ?? price, { said: "It is recorded as owed.",
    standing: { total_paise: 60_00, run_no: 1, finished: true, made_at: null } })); } });
  await atTheCycle(env);
  await page.getByRole("button", { name: "Received, not billed", exact: true }).click();
  await page.getByText("Loose bolts").first().waitFor();
}

const sent = (stub, re, method) => JSON.parse(stub.writesTo(re, method).at(-1).body);
const SEED = { order: { id: "po-1", document_no: ORDER.document_no, currency: "INR" }, notes: ["Steel rod: 6 more was ordered and has not arrived, so it is not on this bill."],
  seed: { vendor_id: "v1", lines: [{ description: "Steel rod", hsn_sac: "7214", quantity: "4", unit: "KGS", rate_paise: 50_00, gst_rate_bps: 1800, is_service: false, service_catalogue_id: "sc9", expense_account_id: null,
    itc_eligible: true, blocked_credit_reason: null, cess_rate_bps: null, cess_specific_paise_per_unit: null, purchase_order_line_id: "pol-1" }] } };

async function openTheBill(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /purchase-cycle\/orders\/po-1\/bill-seed\?/, reply: () => ok(SEED) });
  stub.route({ method: "POST", re: /purchase-bills\/$/, reply: () => ok({ id: "b-1", bill_no: "S/77" }) });
  await atTheCycle(env);
  await page.getByRole("button", { name: ORDER.document_no }).click();
  await page.getByRole("button", { name: "Enter the supplier's bill" }).click();
  await page.getByText("6 more was ordered and has not arrived").waitFor();
  await page.getByRole("button", { name: "Open the bill" }).click();
  await page.waitForURL(/\/purchases\/bills\/new\/edit/);
  await until(async () => (await page.locator('input[aria-label="Line 1 quantity"]').inputValue().catch(() => "")) === "4", "the order's quantity in the bill's first line");
  await page.getByTestId("billed-order-lines").waitFor();
}

export const scenarios = [
  {
    id: "a-draft-order-is-approved-from-its-panel",
    title: "The order's panel offers what the server says may be done with it, and Approve sends that status once",
    async run(env) {
      const { page, stub } = env;
      await atTheCycle(env, { status: "draft", moves: [APPROVE] });
      await page.getByRole("button", { name: ORDER.document_no }).click();
      await page.getByRole("button", { name: "Approve", exact: true }).dblclick();
      await expectWrites(stub, ORDER_AT, 1, "the approval", "PATCH");
      assert.deepEqual(sent(stub, ORDER_AT, "PATCH"), { status: "approved" });
    },
  },
  {
    id: "the-bill-for-an-order-names-the-order-line",
    title: "Enter the supplier's bill: what to read first, then the bill with the order's line in it, saved with the line it bills",
    async run(env) {
      const { page, stub } = env;
      await openTheBill(env);
      await page.fill('input[placeholder="INV-001"]', "S/77");
      await page.getByRole("button", { name: "Save Draft" }).first().click();
      await expectWrites(stub, /purchase-bills\/$/, 1, "the bill", "POST");
      assert.equal(sent(stub, /purchase-bills\/$/, "POST").lines[0].purchase_order_line_id, "pol-1");
    },
  },
  {
    id: "a-line-can-stop-billing-the-order",
    title: "Not for the order: the bill is saved without the order's line",
    async run(env) {
      const { page, stub } = env;
      await openTheBill(env);
      await page.getByRole("button", { name: "Not for the order" }).click();
      assert.equal(await page.getByTestId("billed-order-lines").count(), 0);
      await page.fill('input[placeholder="INV-001"]', "S/77");
      await page.getByRole("button", { name: "Save Draft" }).first().click();
      await expectWrites(stub, /purchase-bills\/$/, 1, "the bill", "POST");
      assert.equal("purchase_order_line_id" in sent(stub, /purchase-bills\/$/, "POST").lines[0], false);
    },
  },
  {
    id: "a-delivery-against-an-order-starts-with-what-is-still-to-come",
    title: "Choosing the order fills the supplier and the lines still to come, and what was turned back is its own figure",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /purchase-cycle\/receipts$/, reply: () => ok({ id: "grn-2" }) });
      await atTheCycle(env);
      await page.getByRole("button", { name: "Goods Receipts", exact: true }).click();
      await page.getByRole("button", { name: "New", exact: true }).click();
      await page.locator("label:has-text('Against order') select").selectOption("po-1");
      await until(async () => (await page.getByLabel("Line 1 quantity", { exact: true }).inputValue()) === "6.000", "what the order still waits for");
      assert.equal(await page.locator("label:has-text('Supplier') select").first().inputValue(), "v1");
      await page.locator("label:has-text('Number') input").first().fill("GRN/2026-27/0002");
      await page.locator("#grn-received").fill("21/09/2026");
      await page.locator("#grn-received").blur();
      await page.getByLabel("Line 1 quantity turned back").fill("two");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText(/Line 1 quantity turned back/).waitFor();
      await page.getByLabel("Line 1 quantity turned back").fill("2");
      await page.getByLabel("Line 1 why it was turned back").fill("Bent");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await expectWrites(stub, /purchase-cycle\/receipts$/, 1, "the delivery", "POST");
      assert.deepEqual(sent(stub, /purchase-cycle\/receipts$/, "POST").lines, [{ description: "Steel rod", hsn_sac: "7214", quantity: 6, unit: "KGS", rejected_qty: 2, rejection_reason: "Bent",
        service_catalogue_id: "sc9", order_line_id: "pol-1" }]);
    },
  },
  {
    id: "the-bill-a-delivery-nobody-ordered-came-on",
    title: "A delivery nobody ordered is tied to its bill, and a refusal is said in the server's words with the bill still chosen",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("purchase_bills", [{ id: "b-9", client_id: env.clientId, bill_no: "S/90", our_reference: null, bill_date: "2026-09-25", vendor_id: "v1", vendors: { name: VENDOR.name } }]);
      stub.route({ method: "PUT", re: /receipts\/grn-1\/billed-on\?/, ...refuse("That bill is another supplier's.", 422) });
      await openTheDelivery(env);
      await page.getByRole("button", { name: "Bill this delivery came on" }).click();
      await page.keyboard.type("S/90");
      await page.locator("[role=listbox] [role=option]", { hasText: "S/90" }).first().click();
      await page.getByRole("button", { name: "Record the bill" }).click();
      await page.getByRole("alert").filter({ hasText: "That bill is another supplier's." }).waitFor();
      assert.deepEqual(sent(stub, /receipts\/grn-1\/billed-on\?/, "PUT"), { bill_id: "b-9" });
    },
  },
  {
    id: "an-entry-in-the-ledger-opens-its-own-day",
    title: "The run an entry names opens Received, not billed at the day it was recorded for",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: WORKING, reply: (req, body) => ok(READ(JSON.parse(body).as_at, 100_00, { days: [{ as_at: "2026-08-31", runs: ["run-2"] }, { as_at: "2026-07-31", runs: ["run-1"] }] })) });
      await page.goto(env.at("/purchases/?tab=purchase-cycle&doc=run-1"), { waitUntil: "networkidle" });
      await until(async () => (await page.locator("#gnb-as-at").inputValue().catch(() => "")) === "31/07/2026", "the day of the run");
      await page.getByText("Owed on 31 Jul 2026").waitFor();
    },
  },
  {
    id: "a-price-typed-is-worked-out-before-it-is-recorded",
    title: "Received, not billed: the price goes as paise, nothing can be recorded on a figure not yet worked out, and the server's sentence is shown",
    async run(env) {
      const { page, stub } = env;
      await openNotBilled(env);
      const price = page.getByLabel("Price of one Loose bolts, before GST (₹)");
      assert.equal(await price.inputValue(), "100.00");
      await price.fill("12");
      const record = page.getByRole("button", { name: /^Record / });
      assert.equal(await record.isDisabled(), true, "a figure that is not worked out yet can be recorded");
      await page.getByRole("button", { name: "Work it out again" }).click();
      await page.getByRole("button", { name: /^Record ₹60\.00 for / }).click();
      await expectWrites(stub, RECORD, 1, "the record", "POST");
      assert.deepEqual(sent(stub, RECORD, "POST").answers, [{ key: "grl-1", rate_paise: 1200, account_id: null }]);
      await page.getByRole("status").filter({ hasText: "It is recorded as owed." }).waitFor();
      await page.getByRole("button", { name: "Take it back" }).waitFor();
    },
  },
];
