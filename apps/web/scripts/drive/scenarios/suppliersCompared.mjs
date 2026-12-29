/**
 * THE SAME SUPPLIER TREATED DIFFERENTLY BY TWO CLIENTS (POST-B-183), driven against a stand-in server.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";

export const group = "suppliers-compared";

const AT = /\/api\/supplier-treatment\?financial_year=/;
const said = (id, name, words, bills) => ({ client_id: id, client_name: name, said: words, bills, taxable_paise: 10000000, examples: [{ id: `b-${id}`, no: `B/${id}`, date: "2026-05-05" }] });
const ANSWER = { financial_year: "2026-27", too_few_clients: false, note: "Different is not wrong. Look at the bills before changing anything.",
  suppliers: [{ gstin: "27AAPFU0939F1ZV", supplier: "Volt Services", also_called: ["Volt Svcs"], clients: 2, taxable_paise: 20000000, differences: [
    { kind: "tds", title: "Tax withheld", about: null, clients: [said("c1", "Asha Mills", "Rs 2,000 withheld under section 194C at 2%", 4), said("c2", "Bala Stores", "nothing withheld, and the supplier is not set for it", 1)] },
    { kind: "account", title: "Account it is booked to", about: "HSN or SAC 9987", clients: [said("c1", "Asha Mills", "Repairs", 1), said("c2", "Bala Stores", "Office expenses", 1)] }] }] };

export const scenarios = [
  {
    id: "each-difference-names-the-clients-and-opens-their-bills",
    title: "Both clients' answers are side by side with a bill that opens, how many bills there are is said, and so is that different is not wrong",
    async run(env) {
      const { page, stub, base } = env;
      stub.route({ method: "GET", re: AT, reply: () => ok(ANSWER) });
      await page.goto(`${base}/accounting/suppliers-compared/`, { waitUntil: "networkidle" });
      const card = page.getByLabel(/^Volt Services, 27AAPFU0939F1ZV/);
      await card.getByText("Rs 2,000 withheld under section 194C at 2%").waitFor({ timeout: 15000 });
      await card.getByText("Also called Volt Svcs").waitFor();
      await card.getByText("Account it is booked to · HSN or SAC 9987").waitFor();
      await card.getByText("of 4").waitFor();
      await page.getByText("Different is not wrong.").waitFor();
      assert.match(await card.getByRole("link", { name: /B\/c1/ }).first().getAttribute("href"), /\/clients\/c1\/purchases\/bills\/b-c1\/edit/);
    },
  },
  {
    id: "nobody-to-compare-and-an-unread-answer-are-not-all-the-same",
    title: "A person with one client is told there is nothing to compare, and a refusal is said in its own words",
    async run(env) {
      const { page, stub, base } = env;
      stub.route({ method: "GET", re: AT, reply: () => ok({ ...ANSWER, suppliers: [], too_few_clients: true }) });
      await page.goto(`${base}/accounting/suppliers-compared/`, { waitUntil: "networkidle" });
      await page.getByText("There is nothing to compare yet").waitFor({ timeout: 15000 });
      stub.route({ method: "GET", re: AT, ...refuse("You do not have access to this.", 403) });
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("You do not have access to this.").waitFor({ timeout: 15000 });
      assert.equal(await page.getByText("There is nothing to compare yet").count(), 0);
    },
  },
];
