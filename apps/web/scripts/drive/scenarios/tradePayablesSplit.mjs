/**
 * TRADE PAYABLES ARE SPLIT ON THE FACE THE WAY SCHEDULE III PRINTS THEM (POST-A-595, migration 867), driven in a browser on both screens
 * that print the balance sheet.
 *
 *   1. the Schedule III report draws the two parts under the figure they add up to, the server's own sentence, and one line for share
 *      application money with no total of the same amount under it;
 *   2. a part nobody can work out yet is said in words with the server's reason, and never drawn as nil;
 *   3. the year-end balance sheet draws the parts in the unit the statement is printed in, and share money only where a year holds some.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { ok } from "../stub.mjs";

export const group = "trade-payables-split";

const A = "(A) total outstanding dues of micro enterprises and small enterprises";
const B = "(B) total outstanding dues of creditors other than micro enterprises and small enterprises";
const TODAYS = "Both years use each supplier's MSME class as it is recorded today.";
const UNCLASSED = "On 31 March 2027, ₹5,000.00 was owed to 2 suppliers whose MSME class is not recorded, so the split is not known. Record it on the Payables ageing report.";

const report = (parts, notes) => ({
  balance_sheet: {
    equity_and_liabilities: [
      { heading: "I. Shareholders' Funds", total_label: "Total shareholders' funds", total_paise: 70_000_00, prior_total_paise: 60_000_00, lines: [
        { label: "Share capital", paise: 50_000_00, prior_paise: 50_000_00 }, { label: "Reserves and surplus", paise: 20_000_00, prior_paise: 10_000_00 }] },
      { heading: "II. Share Application Money Pending Allotment", total_label: "Total share application money pending allotment", total_paise: 20_000_00,
        prior_total_paise: 0, lines: [{ label: "Share application money pending allotment", paise: 20_000_00, prior_paise: 0 }] },
      { heading: "IV. Current Liabilities", total_label: "Total current liabilities", total_paise: 10_000_00, prior_total_paise: 4_000_00, lines: [
        { label: "Trade payables", paise: 9_000_00, prior_paise: 4_000_00, parts, parts_notes: notes },
        { label: "Other current liabilities", paise: 1_000_00, prior_paise: 0 }] }],
    assets: [{ heading: "II. Current Assets", total_label: "Total current assets", total_paise: 1_00_000_00, prior_total_paise: 64_000_00, lines: [
      { label: "Cash and cash equivalents", paise: 1_00_000_00, prior_paise: 64_000_00 }] }],
    total_equity_liabilities_paise: 1_00_000_00, total_assets_paise: 1_00_000_00, is_balanced: true,
    total_equity_liabilities_prior_paise: 64_000_00, total_assets_prior_paise: 64_000_00,
  },
  profit_and_loss: { revenue: [], expenses: [], total_revenue_paise: 0, total_expenses_paise: 0, profit_before_tax_paise: 0, tax_expense_paise: 0,
    profit_after_tax_paise: 0 },
  comparatives: { present: true, period: { fy_start: "2025-04-01", fy_end: "2026-03-31" } },
});

async function theReport(env, parts, notes) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /\/api\/accounting\/schedule-iii(\?|$)/, reply: () => ok(report(parts, notes)) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/reports/?view=schedule-iii`, { waitUntil: "networkidle" });
  await page.getByText(A, { exact: true }).waitFor();
}
/** The amounts drawn beside one label, in the order the columns are in. */
const beside = async (page, label) => (await page.getByText(label, { exact: true }).locator("xpath=following-sibling::*").allInnerTexts()).map((t) => t.trim());

export const scenarios = [
  {
    id: "the-report-draws-both-parts-under-the-figure",
    title: "the Schedule III report draws trade payables in its two parts, with the server's note and no total under a single line",
    async run(env) {
      const { page } = env;
      await theReport(env, [{ label: A, paise: 3_000_00, prior_paise: 1_000_00 }, { label: B, paise: 6_000_00, prior_paise: 3_000_00 }], [TODAYS]);
      assert.deepEqual(await beside(page, A), ["₹3,000.00", "₹1,000.00"]);
      assert.deepEqual(await beside(page, B), ["₹6,000.00", "₹3,000.00"]);
      await page.getByText(TODAYS).waitFor();
      await page.getByText("Share application money pending allotment", { exact: true }).waitFor();
      assert.equal(await page.getByText("Total share application money pending allotment").count(), 0, "one line was given a total of the same amount");
      assert.equal(await page.getByText("Total current liabilities").count(), 1);
    },
  },
  {
    id: "a-part-not-known-is-said-and-not-drawn-as-nil",
    title: "a supplier with no MSME class: both parts read Not known yet, with the reason",
    async run(env) {
      const { page } = env;
      await theReport(env, [{ label: A, paise: null, prior_paise: null }, { label: B, paise: null, prior_paise: null }], [UNCLASSED]);
      for (const part of [A, B]) assert.deepEqual(await beside(page, part), ["Not known yet", "Not known yet"]);
      await page.getByText(UNCLASSED).waitFor();
      assert.deepEqual(await beside(page, "Trade payables"), ["₹9,000.00", "₹4,000.00"], "the caption stands, it is the ledger's");
    },
  },
  {
    id: "the-year-end-balance-sheet-draws-the-parts-in-its-own-unit",
    title: "the year-end balance sheet draws the two parts in thousands, and share money only where a year holds some",
    async run(env) {
      const { page, stub } = env;
      const lines = { trade_payables: 9, share_application_money: 20 };
      const totals = { total_equity_and_liabilities: 29, total_assets: 29, surplus_brought_forward: 0, profit_for_the_year: 0, surplus_carried_forward: 0 };
      const pl = { income: {}, expenses: {}, total_income: 0, total_expense: 0, profit_before_tax: 0, tax_expense: 0, profit_after_tax: 0 };
      const paise = {
        balance_sheet: { equity_and_liabilities: { trade_payables: 9_000_00, share_application_money: 20_000_00 }, assets: { cash_and_bank: 29_000_00 },
          total_equity_and_liabilities_paise: 29_000_00, total_assets_paise: 29_000_00, is_balanced: true },
        profit_loss: { income: {}, expenses: {}, profit_before_tax_paise: 0, tax_expense_paise: 0, profit_after_tax_paise: 0 } };
      const rounded = (el) => ({ balance_sheet: { equity_and_liabilities: el, assets: { cash_and_bank: 29 }, ...totals }, profit_loss: pl });
      stub.route({ method: "GET", re: /\/api\/year-end\/(engagements\/)?eng-1$/, reply: () => ok({ id: "eng-1", client_id: CLIENT_ID, status: "draft",
        financial_year: "2026-27", fy_start: "2026-04-01", fy_end: "2027-03-31" }) });
      stub.route({ method: "GET", re: /\/api\/year-end\/eng-1\/financial-statements$/, reply: () => ok({
        ...paise, comparatives: { fy_start: "2025-04-01", fy_end: "2026-03-31", ...paise }, closing_entry_dates: [],
        rounding: { unit: "thousands", label: "₹ in thousands", permitted_units: ["thousands"], total_income_paise: 0, current: rounded(lines),
          comparative: rounded({ trade_payables: 4 }) },
        trade_payables_split: { labels: [A, B], current: { msme_paise: 3_000_00, others_paise: 6_000_00 }, comparative: { msme_paise: null, others_paise: null },
          rounded: { current: { msme: 3, others: 6 }, comparative: { msme: null, others: null } }, notes: [TODAYS] },
        trial_balance_hash: "h", fy_start: "2026-04-01", fy_end: "2027-03-31" }) });
      stub.route({ method: "GET", re: /\/api\/year-end\/eng-1\/financial-statements\/versions$/, reply: () => ok([]) });
      await page.goto(`${env.base}/clients/${CLIENT_ID}/year-end/eng-1/?tab=financial-statements`, { waitUntil: "networkidle" });
      const row = async (label) => (await page.locator("tr", { has: page.getByText(label, { exact: true }) }).last().locator("td").allInnerTexts()).map((t) => t.trim());
      await page.getByText(A, { exact: true }).waitFor();
      const under = async (label) => (await page.locator("tr", { has: page.getByText(label, { exact: true }) }).last()
        .locator("xpath=following-sibling::tr[1]/td").allInnerTexts()).map((t) => t.trim());
      assert.deepEqual(await under(A), ["", "3", "Not known"]);
      assert.deepEqual(await under(B), ["", "6", "Not known"]);
      assert.deepEqual(await row("Share application money pending allotment"), ["Share application money pending allotment", "20", "—"]);
      assert.equal(await page.getByText("Money received against share warrants").count(), 0, "a caption no year holds was drawn");
      await page.getByText(`Trade payables: ${TODAYS}`).waitFor();
    },
  },
];
