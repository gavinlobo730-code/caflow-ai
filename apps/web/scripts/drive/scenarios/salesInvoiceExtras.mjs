/**
 * What the sales batch of 23-12-2026 added to the invoice editor and beside it, clicked through: a charge that takes the tax of the line it goes with
 * (POST-B-199), the documents kept with an invoice (B-202), an unsent draft offered back (B-290), amounts in a currency without two decimals
 * (A-776), a price list through a customer group (B-205), late interest on debit notes (B-209) and the firm's own dated GST rates (B-200).
 */
import assert from "node:assert/strict";
import { pick, until, expectWrites } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID, CUSTOMER, ITEM } from "../fixtures.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "sales-extras";

const CREATE = /api\/sales-invoices\/$/;
const SOAP = { ...ITEM, id: "sc-soap", name: "Soap", description: "Soap", hsn_sac: "3401", unit: "NOS", gst_rate_bps: 500, default_rate_paise: 4_000, item_type: "goods" };
const line = (page, n, what) => page.getByLabel(`Line ${n} ${what}`, { exact: true });
const JPY = { code: "JPY", symbol: "¥", display_name: "Japanese Yen", minor_unit: 0, is_active: true };

async function newInvoice(env) {
  const { page, stub } = env;
  stub.setTable("customers", [CUSTOMER]);
  stub.setTable("service_catalogue", [ITEM, SOAP]);
  stub.route({ method: "GET", re: /api\/service-catalogue\/?\?/, reply: () => ok([ITEM, SOAP]) });
  stub.route({ method: "GET", re: /next-number/, reply: () => ok({ suggested_number: "INV-0007", series_head: "INV-" }) });
  stub.route({ method: "POST", re: CREATE, reply: () => ok({ id: "inv-new", invoice_no: "INV-0007" }) });
  await page.goto(env.at("/sales/invoices/new/edit/"), { waitUntil: "networkidle" });
  await page.waitForSelector('button[aria-label="Customer"]');
}
async function customerAndLine(page, item = "Consulting") {
  await pick(page, page.locator('button[aria-label="Customer"]'), CUSTOMER.name);
  await pick(page, line(page, 1, "product or service"), item);
}
const addCharge = (page) => page.getByRole("button", { name: "Add freight, packing or insurance" }).click();
const saveDraft = (page) => page.getByRole("button", { name: "Save Draft", exact: true }).first().click();
async function sentInvoice(stub) {
  await expectWrites(stub, CREATE, 1, "saving the invoice", "POST");
  return JSON.parse(stub.writesTo(CREATE, "POST")[0].body);
}

export const scenarios = [
  {
    id: "freight-takes-the-tax-of-the-one-line-there-is",
    title: "freight of 1,000 beside one 18% service: shown at 18%, no quantity, and sent as that line's code and rate",
    async run(env) {
      const { page, stub } = env;
      await newInvoice(env);
      await customerAndLine(page);
      await addCharge(page);
      await line(page, 2, "rate").fill("1000");
      assert.equal(await line(page, 2, "quantity").count(), 0, "a charge has no quantity of its own");
      await page.getByText("₹7,080.00").first().waitFor();
      await saveDraft(page);
      const [service, freight] = (await sentInvoice(stub)).lines;
      assert.deepEqual([service.charge_kind, service.hsn_sac, service.quantity], [undefined, "998313", 1]);
      assert.deepEqual([freight.charge_kind, freight.description, freight.hsn_sac, freight.gst_rate_percent ?? freight.gst_rate_bps, freight.quantity, freight.rate_paise, freight.service_catalogue_id ?? null],
        ["freight", "Freight", "998313", service.gst_rate_percent ?? service.gst_rate_bps, 1, 100_000, null]);
    },
  },
  {
    id: "freight-over-two-rates-asks-which-line",
    title: "with a 5% and an 18% line the save says which line the freight goes with has to be chosen, and sends what was chosen",
    async run(env) {
      const { page, stub } = env;
      await newInvoice(env);
      await customerAndLine(page);
      await page.getByRole("button", { name: "Add line", exact: true }).click();
      await pick(page, line(page, 2, "product or service"), "Soap");
      await addCharge(page);
      await line(page, 3, "rate").fill("500");
      await saveDraft(page);
      await page.getByText(/Say which line freight on line 3 goes with/).first().waitFor();
      await expectWrites(stub, CREATE, 0, "an undecided charge", "POST");
      await line(page, 3, "goes with").selectOption({ label: "Line 2: 3401, 5%" });
      await saveDraft(page);
      const freight = (await sentInvoice(stub)).lines[2];
      assert.deepEqual([freight.charge_kind, freight.hsn_sac], ["freight", "3401"]);
    },
  },
  {
    id: "documents-are-kept-by-link-and-by-file",
    title: "a link typed and not added stops the save; added, and with a file uploaded, both go with the invoice and the file by its id",
    async run(env) {
      const { page, stub } = env;
      await newInvoice(env);
      stub.route({ method: "POST", re: /api\/client-documents\/upload/, reply: () => ok({ document: { id: "doc-9" } }) });
      await customerAndLine(page);
      await page.getByLabel("Document name", { exact: true }).fill("Purchase order 44");
      await page.getByLabel("Document link", { exact: true }).fill("https://drive.example/po-44");
      await saveDraft(page);
      await page.getByText(/A document link is typed and not added/).waitFor();
      await expectWrites(stub, CREATE, 0, "a link not added", "POST");
      await page.getByRole("button", { name: "Add link" }).click();
      await page.getByLabel("File to keep with this invoice").setInputFiles({ name: "work-order.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 x") });
      await page.getByRole("button", { name: "Remove work-order.pdf" }).waitFor();
      await saveDraft(page);
      assert.deepEqual((await sentInvoice(stub)).attachments,
        [{ name: "Purchase order 44", url: "https://drive.example/po-44" }, { name: "work-order.pdf", document_id: "doc-9" }]);
    },
  },
  {
    id: "an-unsent-invoice-is-offered-back",
    title: "a reload over a typed invoice offers it; Restore brings back the customer, the lines and the charge; the save clears it",
    async run(env) {
      const { page, stub } = env;
      await newInvoice(env);
      await customerAndLine(page);
      await line(page, 1, "rate").fill("125000");
      await addCharge(page);
      await line(page, 2, "rate").fill("750");
      const kept = (n) => page.waitForFunction((want) => Object.keys(sessionStorage).filter((k) => k.startsWith("ps:draft:v1")).length === want, n, { timeout: 8000 });
      await kept(1);
      await page.waitForTimeout(1200);
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("Restore your unsaved sales invoice?").waitFor();
      assert.equal(await line(page, 1, "rate").inputValue(), "", "the draft was applied and not offered");
      await page.getByRole("button", { name: "Restore draft" }).click();
      assert.equal(await line(page, 1, "rate").inputValue(), "125000");
      assert.equal(await line(page, 2, "rate").inputValue(), "750");
      await page.locator('button[aria-label="Customer"]').getByText(CUSTOMER.name).waitFor();
      await until(async () => (await line(page, 1, "product or service").innerText()).includes("Consulting"), "the restored line's product");
      await saveDraft(page);
      const sent = await sentInvoice(stub);
      assert.deepEqual([sent.customer_id, sent.invoice_no, sent.lines.length, sent.lines[1].charge_kind], [CUSTOMER.id, "INV-0007", 2, "freight"]);
      await kept(0);
    },
  },
  {
    id: "a-yen-amount-is-sent-as-yen",
    title: "1,000 yen on an invoice is sent as 1,000 of its own unit, an amount with decimals is refused, and the catalogue's rupee rate is not put on it",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/currencies\/policy/, reply: () => ok({ active: true }) });
      stub.route({ method: "GET", re: /api\/currencies\?active_only/, reply: () => ok([JPY]) });
      await newInvoice(env);
      await page.getByLabel(/^Currency/).selectOption("JPY");
      await page.getByLabel(/^Exchange [Rr]ate/).fill("0.58");
      await customerAndLine(page);
      assert.equal(await line(page, 1, "rate").inputValue(), "", "5,000 rupees were put on a yen invoice as 5,000 yen");
      await page.getByText(/The catalogue's rate is in rupees/).waitFor();
      await line(page, 1, "rate").fill("1000.50");
      await saveDraft(page);
      await expectWrites(stub, CREATE, 0, "half a yen", "POST");
      await line(page, 1, "rate").fill("1000");
      await page.getByText(/1,180/).first().waitFor();
      await saveDraft(page);
      const sent = await sentInvoice(stub);
      assert.deepEqual([sent.currency, sent.lines[0].rate_paise], ["JPY", 1000]);
    },
  },
  {
    id: "a-group-shares-a-price-list",
    title: "Sales > Customers > Price lists: a group is created and given a list, a customer is put in it and shows the list it now uses",
    async run(env) {
      const { page, stub } = env;
      const groups = [];
      const member = { customer_id: CUSTOMER.id, customer_name: CUSTOMER.name, is_active: true, price_list_id: null, price_list_name: null, price_list_archived: false, customer_group_id: null, customer_group_name: null };
      stub.setTable("customers", [CUSTOMER]);
      stub.route({ method: "GET", re: /api\/price-lists\?/, reply: () => ok({ price_lists: [{ id: "pl-1", client_id: CLIENT_ID, name: "Dealer", description: null, is_active: true }] }) });
      stub.route({ method: "GET", re: /api\/price-lists\/customers\?/, reply: () => ok({ customers: [member] }) });
      stub.route({ method: "GET", re: /api\/price-lists\/groups\?/, reply: () => ok({ groups }) });
      stub.route({ method: "POST", re: /api\/price-lists\/groups$/, reply: (_r, body) => { groups.push({ id: "g-1", name: JSON.parse(body).name, price_list_id: null }); return ok(groups[0]); } });
      stub.route({ method: "PATCH", re: /api\/price-lists\/groups\/g-1$/, reply: (_r, body) => { groups[0].price_list_id = JSON.parse(body).price_list_id; return ok(groups[0]); } });
      stub.route({ method: "PUT", re: /api\/price-lists\/group-member$/, reply: (_r, body) => { member.customer_group_id = JSON.parse(body).customer_group_id; return ok({}); } });
      await page.goto(env.at("/sales/?tab=customers"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /^Price lists/ }).click();
      await page.getByLabel("New group", { exact: true }).fill("Dealers");
      await page.getByRole("button", { name: "Create group" }).click();
      await page.getByLabel("Price list for the group Dealers").selectOption({ label: "Dealer" });
      await page.getByLabel(`Group of ${CUSTOMER.name}`).selectOption({ label: "Dealers" });
      await page.getByText("1 customer", { exact: true }).waitFor();
      await until(async () => (await page.getByLabel(`Default price list for ${CUSTOMER.name}`).innerText()).includes("From the group: Dealer"), "the list the customer now uses");
    },
  },
  {
    id: "late-interest-goes-on-debit-notes",
    title: "Sales > Overdue Interest: choosing debit notes sends that choice, and the answer links to each draft note",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/late-interest\/preview\?/, reply: () => ok({
        as_of: "2026-10-08", convention: { statement: "Simple interest.", day_count: "stub", as_of: "2026-10-08" }, statutory_reading: null, caveats: [], gaps: [],
        totals: { interest_paise: 120_000, parties_with_interest: 1, parties_without_terms: 0, overdue_outstanding_paise: 5_000_000 },
        parties: [{ customer_id: CUSTOMER.id, customer_name: CUSTOMER.name, terms_set: true, terms: { rate_bps: 1800, grace_days: 0, basis: "simple" },
          overdue_outstanding_paise: 5_000_000, interest_paise: 120_000, documents: [] }] }) });
      stub.route({ method: "GET", re: /api\/late-interest\/terms\?/, reply: () => ok({ customers: [] }) });
      stub.route({ method: "POST", re: /api\/late-interest\/drafts$/, reply: () => ok({ as_of: "2026-10-08", not_drafted: [], failed: [], caveats: [],
        drafts: [{ document: "debit_note", id: "dn-7", number: "INT-DN-1", status: "draft", total_paise: 141_600, interest_paise: 120_000, gst_rate_bps: 1800, is_interstate: false, invoice_nos: ["INV-1"] }] }) });
      await page.goto(env.at("/sales/?tab=interest"), { waitUntil: "networkidle" });
      await page.getByLabel("a draft debit note against each late invoice").check();
      await page.getByRole("button", { name: "Prepare draft debit notes" }).click();
      await page.getByText("1 draft debit note prepared").waitFor();
      assert.equal(JSON.parse(stub.writesTo(/api\/late-interest\/drafts$/, "POST")[0].body).document, "debit_note");
      assert.match(await page.getByRole("link", { name: "Review draft" }).getAttribute("href"), /\/sales\/debit-notes\/dn-7\/edit/);
    },
  },
  {
    id: "a-recorded-rate-is-offered-and-not-applied",
    title: "an 18% line whose code the firm recorded at 5% from 22-09-2025 says so; the rate changes only when it is clicked",
    async run(env) {
      const { page, stub } = env;
      const asked = [];
      await newInvoice(env);
      stub.route({ method: "GET", re: /firm-hsn-rate-history\/resolve/, reply: (_r, _b, url) => { asked.push(url.searchParams.get("codes")); return ok({ codes: [{ hsn_code: "998313", rates: [{ id: "r1", gst_rate_pct: "5.00", effective_from: "2025-09-22", effective_to: null, notes: null }] }] }); } });
      await customerAndLine(page);
      await page.getByText(/your HSN library has 5% for 998313 from 22 Sept? 2025\. This line is at 18%/).waitFor();
      assert.deepEqual(asked, ["998313"]);
      assert.equal(await line(page, 1, "GST rate").inputValue(), "18");
      await page.getByRole("button", { name: "Use 5%" }).click();
      assert.equal(await line(page, 1, "GST rate").inputValue(), "5");
      await until(async () => (await page.getByText(/your HSN library has/).count()) === 0, "the hint going once the rate agrees");
    },
  },
  {
    id: "the-firm-records-a-rate-with-its-dates",
    title: "Settings > Firm HSN/SAC Library > the clock on a code: a rate is recorded from a day, with where it comes from",
    async run(env) {
      const { page, stub } = env;
      const held = [];
      stub.route({ method: "GET", re: /firm-hsn-library\/?(\?|$)/, reply: () => ok({ codes: [{ id: "lib-1", hsn_code: "3401", description: "Soap", hsn_type: "goods", gst_rate_pct: 18, is_active: true }], has_more: false, limit: 200, max_limit: 200 }) });
      stub.route({ method: "GET", re: /firm-hsn-rate-history\/?\?/, reply: () => ok(held) });
      stub.route({ method: "POST", re: /firm-hsn-rate-history\/$/, reply: (_r, body) => { held.push({ id: "r1", ...JSON.parse(body) }); return ok(held[0]); } });
      await page.goto(`${env.base}/settings/firm-hsn-library/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "GST rates for 3401 by date" }).click();
      const dialog = page.getByRole("dialog", { name: "GST rates for 3401" });
      await dialog.getByText("Nothing recorded yet").waitFor();
      await dialog.getByLabel("GST rate (%)").fill("5");
      await dialog.getByRole("button", { name: "Record rate" }).click();
      await dialog.getByText("Say whether the supply is taxable, exempt, nil rated or non-GST.").waitFor();
      await dialog.getByLabel("The supply is").selectOption("taxable");
      await dialog.getByRole("button", { name: "Record rate" }).click();
      await dialog.getByText("Give the day the rate began.").waitFor();
      await typeAndLeave(dialog.locator("#recorded-rate-from"), "22/09/2025");
      await dialog.getByLabel("Where it comes from").fill("Notification 9/2025-Central Tax (Rate)");
      await dialog.getByRole("button", { name: "Record rate" }).click();
      await dialog.getByText(/from 22 Sept? 2025/).waitFor();
      assert.deepEqual(JSON.parse(stub.writesTo(/firm-hsn-rate-history\/$/, "POST")[0].body),
        { firm_hsn_library_id: "lib-1", supply_type: "taxable", gst_rate_pct: 5, effective_from: "2025-09-22", effective_to: null, notes: "Notification 9/2025-Central Tax (Rate)" });
    },
  },
  {
    id: "a-credit-note-corrects-the-freight-and-uses-the-customers-list",
    title: "New credit note: the item's rate comes from the customer's price list, and a freight row is sent as freight",
    async run(env) {
      const { page, stub } = env;
      const NOTE = /api\/credit-notes\/$/;
      stub.setTable("customers", [CUSTOMER]);
      stub.setTable("service_catalogue", [ITEM]);
      stub.route({ method: "GET", re: /api\/price-lists\/resolve\?/, reply: () => ok({ rate_paise: 450_000, source: "price_list", price_list_id: "pl-1", price_list_name: "Dealer", note: "Rate from Dealer (the group Dealers)." }) });
      stub.route({ method: "POST", re: NOTE, reply: () => ok({ id: "cn-1", credit_note_no: "CN-1" }) });
      await page.goto(env.at("/sales/credit-notes/new/edit/"), { waitUntil: "networkidle" });
      await pick(page, page.locator('button[aria-label="Customer"]'), CUSTOMER.name);
      await pick(page, line(page, 1, "product or service"), "Consulting");
      await until(async () => (await line(page, 1, "rate").inputValue()) === "4500.00", "the price list's rate");
      await page.getByText("Rate from Dealer (the group Dealers).").waitFor();
      await addCharge(page);
      await line(page, 2, "rate").fill("200");
      await page.getByRole("button", { name: "Save Draft", exact: true }).first().click();
      // The freight of the invoice being corrected: its rate is asked for and not taken to be the other line's.
      await page.getByText("Choose the GST rate on line 2.").first().waitFor();
      assert.equal(stub.writesTo(NOTE, "POST").length, 0, "a note was sent with no rate on its freight");
      await line(page, 2, "GST rate").selectOption("18");
      await page.getByRole("button", { name: "Save Draft", exact: true }).first().click();
      await expectWrites(stub, NOTE, 1, "saving the note", "POST");
      const [, freight] = JSON.parse(stub.writesTo(NOTE, "POST")[0].body).lines;
      assert.deepEqual([freight.charge_kind, freight.description, freight.quantity, freight.rate_paise], ["freight", "Freight", 1, 20_000]);
    },
  },
];
