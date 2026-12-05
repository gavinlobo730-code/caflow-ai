/**
 * A LIST ROW WITH AN ADDRESS OPENS IN A NEW TAB (POST-A-588, its second slice), driven in a browser.
 *
 * Against a stubbed server, in Chromium, on the client health list:
 *   1. a middle-click on a row (on a cell that is not its link) opens the client's health page in a NEW tab, and the list stays;
 *   2. a Ctrl-click on the row does the same;
 *   3. the row's first cell is a real link to that address (the browser's own "open in new tab" and copied address);
 *   4. a plain click still goes where it went, in the same tab.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";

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
];
