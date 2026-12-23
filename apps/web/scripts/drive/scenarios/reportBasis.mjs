/**
 * Group: the basis a client's reports open on (POST-B-187), and the number an entry is cited by (POST-B-178).
 *
 *   1. a client whose default is cash opens on cash, is read ONCE on cash (never first on accrual), and shows what the server says of it;
 *   2. the switch changes this look only; "Open on ... from now on" sends the client's default once and the offer goes;
 *   3. the address outranks the default, and a default that cannot be read says so and shows accrual;
 *   4. the ledger and the Journal tab lead with the voucher number and keep the document's own under it.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { until } from "../kit.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "report-basis";

const COMPANY = "This client is a company: its books must be kept on the accrual basis (Companies Act 2013, section 128(1)), so its statutory accounts cannot be on this view.";
const own = (basis, chosen = true) => ({ client_id: CLIENT_ID, default_basis: basis, is_chosen: chosen, cash_notes: [COMPANY] });
const LINE = { account_id: "a1", account_code: "1000", account_name: "Cash in Hand", account_type: "Asset", total_debit_paise: 118000, total_credit_paise: 0 };
const TB = { lines: [LINE, { ...LINE, account_id: "a2", account_code: "4001", account_name: "Sales Revenue", account_type: "Revenue", total_debit_paise: 0, total_credit_paise: 118000 }],
  total_debit_paise: 118000, total_credit_paise: 118000, is_balanced: true };

/** Every basis the trial balance was asked for, in order. */
function trialBalance(stub) {
  const asked = [];
  stub.route({ method: "GET", re: /accounting\/trial-balance\?/, reply: (_req, _raw, url) => { asked.push(url.searchParams.get("basis")); return ok(TB); } });
  return asked;
}
const pressed = (page, name) => page.getByRole("group", { name: "Basis" }).getByRole("button", { name, exact: true }).getAttribute("aria-pressed");
const text = async (page) => (await page.locator("body").innerText()).replace(/\s+/g, " ");

export const scenarios = [
  {
    id: "a-client-that-opens-on-cash",
    title: "Trial Balance: a client whose default is cash opens on cash at once, and says what the law says of a company",
    async run(env) {
      const { page, stub } = env;
      const asked = trialBalance(stub);
      stub.route({ method: "GET", re: /accounting\/report-basis\?/, reply: () => ok(own("cash")) });
      await page.goto(env.at("/reports/?report=tb"), { waitUntil: "networkidle" });
      await page.getByText("Cash in Hand").first().waitFor();
      assert.deepEqual([...new Set(asked)], ["cash"], `the report was asked for on ${asked}`);
      assert.equal(await pressed(page, "Cash"), "true");
      const said = await text(page);
      assert.ok(said.includes(COMPANY), "the company's sentence is not shown");
      assert.ok(said.includes("Cash basis: income is counted when it is collected"));
      assert.ok(!said.includes("from now on"), "an offer to open on what it already opens on");
      await page.getByRole("button", { name: "Accrual", exact: true }).click();
      await until(async () => asked.includes("accrual"), "the report to be asked for on accrual");
      assert.ok(!(await text(page)).includes(COMPANY), "the cash sentence stayed on accrual");
    },
  },
  {
    id: "the-default-is-changed-once",
    title: "Profit and Loss: on cash the offer makes it the client's default with one request, and then goes",
    async run(env) {
      const { page, stub } = env;
      const puts = [];
      stub.route({ method: "GET", re: /accounting\/report-basis\?/, reply: () => ok(own("accrual", false)) });
      stub.route({ method: "PUT", re: /accounting\/report-basis$/, reply: (_req, raw) => { puts.push(JSON.parse(raw)); return ok(own("cash")); } });
      await page.goto(env.at("/reports/?report=pl"), { waitUntil: "networkidle" });
      assert.equal(await pressed(page, "Accrual"), "true");
      assert.ok(!(await text(page)).includes("from now on"));
      await page.getByRole("button", { name: "Cash", exact: true }).click();
      const offer = page.getByRole("button", { name: "Open on cash from now on" });
      await offer.waitFor();
      assert.ok((await text(page)).includes(COMPANY), "the warning is not beside the offer");
      await offer.dblclick();
      await until(async () => (await offer.count()) === 0, "the offer to go once it is the default");
      assert.deepEqual(puts, [{ client_id: CLIENT_ID, basis: "cash" }]);
    },
  },
  {
    id: "a-refused-default-is-said",
    title: "Balance Sheet: a refused change is said in words and the offer stays",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /accounting\/report-basis\?/, reply: () => ok(own("accrual")) });
      stub.route({ method: "PUT", re: /accounting\/report-basis$/, reply: () => refuse("You do not have access to do that.", 403) });
      await page.goto(env.at("/reports/?report=bs&basis=cash"), { waitUntil: "networkidle" });
      await page.getByText("Unpaid receivables and payables are left out.").waitFor();
      await page.getByRole("button", { name: "Open on cash from now on" }).click();
      await page.getByText("The default was not changed").first().waitFor();
      await page.getByRole("button", { name: "Open on cash from now on" }).waitFor();
    },
  },
  {
    id: "the-address-outranks-and-an-unread-default-says-so",
    title: "Trial Balance: a basis in the address is kept; with none, a default that cannot be read is said and accrual is shown",
    async run(env) {
      const { page, stub } = env;
      const asked = trialBalance(stub);
      stub.route({ method: "GET", re: /accounting\/report-basis\?/, reply: () => ok(own("cash")) });
      await page.goto(env.at("/reports/?report=tb&basis=accrual"), { waitUntil: "networkidle" });
      await page.getByText("Cash in Hand").first().waitFor();
      assert.deepEqual([...new Set(asked)], ["accrual"]);
      stub.route({ method: "GET", re: /accounting\/report-basis\?/, reply: () => refuse("Something went wrong.", 500) });
      await page.goto(env.at("/reports/?report=tb"), { waitUntil: "networkidle" });
      await page.getByText("Which basis this client's reports open on could not be read, so accrual is shown.").waitFor();
      assert.equal(await pressed(page, "Accrual"), "true");
    },
  },
  {
    id: "an-entry-leads-with-its-voucher-number",
    title: "Day Book: the voucher number leads, a receipt's own number sits under it, and a made-up reference is not shown",
    async run(env) {
      const { page, stub } = env;
      const entry = (id, voucher_no, reference_no, source_type) => ({ entry_id: id, entry_date: "2026-09-14", voucher_no, reference_no, narration: `Entry ${id}`,
        entry_type: "Journal", source_type, source_id: null, debit_paise: 5000, credit_paise: 5000 });
      const entries = [entry("e1", "JV/26-27/0047", "MJ-0A1B2C3D", "manual"), entry("e2", "RV/26-27/0004", "RCPT-0007", "receipt"), entry("e3", null, "INV-0003", "sales_invoice")];
      stub.route({ method: "GET", re: /accounting\/day-book/, reply: () => ok({ start_date: "2026-04-01", end_date: "2027-03-31", entries, total_entries: 3,
        total_debit_paise: 15000, total_credit_paise: 15000, sources: [], newest_first: true, limit: 500, offset: 0, returned: 3, has_more: false, max_limit: 1000 }) });
      await page.goto(env.at("/accounting/?tab=day-book"), { waitUntil: "networkidle" });
      await page.getByText("JV/26-27/0047").first().waitFor();
      const said = await text(page);
      for (const shown of ["RV/26-27/0004", "RCPT-0007", "INV-0003"]) assert.ok(said.includes(shown), `not shown: ${shown}`);
      assert.ok(!said.includes("MJ-0A1B2C3D"), "the posting's key is shown as though it were a number");
    },
  },
];
