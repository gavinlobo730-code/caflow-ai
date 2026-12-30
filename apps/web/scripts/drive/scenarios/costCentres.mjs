/**
 * SUB-CENTRES, SHARED COSTS, BUDGETS AND A BALANCE SHEET BY COST CENTRE, AND THE CENTRE OF A JOURNAL LINE (POST-B-182), driven against a stand-in server.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, pick, sameTickDouble, until } from "../kit.mjs";

export const group = "cost-centres";

const LIST = /\/api\/cost-centres\?/;
const YEAR = /\/api\/cost-centres\/allocation\?/;
const SHARED = /\/api\/cost-centres\/shared-costs/;
const BUDGET = /\/api\/cost-centres\/cc-n\/budget$/;
const PARENT = /\/api\/cost-centres\/cc-s\/parent$/;
const SHEET = /\/api\/cost-centres\/balance-sheet\?/;
const JOURNAL = /\/accounting\/journal$/;
const CENTRES = [{ id: "cc-n", code: "N", name: "North", is_active: true }, { id: "cc-s", code: "S", name: "Shop", is_active: true }, { id: "cc-o", code: "O", name: "Old depot", is_active: false }];

const sums = (income, expense, shared) => ({ income_paise: income, expense_paise: expense, shared_paise: shared, result_paise: income - expense });
const RENT = { account_id: "a5", account_name: "Rent", kind: "expense", own_paise: 0, shared_paise: 6000000, actual_paise: 6000000, budget_paise: null, difference_paise: null };
const row = (id, name, parent, more = {}) => ({ cost_centre_id: id, name, parent_id: parent, depth: parent ? 1 : 0, has_sub_centres: false, with_sub_centres: null, budget: null, accounts: [RENT], ...sums(50000000, 6000000, 6000000), ...more });

/** The tab, with what the server holds kept in `held` so that a saved change is read back. */
async function openTab(env) {
  const { page, stub } = env;
  const held = { under: null, budget: null, rules: [] };
  const tree = () => ({
    rows: [
      row("cc-n", "North", null, {
        has_sub_centres: Boolean(held.under), with_sub_centres: held.under ? sums(100000000, 12000000, 12000000) : null,
        budget: held.budget === null ? null : { income_budget_paise: 0, income_actual_paise: 0, expense_budget_paise: held.budget, expense_actual_paise: 6000000 },
        accounts: [{ ...RENT, budget_paise: held.budget, difference_paise: held.budget === null ? null : 6000000 - held.budget }],
      }),
      row("cc-s", "Shop", held.under),
    ],
    no_centre: { name: "No cost centre", ...sums(0, 300000, 0) }, said: ["The part of Rent with no cost centre is shared from April 2026."],
  });
  stub.route({ method: "GET", re: LIST, reply: () => ok({ cost_centres: CENTRES }) });
  stub.route({ method: "GET", re: YEAR, reply: () => ok({ financial_year: "2026-27", centres: [], unallocated: null, centres_with_no_activity: [], notes: [], tree: tree() }) });
  stub.route({ method: "GET", re: SHARED, reply: () => ok({ rules: held.rules, bases: { percent: "By percentages", equal: "In equal parts", income: "By what each earned that month" },
    accounts: [{ id: "a5", account_code: "5000", account_name: "Rent", account_type: "Expense" }] }) });
  stub.route({ method: "PUT", re: PARENT, reply: (_req, body) => { held.under = JSON.parse(body).parent_id; return ok({ cost_centre_id: "cc-s", parent_id: held.under }); } });
  stub.route({ method: "PUT", re: BUDGET, reply: (_req, body) => { held.budget = JSON.parse(body).budget_paise; return ok({ budget_paise: held.budget }); } });
  stub.route({ method: "POST", re: SHARED, delay: 400, reply: (_req, body) => { const b = JSON.parse(body); held.rules = [{ id: "r1", account_id: b.account_id, account_name: "Rent", from_month: b.from_month, basis: b.basis,
    shares: Object.fromEntries(b.shares.map((s) => [s.cost_centre_id, s.share_bps])) }]; return ok(held.rules[0]); } });
  await page.goto(env.at("/accounting/?tab=cost-centres"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "North", exact: true }).waitFor({ timeout: 15000 });
}

export const scenarios = [
  {
    id: "a-centre-goes-under-another-and-its-totals-are-shown",
    title: "Choosing the centre above sends it, and the row of the one above then shows the total with those under it",
    async run(env) {
      const { page, stub } = env;
      await openTab(env);
      stub.forgetWrites();
      await page.getByLabel("The centre Shop is under").selectOption({ label: "North" });
      await expectWrites(stub, PARENT, 1, "one centre put under another", "PUT");
      assert.deepEqual(JSON.parse(stub.writesTo(PARENT, "PUT")[0].body).parent_id, "cc-n");
      await page.getByText("North, with the centres under it").waitFor();
      await page.getByText("₹10,00,000.00").waitFor();
    },
  },
  {
    id: "a-budget-is-typed-read-and-taken-away",
    title: "A centre's row opens into its accounts; an unreadable budget is refused on the screen, a good one is sent in paise and shown beside what was spent",
    async run(env) {
      const { page, stub } = env;
      await openTab(env);
      await page.getByRole("button", { name: "North", exact: true }).click();
      await page.getByRole("button", { name: "Change the budget of Rent" }).click();
      const box = page.getByLabel("For the year 2026-27 (₹)");
      stub.forgetWrites();
      await box.fill("fifty");
      await page.getByRole("button", { name: "Save the budget" }).click();
      await page.getByText("The budget is not readable.").waitFor();
      assert.equal(stub.writesTo(BUDGET, "PUT").length, 0);
      await box.fill("50,000");
      await page.getByRole("button", { name: "Save the budget" }).click();
      await expectWrites(stub, BUDGET, 1, "the budget", "PUT");
      assert.equal(JSON.parse(stub.writesTo(BUDGET, "PUT")[0].body).budget_paise, 5000000);
      await page.getByText("₹60,000.00 of ₹50,000.00").waitFor();
      await page.getByRole("button", { name: "Remove the budget of Rent" }).click();
      await until(() => stub.writesTo(BUDGET, "PUT").length === 2, "the budget is taken away");
      assert.equal(JSON.parse(stub.writesTo(BUDGET, "PUT")[1].body).budget_paise, null);
    },
  },
  {
    id: "a-cost-is-shared-once-between-the-centres-ticked",
    title: "Sharing a cost asks for two centres and readable percentages, sends basis points once on a double press, and the rule is then listed in words",
    async run(env) {
      const { page, stub } = env;
      await openTab(env);
      const card = page.getByLabel("Shared costs", { exact: true });
      await card.getByRole("button", { name: "Share a cost" }).click();
      await pick(page, card.getByLabel("Account to share"), "Rent");
      await card.getByLabel("From the month").fill("2026-04");
      await card.getByRole("checkbox", { name: "North" }).check();
      const save = card.getByRole("button", { name: "Save", exact: true });
      assert.ok(await save.isDisabled(), "one centre alone is not a share");
      await card.getByRole("checkbox", { name: "Shop" }).check();
      assert.equal(await card.getByRole("checkbox", { name: "Old depot" }).count(), 0, "a retired centre is not offered");
      await card.getByLabel("Share of North, per cent").fill("60%%");
      await card.getByLabel("Share of Shop, per cent").fill("40");
      stub.forgetWrites();
      await save.click();
      await card.getByText("The share of North is not a percentage.").waitFor();
      await card.getByLabel("Share of North, per cent").fill("60");
      await sameTickDouble(save);
      await expectWrites(stub, SHARED, 1, "one rule on a double press", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(SHARED, "POST")[0].body).shares, [{ cost_centre_id: "cc-n", share_bps: 6000 }, { cost_centre_id: "cc-s", share_bps: 4000 }]);
      await card.getByText(/by percentages: North 60%, Shop 40%/).waitFor();
    },
  },
  {
    id: "a-balance-sheet-is-drawn-when-asked-and-a-refusal-is-said",
    title: "Nothing is read until it is asked for; the columns are the server's; a refusal is not an empty sheet",
    async run(env) {
      const { page, stub } = env;
      await openTab(env);
      const card = page.getByLabel("Balance sheet by cost centre");
      stub.route({ method: "GET", re: SHEET, ...refuse("That cost centre was not found.", 404) });
      await card.getByRole("button", { name: "Show it" }).click();
      await card.getByText("That cost centre was not found.").waitFor();
      const column = (id, name, assets, earlier, year, rest) => ({ cost_centre_id: id, name, assets_paise: assets, liabilities_and_capital_paise: 0, result_of_earlier_years_paise: earlier, result_of_the_year_paise: year, owed_to_the_rest_paise: rest });
      stub.route({ method: "GET", re: SHEET, reply: () => ok({ as_at: "2026-09-30", under: null, note: "A centre's own lines do not balance.", lines: [{ account_id: "a1", account_name: "Cash in Hand", kind: "asset", amounts_paise: [10000000, 41000000], total_paise: 51000000 }],
        columns: [column("cc-n", "North", 10000000, 10000000, 50000000, -50000000), column(null, "No cost centre", 41000000, 0, -9000000, 50000000)] }) });
      await card.getByRole("button", { name: "Show it" }).click();
      await card.getByRole("cell", { name: "Cash in Hand" }).waitFor();
      await card.getByRole("cell", { name: "Put in by the rest of the business" }).waitFor();
      assert.equal(await card.getByText("That cost centre was not found.").count(), 0);
    },
  },
  {
    id: "a-journal-line-says-its-cost-centre",
    title: "A manual journal's line can name a centre, a retired one is not offered, and what is saved carries it",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: LIST, reply: () => ok({ cost_centres: CENTRES }) });
      stub.route({ method: "POST", re: JOURNAL, reply: () => ok({ id: "j-1" }) });
      await page.goto(env.at("/accounting/journal/new/edit/"), { waitUntil: "networkidle" });
      await page.fill("#je-narration", "Being cash sale");
      await pick(page, page.locator("#je-account-l0"), "Cash in Hand");
      await pick(page, page.locator("#je-account-l1"), "Sales");
      const centres = page.getByLabel("Cost centre", { exact: true });
      assert.equal(await centres.first().locator("option").count(), 3, "no centre, North and Shop");
      await centres.nth(1).selectOption({ label: "Shop" });
      await page.getByLabel("Debit", { exact: true }).first().fill("100");
      await page.getByLabel("Credit", { exact: true }).nth(1).fill("100");
      stub.forgetWrites();
      await page.getByRole("button", { name: "Save Draft", exact: true }).click();
      await expectWrites(stub, JOURNAL, 1, "the entry is saved", "POST");
      const lines = JSON.parse(stub.writesTo(JOURNAL, "POST")[0].body).lines;
      assert.equal(lines[1].cost_centre_id, "cc-s");
      assert.ok(!lines[0].cost_centre_id);
    },
  },
];
