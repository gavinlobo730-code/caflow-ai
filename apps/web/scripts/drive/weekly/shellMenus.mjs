/**
 * THE SHELL'S MENUS CLOSE THE SAME WAY, AND THE ACCOUNT MENU HAS NO LAYER OVER THE WINDOW (POST-A-130, twenty-third step), driven
 * in a browser.
 *
 * Restated against the top bar on 18-12-2026 (POST-A-744). The drop-down workspace menu and a client's module menu, the two this
 * drove beside the account menu, were replaced by the bar's areas with "More" and by the side menu (POST-A-679, 10-12-2026), so
 * the scenarios that opened them by `aria-controls` failed on their first line. What they held is held again against what replaced
 * them:
 *
 *   1. the account menu says whether it is open, opens from the keyboard with nothing covering the window, and Escape closes it with
 *      focus back on the Account button; with it open, ONE click on the bar's More button closes it and opens More (the old layer
 *      ate that click);
 *   2. More, a disclosure with no layer over the window: opening it from the keyboard moves the keyboard into it, Escape closes it
 *      with the keyboard back on More, and a click outside it closes it;
 *   3. on a phone, the one menu button opens the menu with a client's sections in it; Escape closes it with the keyboard back on the
 *      button.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";

export const group = "shell-menus";

const focusIsOn = (locator) => locator.evaluate((el) => el === document.activeElement);
/** A layer that covers the whole window (the hand-built kind): fixed, as wide as the window and starting at its top. */
const windowLayers = (page) => page.evaluate(() => [...document.querySelectorAll("div")].filter((d) => {
  const s = getComputedStyle(d);
  if (s.position !== "fixed") return false;
  const r = d.getBoundingClientRect();
  return r.top <= 0 && r.left <= 0 && r.width >= window.innerWidth && r.height >= window.innerHeight;
}).length);

const moreButton = (page) => page.locator('header nav[aria-label="Firm areas"] button[data-area="more"]');
const moreRegion = (page) => page.getByRole("region", { name: "More areas" });

export const scenarios = [
  {
    id: "the-account-menu-has-no-layer-closes-on-escape-and-does-not-eat-the-next-click",
    title: "Account menu: says whether it is open, opens from the keyboard with nothing covering the window, Escape closes it with focus back on Account, and one click on More closes it and opens More",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/tasks/`, { waitUntil: "networkidle" });
      const account = page.getByRole("button", { name: "Account" }).first();
      await account.waitFor();
      assert.equal(await account.getAttribute("aria-expanded"), "false", "the Account button says its menu is open before it is pressed");
      await account.focus();
      await page.keyboard.press("Enter");
      const menu = page.getByRole("group", { name: "Account menu" });
      await menu.waitFor();
      assert.equal(await account.getAttribute("aria-expanded"), "true", "the Account button does not say its menu is open");
      assert.equal(await menu.getByRole("button", { name: "Sign out" }).count(), 1, "Sign out is not in the account menu");
      assert.equal(await windowLayers(page), 0, "a layer covers the window while the account menu is open");
      await page.keyboard.press("Escape");
      await menu.waitFor({ state: "detached" });
      assert.equal(await focusIsOn(account), true, "focus did not return to the Account button");
      assert.equal(await account.getAttribute("aria-expanded"), "false", "the Account button still says its menu is open");

      // One click elsewhere closes it AND acts: More opens at once.
      await account.click();
      await menu.waitFor();
      await moreButton(page).click();
      await moreRegion(page).waitFor({ timeout: 3000 }).catch(() => { throw new Error("the click that closed the account menu was swallowed: More did not open"); });
      assert.equal(await menu.count(), 0, "the account menu stayed open after a click elsewhere");
      // And a click on its own button only closes it.
      await page.keyboard.press("Escape");
      await account.click();
      await menu.waitFor();
      await account.click();
      await menu.waitFor({ state: "detached" });
    },
  },
  {
    id: "more-gives-the-keyboard-back-on-escape-and-closes-on-a-click-outside",
    title: "More: opened from the keyboard it takes the keyboard in with nothing covering the window; Escape closes it with the keyboard back on More; a click outside closes it",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/tasks/`, { waitUntil: "networkidle" });
      const more = moreButton(page);
      await more.waitFor();
      assert.equal(await more.getAttribute("aria-expanded"), "false", "More says it is open before it is pressed");
      await more.focus();
      await page.keyboard.press("Enter");
      await moreRegion(page).waitFor();
      assert.equal(await more.getAttribute("aria-expanded"), "true", "More does not say it is open");
      assert.equal(await windowLayers(page), 0, "a layer covers the window while More is open");
      await until(() => moreRegion(page).evaluate((r) => r.contains(document.activeElement)), "the keyboard to move into More when it opens");
      await page.keyboard.press("Tab");
      assert.equal(await moreRegion(page).evaluate((r) => r.contains(document.activeElement)), true, "the first Tab inside More left it");
      await page.keyboard.press("Escape");
      await moreRegion(page).waitFor({ state: "detached" });
      assert.equal(await focusIsOn(more), true, "Escape left the keyboard on nothing: it did not return to More");
      assert.equal(await more.getAttribute("aria-expanded"), "false", "More still says it is open");
      // A click outside closes it.
      await more.click();
      await moreRegion(page).waitFor();
      await page.mouse.click(20, (await page.viewportSize()).height - 10);
      await moreRegion(page).waitFor({ state: "detached" });
    },
  },
  {
    id: "the-phone-menu-holds-a-clients-sections-and-gives-the-keyboard-back-on-escape",
    title: "On a phone: the one menu button opens the menu with the client's sections in it; Escape closes it with the keyboard back on the button",
    async run(env) {
      const { page } = env;
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(env.at("/health/"), { waitUntil: "networkidle" });
      const opener = page.locator("header button[data-menu-button]");
      await opener.waitFor();
      assert.equal(await opener.getAttribute("aria-expanded"), "false");
      await opener.focus();
      await page.keyboard.press("Enter");
      const drawer = page.locator("#menu-drawer");
      await drawer.waitFor();
      assert.equal(await opener.getAttribute("aria-expanded"), "true", "the menu button does not say the menu is open");
      assert.ok((await drawer.getByRole("link", { name: "Accounting", exact: true }).count()) >= 1, "the client's sections are not in the phone's menu");
      await until(() => drawer.evaluate((d) => d.contains(document.activeElement)), "the keyboard to move into the menu when it opens");
      await page.keyboard.press("Escape");
      await drawer.waitFor({ state: "detached" });
      assert.equal(await focusIsOn(opener), true, "Escape did not give the keyboard back to the menu button");
    },
  },
];
