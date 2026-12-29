/**
 * A manual journal's line on Trade Receivables names its customer and the invoice it settles (POST-B-180, POST-B-186).
 *
 * What only a page shows: the two pickers come with the account and go with it, choosing an invoice on a line with no amount offers what is open on it, and what is
 * sent is what the screen says. The settlement is the database's (`tests/test_983_…_pg.py`).
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { pick, until } from "../kit.mjs";

export const group = "journal-party";

const CUSTOMER_BOX = "Customer this line is for";
const SETTLES = 'select[aria-label="Invoice this line settles"]';

/** The chart's Cash in Hand stands for Trade Receivables here: which account it is, is the server's answer and not its name. */
async function open(env, { documents = [{ id: "inv-1", number: "INV-0042", date: "2026-06-01", outstanding_paise: 12500000 }] } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /journal-parties\?/, reply: (_req, _body, url) => ok({ accounts: { customer: "a1", vendor: null },
    parties: /kind=customer/.test(String(url)) ? [{ id: "cu-1", name: "Acme Traders", gstin: null }] : null }) });
  stub.route({ method: "GET", re: /journal-parties\/cu-1\/open-documents/, reply: () => ok({ documents, in_foreign_currency: 0, stopped_at: null }) });
  stub.route({ method: "POST", re: /accounting\/journal$/, reply: () => ok({ id: "j-1" }) });
  await page.goto(env.at("/accounting/journal/new/edit/"), { waitUntil: "networkidle" });
  await page.waitForSelector("#je-narration");
  await page.fill("#je-narration", "Being the debt written off");
}

const customerBox = (page) => page.getByRole("combobox", { name: CUSTOMER_BOX }).or(page.locator(`[aria-label="${CUSTOMER_BOX}"]`)).first();

export const scenarios = [
  {
    id: "an-invoice-chosen-on-a-line-with-no-amount-offers-what-is-open-and-both-are-sent",
    title: "A receivables line takes a customer and an invoice, offers what is open on it as a credit, and sends all three",
    async run(env) {
      const { page, stub } = env;
      await open(env);
      await pick(page, page.locator("#je-account-l1"), "Cash in Hand");
      await pick(page, customerBox(page), "Acme Traders");
      await until(async () => (await page.locator(`${SETTLES} option`).count()) === 2, "the open invoice to be offered");
      await page.selectOption(SETTLES, "inv-1");
      assert.equal(await page.locator('input[aria-label="Credit"]').nth(1).inputValue(), "125000.00", "what is open was not offered as the credit");
      await pick(page, page.locator("#je-account-l0"), "Sales");
      await until(async () => (await page.locator('input[aria-label="Debit"]').first().inputValue()) === "125000.00", "the balancing debit");
      await page.getByRole("button", { name: "Post Entry" }).click();
      await until(() => stub.writesTo(/accounting\/journal$/, "POST").length === 1, "the entry to be posted");
      const line = JSON.parse(stub.writesTo(/accounting\/journal$/, "POST")[0].body).lines.find((l) => l.credit_paise > 0);
      assert.deepEqual([line.customer_id, line.settles_invoice_id, line.credit_paise], ["cu-1", "inv-1", 12500000]);
    },
  },
  {
    id: "another-account-takes-the-customer-away-and-a-payable-side-offers-no-invoice",
    title: "Changing the account clears the customer, and a debit on receivables names the customer with no invoice to settle",
    async run(env) {
      const { page, stub } = env;
      await open(env);
      await pick(page, page.locator("#je-account-l0"), "Cash in Hand");
      await page.locator('input[aria-label="Debit"]').first().fill("500");
      await pick(page, customerBox(page), "Acme Traders");
      assert.equal(await page.locator(SETTLES).count(), 0, "a debit on receivables settles no invoice");
      await pick(page, page.locator("#je-account-l0"), "Sales");
      assert.equal(await page.locator(`[aria-label="${CUSTOMER_BOX}"]`).count(), 0, "another account still asks for a customer");
      await pick(page, page.locator("#je-account-l1"), "Cash in Hand");
      await page.getByRole("button", { name: "Post Entry" }).click();
      await until(() => stub.writesTo(/accounting\/journal$/, "POST").length === 1, "the entry to be posted");
      for (const line of JSON.parse(stub.writesTo(/accounting\/journal$/, "POST")[0].body).lines) assert.ok(!("customer_id" in line), "a customer nobody can see was sent");
    },
  },
  {
    id: "an-invoice-paid-since-is-said-in-the-servers-words-and-nothing-typed-is-lost",
    title: "The server's refusal is shown as it is said, and the line keeps its customer and invoice",
    async run(env) {
      const { page, stub } = env;
      await open(env);
      await pick(page, page.locator("#je-account-l1"), "Cash in Hand");
      await pick(page, customerBox(page), "Acme Traders");
      await until(async () => (await page.locator(`${SETTLES} option`).count()) === 2, "the open invoice to be offered");
      await page.selectOption(SETTLES, "inv-1");
      await pick(page, page.locator("#je-account-l0"), "Sales");
      stub.route({ method: "POST", re: /accounting\/journal$/, ...refuse("Invoice INV-0042 has ₹0 left to settle, and this entry puts more than that against it.", 409) });
      await page.getByRole("button", { name: "Post Entry" }).click();
      await page.getByText("Invoice INV-0042 has ₹0 left to settle").waitFor();
      assert.equal(await page.locator(SETTLES).inputValue(), "inv-1");
    },
  },
];
