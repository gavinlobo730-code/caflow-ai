/**
 * A CLIENT'S OWN GROUPS OF ACCOUNTS AND THE STATEMENTS BY GROUP (POST-B-189), driven against a stand-in server.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";

export const group = "account-groups";

const LIST = /\/api\/chart-groups\?/;
const ADD = /\/api\/chart-groups$/;
const PUT = /\/api\/chart-groups\/accounts$/;
const HEADINGS = /\/api\/chart-groups\/from-headings$/;
const STATEMENT = /\/api\/chart-groups\/statement\?/;
const KINDS = { Asset: "Assets", Liability: "Liabilities", Equity: "Capital and reserves", Revenue: "Income", Expense: "Expenses" };

async function openGroups(env) {
  const { page, stub } = env;
  const held = { groups: [{ id: "g1", name: "Current Assets", kind: "Asset", parent_id: null, depth: 0, accounts: 0 }], home: {} };
  const account = (id, code, name, kind) => ({ id, account_code: code, account_name: name, kind, is_active: true, group_id: held.home[id] ?? null });
  stub.route({ method: "GET", re: LIST, reply: () => ok({ groups: held.groups, kinds: KINDS, from_headings: 2, accounts: [account("a1", "1001", "Cash in Hand", "Asset"), account("a2", "4001", "Sales", "Revenue")] }) });
  stub.route({ method: "POST", re: ADD, delay: 400, reply: (_req, body) => { const b = JSON.parse(body); held.groups = [...held.groups, { id: "g2", name: b.name, kind: b.kind, parent_id: b.parent_id, depth: 1, accounts: 0 }]; return ok({ id: "g2" }); } });
  stub.route({ method: "PUT", re: PUT, reply: (_req, body) => { const b = JSON.parse(body); for (const a of b.account_ids) held.home[a] = b.group_id; return ok({ accounts: b.account_ids.length }); } });
  stub.route({ method: "POST", re: HEADINGS, reply: () => ok({ groups: 1, accounts: 2 }) });
  await page.goto(env.at("/accounting/?tab=coa&view=groups"), { waitUntil: "networkidle" });
  await page.getByRole("cell", { name: "Current Assets", exact: true }).waitFor({ timeout: 15000 });
}

const row = (r, id, name, kind, depth, under, a, b) => ({ row: r, id, code: "", name, kind, depth, under, figures: { 0: a, 1: b, total_debit_paise: a, total_credit_paise: b } });

export const scenarios = [
  {
    id: "a-group-is-made-under-another-once-and-an-account-is-put-in-it",
    title: "A new group goes under another on a double press once; a ticked account is moved into it and the table then says so",
    async run(env) {
      const { page, stub } = env;
      await openGroups(env);
      stub.forgetWrites();
      await page.getByRole("button", { name: "Add a group under Current Assets" }).click();
      await page.getByLabel("Name", { exact: true }).fill("Banks");
      await sameTickDouble(page.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, ADD, 1, "one group on a double press", "POST");
      assert.deepEqual([JSON.parse(stub.writesTo(ADD, "POST")[0].body)].map((b) => [b.name, b.kind, b.parent_id])[0], ["Banks", "Asset", "g1"]);
      const card = page.getByLabel("Accounts in the groups");
      assert.equal(await card.getByRole("cell", { name: "Sales" }).count(), 0, "one kind at a time");
      await card.getByLabel("Tick Cash in Hand").check();
      await card.getByLabel("Put the ticked accounts in").selectOption("g2");
      await card.getByRole("button", { name: "Move 1 account" }).click();
      await expectWrites(stub, PUT, 1, "the account is moved", "PUT");
      assert.deepEqual(JSON.parse(stub.writesTo(PUT, "PUT")[0].body).account_ids, ["a1"]);
      await card.getByRole("cell", { name: "Banks" }).waitFor();
    },
  },
  {
    id: "a-refusal-is-the-servers-own-words-and-the-headings-are-one-press",
    title: "A group that cannot go there is refused in the server's words; the chart's own headings make the first groups",
    async run(env) {
      const { page, stub } = env;
      await openGroups(env);
      stub.route({ method: "POST", re: ADD, ...refuse("There is already a group called Banks there.", 422) });
      await page.getByRole("button", { name: "New group" }).click();
      await page.getByLabel("Name", { exact: true }).fill("Banks");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText("There is already a group called Banks there.").waitFor();
      assert.equal(await page.getByLabel("Name", { exact: true }).inputValue(), "Banks", "what was typed is kept");
      await page.getByRole("button", { name: /Start from the chart's own headings \(2\)/ }).click();
      await page.getByText("are in groups of that name").waitFor();
    },
  },
  {
    id: "the-profit-and-loss-opens-group-by-group",
    title: "By group, a statement shows the groups with their totals and opens to the accounts; a closed group hides what is under it",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: STATEMENT, reply: () => ok({ statement: "profit-loss", basis: "accrual", has_groups: true, kinds: KINDS, totals: [{ Revenue: 9000000, Expense: 6900000, net_profit_paise: 2100000 }],
        rows: [row("account", "a2", "Sales", "Revenue", 0, null, 9000000), row("group", "g", "Office costs", "Expense", 0, null, 6900000), row("group", "h", "Premises", "Expense", 1, "g", 6000000), row("account", "a5", "Rent", "Expense", 2, "h", 6000000),
          row("account", "a6", "Postage", "Expense", 1, "g", 900000)] }) });
      await page.goto(env.at("/reports/?report=pl"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "By group" }).click();
      await page.getByRole("button", { name: "Office costs" }).waitFor();
      assert.match(page.url(), /grouped=1/);
      assert.equal(await page.getByRole("button", { name: "Rent" }).count(), 0);
      await page.getByRole("button", { name: "Office costs" }).click();
      await page.getByRole("button", { name: "Postage" }).waitFor();
      assert.equal(await page.getByRole("button", { name: "Rent" }).count(), 0, "Premises is still closed");
      await page.getByRole("button", { name: "Open every group" }).click();
      await page.getByRole("button", { name: "Rent" }).waitFor();
      await page.getByRole("cell", { name: "Total expenses" }).waitFor();
      await page.getByRole("button", { name: "Close every group" }).click();
      await until(async () => (await page.getByRole("button", { name: "Postage" }).count()) === 0, "every group closes");
    },
  },
  {
    id: "a-statement-by-group-that-could-not-be-read-is-said",
    title: "A refusal is shown in its own words and never as a statement of nothing",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: STATEMENT, ...refuse("The server is busy. Try again in a minute.", 503) });
      await page.goto(env.at("/reports/?report=tb&grouped=1"), { waitUntil: "networkidle" });
      await page.getByText("The server is busy. Try again in a minute.").waitFor({ timeout: 40000 });
      assert.equal(await page.getByText("Nothing is posted in these dates").count(), 0);
    },
  },
];
