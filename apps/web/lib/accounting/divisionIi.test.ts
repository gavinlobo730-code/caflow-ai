/** Which figure of a Division II document a page draws (POST-B-342): paise, or the unit the statements are printed in, for every figure on it. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { drawn, type DivisionIiDocument } from "./divisionIi.ts";

const line = (label: string, more = {}) => ({ label, paise: 12_34_567_00, prior_paise: 1_00_000_00, rounded: 12, prior_rounded: 1, ...more });
const section = (heading: string, lines: ReturnType<typeof line>[]) => ({
  heading, lines, total_label: `Total ${heading}`, total_paise: 12_34_567_00, prior_total_paise: 1_00_000_00, total_rounded: 12, prior_total_rounded: 1,
});
const document = (rounding: DivisionIiDocument["rounding"]) => ({
  division: "II", rounding, notes: [],
  balance_sheet: {
    assets: [section("Current assets", [line("Inventories")])],
    equity_and_liabilities: [section("Current liabilities", [line("Trade payables", {
      parts: [{ label: "(A)", paise: 2_34_567_00, prior_paise: null, rounded: 2, prior_rounded: null }] })])],
    total_assets_paise: 12_34_567_00, total_assets_prior_paise: 1_00_000_00, total_assets_rounded: 12, total_assets_prior_rounded: 1,
    total_equity_liabilities_paise: 12_34_567_00, total_equity_liabilities_prior_paise: 1_00_000_00,
    total_equity_liabilities_rounded: 12, total_equity_liabilities_prior_rounded: 1, is_balanced: true,
  },
  profit_and_loss: {
    revenue: [section("Income", [line("Revenue From Operations")])], expenses: [section("Expenses", [line("Other expenses")])],
    after_expenses: [line("Profit/(loss) for the period", { code: "profit_for_period" })],
  },
}) as unknown as DivisionIiDocument;

test("with no unit recorded every figure is in paise", () => {
  const out = drawn(document(undefined));
  assert.equal(out.assets[0].lines[0].paise, 12_34_567_00);
  assert.equal(out.assets[0].total_paise, 12_34_567_00);
  assert.equal(out.assets[0].totalLabel, "Total Current assets");
});

test("in the statements' unit no figure is left in paise, a payables part and the closing profit included", () => {
  const out = drawn(document({ unit: "lakhs", label: "₹ in lakhs" }));
  const figures = JSON.stringify(out);
  assert.doesNotMatch(figures, /1234567|10000000|23456700/, "a figure in paise is drawn beside rounded ones");
  assert.equal(out.equityAndLiabilities[0].lines[0].parts?.[0].paise, 2);
  assert.equal(out.equityAndLiabilities[0].lines[0].parts?.[0].prior_paise, null, "a part not known became a figure");
});
