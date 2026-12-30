/**
 * THE COST CENTRE OF A DOCUMENT'S LINE, OF FREIGHT, OF A BANK LINE AND OF AN EMPLOYEE (POST-A-965), driven against a stand-in server: chosen once for a whole document or line
 * by line, sent as chosen, kept when a template is saved again, named on the document, and said in words where the list cannot be read.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, pick, until } from "../kit.mjs";
import { ACCOUNTS, billRow, invoiceDetail, invoiceRow } from "../fixtures.mjs";
import { RECURRING_INVOICE, openBill, openEditRecurringBill, openEmployeeDrawer, openEmployeeForm, openInvoice, openNoteEditor, openRecurringInvoiceTemplate } from "./dates.mjs";

export const group = "document-centres";

const LIST = /\/api\/cost-centres\?/;
const CENTRES = [{ id: "cc-w", code: "W", name: "Works", is_active: true }, { id: "cc-s", code: "S", name: "Shop", is_active: true }, { id: "cc-o", code: "O", name: "Old depot", is_active: false }];
const EVERY = "Cost centre for every line";
const line = (n) => `Line ${n} cost centre`;
const withCentres = ({ stub }) => stub.route({ method: "GET", re: LIST, reply: () => ok({ cost_centres: CENTRES }) });
const sent = (stub, re, method = "POST") => JSON.parse(stub.writesTo(re, method)[0].body);
const centresOf = (body) => body.lines.map((l) => l.cost_centre_id ?? null);
const words = (select) => select.locator("option").allTextContents();

const NOTES = [
  { id: "sales-credit-note", path: "/sales/credit-notes/new/edit/", party: { label: "Customer", name: "Beta Stores" }, write: /\/api\/credit-notes\/$/ },
  { id: "sales-debit-note", path: "/sales/debit-notes/new/edit/", party: { label: "Customer", name: "Beta Stores" }, write: /\/api\/sales-debit-notes\/$/ },
  { id: "purchase-debit-note", path: "/purchases/debit-notes/new/edit/", party: { label: "Vendor", name: "Gamma Supplies" }, write: /\/api\/debit-notes\/$/ },
  { id: "purchase-credit-note", path: "/purchases/credit-notes/new/edit/", party: { label: "Vendor", name: "Gamma Supplies" }, write: /\/api\/purchase-credit-notes\/$/ },
];

const BANK_LINE = {
  id: "e-1", transaction_date: "2026-05-04", description: "NEFT SHOP RENT", reference_no: null, match_status: "unmatched", category: null, account_id: null, matched_entity_type: null,
  matched_entity_id: null, matched_document_no: null, posted_journal_id: null, transfer_pair_id: null, transfer_is_primary: null, payee_name: null, payee_type: null, payee_id: null,
  has_splits: false, entry_state: "needs_you", draft_source: null, draft_grade: null, draft_label: null, draft_reason: null, draft_account_id: null, draft_category: null,
  draft_entity_type: null, draft_entity_id: null, draft_rule_id: null, draft_gst_rate_bps: null, draft_is_interstate: false, draft_error: null, drafted_at: null, posted_by_rule_id: null,
  gst_allowed: false, attachments: [], splits: [], parsed: null, memo: null, memo_is_narration: false, cheque_returned_on: null, debit_paise: 1180000, credit_paise: 0, kind: "payment",
};
const COUNTS = { needs_you: 1, proposed: 0, ready: 0, covered: 0, passed: 0, set_aside: 0, to_do: 1, undrafted: 0, trusted_pending: 0, tds_decision_pending: 0 };

async function atTheBankLine(env, row) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/banking\/entries\/counts/, reply: () => ok(COUNTS) });
  stub.route({ method: "GET", re: /api\/banking\/entries\/e-1/, reply: () => ok({ ...row, suggestions: [], history: null, suggested_payee: null, transfer_candidate: null }) });
  stub.route({ method: "GET", re: /api\/banking\/entries\?/, reply: () => ok({ rows: [row], total: 1, ledger_order: [] }) });
  await page.goto(env.at("/bank/"), { waitUntil: "networkidle" });
  await page.locator("tr[data-row-clickable]").first().click();
  const dialog = page.getByRole("dialog").first();
  await dialog.waitFor();
  return dialog;
}

export const scenarios = [
  {
    id: "a-bill-takes-one-centre-for-every-line-and-then-a-line-its-own",
    title: "One choice puts every line of a bill under a centre, a line given its own says the lines differ, a retired centre is not offered, and each line is sent with its own",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      await openBill(env);
      await page.fill('input[aria-label="Line 1 rate"]', "1180");
      await page.getByRole("button", { name: "Add line", exact: true }).click();
      await pick(page, page.locator('button[aria-label="Line 2 product or service"]'), "Consulting");
      await page.fill('input[aria-label="Line 2 rate"]', "500");
      const every = page.getByLabel(EVERY);
      assert.deepEqual(await words(every), ["No cost centre", "Works", "Shop"], "a retired centre is offered, or one in use is not");
      await every.selectOption({ label: "Works" });
      assert.deepEqual([await page.getByLabel(line(1)).inputValue(), await page.getByLabel(line(2)).inputValue()], ["cc-w", "cc-w"]);
      await page.getByLabel(line(2)).selectOption({ label: "Shop" });
      assert.equal(await every.locator("option:checked").textContent(), "Different on the lines");
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, /purchase-bills\/$/, 1, "one bill saved");
      assert.deepEqual(centresOf(sent(stub, /purchase-bills\/$/)), ["cc-w", "cc-s"]);
    },
  },
  {
    id: "a-client-without-centres-is-asked-nothing",
    title: "Where a client keeps no cost centres a bill shows no box for one and sends none",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: LIST, reply: () => ok({ cost_centres: [] }) });
      await openBill(env);
      await page.fill('input[aria-label="Line 1 rate"]', "1180");
      assert.equal(await page.getByLabel(EVERY).count() + await page.getByLabel(line(1)).count(), 0);
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, /purchase-bills\/$/, 1, "one bill saved");
      assert.equal("cost_centre_id" in sent(stub, /purchase-bills\/$/).lines[0], false);
    },
  },
  {
    id: "an-invoice-line-is-sent-with-its-centre",
    title: "A centre chosen on an invoice's line is sent with that line",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      await openInvoice(env);
      await page.getByLabel(line(1)).selectOption({ label: "Shop" });
      assert.equal(await page.getByLabel(EVERY).inputValue(), "cc-s", "one line with a centre is every line");
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, /sales-invoices\/$/, 1, "one invoice saved");
      assert.deepEqual(centresOf(sent(stub, /sales-invoices\/$/)), ["cc-s"]);
    },
  },
  ...NOTES.map((n) => ({
    id: `a-${n.id}s-line-is-sent-with-its-centre`,
    title: `The centre chosen for a ${n.id.replaceAll("-", " ")} is sent with its line`,
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      await openNoteEditor(n)(env);
      await page.getByLabel(EVERY).selectOption({ label: "Works" });
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, n.write, 1, "one note saved");
      assert.deepEqual(centresOf(sent(stub, n.write)), ["cc-w"]);
    },
  })),
  {
    id: "a-recurring-bill-keeps-its-ledger-and-its-centre-when-it-is-saved-again",
    title: "A template's expense account and cost centre are shown when it is opened and are still there after a save that touched neither",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      const PUT = /api\/recurring-purchase-bills\/rb-1$/;
      const expense = ACCOUNTS.find((a) => a.account_type === "Expense");
      await openEditRecurringBill(env, { expense_account_id: expense.id, cost_centre_id: "cc-o" });
      await until(async () => (await page.getByLabel("Expense account for line 1").textContent()).includes(expense.account_name), "the template's ledger to be shown");
      assert.equal(await page.getByLabel(line(1)).locator("option:checked").textContent(), "Old depot (retired)", "the centre the template already has is not shown");
      await page.getByLabel("Name", { exact: true }).fill("Office rent, second floor");
      stub.forgetWrites();
      await page.getByRole("button", { name: /^Save/ }).last().click();
      await expectWrites(stub, PUT, 1, "one template saved", "PUT");
      const [kept] = sent(stub, PUT, "PUT").lines;
      assert.deepEqual([kept.expense_account_id, kept.cost_centre_id], [expense.id, "cc-o"]);
    },
  },
  {
    id: "a-recurring-invoices-line-is-sent-with-its-centre",
    title: "A new recurring invoice's line is sent with the centre chosen for it",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      const POST = /api\/recurring-invoices$/;
      stub.route({ method: "POST", re: POST, reply: () => ok(RECURRING_INVOICE) });
      await openRecurringInvoiceTemplate(env);
      await page.getByLabel(line(1)).selectOption({ label: "Works" });
      stub.forgetWrites();
      await page.getByRole("button", { name: /^(Create|Save)/ }).last().click();
      await expectWrites(stub, POST, 1, "one template saved");
      assert.deepEqual(centresOf(sent(stub, POST)), ["cc-w"]);
    },
  },
  {
    id: "freight-says-the-ledger-and-the-centre-it-was-booked-to",
    title: "Landed costs: the charge is sent with the ledger and the centre the transporter's bill put it on, and the row then names both",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      const AT = /purchase-bills\/b9\/landed-costs/;
      const expense = ACCOUNTS.find((a) => a.account_type === "Expense");
      const charges = [];
      stub.setTable("purchase_bills", [billRow("draft", "b9")]);
      stub.route({ method: "GET", re: AT, reply: () => ok({
        found: true, bill_no: "GS/114", bill_status: "draft", basis: "value", basis_label: "By value", client_basis: "value", bill_basis: null, basis_is_recorded: true,
        bases: [{ value: "value", label: "By value" }], charges, lines: [], total_paise: 0, unapportioned_paise: 0, gaps: [], notes: [], measure: null,
        freight_outward_is_not_cost: "Freight outward is a selling cost and is not recorded here." }) });
      stub.route({ method: "POST", re: AT, reply: (_req, body) => { charges.push({ id: "c1", source: "manual", notes: null, is_applied: false, why_not_in_cost: null, ...JSON.parse(body) }); return ok(charges[0]); } });
      await page.goto(env.at("/purchases/?tab=bills"), { waitUntil: "networkidle" });
      await page.getByLabel(/Actions for bill/).first().click();
      await page.getByRole("button", { name: "Landed costs", exact: true }).click();
      const panel = page.getByRole("dialog", { name: "Landed costs", exact: true });
      await panel.getByLabel("What it is").fill("Freight inward");
      await panel.getByLabel("Amount (₹)").fill("6000");
      await pick(page, panel.getByRole("button", { name: "The ledger the charge was booked to" }), expense.account_name);
      await panel.getByLabel("The cost centre the charge was booked under").selectOption({ label: "Works" });
      stub.forgetWrites();
      await panel.getByRole("button", { name: "Add", exact: true }).click();
      await panel.getByText(`Booked to ${expense.account_name}`).waitFor();
      await panel.getByText("Cost centre: Works").waitFor();
      await expectWrites(stub, AT, 1, "one charge recorded");
      assert.deepEqual(sent(stub, AT), { client_id: env.clientId, description: "Freight inward", amount_paise: 600000, expense_account_id: expense.id, cost_centre_id: "cc-w" });
    },
  },
  {
    id: "a-bank-line-is-given-a-centre-and-a-refusal-leaves-it-as-it-was",
    title: "Bank > a line: the centre is saved as it is chosen, and where the server refuses the next one its words are shown and the box goes back",
    async run(env) {
      const { stub } = env;
      withCentres(env);
      const PUT = /api\/banking\/transactions\/e-1\/cost-centre$/;
      stub.route({ method: "PUT", re: PUT, reply: (_req, body) => ok({ id: "e-1", ...JSON.parse(body) }) });
      const dialog = await atTheBankLine(env, BANK_LINE);
      const box = dialog.getByLabel("Cost centre", { exact: true });
      stub.forgetWrites();
      await box.selectOption({ label: "Shop" });
      await expectWrites(stub, PUT, 1, "one centre saved", "PUT");
      assert.deepEqual(sent(stub, PUT, "PUT"), { cost_centre_id: "cc-s" });
      await until(async () => (await box.inputValue()) === "cc-s", "the saved centre to be shown");
      stub.refuseNextWrite(PUT, "This line has just been passed by somebody else.");
      await box.selectOption({ label: "Works" });
      await dialog.getByText("This line has just been passed by somebody else.").waitFor();
      assert.equal(await box.inputValue(), "cc-s", "the box shows a centre the server did not take");
    },
  },
  {
    id: "a-bank-line-in-the-books-keeps-its-centre",
    title: "Bank > a line already passed: its centre is shown, cannot be changed there, and it says how the amount is moved",
    async run(env) {
      withCentres(env);
      const dialog = await atTheBankLine(env, { ...BANK_LINE, entry_state: "passed", match_status: "matched", posted_journal_id: "j-1", cost_centre_id: "cc-w" });
      const box = dialog.getByLabel("Cost centre", { exact: true });
      await box.waitFor();
      assert.deepEqual([await box.inputValue(), await box.isDisabled()], ["cc-w", true]);
      await dialog.getByText(/pass a journal between the two cost centres on the same ledger/).waitFor();
    },
  },
  {
    id: "a-payment-of-what-a-supplier-is-owed-is-not-asked-for-a-centre",
    title: "Bank > a line booked to what suppliers are owed: the server says it is no department's, so its screen shows no box for one",
    async run(env) {
      withCentres(env);
      const owed = { ...BANK_LINE, category: "Vendor Payment", account_id: "ap", centre_allowed: false };
      const dialog = await atTheBankLine(env, owed);
      await dialog.getByText("NEFT SHOP RENT").first().waitFor();
      await dialog.getByPlaceholder("What this was for, in your own words").waitFor();
      assert.equal(await dialog.getByLabel("Cost centre", { exact: true }).count(), 0);
    },
  },
  {
    id: "the-parts-of-a-split-each-take-a-centre",
    title: "Bank > Split across several: each part is sent with its own centre, and a part given none sends none",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      const SAVE = /api\/banking\/transactions\/e-1\/splits$/;
      stub.route({ method: "GET", re: SAVE, reply: () => ok({ splits: [], editable: true }) });
      stub.route({ method: "GET", re: /api\/banking\/gst-facts$/, reply: () => ok({ blocked_clauses: [], recipient_classes: [] }) });
      stub.route({ method: "PUT", re: SAVE, reply: () => ok({ splits: [] }) });
      const [expense, other] = [ACCOUNTS.find((a) => a.account_type === "Expense"), ACCOUNTS.find((a) => a.account_type === "Revenue")];
      const bankLine = await atTheBankLine(env, BANK_LINE);
      await bankLine.getByRole("button", { name: /Split across several/ }).click();
      const dialog = page.getByRole("dialog", { name: "Split across ledgers" });
      await pick(page, dialog.getByRole("button", { name: "Ledger for line 1" }), expense.account_name);
      await dialog.getByLabel("Amount for line 1").fill("1180");
      await dialog.getByLabel("Cost centre for line 1").selectOption({ label: "Works" });
      await pick(page, dialog.getByRole("button", { name: "Ledger for line 2" }), other.account_name);
      await dialog.getByRole("button", { name: "Take the rest" }).nth(1).click();
      await dialog.getByText("Fully allocated").waitFor();
      stub.forgetWrites();
      await dialog.getByRole("button", { name: "Save the split" }).click();
      await expectWrites(stub, SAVE, 1, "saving the split", "PUT");
      assert.deepEqual(sent(stub, SAVE, "PUT").splits.map((p) => p.cost_centre_id ?? null), ["cc-w", null]);
    },
  },
  {
    id: "a-new-employee-is-put-under-a-centre",
    title: "Payroll > Add Employee: the centre chosen is sent with the person",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      const POST = /api\/payroll\/employees$/;
      await openEmployeeForm(env);
      await page.getByLabel("Cost centre", { exact: true }).selectOption({ label: "Shop" });
      stub.forgetWrites();
      await page.getByRole("dialog").last().getByRole("button", { name: "Add Employee", exact: true }).click();
      await expectWrites(stub, POST, 1, "one employee added");
      assert.equal(sent(stub, POST).cost_centre_id, "cc-s");
    },
  },
  {
    id: "a-document-names-the-centre-of-its-line-and-says-so-where-the-list-cannot-be-read",
    title: "An invoice's drawer names each line's centre; where the list of centres cannot be read it says the line has one and that its name is not shown",
    async run(env) {
      const { page, stub } = env;
      let refused = false;
      stub.route({ method: "GET", re: LIST, reply: () => ok({ cost_centres: CENTRES }) });
      const invoice = invoiceDetail("issued", "inv-9");
      stub.setTable("client_sales_invoices", [invoiceRow("issued", "inv-9")]);
      stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok({ ...invoice, lines: invoice.lines.map((l) => ({ ...l, cost_centre_id: "cc-o" })) }) });
      for (const said of ["Cost centre: Old depot", "Has a cost centre. The list could not be read, so its name is not shown."]) {
        if (refused) stub.route({ method: "GET", re: LIST, ...refuse("The centres could not be read.", 503) });
        await page.goto(env.at("/sales/"), { waitUntil: "networkidle" });
        await page.locator("tr[data-row-clickable]").first().click();
        await page.getByRole("dialog").getByText(said).waitFor();
        refused = true;
      }
    },
  },
  {
    id: "an-employee-is-moved-to-a-centre-and-an-edit-of-something-else-leaves-it-alone",
    title: "Payroll > an employee > Profile: the centre is sent when it is changed, an empty one takes it off, and a save that did not touch it does not name it",
    async run(env) {
      const { page, stub } = env;
      withCentres(env);
      const PATCH = /api\/payroll\/employees\/emp-1$/;
      await openEmployeeDrawer("Profile", { more: { cost_centre_id: "cc-w" } })(env);
      const drawer = page.getByRole("dialog");
      const box = drawer.getByLabel("Cost centre", { exact: true });
      const save = async (what) => { stub.forgetWrites(); await drawer.getByRole("button", { name: "Save", exact: true }).click(); await expectWrites(stub, PATCH, 1, what, "PATCH"); return sent(stub, PATCH, "PATCH"); };
      await until(async () => (await box.count()) === 1 && (await box.inputValue()) === "cc-w", "the person's centre to be shown");
      await drawer.getByLabel("HRA %").fill("35");
      assert.equal("cost_centre_id" in (await save("an edit of the HRA alone")), false);
      await box.selectOption({ label: "Shop" });
      assert.equal((await save("a move to another centre")).cost_centre_id, "cc-s");
      await box.selectOption({ label: "No cost centre" });
      assert.equal((await save("the centre taken off")).cost_centre_id, null);
    },
  },
];
