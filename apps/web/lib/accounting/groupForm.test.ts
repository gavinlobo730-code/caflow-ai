import { test } from "node:test";
import assert from "node:assert/strict";
import { mayHaveSteps, memberBody, memberForm, oneMoreStep, rateText, yearBody, yearForm } from "./groupForm.ts";

const LINES = {
  balance_sheet: [{ line: "Share capital", side: "equity_and_liabilities", at_the_day_bought: false }, { line: "Reserves and surplus", side: "equity_and_liabilities", at_the_day_bought: false },
    { line: "Inventories", side: "assets", at_the_day_bought: true }],
  profit_and_loss: [{ line: "Revenue from operations", side: "income", at_the_day_bought: false }],
  cash: [{ line: "Operating activities", section: "operating" }, { line: "Investments", section: "investing" }, { line: "Interest paid", section: "financing" }],
} as const;
const STORED = {
  name: "Mehta Austin", kind: "subsidiary", member_client_id: null, country: "United States", currency: "USD", operation: "non_integral", holding_bps: 7_550, voting_bps: null, control_nature: null,
  control_from: "2025-04-01", control_to: null, investment_account_id: "a1", investment_paise: 0, capital_at_control: 100_000, reserves_at_control: -25_050, preference_at_control: 0,
  rate_at_control: 83.1234, minority_bears_losses: false, left_out: null, left_out_reason: null, holding_changes: [],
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
    stated_figures: { Inventories: 8_200_000 }, consideration_paise: 100, consideration_cash_paise: 0,
    cash_flow: { operating: -5, working_capital: 0, income_tax: -2, investing: { Investments: 0 }, financing: { "Interest paid": -700 }, opening: 0, closing: -705 },
  };
  const about = { unit: 2, foreign: true, statesItsOwn: true, integral: true, statesItsCash: true, hasAPrice: true };
  const { body } = yearBody("c1", "2025-26", yearForm(stored, 2, LINES), LINES, about);
  assert.deepEqual(body, { client_id: "c1", financial_year: "2025-26", ...stored, closing_rate: "84.5", average_rate: "83" });
  assert.equal("Inventories" in (body?.statement?.balance_sheet ?? {}), false);
});

test("a member whose books are kept here states no statement and no rate", () => {
  const typed = { ...yearForm(null, 2), closingRate: "84", own: { "Share capital": "5" }, rupees: { Inventories: "7" }, preference: "10" };
  const { body } = yearBody("c1", "2025-26", typed, LINES, { unit: 2, foreign: false, statesItsOwn: false, integral: false, statesItsCash: false, hasAPrice: false });
  assert.deepEqual([body?.closing_rate, body?.statement, body?.stated_figures, body?.preference_amount, body?.absorbed_before_paise], [null, null, {}, 1_000, null]);
});

test("an unread line of the statement is named by the line, and by which of its two boxes", () => {
  const about = { unit: 2, foreign: true, statesItsOwn: true, integral: true, statesItsCash: false, hasAPrice: false };
  const { problem } = yearBody("c1", "2025-26", { ...yearForm(null, 2), own: { "Share capital": "x" }, rupees: { Inventories: "y" } }, LINES, about);
  assert.match(problem ?? "", /^Share capital, Inventories in rupees: /);
});

test("a rate shows the digits it has", () => {
  assert.deepEqual([rateText(83.1234), rateText("84.50000000"), rateText(0.00000012), rateText(100), rateText(null)], ["83.1234", "84.5", "0.00000012", "100", ""]);
});

test("shares bought and sold in steps read back as themselves, and a figure left to the books is null and not nil", () => {
  const stored = { ...STORED, kind: "associate", currency: memberForm(null, 2).currency, operation: null, rate_at_control: null, holding_bps: 2_500,
    holding_changes: [{ changed_on: "2025-10-01", bps: 550, equity: 56_000, profit_before: 0 }, { changed_on: "2026-01-01", bps: -300, equity: null, profit_before: null }] } as const;
  const form = memberForm(stored, 2);
  assert.deepEqual(form.steps.map((s) => [s.what, s.percent, s.equity, s.profit]), [["bought", "5.50", "560.00", "0.00"], ["sold", "3", "", ""]]);
  assert.deepEqual(memberBody("c1", form, 2).body?.holding_changes, stored.holding_changes);
});

test("steps are sent only for what the server works them out for", () => {
  const typed = { ...memberForm(null, 2), steps: oneMoreStep([]) };
  assert.deepEqual([mayHaveSteps(typed), memberBody("c1", typed, 2).body?.holding_changes?.length], [true, 1]);
  for (const part of [{ kind: "joint_venture" }, { kind: "branch" }, { currency: "USD" }] as const) assert.deepEqual(memberBody("c1", { ...typed, ...part }, 2).body?.holding_changes, []);
});

test("each step keeps a name of its own when one before it is taken off", () => {
  const three = oneMoreStep(oneMoreStep(oneMoreStep([])));
  assert.deepEqual(oneMoreStep(three.slice(1)).map((s) => s.key), [1, 2, 3]);
});

test("a step that cannot be read is named by which step it is", () => {
  const [step] = oneMoreStep([]);
  const { problem } = memberBody("c1", { ...memberForm(null, 2), steps: [step, { ...step, key: 2, what: "sold", percent: "five" }] }, 2);
  assert.match(problem ?? "", /^What was sold in step 2: /);
});

test("what only a subsidiary has is not sent for another kind, whatever the boxes held before the choice", () => {
  const typed = { ...memberForm(STORED, 2), minorityBearsLosses: true, preference: "50" };
  const sent = (kind: "subsidiary" | "associate" | "joint_venture") => { const { body } = memberBody("c1", { ...typed, kind }, 2); return [body?.minority_bears_losses, body?.preference_at_control]; };
  assert.deepEqual([sent("subsidiary"), sent("associate"), sent("joint_venture")], [[true, 5_000], [false, 5_000], [false, 0]]);
});

test("no cash flow is stated while every box of it is empty, and one of nil is once a nil is typed", () => {
  const about = { unit: 2, foreign: false, statesItsOwn: true, integral: false, statesItsCash: true, hasAPrice: true };
  const empty = yearForm(null, 2, LINES);
  assert.deepEqual([yearBody("c1", "2025-26", empty, LINES, about).body?.cash_flow, yearBody("c1", "2025-26", empty, LINES, about).body?.consideration_paise], [null, null]);
  assert.deepEqual(yearBody("c1", "2025-26", { ...empty, closingCash: "0" }, LINES, about).body?.cash_flow,
    { operating: 0, working_capital: 0, income_tax: 0, investing: {}, financing: {}, opening: 0, closing: 0 });
  const { problem } = yearBody("c1", "2025-26", { ...empty, cash: { "Interest paid": "1,2" }, priceInCash: "x" }, LINES, about);
  assert.match(problem ?? "", /^Interest paid, The price in cash: /);
});
