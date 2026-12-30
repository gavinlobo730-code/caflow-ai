/**
 * HELP FROM ANY SCREEN (POST-A-001), in a real browser: the "?" key, the link beside a statutory screen's heading, and a phone's account menu open the same panel; a "?" typed
 * into a box stays a "?"; and closing it gives the keyboard back.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";

export const group = "help-panel";

const PANEL = "[data-help-panel]";

export const scenarios = [
  {
    id: "the-key-the-link-and-the-guide",
    title: "The link on Payroll opens Payroll's help, Escape closes it onto the link, the ? key opens it, and Ask where it is opens the guide",
    async run({ page, at }) {
      await page.goto(at("/payroll/"), { waitUntil: "networkidle" });
      const link = page.locator("[data-how-this-works]");
      await link.click();
      const panel = page.locator(PANEL);
      await panel.getByText("A draft pays nobody and withholds nothing", { exact: false }).waitFor();
      assert.equal(await panel.getAttribute("data-help-panel"), "payroll");
      await page.keyboard.press("Escape");
      await panel.waitFor({ state: "detached" });
      await until(async () => link.evaluate((el) => el === document.activeElement), "the keyboard is not back on the link");
      await page.keyboard.press("?");
      await panel.waitFor();
      await page.getByRole("button", { name: "Ask where it is" }).click();
      await panel.waitFor({ state: "detached" });
      await page.getByRole("dialog").getByRole("textbox").first().waitFor();
    },
  },
  {
    id: "a-question-mark-typed-is-typed-and-a-screen-without-help-says-only-the-keys",
    title: "On a screen with no help of its own the panel shows the keys alone, and a ? typed into a box opens nothing",
    async run({ page, base }) {
      await page.goto(`${base}/client-portal/?client=${CLIENT_ID}`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /New Request/ }).first().click();
      const title = page.getByLabel("Title", { exact: true });
      await title.fill("");
      await title.press("?");
      assert.equal(await title.inputValue(), "?");
      assert.equal(await page.locator(PANEL).count(), 0);
      await page.keyboard.press("Escape");
      await page.setViewportSize({ width: 360, height: 740 });
      assert.equal(await page.locator("[data-help-open]").isVisible(), false, "a phone's bar holds a fifth control");
      await page.getByRole("button", { name: "Account", exact: true }).click();
      await page.getByRole("button", { name: "Help and keys", exact: true }).last().click();
      assert.equal(await page.locator(PANEL).getAttribute("data-help-panel"), "general");
      await page.locator(PANEL).getByText("Search for a client, a screen or a record").waitFor();
      const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
      assert.equal(wide, false, "the panel is wider than the phone");
    },
  },
];
