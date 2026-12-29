/**
 * A LIST THAT DRAWS ITS OWN ROWS IS SEARCHED AND PUT IN ORDER (POST-A-157), in a real browser: a word finds its row, a heading orders the list and says how, a list whose search
 * matches nothing says so with the way back, and a tick for every row takes only the rows on the screen.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { expectWrites, until } from "../kit.mjs";
import { RECURRING_INVOICE } from "./dates.mjs";

export const group = "list-tools";

const asset = (n, name, cost, day, over = {}) => ({
  id: `asset-${n}`, asset_code: `FA-${String(n).padStart(3, "0")}`, asset_name: name, asset_category: "Computers and data processing", location: null, custodian: null,
  purchase_date: day, purchase_cost_paise: cost, salvage_value_paise: 0, depreciation_method: "WDV", wdv_rate_percent: 63, useful_life_years: 3,
  accumulated_depreciation_paise: 0, depreciation_posted_through: null, is_disposed: false, component_of: null, ...over,
});
const ASSETS = [
  asset(1, "Reception laptop", 5500000, "2026-04-10"), asset(2, "Server", 42000000, "2026-05-02", { location: "Pune office" }), asset(3, "Printer", 1200000, "2026-06-15"),
  ...Array.from({ length: 9 }, (_, i) => asset(i + 4, `Desk ${i + 1}`, 900000 + i * 1000, "2026-07-01")),
];

export const scenarios = [
  {
    id: "the-asset-register-is-searched-and-put-in-order",
    title: "Fixed Assets > Register: a word finds an asset by its name or its place, a heading orders by cost and says so, and a search that matches nothing can be cleared",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("fixed_assets", ASSETS);
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      const table = page.locator("table", { has: page.getByRole("columnheader", { name: "Asset Name" }) });
      const names = () => table.locator("tbody tr td:nth-child(3)").allInnerTexts();
      const box = page.getByLabel("Search the asset register");
      await until(async () => (await names()).length === 12, "the twelve assets");
      await box.fill("pune");
      await until(async () => (await names()).join() === "Server", "the one asset in Pune");
      await page.getByText("1 of 12").waitFor();
      await box.fill("zzz");
      await page.getByText("Nothing here matches “zzz”.").waitFor();
      await page.getByRole("button", { name: "Clear the search" }).click();
      await until(async () => (await names()).length === 12, "every asset again");
      const cost = table.getByRole("columnheader", { name: "Cost" });
      assert.equal(await cost.getAttribute("aria-sort"), "none");
      await cost.getByRole("button").focus();
      await page.keyboard.press("Enter");
      await until(async () => (await cost.getAttribute("aria-sort")) === "ascending", "the heading to say how the list is ordered");
      assert.equal((await names())[0], "Desk 1");
      await cost.getByRole("button").click();
      await until(async () => (await names())[0] === "Server", "the dearest asset first");
      assert.equal(await cost.getAttribute("aria-sort"), "descending");
    },
  },
  {
    id: "a-tick-for-every-row-takes-the-rows-shown",
    title: "Sales > Recurring: with a search typed the tick at the top takes only the templates it shows, a template the search hides leaves the selection, and Pause reaches no other",
    async run(env) {
      const { page, stub } = env;
      const LIST = /api\/recurring-invoices\?/;
      const PAUSE = /api\/recurring-invoices\/[\w-]+\/pause$/;
      const templates = Array.from({ length: 11 }, (_, i) => ({ ...RECURRING_INVOICE, id: `ri-${i + 1}`, title: i < 2 ? `Rent of shop ${i + 1}` : `Bookkeeping ${i + 1}` }));
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"], sales: ["read", "write"], invoice: ["read", "write", "approve"] } }) });
      stub.route({ method: "GET", re: LIST, reply: () => ok(templates) });
      stub.route({ method: "POST", re: PAUSE, reply: () => ok({}) });
      await page.goto(env.at("/sales/?tab=recurring"), { waitUntil: "networkidle" });
      const box = page.getByLabel("Search the recurring invoices");
      const everyRow = page.locator("thead input[type=checkbox]").first();
      await box.waitFor();
      await everyRow.check();
      await page.getByText("11 selected").waitFor();
      await box.fill("rent");
      await page.getByText("2 of 11").waitFor();
      await page.getByText("2 selected").waitFor();
      await page.getByRole("button", { name: /^Pause/ }).first().click();
      await expectWrites(stub, PAUSE, 2, "a pause for each template shown", "POST");
      assert.deepEqual(stub.writesTo(PAUSE, "POST").map((w) => String(w.path).match(/ri-\d+/)[0]).sort(), ["ri-1", "ri-2"]);
    },
  },
];
