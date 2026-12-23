/**
 * STOCK MOVED BETWEEN TWO GST REGISTRATIONS IS LISTED UNTIL ITS TAX INVOICE IS PREPARED (POST-B-221, migration 870). Inventory > Locations and
 * lots: a transfer that is a supply appears on the list after the move; the ways Rule 28 gives, what each asks for and what has to be true for it
 * are the server's; the draft goes with what the CA chose and is linked; a refusal is said in the server's words and leaves the form as it was.
 *
 * Its dates are the server's own days, so it has no zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "stock-transfer-invoice";

const MH = "27AAPFU0939F1ZV", KA = "29AAPFU0939F1ZR";
const BASES = [
  { code: "declared", label: "The value declared on the invoice", asks: "Value a unit", condition: "The receiving registration may take full input tax credit on these goods.", citation: "Rule 28(1), second proviso" },
  { code: "open_market", label: "Open market value", asks: "Open market value a unit", condition: null, citation: "Rule 28(1)(a)" },
  { code: "cost_110", label: "110% of cost", asks: null, condition: "Neither the open market value nor the value of like goods can be determined.", citation: "Rule 28(1)(c) with Rule 30" },
];
const row = (invoice = null) => ({ id: "sup-1", movement_date: "2026-10-05", item_name: "Silk saree", quantity: "10.000", unit: "PCS", cost_paise: 10_000_00,
  from_godown: "Bhiwandi", to_godown: "Hosur Road", from_gstin: MH, to_gstin: KA, hsn_sac: "50072010", gst_rate_bps: 500, invoice });
const listing = (rows) => ({ rows, owing: rows.filter((r) => !r.invoice).length, bases: BASES, not_listed: "Transfers made before this list existed are not on it.",
  what_issuing_does: "Issuing the invoice charges GST under the sending registration." });

async function open(env, state) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { inventory: ["read", "write"], accounting: state.may ?? ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([{ id: "sc1", name: "Silk saree", kind: "good", unit: "PCS", stock_qty_units: "100", avg_cost_paise: 1_000_00 }]) });
  stub.route({ method: "GET", re: /api\/inventory\/godowns\?/, reply: () => ok({ unallocated_means: "", godowns: [
    { id: "g1", name: "Bhiwandi", code: null, state_code: "27", gstin: MH, is_default: true, is_active: true },
    { id: "g2", name: "Hosur Road", code: null, state_code: "29", gstin: KA, is_default: false, is_active: true }] }) });
  stub.route({ method: "GET", re: /api\/inventory\/position-detail\?/, reply: () => ok({ rows: [{ service_catalogue_id: "sc1", item_name: "Silk saree", unit: "PCS",
    godown_id: "g1", godown_name: "Bhiwandi", batch_id: null, batch_no: null, qty_units: "100", value_paise: 1_00_000_00 }] }) });
  stub.route({ method: "GET", re: /api\/inventory\/expiry\?/, reply: () => ok({ bucket_order: [], bucket_labels: {}, buckets: {}, rows: [], notes: [] }) });
  stub.route({ method: "GET", re: /api\/inventory\/batches\?/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /api\/inventory\/transfer-preview\?/, reply: () => ok({ is_supply: true, reason: "These two godowns operate under different GST registrations." }) });
  stub.route({ method: "POST", re: /api\/inventory\/transfer$/, reply: () => { state.rows = [row()]; return ok({ ok: true, invoice_note_not_kept: null }); } });
  stub.route({ method: "GET", re: /api\/inventory\/transfer-supplies\?/, reply: () => ok(listing(state.rows)) });
  stub.route({ method: "POST", re: /api\/inventory\/transfer-supplies\/sup-1\/invoice$/, reply: (_q, body) => {
    state.sent = JSON.parse(body);
    state.rows = [row({ id: "inv-9", invoice_no: "DRAFT-9", status: "draft", taxable_amount_paise: 12_000_00, value_basis: state.sent.basis })];
    return ok({ invoice_id: "inv-9", invoice_no: "DRAFT-9", working: "" });
  } });
  await page.goto(env.at("/inventory/?tab=locations"), { waitUntil: "networkidle" });
}
const list = (page) => page.getByRole("region", { name: "Transfers that need a tax invoice" });

export const scenarios = [
  {
    id: "a-transfer-is-listed-and-its-draft-is-prepared",
    title: "a transfer between registrations is listed after the move, and its draft goes with the way and the value the CA chose",
    async run(env) {
      const { page } = env;
      const state = { rows: [] };
      await open(env, state);
      await page.getByText("Move stock between godowns").waitFor();
      assert.equal(await list(page).count(), 0, "an empty list is drawn");
      await page.locator("label:has-text('Item') select").first().selectOption("sc1");
      await page.locator("label:has-text('Quantity') input").first().fill("10");
      await page.getByRole("button", { name: "Move stock", exact: true }).click();
      await list(page).waitFor();
      const said = await list(page).innerText();
      assert.match(said, /1 without an invoice/);
      assert.match(said, new RegExp(`Bhiwandi \\(${MH}\\) to Hosur Road \\(${KA}\\)`));
      await list(page).getByRole("button", { name: /Prepare the invoice for Silk saree/ }).click();
      const form = page.getByRole("dialog");
      const prepare = form.getByRole("button", { name: "Prepare draft" });
      assert.equal(await prepare.isDisabled(), true, "a draft can be prepared before the way is chosen");
      await form.getByRole("radio", { name: /110% of cost/ }).check();
      assert.equal(await form.getByRole("textbox", { name: /a unit/ }).count(), 0, "a way that asks for nothing asks for an amount");
      await form.getByRole("radio", { name: /The value declared on the invoice/ }).check();
      await form.getByRole("checkbox", { name: /may take full input tax credit/ }).check();
      await form.getByRole("textbox", { name: /Value a unit/ }).fill("1,200");
      const day = form.getByRole("textbox", { name: "Invoice date" });
      await typeAndLeave(day, "31/02/2026");
      await prepare.click();
      assert.equal(state.sent, undefined, "a day that does not exist was sent");
      await typeAndLeave(day, "06/10/2026");
      await prepare.click();
      await form.waitFor({ state: "detached" });
      assert.deepEqual(state.sent, { client_id: state.sent.client_id, basis: "declared", confirmed: true, stated_paise: 1_200_00, gst_rate_bps: 500,
        income_account_id: null, invoice_date: "2026-10-06" });
      const link = list(page).getByRole("link", { name: "Draft invoice" });
      await link.waitFor();
      assert.match(await link.getAttribute("href"), /sales\/?\?tab=invoices&doc=inv-9$/);
      assert.match(await list(page).innerText(), /Each has its invoice[\s\S]*₹12,000\.00 before tax, not issued yet/);
    },
  },
  {
    id: "a-refusal-is-said-and-a-reader-has-no-button",
    title: "a draft the server refuses says why and keeps the form; a member who may only read sees the list and has nothing to press",
    async run(env) {
      const { page, stub } = env;
      const refused = "Open market value is open only where this is so.";
      await open(env, { rows: [row()] });
      stub.route({ method: "POST", re: /transfer-supplies\/sup-1\/invoice$/, status: 422, reply: () => ({ detail: refused }) });
      await list(page).getByRole("button", { name: /Prepare the invoice/ }).click();
      const form = page.getByRole("dialog");
      await form.getByRole("radio", { name: /Open market value/ }).check();
      await form.getByRole("textbox", { name: /Open market value a unit/ }).fill("abc");
      await form.getByRole("button", { name: "Prepare draft" }).click();
      await form.getByText(/enter an amount in rupees/).waitFor();
      await form.getByRole("textbox", { name: /Open market value a unit/ }).fill("1300.50");
      await form.getByRole("button", { name: "Prepare draft" }).click();
      await form.getByText(refused, { exact: true }).waitFor();
      assert.equal(await form.getByRole("textbox", { name: /Open market value a unit/ }).inputValue(), "1300.50");
      await form.getByRole("button", { name: "Cancel" }).click();
      await open(env, { rows: [row()], may: ["read"] });
      await until(async () => (await list(page).innerText()).includes("Invoice not prepared yet"), "a reader is told the invoice is owed");
      assert.equal(await list(page).getByRole("button").count(), 0);
    },
  },
];
