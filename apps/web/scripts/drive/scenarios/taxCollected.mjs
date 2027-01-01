/**
 * THE INCOME TAX AN INVOICE COLLECTS FROM ITS BUYER (TCS; POST-A-590), pressed: choosing what is sold asks the server with the amount payable and the buyer, shows its figure, adds it to
 * the Grand Total and sends the answer on save; a refusal is said in its own words and no total is shown that leaves the tax out; an issued invoice shows what it stored and changes
 * nothing. Then the quarter's statement of it (27EQ, Form 143) is computed on the TDS workspace in the words of a collection, and what its file asks about a buyer is kept on the
 * customer.
 */
import assert from "node:assert/strict";
import { invoiceDetail } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "tax-collected";

const LEFT_OUT = "Not from a Government, or from somebody buying for their own use (s.402(6)).";
const CHOICES = {
  kinds: [
    { kind: "scrap", label: "Scrap", rate_bps: 200, who_is_left_out: LEFT_OUT, reasons: ["B", "A"] },
    { kind: "motor_vehicle", label: "A motor vehicle above ₹10 lakh", rate_bps: 100, who_is_left_out: LEFT_OUT, reasons: ["A", "Z"] },
  ],
  reasons: [
    { reason: "B", label: "The buyer declared the goods go into manufacture or power, not trading" },
    { reason: "A", label: "The Assessing Officer certified a lower rate" },
    { reason: "Z", label: "A notification lowers the rate or takes it away" },
  ],
  not_offered_because: null,
};
const box = (page) => page.getByLabel("Collect income tax from the buyer (TCS)?");
const plain = async (at) => (await at.innerText()).replace(/\s+/g, " ");

async function open(env, status, over, preview) {
  const { page, stub } = env;
  const detail = { ...invoiceDetail(status, "inv-9"), invoice_date: "2026-12-10", ...over };
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok(detail) });
  stub.route({ method: "GET", re: /sales-invoices\/tcs-choices\?/, reply: () => ok(CHOICES) });
  const asked = [];
  stub.route({ method: "POST", re: /sales-invoices\/tcs-preview$/, ...preview(asked) });
  const saved = [];
  stub.route({ method: "PATCH", re: /sales-invoices\/inv-9$/, reply: (_req, body) => { saved.push(typeof body === "string" ? JSON.parse(body) : body); return ok(detail); } });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.getByText("Line items").first().waitFor();
  return { asked, saved };
}

/** What the server answers: 2% of what was payable, or nil under a declaration. */
const worksItOut = (asked) => ({
  reply: (_req, raw) => {
    const q = typeof raw === "string" ? JSON.parse(raw) : raw;
    asked.push(q);
    const nil = q.tcs.reason === "B";
    const tax = nil ? 0 : Math.floor(q.payable_paise / 50);
    return ok({
      tax_paise: tax, base_paise: q.payable_paise, rate_bps: nil ? 0 : 200, reason: q.tcs.reason, reason_label: null, notes: nil ? ["Keep the buyer's Form 127."] : [],
      who_is_left_out: LEFT_OUT, round_off_paise: 0, total_paise: q.payable_paise + tax,
    });
  },
});

const rupees = (paise) => `₹${(paise / 100).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

export const scenarios = [
  {
    id: "choosing-what-is-sold-adds-the-tax-and-saves-the-answer",
    title: "a sale of scrap shows the server's tax, adds it to the Grand Total, and is saved with what was chosen",
    async run(env) {
      const { page } = env;
      const { asked, saved } = await open(env, "draft", {}, worksItOut);
      assert.equal(await box(page).inputValue(), "");
      assert.equal(asked.length, 0, "an invoice that collects nothing asks for a tax");
      await box(page).selectOption("scrap");
      const block = page.locator("[data-tax-collected]");
      await until(async () => /2% on ₹/.test(await plain(block)), "the server's figure");
      const q = asked[asked.length - 1];
      assert.equal(q.tcs.kind, "scrap");
      assert.equal(q.invoice_date, "2026-12-10");
      assert.ok(q.customer_id && q.payable_paise > q.taxable_paise, JSON.stringify(q));
      assert.ok((await plain(block)).includes(rupees(Math.floor(q.payable_paise / 50))));
      assert.ok((await plain(block)).includes(LEFT_OUT));
      await until(async () => (await plain(page.locator("body"))).includes(`Grand Total ${rupees(q.payable_paise + Math.floor(q.payable_paise / 50))}`), "the total with the tax in it");

      await page.getByLabel("A different rate?").selectOption("B");
      await until(async () => (await plain(block)).includes("Keep the buyer's Form 127."), "the note on a declaration");
      assert.equal(await page.getByLabel("The rate it gives (%)").count(), 0, "a declaration states no rate");
      await page.getByRole("button", { name: /^Save( Draft| Changes)?$/i }).first().click();
      await until(async () => saved.length === 1, "the save");
      assert.deepEqual(saved[0].tcs, { kind: "scrap", part_paise: null, reason: "B", rate_bps: null, certificate_no: null });
    },
  },
  {
    id: "a-refusal-is-said-and-no-total-leaves-the-tax-out",
    title: "where the server cannot work the tax out its sentence is shown and the Grand Total is a dash; a box that cannot be read is not sent",
    async run(env) {
      const { page } = env;
      const { asked, saved } = await open(env, "draft", { tcs_kind: "scrap" }, () => refuse("Tax collected from a buyer outside India is not worked out here.", 422));
      const block = page.locator("[data-tax-collected]");
      await until(async () => (await plain(block)).includes("a buyer outside India is not worked out here"), "the server's sentence");
      assert.match(await plain(page.locator("body")), /Grand Total —/);
      await page.getByLabel("Only part of this invoice? (₹)").fill("half");
      await until(async () => /part of the invoice the tax is on/.test(await plain(block)), "the unreadable box");
      await page.getByRole("button", { name: /^Save( Draft| Changes)?$/i }).first().click();
      await page.getByText(/Enter the part of the invoice the tax is on in rupees/).nth(1).waitFor();
      assert.equal(saved.length, 0, "an unreadable box was saved");
      assert.equal(asked.length, 0);
    },
  },
  {
    id: "an-issued-invoice-shows-the-tax-it-collected",
    title: "an issued invoice shows the tax it stored and its total, asks nothing and lets nothing be changed",
    async run(env) {
      const { page } = env;
      const { asked } = await open(env, "issued", { tcs_kind: "scrap", tcs_rate_bps: 200, tcs_base_paise: 11_800_000, tcs_paise: 236_000, total_paise: 12_036_000 }, worksItOut);
      assert.equal(await box(page).isDisabled(), true);
      assert.ok((await plain(page.locator("[data-tax-collected]"))).includes("2% on ₹1,18,000.00 is ₹2,360.00"));
      assert.ok((await plain(page.locator("body"))).includes("Grand Total ₹1,20,360.00"));
      assert.equal(asked.length, 0);
    },
  },
  {
    id: "the-statement-of-tax-collected-speaks-of-buyers",
    title: "27EQ is computed from the sales invoices in the words of a collection, and a question about a buyer is kept on the customer",
    async run(env) {
      const { page, stub } = env;
      const Y = "2026-27";
      const statement = {
        form: "143", tan: "MUMA12345B", deductor_name: "Acme Traders Pvt Ltd", quarter_end_date: "2026-12-31", financial_year: Y, quarter: "Q3",
        total_tds_deducted_paise: 236_000, total_tds_deposited_paise: 236_000, deductee_count: 1, deductees: [], challans: [], validation_errors: [], challan_gaps: [], statutory_gaps: [],
        reconciliation: { matched: true, account_found: true, books_paise: 236_000, ledger_paise: 236_000, difference_paise: 0 },
      };
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "write", "compute", "approve"] } }) });
      stub.route({ method: "GET", re: /api\/tds-workspace\/returns\?/, reply: () => ok({ returns: [], has_more: false, limit: 200, max_limit: 200 }) });
      const built = [];
      stub.route({ method: "POST", re: /api\/tds\/27eq\/from-books$/, reply: (_req, raw) => { built.push(JSON.parse(raw)); return ok(statement); } });
      const person = { name: "Ravi Kulkarni", designation: "Partner", pan: "ABCPK1234L", address: "4 Lake View", city: "Pune", state: "Maharashtra", pincode: "411004",
                       email: "ravi@example.com", mobile: "9820022222", deductor_category: null };
      stub.route({ method: "GET", re: /api\/tds\/statement-file\?/, reply: () => ok({
        built: true, form: "143", asks_about_addresses: false, person, category_from_record: "F", categories: [], states: ["Maharashtra"], last_furnished: null, checked_as_far_as: "" }) });
      let answered = null;
      const file = { form: "143", stops: [], notes: [], asks: [], challans: 1, rows: 1, checked_as_far_as: "Checked against the published format.", filename: "143Q3.txt", text: "1^FH^TC1" };
      stub.route({ method: "POST", re: /api\/tds\/statement-file$/, reply: () => ok(answered ? file : {
        ...file, filename: null, text: null, stops: ["The statement asks a few things about Roadside Dealer that are not recorded. Answer them below."],
        asks: [{ customer_id: "cust-7", name: "Roadside Dealer", asks: ["status", "opts_out"], statuses: [{ code: 2, label: "Individual" }] }] }) });
      stub.route({ method: "PUT", re: /api\/tds\/statement-file\/customer$/, reply: (_req, raw) => { answered = JSON.parse(raw); return ok({ customer_id: "cust-7" }); } });

      await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Returns", exact: true }).click();
      await page.getByRole("heading", { name: "TDS Returns", exact: true }).waitFor();
      await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();
      await page.getByLabel("Return type", { exact: true }).last().selectOption("27EQ");
      await page.getByLabel("Quarter", { exact: true }).last().selectOption("Q3");
      await page.getByLabel("Financial year (for example 2025-26)", { exact: true }).fill(Y);
      await page.getByLabel("TAN (10 characters)", { exact: true }).fill("MUMA12345B");
      await page.getByLabel("Deductor name", { exact: true }).fill("Acme Traders Pvt Ltd");
      await page.getByLabel("Deductor PAN", { exact: true }).fill("AAACA1234A");
      await page.getByRole("button", { name: "Compute", exact: true }).click();
      await page.getByText("TCS collected", { exact: true }).waitFor({ timeout: 4000 });
      assert.equal(built.length, 1);
      assert.equal(await page.getByText("TDS deducted", { exact: true }).count(), 0, "a collection is called a deduction");
      const panel = page.getByRole("region", { name: "Statement file" });
      await panel.getByLabel("No", { exact: true }).check();
      await panel.getByRole("button", { name: "Prepare the file" }).click();
      const about = panel.getByRole("group", { name: "About Roadside Dealer" });
      await about.getByLabel("What kind of person are they?").selectOption("2");
      await about.getByLabel("Yes").check();
      await about.getByRole("button", { name: "Save for this customer" }).click();
      await panel.getByRole("button", { name: "Download 143Q3.txt" }).waitFor();
      assert.deepEqual({ customer_id: answered.customer_id, status: answered.status, opts_out: answered.opts_out }, { customer_id: "cust-7", status: 2, opts_out: true });
      assert.ok(!("vendor_id" in answered) && !("grossed_up" in answered), JSON.stringify(answered));
    },
  },
];
