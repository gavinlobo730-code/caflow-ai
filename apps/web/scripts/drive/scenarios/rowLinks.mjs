/**
 * A LIST ROW WITH AN ADDRESS OPENS IN A NEW TAB (POST-A-588, its second slice), driven in a browser.
 *
 * Against a stubbed server, in Chromium, on the client health list:
 *   1. a middle-click on a row (on a cell that is not its link) opens the client's health page in a NEW tab, and the list stays;
 *   2. a Ctrl-click on the row does the same;
 *   3. the row's first cell is a real link to that address (the browser's own "open in new tab" and copied address);
 *   4. a plain click still goes where it went, in the same tab.
 * And, for the third slice, on the Tasks list and a client's stock register, whose rows open a panel inside the page:
 *   5. an address naming a row (`?task=` or `?item=`) opens that row's panel, and each row's first cell is a link to its address;
 *   6. an address naming a row the list does not hold opens nothing and says so.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";

export const group = "row-links";

const ROWS = [
  { id: "h-1", client_id: "c-1", client_name: "Anand Textiles", overall_score: 72, grade: "Good" },
  { id: "h-2", client_id: "c-2", client_name: "Bharat Steel", overall_score: 41, grade: "At Risk" },
];

async function atTheHealthList(env) {
  const { page, stub } = env;
  stub.setTable("health_scores", ROWS);
  await page.goto(`${env.base}/health/`, { waitUntil: "networkidle" });
  await page.getByText("Anand Textiles", { exact: true }).first().waitFor();
}

const row = (page, name) => page.locator("tr", { has: page.getByText(name, { exact: true }) }).first();

async function newTabFrom(page, act) {
  const [tab] = await Promise.all([page.context().waitForEvent("page", { timeout: 6000 }), act()]);
  await tab.waitForLoadState("domcontentloaded").catch(() => {});
  return tab;
}

const FIRM = "00000000-0000-4000-8000-0000000000f1";
const task = (id, title) => ({ id, firm_id: FIRM, client_id: CLIENT_ID, title, description: null, status: "todo", priority: "medium",
  due_date: "2026-10-20", assigned_to: null, created_by: null, created_at: "2026-10-01T05:00:00Z", updated_at: "2026-10-01T05:00:00Z",
  deleted_at: null, clients: { client_name: CLIENT_ROW.client_name } });
const TASKS = [task("t-1", "Reconcile the September bank"), task("t-2", "File the October GSTR-1")];
const ITEMS = [
  { id: "sc1", name: "Copier paper", description: null, hsn_sac: "4802", unit: "NOS", is_active: true, stock_qty_units: 40, avg_cost_paise: 25000, stock_value_paise: 1000000 },
  { id: "sc2", name: "Toner cartridge", description: null, hsn_sac: "8443", unit: "NOS", is_active: true, stock_qty_units: 5, avg_cost_paise: 150000, stock_value_paise: 750000 },
];

async function atTheTasks(env, query) {
  const { page, stub } = env;
  stub.setTable("tasks", TASKS);
  await page.goto(`${env.base}/tasks/${query}`, { waitUntil: "networkidle" });
  await page.locator("tr", { hasText: "Reconcile the September bank" }).first().waitFor();
}

async function atTheStock(env, query) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { inventory: ["read", "write"], accounting: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok(ITEMS) });
  stub.route({ method: "GET", re: /api\/inventory\/items\/sc[12]\/ledger\?/, reply: (req, body, url) => ok({
    item: ITEMS.find((i) => url.pathname.includes(`/items/${i.id}/`)), lines: [],
    opening: { qty_units: "0", value_paise: 0, as_at: "2026-03-31" }, closing: { qty_units: "5", value_paise: 750000, as_at: "2027-03-31" } }) });
  await page.goto(env.at(`/inventory/${query}`), { waitUntil: "networkidle" });
  await page.locator("tr", { hasText: "Copier paper" }).first().waitFor();
}

export const scenarios = [
  {
    id: "a-middle-click-on-a-row-opens-its-page-in-a-new-tab",
    title: "a middle-click on a health row opens the client's page in a new tab and the list stays",
    async run(env) {
      const { page } = env;
      await atTheHealthList(env);
      const before = page.url();
      const r = row(page, "Anand Textiles");
      const box = await r.locator("td").nth(2).boundingBox();
      assert.ok(box, "the row has a second cell to click");
      const tab = await newTabFrom(page, () => page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, { button: "middle" }));
      assert.match(tab.url(), /\/health\/c-1\/?$/, `the new tab is at ${tab.url()}`);
      await tab.close();
      assert.equal(page.url(), before, "the list did not move");
    },
  },
  {
    id: "a-ctrl-click-on-a-row-opens-its-page-in-a-new-tab",
    title: "a Ctrl-click on a health row opens the client's page in a new tab",
    async run(env) {
      const { page } = env;
      await atTheHealthList(env);
      const tab = await newTabFrom(page, () => row(page, "Bharat Steel").locator("td").nth(2).click({ modifiers: ["Control"] }));
      assert.match(tab.url(), /\/health\/c-2\/?$/, `the new tab is at ${tab.url()}`);
      await tab.close();
    },
  },
  {
    id: "the-first-cell-is-a-real-link-and-a-plain-click-still-goes-there",
    title: "the row's first cell is a real link to its address, and a plain click still goes there in the same tab",
    async run(env) {
      const { page } = env;
      await atTheHealthList(env);
      const link = row(page, "Anand Textiles").locator("td").first().locator("a");
      assert.equal(await link.count(), 1, "the first cell holds a link");
      assert.match(String(await link.getAttribute("href")), /\/health\/c-1\/?$/);
      await row(page, "Anand Textiles").locator("td").nth(2).click();
      await until(async () => /\/health\/c-1\/?$/.test(new URL(page.url()).pathname), "a plain click to go to the client's page", 6000);
    },
  },
  {
    id: "a-task-address-opens-its-panel-and-each-row-carries-its-address",
    title: "Tasks: ?task= opens that task's panel, and each row's first cell links to its task's address",
    async run(env) {
      const { page } = env;
      await atTheTasks(env, "?task=t-2");
      const panel = page.getByRole("dialog", { name: "Task Detail" });
      await panel.waitFor();
      assert.match(await panel.innerText(), /File the October GSTR-1/, "the panel open is not the task the address names");
      // The list has a selection column, so the row's link is in its first cell after the checkbox.
      const link = row(page, "Reconcile the September bank").locator("td a[href]").first();
      assert.match(String(await link.getAttribute("href")), /\/tasks\/?\?task=t-1$/);
    },
  },
  {
    id: "a-task-address-the-list-does-not-hold-is-said",
    title: "Tasks: ?task= naming a task the list does not hold opens nothing and says so",
    async run(env) {
      const { page } = env;
      await atTheTasks(env, "?task=t-9");
      await page.getByText("The task this address names is not in this list", { exact: false }).waitFor();
      assert.equal(await page.getByRole("dialog", { name: "Task Detail" }).count(), 0, "a panel opened for a task the list does not hold");
    },
  },
  {
    id: "a-stock-item-address-opens-its-ledger-and-each-row-carries-its-address",
    title: "Stock register: ?item= opens that item's ledger, and each row's first cell links to its item's address",
    async run(env) {
      const { page } = env;
      await atTheStock(env, "?item=sc2");
      await until(async () => /Toner cartridge/.test(await page.getByRole("dialog").first().innerText().catch(() => "")),
        "the ledger of the item the address names", 6000);
      const link = row(page, "Copier paper").locator("td a[href]").first();
      assert.match(String(await link.getAttribute("href")), new RegExp(`/clients/${CLIENT_ID}/inventory/?\\?item=sc1$`));
    },
  },
  {
    id: "a-stock-item-address-the-register-does-not-hold-is-said",
    title: "Stock register: ?item= naming an item the register does not hold opens nothing and says so",
    async run(env) {
      const { page } = env;
      await atTheStock(env, "?item=sc9");
      await page.getByText("The stock item this address names is not in this client's stock register", { exact: false }).waitFor();
    },
  },
];
