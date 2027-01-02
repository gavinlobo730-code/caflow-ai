/**
 * WHAT NOBODY RECORDED IS SAID TO BE MISSING (POST-A-998, migration 1023). A client's main GST registration with no type is shown as not recorded, with the server's
 * sentence, and never as a regular one. And on the practice's billing screen a yearly fee counts in the year's recurring total (the screen looked for a word the column
 * cannot hold), a fee that does not say how often it is charged is in no figure, and answering it there sends the one answer and reads the list again.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "facts-not-recorded";

const MISSING = "The record of 27AAACA1234A1ZK does not say what type of GST registration it is. This is worked for a regular registration. Record it on the client's details before this return is filed.";

export const scenarios = [
  {
    id: "a-main-registration-with-no-type-is-not-recorded",
    title: "GST > Registrations: a main registration whose type nobody recorded says so, and is not called regular",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({ registration_types: [], composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_note: "" }) });
      stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "", years: [] }) });
      stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
        { id: null, gstin: "27AAACA1234A1ZK", state_code: "27", registration_type: null, filing_frequency: "monthly", not_recorded: MISSING, is_primary: true, trade_name: null,
          effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false },
      ]) });
      await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Registrations", exact: true }).click();
      await page.getByText(MISSING).first().waitFor();
      await page.getByRole("cell", { name: /^Not recorded/ }).waitFor();
    },
  },
  {
    id: "a-yearly-fee-counts-and-one-that-does-not-say-is-asked",
    title: "Billing: the yearly fee is in the year's recurring total; a fee with no cycle is in none of it, and is answered on its row",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      const fee = (id, service_type, fee_paise, billing_cycle) => ({ id, firm_id: "f", client_id: CLIENT_ID, service_type, fee_paise, billing_cycle, status: "Active", start_date: "2026-04-01", letter: null });
      const engagements = [fee("e-1", "Tax audit", 12_000_00, "Annually"), fee("e-2", "Payroll", 1_000_00, "Monthly"), fee("e-3", "Advisory", 7_000_00, null)];
      stub.route({ method: "GET", re: /api\/engagements(\?|$)/, reply: () => ok({ engagements, total: engagements.length }) });
      stub.route({ method: "PATCH", re: /api\/engagements\/e-3$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); engagements[2].billing_cycle = "Quarterly"; return ok({ engagement: engagements[2] }); } });
      await page.goto(`${env.base}/billing/`, { waitUntil: "networkidle" });
      const all = async () => (await page.locator("main").innerText()).replace(/\s+/g, " ");
      await page.getByText("Recurring Revenue Breakdown").waitFor();
      assert.match(await all(), /ARR ₹24,000\.00/, "the yearly fee is not in the year's total");
      assert.match(await all(), /1 running engagement does not say how often the fee is charged, and is not in these figures\./);
      await page.getByRole("button", { name: "Billing engagements", exact: true }).click();
      await page.getByLabel(/^How often the fee for .*Advisory is charged$/).selectOption("Quarterly");
      await page.getByRole("cell", { name: "Quarterly", exact: true }).waitFor();
      assert.deepEqual(sent, [{ billing_cycle: "Quarterly" }]);
      await page.getByRole("button", { name: "Dashboard", exact: true }).first().click();
      assert.match(await all(), /ARR ₹52,000\.00/);
    },
  },
];
