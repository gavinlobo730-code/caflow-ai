/**
 * A FOREIGN CUSTOMER'S RECEIPT WITH INDIAN TAX WITHHELD (POST-B-339). Sales > Receipts > Record Receipt, in USD: the tax is typed twice, in
 * USD, which settles the invoice, and in rupees, which is the credit the certificate shows. The form says what the money and the tax settle
 * together and the rate the two figures imply, sends both as typed, says when one is missing and sends nothing, and forgets both when the
 * currency changes.
 */
import assert from "node:assert/strict";
import { choose, pick, expectWrites } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CUSTOMER } from "../fixtures.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "foreign-receipt-tds";

const SAVE = /api\/receipts\/$/;
const INVOICE = { id: "x1", invoice_no: "EXP/26-27/0001", invoice_date: "2026-08-01", total_paise: 8_000_000, outstanding_paise: 8_000_000, status: "issued", txn_currency: "USD",
                  exchange_rate: "80", txn_total: 100000, paid_txn: 0 };

async function openForeignReceipt(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/currencies\/policy/, reply: () => ok({ active: true }) });
  stub.route({ method: "GET", re: /api\/currencies\?active_only/, reply: () => ok([{ code: "USD", symbol: "$", display_name: "US Dollar", minor_unit: 2, is_active: true },
    { code: "EUR", symbol: "€", display_name: "Euro", minor_unit: 2, is_active: true }]) });
  stub.setTable("customers", [CUSTOMER]);
  stub.setTable("client_sales_invoices", [INVOICE]);
  stub.route({ method: "POST", re: SAVE, reply: () => ok({ id: "r-new" }) });
  await page.goto(env.at("/sales/?tab=receipts"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record Receipt" }).first().click();
  await pick(page, page.locator('button[aria-label="Customer"]'), CUSTOMER.name);
  await typeAndLeave(page.locator("#receipt-date"), "05/10/2026");
  await page.getByLabel("Currency", { exact: true }).selectOption("USD");
  await page.locator("input[aria-label^='Amount (']").fill("900");
  await page.getByLabel("Cash Exchange Rate").fill("83");
  await choose(page, "bank");   // how the money came is asked (POST-A-998)
}

const save = (page) => page.locator("div.rounded-xl", { has: page.locator("#receipt-date") }).last().getByRole("button", { name: "Record Receipt", exact: true }).click();
const inUsd = (page) => page.getByLabel("Indian TDS withheld (USD)", { exact: true });
const inRupees = (page) => page.getByLabel("The same tax in rupees", { exact: true });

export const scenarios = [
  {
    id: "the-tax-is-sent-in-both-currencies-and-the-form-says-what-it-settles",
    title: "USD 900 received and USD 100 withheld, Rs 8,450 deposited: both figures are sent as typed, the form says USD 1,000 is settled and the rate is 84.5",
    async run(env) {
      const { page, stub } = env;
      await openForeignReceipt(env);
      assert.equal(await page.getByLabel(/^TDS/).count(), 0, "the rupee receipt's own TDS box is drawn on a foreign receipt");
      await inUsd(page).fill("100");
      await inRupees(page).fill("8,450");
      await page.getByText(/Settles .*1,000\.00 of invoices, the money and the tax/).waitFor();
      await page.getByText(/₹84\.5000 to 1 USD/).waitFor();
      await page.getByLabel("Amount to apply to EXP/26-27/0001").fill("1000");
      await page.getByText(/Unallocated: .*0\.00/).waitFor();
      await save(page);
      await expectWrites(stub, SAVE, 1, "recording the receipt", "POST");
      const body = JSON.parse(stub.writesTo(SAVE, "POST")[0].body);
      assert.deepEqual([body.currency, body.amount_paise, body.tds_txn, body.tds_paise], ["USD", 90000, 10000, 845000]);
      assert.deepEqual(body.allocations, [{ sales_invoice_id: "x1", allocated_paise: 100000 }]);
    },
  },
  {
    id: "one-of-the-two-figures-alone-is-said-and-another-currency-forgets-both",
    title: "the tax in USD with no rupee figure is said and nothing is sent; choosing another currency empties both boxes",
    async run(env) {
      const { page, stub } = env;
      await openForeignReceipt(env);
      await inUsd(page).fill("100");
      await save(page);
      await page.getByText(/Give the tax withheld twice: in USD/).waitFor();
      await expectWrites(stub, SAVE, 0, "a receipt with one of the two figures", "POST");
      await inRupees(page).fill("8450");
      await page.getByLabel("Currency", { exact: true }).selectOption("EUR");
      assert.equal(await page.getByLabel("Indian TDS withheld (EUR)", { exact: true }).inputValue(), "");
      assert.equal(await inRupees(page).inputValue(), "");
    },
  },
];
