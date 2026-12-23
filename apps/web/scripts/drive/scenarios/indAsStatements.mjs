/**
 * A COMPANY THAT FOLLOWS IND AS (POST-B-342). Its Schedule III report is drawn in Division II, the assets first, down to total comprehensive
 * income; an account the books hold whole and Division II splits waits in a list until the CA chooses its line; and a company with no
 * standards recorded is told so and can record them. The year-end page draws the same document in the rounded unit it is printed in.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "ind-as-statements";

const REPORT = /api\/accounting\/schedule-iii(\?|$)/;
const FRAMEWORK = /api\/accounting\/framework$/;
const line = (code, label, paise, prior, more = {}) => ({ code, label, paise, prior_paise: prior, indent: true, ...more });
const section = (heading, lines, total_label = `Total ${heading}`) => ({
  heading, lines, total_label, total_paise: lines.reduce((n, l) => n + l.paise, 0), prior_total_paise: lines.reduce((n, l) => n + l.prior_paise, 0),
});
const MENU = [
  { section: "Current assets", statement: "balance_sheet", lines: [
    { code: "current_loans", caption: "Financial Assets: Loans" }, { code: "other_current_assets", caption: "Other current assets" }] },
  { section: "Expenses", statement: "profit_loss", lines: [{ code: "other_expenses", caption: "Other expenses" }] },
  { section: "Exceptional items", statement: "profit_loss", lines: [{ code: "exceptional_items", caption: "Exceptional Items" }] },
];
const account = (id, name, basis, more = {}) => ({
  account_id: id, account_code: id, account_name: name, is_shared: false, line: null, line_caption: null, division_i_caption: null,
  statement: "balance_sheet", basis, paise: 1_00_000_00, prior_paise: 50_000_00, ...more,
});
const framework = (held) => ({ client_id: CLIENT_ID, framework: null, ind_as_from_fy: null, is_company: true, applies: false, note: null, ...held });

function divisionIi(moved = false) {
  const advances = moved ? line("current_loans", "Financial Assets: Loans", 1_00_000_00, 50_000_00)
    : line("open:short_term_loans_and_advances", "Not placed yet: Short-term loans and advances (Division I)", 1_00_000_00, 50_000_00, { is_open: true });
  return {
    division: "II",
    balance_sheet: {
      assets: [section("Non-current assets", [line("property_plant_and_equipment", "Property, Plant and Equipment", 6_00_000_00, 5_00_000_00)]),
        section("Current assets", [line("cash_and_cash_equivalents", "Financial Assets: Cash and cash equivalents", 3_00_000_00, 2_00_000_00), advances])],
      equity_and_liabilities: [section("Equity", [line("equity_share_capital", "Equity Share capital", 5_00_000_00, 5_00_000_00),
        line("other_equity", "Other Equity", 4_00_000_00, 2_00_000_00)]),
      section("Current liabilities", [line("trade_payables", "Financial Liabilities: Trade payables", 1_00_000_00, 50_000_00)])],
      total_assets_paise: 10_00_000_00, total_assets_prior_paise: 7_50_000_00,
      total_equity_liabilities_paise: 10_00_000_00, total_equity_liabilities_prior_paise: 7_50_000_00, is_balanced: true,
    },
    profit_and_loss: {
      revenue: [section("Income", [line("revenue_from_operations", "Revenue From Operations", 9_00_000_00, 6_00_000_00), line("other_income", "Other Income", 0, 0)], "Total Income")],
      expenses: [section("Expenses", [line("other_expenses", "Other expenses", 6_00_000_00, 4_00_000_00)], "Total expenses")],
      total_revenue_paise: 9_00_000_00, total_expenses_paise: 6_00_000_00, profit_before_tax_paise: 2_70_000_00, tax_expense_paise: 70_000_00,
      profit_after_tax_paise: 2_00_000_00,
      after_expenses: [
        line("before_exceptional", "Profit/(loss) before exceptional items and tax", 3_00_000_00, 2_00_000_00, { is_total: true }),
        line("exceptional_items", "Exceptional Items", 30_000_00, 0),
        line("before_tax", "Profit/(loss) before tax", 2_70_000_00, 2_00_000_00, { is_total: true }),
        line("current_tax", "Current tax", 70_000_00, 50_000_00), line("deferred_tax", "Deferred tax", 0, 0),
        line("period", "Profit/(loss) for the period", 2_00_000_00, 1_50_000_00, { is_total: true }),
        line("comprehensive", "Total Comprehensive Income for the period", 2_00_000_00, 1_50_000_00, { is_total: true })],
    },
    comparatives: { present: true, period: { fy_start: "2025-04-01", fy_end: "2026-03-31" }, reason: null },
    placement: {
      open: moved ? [] : [account("1410", "Loans & Advances", "open", { division_i_caption: "Short-term loans and advances" })],
      placed: [...(moved ? [account("1410", "Loans & Advances", "chosen", { line: "current_loans", line_caption: "Financial Assets: Loans" })] : []),
        account("5200", "Fire Loss", "same", { statement: "profit_loss", line: "other_expenses", line_caption: "Other expenses", paise: 30_000_00, prior_paise: 0 })],
      reading: "Placed by what the account is called.", menu: MENU,
    },
    notes: ["These are the ledger's balances laid out in Division II's form."],
    framework: framework({ framework: "ind_as", ind_as_from_fy: "2024-25", applies: true }),
  };
}

const divisionI = (held) => ({
  balance_sheet: {
    equity_and_liabilities: [section("Shareholders' Funds", [line("sc", "Share capital", 5_00_000_00, 5_00_000_00), line("rs", "Reserves and surplus", 5_00_000_00, 2_50_000_00)])],
    assets: [section("Current Assets", [line("cash", "Cash and cash equivalents", 6_00_000_00, 5_00_000_00), line("inv", "Inventories", 4_00_000_00, 2_50_000_00)])],
    total_equity_liabilities_paise: 10_00_000_00, total_assets_paise: 10_00_000_00, is_balanced: true,
    total_equity_liabilities_prior_paise: 7_50_000_00, total_assets_prior_paise: 7_50_000_00,
  },
  profit_and_loss: { revenue: [], expenses: [], total_revenue_paise: 0, total_expenses_paise: 0, profit_before_tax_paise: 0, tax_expense_paise: 0, profit_after_tax_paise: 0 },
  comparatives: { present: true, period: { fy_start: "2025-04-01", fy_end: "2026-03-31" }, reason: null }, framework: framework(held),
});
const NOTE = "No accounting standards are recorded for this company, so its statements are in Division I.";

/** Nothing on the page is wider than the window: a caption cut off at the edge is a caption nobody reads. */
async function fits(page) {
  const over = await page.evaluate(() => {
    const main = document.querySelector("main") ?? document.body;
    return main.scrollWidth - main.clientWidth;
  });
  assert.ok(over <= 1, `the page is ${over}px wider than the window`);
}

/** The same document as the year-end statements carry it: every figure also in the rounded unit, here lakhs. */
function inLakhs() {
  const doc = divisionIi();
  const round = (l) => ({ ...l, rounded: Math.round(l.paise / 1_00_000_00), prior_rounded: Math.round(l.prior_paise / 1_00_000_00) });
  const sec = (s) => ({ ...s, lines: s.lines.map(round), total_rounded: Math.round(s.total_paise / 1_00_000_00), prior_total_rounded: Math.round(s.prior_total_paise / 1_00_000_00) });
  const bs = doc.balance_sheet, pl = doc.profit_and_loss;
  return { ...doc, rounding: { unit: "lakhs", label: "in lakhs" },
    balance_sheet: { ...bs, assets: bs.assets.map(sec), equity_and_liabilities: bs.equity_and_liabilities.map(sec),
      total_assets_rounded: 10, total_assets_prior_rounded: 8, total_equity_liabilities_rounded: 10, total_equity_liabilities_prior_rounded: 8 },
    profit_and_loss: { ...pl, revenue: pl.revenue.map(sec), expenses: pl.expenses.map(sec), after_expenses: pl.after_expenses.map(round) } };
}
const YEAR_END = {
  balance_sheet: { equity_and_liabilities: { share_capital: 10_00_000_00 }, assets: { cash_and_bank: 10_00_000_00 },
    total_equity_and_liabilities_paise: 10_00_000_00, total_assets_paise: 10_00_000_00, is_balanced: true },
  profit_loss: { income: {}, expenses: {}, profit_before_tax_paise: 0, tax_expense_paise: 0, profit_after_tax_paise: 0 },
  comparatives: null, trial_balance_hash: "h", fy_start: "2026-04-01", fy_end: "2027-03-31",
  rounding: { unit: "lakhs", label: "in lakhs", permitted_units: ["lakhs"], total_income_paise: 0, comparative: null, current: {
    balance_sheet: { equity_and_liabilities: { share_capital: 10 }, assets: { cash_and_bank: 10 }, total_equity_and_liabilities: 10, total_assets: 10,
      surplus_brought_forward: 0, profit_for_the_year: 0, surplus_carried_forward: 0 },
    profit_loss: { income: {}, expenses: {}, total_income: 0, total_expense: 0, profit_before_tax: 0, tax_expense: 0, profit_after_tax: 0 } } },
};

export const scenarios = [
  {
    id: "the-report-is-division-ii-and-an-account-is-placed",
    title: "the statements run from assets to total comprehensive income, and the waiting account is given its line",
    async run(env) {
      const { page, stub } = env;
      let moved = false;
      const sent = [];
      stub.route({ method: "GET", re: REPORT, reply: () => ok(divisionIi(moved)) });
      stub.route({ method: "PATCH", re: /api\/accounting\/accounts\/1410$/, reply: (_req, body) => { sent.push(JSON.parse(body)); moved = true; return ok({ id: "1410" }); } });
      await page.goto(env.at("/reports/?view=schedule-iii"), { waitUntil: "networkidle" });
      await page.getByText("1 account is not placed yet").waitFor();
      const words = await page.locator("#main-content").innerText();
      const at = (label) => words.toLowerCase().indexOf(label.toLowerCase());
      for (const label of ["Property, Plant and Equipment", "Equity Share capital", "Total equity and liabilities", "Exceptional Items", "Total Comprehensive Income for the period"]) {
        assert.ok(at(label) >= 0, `${label} is not on the page`);
      }
      assert.ok(at("Property, Plant and Equipment") < at("Equity Share capital"), "Division II prints the assets first");
      assert.match(words, /Division II \(Ind AS\)/);
      assert.match(words, /Ind AS, from FY 2024-25/);
      const pick = page.getByLabel("Line for Loans & Advances");
      assert.deepEqual(await pick.locator("optgroup").evaluateAll((g) => g.map((x) => x.label)), ["Current assets"], "only the account's own statement is offered");
      await fits(page);
      await pick.selectOption("current_loans");
      await until(async () => (await page.getByText("1 account is not placed yet").count()) === 0, "the waiting list to empty");
      assert.deepEqual(sent, [{ ind_as_line: "current_loans" }]);
      await page.getByRole("button", { name: "Show where each other account is placed (2)" }).click();
      await page.getByLabel("Find an account").fill("fire");
      assert.equal(await page.getByLabel("Line for Loans & Advances").count(), 0, "the search did not narrow the list");
      assert.deepEqual(await page.getByLabel("Line for Fire Loss").locator("optgroup").evaluateAll((g) => g.map((x) => x.label)), ["Expenses", "Exceptional items"]);
      await fits(page);
    },
  },
  {
    id: "the-standards-are-recorded-and-the-statement-changes-form",
    title: "a company with no standards recorded says so, and recording Ind AS asks for the first year",
    async run(env) {
      const { page, stub } = env;
      let held = { note: NOTE };
      const sent = [];
      stub.route({ method: "GET", re: REPORT, reply: () => ok(held.framework ? divisionIi() : divisionI(held)) });
      stub.route({ method: "PUT", re: FRAMEWORK, reply: (_req, body) => {
        const said = JSON.parse(body); sent.push(said);
        held = { framework: said.framework, ind_as_from_fy: said.ind_as_from_fy };
        return ok(framework(held));
      } });
      await page.goto(env.at("/reports/?view=schedule-iii"), { waitUntil: "networkidle" });
      await page.getByText(NOTE).waitFor();
      await page.getByRole("button", { name: "Record", exact: true }).click();
      await page.getByLabel("Standards followed").selectOption("ind_as");
      const save = page.getByRole("button", { name: "Save", exact: true });
      assert.equal(await save.isDisabled(), true, "Ind AS was offered to be saved with no first year");
      await page.getByLabel("First year under Ind AS").selectOption("2024-25");
      await fits(page);
      await save.click();
      await page.getByText("Ind AS, from FY 2024-25").waitFor();
      assert.deepEqual(sent, [{ client_id: CLIENT_ID, framework: "ind_as", ind_as_from_fy: "2024-25" }]);
      await page.getByText("Total Comprehensive Income for the period").waitFor();
    },
  },
  {
    id: "the-year-end-page-draws-division-ii-in-its-own-unit",
    title: "the year-end statements of an Ind AS company are Division II's, in the unit they are printed in",
    async run(env) {
      const { page, stub } = env;
      const ENGAGEMENT = "eng-ind-as";
      stub.route({ method: "GET", re: new RegExp(`api/year-end/engagements/${ENGAGEMENT}$`), reply: () => ok({ id: ENGAGEMENT, client_id: CLIENT_ID, financial_year: "2026-27", status: "draft" }) });
      stub.route({ method: "GET", re: new RegExp(`api/year-end/${ENGAGEMENT}/financial-statements$`), reply: () => ok({ ...YEAR_END, division_ii: inLakhs() }) });
      stub.route({ method: "GET", re: new RegExp(`api/year-end/${ENGAGEMENT}/financial-statements/versions$`), reply: () => ok([]) });
      await page.goto(env.at(`/year-end/${ENGAGEMENT}/?tab=financial-statements`), { waitUntil: "networkidle" });
      await page.getByText("Property, Plant and Equipment").waitFor();
      const words = await page.locator("#main-content").innerText();
      assert.match(words, /Division II \(Ind AS\)\. Figures: in lakhs/);
      assert.doesNotMatch(words, /Share capital\s+10\b/, "the Division I statement is drawn beside it");
      assert.match(words, /not placed on a line of Division II yet: Loans & Advances/);
      await fits(page);
      // The two years stand beside each other in the narrow column a phone gives this page.
      const [now, before] = await page.getByText("Property, Plant and Equipment").locator("xpath=following-sibling::span").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().top));
      assert.equal(now, before, "last year's figure is under this year's, not beside it");
      await page.getByRole("button", { name: "Profit & Loss", exact: true }).click();
      await page.getByText("Total Comprehensive Income for the period").waitFor();
      await fits(page);
    },
  },
];
