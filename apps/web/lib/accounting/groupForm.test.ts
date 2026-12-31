import { test } from "node:test";
import assert from "node:assert/strict";
import { memberBody, memberForm, rateText, yearBody, yearForm } from "./groupForm.ts";

const LINES = {
  balance_sheet: [{ line: "Share capital", side: "equity_and_liabilities", at_the_day_bought: false }, { line: "Reserves and surplus", side: "equity_and_liabilities", at_the_day_bought: false },
    { line: "Inventories", side: "assets", at_the_day_bought: true }],
  profit_and_loss: [{ line: "Revenue from operations", side: "income", at_the_day_bought: false }],
} as const;
const STORED = {
  name: "Mehta Austin", kind: "subsidiary", member_client_id: null, country: "United States", currency: "USD", operation: "non_integral", holding_bps: 7_550, voting_bps: null, control_nature: null,
  control_from: "2025-04-01", control_to: null, investment_account_id: "a1", investment_paise: 0, capital_at_control: 100_000, reserves_at_control: -25_050, preference_at_control: 0,
  rate_at_control: 83.1234, minority_bears_losses: false, left_out: null, left_out_reason: null,
} as const;

test("a member opened and saved without a change is the member that was stored", () => {
  const { body } = memberBody("c1", memberForm(STORED, 2), 2);
  assert.deepEqual(body, { client_id: "c1", ...STORED, rate_at_control: "83.1234" });
});

test("an investment left empty is the whole balance of its account, and nil is nil", () => {
  assert.equal(memberBody("c1", { ...memberForm(STORED, 2), investment: "" }, 2).body?.investment_paise, null);
  assert.equal(memberForm(STORED, 2).investment, "0.00");
});

test("a member in a currency with no decimals is read in that currency and its investment in rupees", () => {
  const { body } = memberBody("c1", { ...memberForm(null, 0), currency: "JPY", capital: "5,000", reserves: "-12", investment: "1,250.50" }, 0);
  assert.deepEqual([body?.capital_at_control, body?.reserves_at_control, body?.investment_paise], [5000, -12, 125_050]);
});

test("a box that cannot be read stops the save and is named", () => {
  const { body, problem } = memberBody("c1", { ...memberForm(STORED, 2), capital: "1,2,5", holding: "eighty" }, 2);
  assert.equal(body, null);
  assert.match(problem ?? "", /^The holding, Share capital on that day: /);
});

test("a branch is the client's own whole and is never left out, whatever the boxes held before the choice", () => {
  const { body } = memberBody("c1", { ...memberForm(STORED, 2), kind: "branch", holding: "60", leftOut: "temporary", leftOutReason: "To be sold" }, 2);
  assert.deepEqual([body?.holding_bps, body?.voting_bps, body?.left_out, body?.left_out_reason], [10_000, null, null, null]);
});

test("what is stated for a year reads back as itself, a line left empty is not sent, and a nil typed is", () => {
  const stored = {
    closing_rate: "84.50000000", average_rate: 83, rate_source: "FBIL", statement_to: "2025-12-31", brought_forward_paise: 0, other_movement_paise: -40_000, preference_amount: 0, preference_dividend: 0,
    absorbed_before_paise: null, policy_note: null, statement: { balance_sheet: { "Share capital": 100_000, "Reserves and surplus": -5_000 }, profit_and_loss: { "Revenue from operations": 0 } },
    stated_figures: { Inventories: 8_200_000 },
  };
  const about = { unit: 2, foreign: true, statesItsOwn: true, integral: true };
  const { body } = yearBody("c1", "2025-26", yearForm(stored, 2), LINES, about);
  assert.deepEqual(body, { client_id: "c1", financial_year: "2025-26", ...stored, closing_rate: "84.5", average_rate: "83" });
  assert.equal("Inventories" in (body?.statement?.balance_sheet ?? {}), false);
});

test("a member whose books are kept here states no statement and no rate", () => {
  const typed = { ...yearForm(null, 2), closingRate: "84", own: { "Share capital": "5" }, rupees: { Inventories: "7" }, preference: "10" };
  const { body } = yearBody("c1", "2025-26", typed, LINES, { unit: 2, foreign: false, statesItsOwn: false, integral: false });
  assert.deepEqual([body?.closing_rate, body?.statement, body?.stated_figures, body?.preference_amount, body?.absorbed_before_paise], [null, null, {}, 1_000, null]);
});

test("an unread line of the statement is named by the line, and by which of its two boxes", () => {
  const about = { unit: 2, foreign: true, statesItsOwn: true, integral: true };
  const { problem } = yearBody("c1", "2025-26", { ...yearForm(null, 2), own: { "Share capital": "x" }, rupees: { Inventories: "y" } }, LINES, about);
  assert.match(problem ?? "", /^Share capital, Inventories in rupees: /);
});

test("a rate shows the digits it has", () => {
  assert.deepEqual([rateText(83.1234), rateText("84.50000000"), rateText(0.00000012), rateText(100), rateText(null)], ["83.1234", "84.5", "0.00000012", "100", ""]);
});
