/**
 * A SALES LINE NAMES THE LEDGER IT POSTS TO, AND AN ITEM CARRIES THE ONE ITS LINES START FROM (POST-B-177).
 *
 *   1. the column is off until it is asked for, and the client's income ledgers are read only then;
 *   2. it offers income ledgers and nothing else, and a line's choice is sent with the save; a line with none sends none;
 *   3. a draft whose line already posts to a ledger opens with the column shown and sends the ledger back;
 *   4. picking an item puts its own ledger on the line;
 *   5. the product form saves the ledger that was chosen;
 *   6. a ledger that is no longer active is said in the box; a chart that could not be read is said, and never taken for a client with no income ledgers.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ACCOUNTS, ITEM, invoiceDetail } from "../fixtures.mjs";
import { choose, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "sales-ledger";

const EXPORT = { id: "a4", account_code: "4002", account_name: "Export Sales", account_type: "Revenue", is_active: true, client_id: "c1" };
const CLOSED = { id: "a6", account_code: "4003", account_name: "Old Sales", account_type: "Revenue", is_active: false, client_id: "c1" };
const CHART = [...ACCOUNTS, EXPORT, CLOSED];
const READ = /api\/accounting\/accounts\?client_id=/;

/** The draft INV-0009 open in the editor, its one line on `ledger`; the times the chart was read, and the draft's saves. */
async function draft(env, ledger, chart = () => ok(CHART)) {
  const { page, stub } = env;
  const detail = invoiceDetail("draft", "inv-9");
  const reads = [];
  stub.route({ method: "GET", re: READ, reply: () => { reads.push(1); return chart(); } });
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok({ ...detail, lines: detail.lines.map((l) => ({ ...l, income_account_id: ledger })) }) });
  stub.route({ method: "PATCH", re: /sales-invoices\/inv-9$/, reply: () => ok(detail) });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.getByText("Line items").first().waitFor();
  return { reads, box: page.getByLabel("Line 1 sales ledger", { exact: true }) };
}

async function saved(env) {
  env.stub.forgetWrites();
  await env.page.getByRole("button", { name: /^Save draft$/i }).first().click();
  const writes = () => env.stub.writesTo(/sales-invoices\/inv-9$/);
  await until(() => writes().length === 1, "the draft was not sent");
  return JSON.parse(writes()[0].body).lines[0];
}

export const scenarios = [
  {
    id: "the-column-is-asked-for-and-offers-income-ledgers",
    title: "the sales-ledger column is off until asked for, offers the client's active income ledgers, and the choice is sent",
    async run(env) {
      const { reads, box } = await draft(env, null);
      assert.equal(await box.count(), 0);
      assert.equal(reads.length, 0, "the chart was read before anybody asked for the column");
      await env.page.getByLabel("Sales ledger", { exact: true }).check();
      await box.click();
      await env.page.getByRole("option", { name: /Export Sales/ }).waitFor();
      const offered = (await env.page.getByRole("option").allInnerTexts()).join(" | ");
      assert.match(offered, /Sales/); assert.doesNotMatch(offered, /Cash in Hand|Purchases|Old Sales/);
      await env.page.getByRole("option", { name: /Export Sales/ }).click();
      assert.equal((await saved(env)).income_account_id, EXPORT.id);
    },
  },
  {
    id: "a-line-with-no-ledger-sends-none",
    title: "a line nobody gave a ledger leaves it to the server",
    async run(env) {
      await draft(env, null);
      assert.equal("income_account_id" in (await saved(env)), false);
    },
  },
  {
    id: "a-line-on-a-ledger-opens-with-it-and-keeps-it",
    title: "a draft whose line posts to a ledger opens with the column shown, names it, and sends it back",
    async run(env) {
      const { box } = await draft(env, EXPORT.id);
      await until(async () => /Export Sales/.test(`${await box.innerText().catch(() => "")}${await box.inputValue().catch(() => "")}`), "the ledger's name");
      assert.equal(await env.page.getByLabel("Sales ledger", { exact: true }).isDisabled(), true, "the column could be hidden while a line posts to a ledger");
      assert.equal((await saved(env)).income_account_id, EXPORT.id);
    },
  },
  {
    id: "picking-an-item-brings-its-ledger",
    title: "picking a product or service puts its own sales ledger on the line",
    async run(env) {
      const { page, stub } = env;
      // Before the page opens: the picker reads the client's recent items as it mounts.
      stub.route({ method: "GET", re: /api\/service-catalogue\/?\?/, reply: () => ok([{ ...ITEM, id: "sc2", name: "Export consulting", income_account_id: EXPORT.id }]) });
      const { box } = await draft(env, null);
      await page.getByLabel("Line 1 product or service", { exact: true }).click();
      await page.getByRole("option", { name: /Export consulting/ }).first().click();
      await box.waitFor();
      assert.equal((await saved(env)).income_account_id, EXPORT.id);
    },
  },
  {
    id: "a-product-keeps-its-ledger",
    title: "the product form saves the sales ledger that was chosen",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: READ, reply: () => ok(CHART) });
      stub.route({ method: "POST", re: /api\/service-catalogue\/?$/, reply: () => ok({ ...ITEM, id: "sc-new" }) });
      await page.goto(env.at("/sales/invoices/new/edit/"), { waitUntil: "networkidle" });
      await page.getByLabel("Line 1 product or service", { exact: true }).click();
      await page.locator("[role=listbox] [role=option]", { hasText: "Add Product/Service" }).first().click();
      await page.getByRole("button", { name: "New Product/Service" }).click();
      const form = page.getByRole("dialog", { name: "New Product/Service" });
      await form.getByPlaceholder("e.g. Statutory Audit, Steel Rod").fill("Export consulting");
      await choose(form, "service");
      await form.getByLabel("Sales ledger", { exact: true }).click();
      await page.getByRole("option", { name: /Export Sales/ }).click();
      await form.getByRole("button", { name: "Create", exact: true }).click();
      const writes = () => stub.writesTo(/api\/service-catalogue\/?$/).filter((w) => w.method === "POST");
      await until(() => writes().length === 1, "the product was not sent");
      assert.equal(JSON.parse(writes()[0].body).income_account_id, EXPORT.id);
    },
  },
  {
    id: "an-archived-ledger-is-said",
    title: "a line whose ledger is no longer active says so in the box, not that nothing was chosen",
    async run(env) {
      const { box } = await draft(env, CLOSED.id);
      await until(async () => /Not an active income ledger/.test(await box.innerText()), "the box's words");
    },
  },
  {
    id: "an-unread-chart-is-said",
    title: "a chart that could not be read is said beside the lines",
    async run(env) {
      await draft(env, EXPORT.id, () => refuse("The chart could not be read.", 500));
      await env.page.getByText("The client's income ledgers could not be read. Reload the page to choose one.").waitFor();
    },
  },
];
