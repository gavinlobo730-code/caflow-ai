/**
 * Group: settings-list. Settings is a list of six headings beside the setting that is open (POST-A-681, the owner's choice
 * of 11-12-2026, IST), restated on 18-12-2026 (POST-A-749's batch) from the `settings-tabs` drive, whose row of six tabs
 * across the top the owner replaced.
 *
 * The claims PRE-A-023 made for the tabs still stand, against the list: the six headings are there in order, only the open
 * setting's heading starts open, the security settings are one heading and one click away by their own name, a Settings
 * screen opens the heading it belongs to with its entry marked, and on a phone a box at the top opens the same six headings
 * from the bottom of the screen without widening the page.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";

export const group = "settings-list";

const HEADINGS = ["Your profile", "The firm", "Security and access", "Invoices and documents", "Tax and statutory values", "AI and connections"];

const list = (page) => page.getByRole("navigation", { name: "Settings" });
/** The list is drawn at the laptop breakpoint and above; a phone has the box instead (the last scenario). */
const laptop = (page) => page.setViewportSize({ width: 1440, height: 900 });
const heading = (scope, name) => scope.locator("button[aria-expanded]").filter({ hasText: name });

async function headingNames(scope) {
  return (await scope.locator("button[aria-expanded]").allInnerTexts()).map((t) => t.replace(/\s*\d+\s*$/, "").trim());
}

export const scenarios = [
  {
    id: "settings-lists-six-headings-beside-the-open-setting",
    title: "Settings opens with six headings in a list beside the setting, only Your profile open and Your name marked",
    async run(env) {
      const { page } = env;
      await laptop(page);
      await page.goto(env.base + "/settings/", { waitUntil: "networkidle" });
      await list(page).waitFor();
      assert.deepEqual(await headingNames(list(page)), HEADINGS, "the headings, in order");
      for (const name of HEADINGS) {
        const open = await heading(list(page), name).getAttribute("aria-expanded");
        assert.equal(open, name === "Your profile" ? "true" : "false", `${name}: open is ${open}`);
      }
      assert.equal((await list(page).locator('[aria-current="page"]').innerText()).trim(), "Your name");
      const nav = await list(page).boundingBox();
      const main = await page.locator("main").boundingBox();
      assert.ok(nav && main && nav.x + nav.width <= main.x + 400, "the list sits beside the setting, at its left");
    },
  },
  {
    id: "the-security-settings-are-one-heading-and-one-click-away",
    title: "Security and access opens to the authenticator and password setting by name, and the link opens it with its entry marked",
    async run(env) {
      const { page } = env;
      await laptop(page);
      await page.goto(env.base + "/settings/", { waitUntil: "networkidle" });
      await heading(list(page), "Security and access").click();
      assert.equal(await heading(list(page), "Security and access").getAttribute("aria-expanded"), "true");
      const link = list(page).getByRole("link", { name: "Your authenticator app and password" });
      await link.click();
      await page.waitForURL(/\/settings\/security\/?$/);
      await until(async () => (await link.getAttribute("aria-current")) === "page", "the security entry marked as the open setting");
      assert.equal(await heading(list(page), "Security and access").getAttribute("aria-expanded"), "true", "the heading stayed open");
    },
  },
  {
    id: "a-settings-screen-opens-the-heading-it-belongs-to",
    title: "Branding opens Invoices and documents with its entry marked, and no other heading",
    async run(env) {
      const { page } = env;
      await laptop(page);
      await page.goto(env.base + "/settings/branding/", { waitUntil: "networkidle" });
      await list(page).waitFor();
      for (const name of HEADINGS) {
        const open = await heading(list(page), name).getAttribute("aria-expanded");
        assert.equal(open, name === "Invoices and documents" ? "true" : "false", `${name}: open is ${open}`);
      }
      assert.equal(await list(page).locator('[aria-current="page"]').count(), 1);
    },
  },
  {
    id: "on-a-phone-a-box-opens-the-same-headings-and-the-page-does-not-widen",
    title: "at phone width a box names the open setting and opens the six headings from the bottom, and the page is no wider than the window",
    async run(env) {
      const { page } = env;
      await page.setViewportSize({ width: 375, height: 800 });
      await page.goto(env.base + "/settings/branding/", { waitUntil: "networkidle" });
      const box = page.locator('button[aria-haspopup="dialog"]').filter({ hasText: "All settings" });
      await box.waitFor();
      assert.match((await box.innerText()).replace(/\s+/g, " "), /Invoices and documents/);
      await box.click();
      const sheet = page.getByRole("dialog", { name: "All settings" });
      await sheet.waitFor();
      assert.deepEqual(await headingNames(sheet), HEADINGS, "the same headings, in order");
      const m = await page.evaluate(() => ({ pageWide: document.documentElement.scrollWidth, window: innerWidth }));
      assert.ok(m.pageWide <= m.window, `the page is ${m.pageWide}px wide in a ${m.window}px window`);
    },
  },
];
