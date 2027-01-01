/**
 * What a customer or a supplier holds in credit, under their statement (POST-A-969): paid back, put back, and a refund undone, driven in a browser.
 *
 * What only a browser shows: the amounts typed are the ones sent, in the credit's own currency; the refund cannot be recorded before the server has said what it does; one
 * click of a repeated two is one refund; and the panel stays on the screen while the statement is read again.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, sameTickDouble } from "../kit.mjs";

export const group = "credits-held";

const HELD = /api\/credits-held\/(customer|supplier)\/[^/]+\?client_id=/;
const credit = (over = {}) => ({ kind: "receipt", id: "r-usd", number: "RCPT-7", date: "2026-07-01", currency: "USD", minor_unit: 2, left: 100_000, carried_paise: 8_500_000, ...over });
export const HOLDS = {
  credits: [credit()], left_paise: 8_500_000,
  applications: [{ kind: "credit_note", allocation_id: "app-1", number: "CN-3", document_id: "i-9", document_no: "INV-9", applied_on: "2026-07-05", currency: "INR", minor_unit: 2, amount: 1_000_000 }],
  refunds: [{ id: "rf-1", number: "RFND-2627-0001", date: "2026-07-08", currency: "INR", minor_unit: 2, amount: 500_000, rupees_paise: 500_000, reference_no: "UTR5", journal_entry_id: "je-5" }],
};
const PLAN = { refund_date: "2026-10-08", currency: "USD", minor_unit: 2, amount: 40_000, carried_paise: 3_400_000, rupees_paise: 3_360_000, exchange_rate: "84.00", difference_paise: 40_000,
  why: "400.00 USD goes back to the customer, for ₹33,600.00, at 84.00." };
const STATEMENT = { customer: { id: "cu1", name: "Beta Stores", email: null, gstin: null }, period: { start_date: "2026-04-01", end_date: "2027-03-31" }, opening_balance_paise: 0,
  closing_balance_paise: -8_500_000, transactions: [], totals: { invoiced_paise: 0, received_paise: 0, credited_paise: 0, debited_paise: 0, transaction_count: 0 } };

/** A customer's statement on the screen, with what they hold in credit under it. */
export async function openCreditsHeld(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/customer-statements\?client_id=/, reply: () => ok(STATEMENT) });
  stub.route({ method: "GET", re: HELD, reply: () => ok(HOLDS) });
  stub.route({ method: "POST", re: /\/refund\/preview$/, reply: () => ok(PLAN) });
  stub.route({ method: "POST", re: /\/customer\/cu1\/refund$/, reply: () => ok({ ...PLAN, id: "rf-2", refund_no: "RFND-2627-0002", journal_entry_id: "je-6" }) });
  await page.goto(env.at("/reports/?report=customer-statements&cust=cu1"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Generate", exact: true }).click();
  await page.getByRole("region", { name: "What they hold in credit" }).waitFor();
}

/** The same with "Pay it back" open and filled in but for its day. */
export async function openPayBack(env) {
  await openCreditsHeld(env);
  await env.page.getByRole("button", { name: "Pay it back" }).click();
  const form = env.page.getByRole("dialog");
  await form.getByLabel("Amount of RCPT-7").fill("400");
  await form.getByLabel("Rupees the bank moved").fill("33,600");
  await form.getByLabel("Mode", { exact: true }).selectOption("bank");
  await form.getByText("goes back to the customer").waitFor();
  return form;
}

export const scenarios = [
  {
    id: "pays-it-back-once", title: "A credit in dollars is paid back: what is typed is sent in dollars and in rupees, once, and the statement stays on the screen",
    async run(env) {
      const { page, stub } = env;
      const form = await openPayBack(env);
      const asked = JSON.parse(stub.writesTo(/\/refund\/preview$/, "POST").at(-1).body);
      assert.deepEqual([asked.credits, asked.rupees_paise], [[{ kind: "receipt", credit_id: "r-usd", amount: 40_000 }], 3_360_000]);
      await sameTickDouble(form.getByRole("button", { name: "Record the refund" }));
      await expectWrites(stub, /\/customer\/cu1\/refund$/, 1, "the refund", "POST");
      await page.getByText("Refund RFND-2627-0002 recorded.").waitFor();
      assert.ok(await page.getByText("Closing Outstanding").first().isVisible(), "the statement did not go away");
    },
  },
  {
    id: "takes-back-and-undoes", title: "An application is taken back and a refund undone, each asked first, and a refusal is said in the server's words",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /applications\/credit_note\/app-1\/take-back$/, reply: () => ok({ allocation_id: "app-1", number: "CN-3", document_no: "INV-9", taken_back_on: "2026-07-05", journal_entry_id: null }) });
      stub.route({ method: "POST", re: /refunds\/rf-1\/undo$/, ...refuse("Refund RFND-2627-0001 has been undone already. Nothing was changed.", 409) });
      await openCreditsHeld(env);
      await page.getByRole("button", { name: "Take back" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it off" }).click();
      await page.getByText("CN-3 was taken off INV-9.").waitFor();
      await page.getByRole("button", { name: "Undo", exact: true }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Undo the refund" }).click();
      await page.getByText("has been undone already. Nothing was changed.").waitFor();
    },
  },
  {
    id: "read-only", title: "Somebody who may only read sees what is held and is offered nothing",
    async run(env) {
      env.stub.signInAs("Executive", { block: ["accounting:write"] });
      await openCreditsHeld(env);
      assert.equal(await env.page.getByRole("button", { name: /Pay it back|Take back|^Undo$/ }).count(), 0);
    },
  },
];
