/**
 * A FIXED DEPOSIT'S MATURITY AMOUNT IS THE RECEIPT'S, OR WHAT ITS OWN TERMS GIVE, OR NOT RECORDED (POST-A-266), driven against a stand-in server.
 *
 *   1. nothing is picked beforehand; a term still needed is named in the server's words; the amount shown is the server's; and the record sends the
 *      terms and no amount of the browser's;
 *   2. an amount typed off the receipt is sent as typed and puts the terms away;
 *   3. the register says whose each amount is, shows "Not recorded" for none, and the total says what it leaves out.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";
import { expectWrites, pick } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "deposit-terms";

const FD = { id: "fd-1", client_id: CLIENT_ID, bank_name: "State Bank of India", fd_number: "FD-1", principal_paise: 10000000, interest_rate_percent: 7,
  start_date: "2026-04-01", maturity_date: "2027-04-01", maturity_amount_paise: 10718600, maturity_amount_is_estimate: false, is_auto_renewed: false,
  tds_applicable: true, status: "active", notes: null, created_at: "2026-04-02T00:00:00Z", clients: { name: CLIENT_ROW.client_name } };
const NEEDED = "The deposit runs 44 days past its last whole quarter. Say how the receipt pays them.";
const WORKED = "Compounded for 4 whole quarters, then simple interest on a 365-day year for 44 days.";
const DEPOSITS = /\/api\/accounting\/fixed-deposits$/;

async function openTheRegister(env, rows) {
  const { page, stub } = env;
  stub.setTable("clients", [CLIENT_ROW]);
  stub.route({ method: "GET", re: /\/api\/accounting\/loans$/, reply: () => ok({ loans: [] }) });
  stub.route({ method: "GET", re: DEPOSITS, reply: () => ok({ deposits: rows }) });
  stub.route({ method: "POST", re: DEPOSITS, reply: () => ok({ deposit: FD }) });
  await page.goto(`${env.base}/accounting/loans/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Fixed Deposits/ }).first().click();
}

/** The form with everything but the maturity amount: Rs 1,00,000 at 7% from 1 April 2026 to 15 May 2027. */
async function openTheForm(env) {
  const { page } = env;
  await page.getByRole("button", { name: "Add FD", exact: true }).first().click();
  const form = page.getByRole("dialog", { name: "Add Fixed Deposit" });
  await pick(page, form.getByRole("button", { name: "Client", exact: true }), CLIENT_ROW.client_name);
  await form.getByPlaceholder("e.g. State Bank of India").fill("State Bank of India");
  await form.locator('input[type="number"]').nth(0).fill("100000");
  await form.locator('input[type="number"]').nth(1).fill("7");
  await form.getByLabel("Fixed deposit start date").fill("01/04/2026");
  await form.getByLabel("Fixed deposit maturity date").fill("15/05/2027");
  await form.getByLabel("Fixed deposit maturity date").blur();
  await form.getByLabel("Does the bank deduct TDS on its interest?").selectOption("no");
  return form;
}

const sent = (stub) => JSON.parse(stub.writesTo(DEPOSITS, "POST").at(-1).body);

export const scenarios = [
  {
    id: "the-amount-is-the-servers-from-the-terms-the-person-states",
    title: "Add a deposit: nothing is picked beforehand, a missing term is named, the amount shown is the server's and the record sends the terms",
    async run(env) {
      const { page, stub } = env;
      await openTheRegister(env, []);
      const asked = [];
      stub.route({ method: "GET", re: /\/api\/accounting\/fixed-deposits\/maturity\?/, reply: (req) => {
        const q = Object.fromEntries(new URL(req.url, "http://x").searchParams);
        asked.push(q);
        return q.days_left_terms ? ok({ maturity_amount_paise: 10809035, whole_periods: 4, days_left: 44, worked: WORKED }) : { detail: NEEDED };
      }, status: (req) => (new URL(req.url, "http://x").searchParams.get("days_left_terms") ? 200 : 422) });
      const form = await openTheForm(env);
      assert.equal(await form.getByLabel("How the interest is paid").inputValue(), "", "a way of paying interest is picked before the person picks it");
      assert.equal(asked.length, 0, "an amount was asked for before any term was stated");
      await form.getByLabel("How the interest is paid").selectOption("compounded");
      await form.getByLabel("How often it is added").selectOption("3");
      await form.getByText(NEEDED).waitFor();
      await form.getByLabel("Days left after the last whole period").selectOption("simple_365");
      await form.getByText("₹1,08,090.35").waitFor();
      await form.getByText(WORKED).waitFor();
      assert.deepEqual(asked.at(-1), { principal_paise: "10000000", annual_rate_bps: "700", start_date: "2026-04-01", maturity_date: "2027-05-15",
        interest_terms: "compounded", compounding_months: "3", days_left_terms: "simple_365" });
      await form.getByRole("button", { name: "Add FD", exact: true }).click();
      await expectWrites(stub, DEPOSITS, 1, "the deposit", "POST");
      const body = sent(stub);
      assert.deepEqual([body.maturity_amount_paise, body.interest_terms, body.compounding_months, body.days_left_terms], [null, "compounded", 3, "simple_365"]);
      await page.getByRole("dialog", { name: "Add Fixed Deposit" }).waitFor({ state: "hidden" });
    },
  },
  {
    id: "an-amount-typed-off-the-receipt-is-sent-as-typed",
    title: "Add a deposit: the receipt's amount puts the terms away and is what is recorded; one below the principal is refused",
    async run(env) {
      const { stub } = env;
      await openTheRegister(env, []);
      const form = await openTheForm(env);
      const receipt = form.getByPlaceholder("e.g. 107186.50");
      await receipt.fill("99,000");
      assert.equal(await form.getByLabel("How the interest is paid").count(), 0, "the terms are still asked beside a receipt amount");
      await form.getByRole("button", { name: "Add FD", exact: true }).click();
      await form.getByText(/below the principal/).waitFor();
      await receipt.fill("1,08,100");
      await form.getByRole("button", { name: "Add FD", exact: true }).click();
      await expectWrites(stub, DEPOSITS, 1, "the deposit", "POST");
      assert.equal(sent(stub).maturity_amount_paise, 10810000);
    },
  },
  {
    id: "the-register-says-whose-each-amount-is",
    title: "The deposit register: the receipt's amount, one from its terms, and one not recorded, which the total leaves out and says so",
    async run(env) {
      const { page } = env;
      await openTheRegister(env, [FD,
        { ...FD, id: "fd-2", bank_name: "HDFC Bank", maturity_amount_paise: 10700000, maturity_amount_is_estimate: true, interest_terms: "at_maturity", days_left_terms: "simple_365" },
        { ...FD, id: "fd-3", bank_name: "Cosmos Bank", maturity_amount_paise: null, maturity_amount_is_estimate: true }]);
      const row = (bank) => page.locator("tbody tr", { hasText: bank });
      await row("Cosmos Bank").getByText("Not recorded").waitFor();
      assert.equal(await row("State Bank of India").getByText("from its terms").count(), 0);
      assert.equal(await row("HDFC Bank").getByText("from its terms").count(), 1);
      await page.getByText("₹2,14,186.00").first().waitFor();
      await page.getByText("leaves out 1 with no amount recorded").waitFor();
    },
  },
];
