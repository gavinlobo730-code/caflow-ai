/**
 * EXCEPTIONAL ITEMS AND EARNINGS PER SHARE AT THE FOOT OF A COMPANY'S PROFIT AND LOSS (POST-C-151). The two new rows are drawn between the
 * expenses and the profit before tax; with no share count recorded the statement says so and shows no figure; the CA records the shares on
 * the report and the figures come back from the server; a box that cannot be read sends nothing; somebody who may not write the books sees
 * the rows and no button; and the statement fits a phone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { expectWrites, until } from "../kit.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "earnings-per-share";

const REPORT = /api\/accounting\/schedule-iii(\?|$)/;
const SHARES = /api\/accounting\/equity-shares$/;
const NONE = "Earnings per share are not worked out: the number of equity shares is not recorded for this year.";
const line = (label, paise) => ({ label, paise, prior_paise: 0, indent: true });
const section = (heading, lines) => ({ heading, lines, total_label: `Total ${heading}`, total_paise: lines.reduce((n, l) => n + l.paise, 0), prior_total_paise: 0 });
const NOT_WORKED = { heading: "Earnings per equity share", rows: [], notes: [], gap: NONE, financial_year: "2026-27" };
const WORKED = { ...NOT_WORKED, gap: null, notes: ["Basic: Rs 2,00,000 divided by 1,00,000 shares."],
  rows: [{ label: "Basic", paise: 2_00, prior_paise: null }, { label: "Diluted", paise: null, prior_paise: null }] };
const FACTS = { weighted_average_shares: 100000, nominal_value_paise: 1000, preference_dividend_paise: 0, has_potential_shares: null, potential_shares: null,
  potential_shares_earnings_paise: null, prior_weighted_average_shares: null, prior_potential_shares: null, note: null };

const report = (block) => ({
  balance_sheet: { equity_and_liabilities: [section("Shareholders' funds", [line("Share capital", 10_00_000_00)])], assets: [section("Current assets", [line("Cash and cash equivalents", 10_00_000_00)])],
    total_equity_liabilities_paise: 10_00_000_00, total_assets_paise: 10_00_000_00, is_balanced: true, total_equity_liabilities_prior_paise: 0, total_assets_prior_paise: 0 },
  profit_and_loss: { revenue: [section("Income", [line("Revenue from operations", 9_00_000_00)])], expenses: [section("Expenses", [line("Other expenses", 6_00_000_00)])],
    total_revenue_paise: 9_00_000_00, total_expenses_paise: 6_00_000_00, profit_before_exceptional_paise: 3_00_000_00, exceptional_items_paise: 30_000_00,
    profit_before_tax_paise: 2_70_000_00, tax_expense_paise: 70_000_00, profit_after_tax_paise: 2_00_000_00 },
  comparatives: { present: false, period: null, reason: "There is no earlier year." },
  earnings_per_share: block,
});

async function open(env, block, permissions) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: REPORT, reply: () => ok(report(block())) });
  stub.route({ method: "GET", re: /api\/accounting\/equity-shares\?/, reply: () => ok({ client_id: CLIENT_ID, financial_year: "2026-27", is_company: true, facts: null, last_year: null }) });
  if (permissions) stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Reviewer", permissions }) });
  await page.goto(env.at("/reports/?view=schedule-iii"), { waitUntil: "networkidle" });
  await page.getByText("Earnings per equity share", { exact: true }).waitFor();
}

export const scenarios = [
  {
    id: "the-shares-are-recorded-and-the-figures-come-back",
    title: "the exceptional items are struck before the profit before tax; the share count is recorded on the report and the server's figures are drawn",
    async run(env) {
      const { page, stub } = env;
      let block = NOT_WORKED;
      const sent = [];
      stub.route({ method: "PUT", re: SHARES, reply: (_req, body) => { sent.push(JSON.parse(body)); block = WORKED; return ok({}); } });
      await open(env, () => block);
      const words = await page.locator("#main-content").innerText();
      const at = (label) => words.toLowerCase().indexOf(label.toLowerCase());
      const order = ["Other expenses", "Profit before exceptional items and tax", "Exceptional items\n", "Profit before tax\n", "Earnings per equity share"].map(at);
      assert.ok(order.every((n) => n >= 0) && order.every((n, i) => i === 0 || order[i - 1] < n), `the foot of the statement is out of order: ${order.join(", ")}`);
      assert.match(words, /number of equity shares is not recorded/);
      await page.getByRole("button", { name: "Record the shares" }).click();
      const shares = page.getByLabel("Weighted average number of equity shares");
      await shares.fill("1,2,5");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByRole("alert").getByText("as a whole number").waitFor();
      await shares.fill("1,00,000");
      await page.getByLabel("Nominal value of one share (₹)").fill("10");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByRole("alert").getByText("or 0 where there is none").waitFor();
      assert.equal(sent.length, 0, "something was sent before the boxes could be read");
      await page.getByLabel(/^Preference dividend for the year/).fill("0");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await expectWrites(stub, SHARES, 1, "the share count", "PUT");
      assert.deepEqual(sent, [{ client_id: CLIENT_ID, fy: "2026-27", facts: FACTS }]);
      await page.getByText("₹2.00", { exact: true }).waitFor();
      await page.getByText("Not worked out", { exact: true }).waitFor();
      await until(async () => (await page.getByLabel("Weighted average number of equity shares").count()) === 0, "the form to close");
      await page.getByRole("button", { name: "Change the shares" }).waitFor();
    },
  },
  {
    id: "a-refused-save-keeps-the-form-and-a-reader-has-no-button",
    title: "the server's refusal is said in the form and what was typed stays; a member who may only read has no button; the statement fits a phone",
    async run(env) {
      const { page, stub } = env;
      await open(env, () => NOT_WORKED);
      await page.getByRole("button", { name: "Record the shares" }).click();
      await page.getByLabel("Weighted average number of equity shares").fill("100000");
      await page.getByLabel("Nominal value of one share (₹)").fill("10");
      await page.getByLabel(/^Preference dividend for the year/).fill("0");
      await page.getByLabel("Convertible debentures, preference shares, options or warrants").selectOption("yes");
      await page.getByLabel("Equity shares they would add (weighted average)").fill("5000");
      await page.getByLabel("What conversion adds to the profit after tax (₹)").fill("1,250.50");
      stub.refuseNextWrite(SHARES, "The number of shares has to be more than nil.");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByRole("alert").getByText("The number of shares has to be more than nil.").waitFor();
      assert.equal(await page.getByLabel("Equity shares they would add (weighted average)").inputValue(), "5000");
      await page.setViewportSize({ width: 390, height: 844 });
      const over = await page.evaluate(() => { const m = document.querySelector("main") ?? document.body; return m.scrollWidth - m.clientWidth; });
      assert.ok(over <= 1, `the page is ${over}px wider than the window`);
      await open(env, () => WORKED, { accounting: ["read"], report: ["read"] });
      assert.equal(await page.getByRole("button", { name: /the shares$/ }).count(), 0, "a reader is offered the form");
    },
  },
];
