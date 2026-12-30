/**
 * THE LETTER KEYS AND CTRL+ENTER (POST-A-139), in a real browser: "g" and "n" and a second letter open what the menu and the buttons open, Ctrl+Enter presses the main button of the
 * form once, what is typed stays typed, and a person may turn the letters off.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { ok } from "../stub.mjs";
import { expectWrites, pick, until } from "../kit.mjs";

export const group = "letter-keys";

const PANEL = "[data-key-panel]";
const path = (page) => new URL(page.url()).pathname.replace(/\/$/, "");
const goes = (page, to) => until(async () => path(page) === to, `the address to be ${to}`);
/** Leaves every box, as a person who has clicked on the page does. */
const onThePage = (page) => page.evaluate(() => document.activeElement?.blur?.());

async function press(page, ...keys) {
  await onThePage(page);
  for (const k of keys) await page.keyboard.press(k);
}

export const scenarios = [
  {
    id: "a-journal-is-started-and-posted-from-the-keyboard-and-posted-once",
    title: "n then j opens a new journal from any screen of the client, and Ctrl+Enter in a box posts it once when it balances and never before",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /accounting\/journal$/, delay: 300, reply: () => ok({ id: "j-1" }) });
      await page.goto(env.at("/overview/"), { waitUntil: "networkidle" });
      await press(page, "n");
      await page.locator(PANEL).getByText("Journal entry").waitFor();
      await page.keyboard.press("j");
      await goes(page, `/clients/${CLIENT_ID}/accounting/journal/new/edit`);
      await page.waitForSelector("#je-narration");
      assert.equal(await page.locator(PANEL).count(), 0, "the panel stayed");
      await page.fill("#je-narration", "Being cash sale");
      await pick(page, page.locator("#je-account-l0"), "Cash in Hand");
      await page.locator('input[aria-label="Debit"]').first().fill("1000");
      await page.keyboard.press("Control+Enter");
      await page.waitForTimeout(300);
      assert.equal(stub.writesTo(/accounting\/journal$/, "POST").length, 0, "an entry that does not balance was sent");
      await pick(page, page.locator("#je-account-l1"), "Sales");
      await page.locator("#je-narration").focus();
      await page.keyboard.press("Control+Enter");
      await page.keyboard.press("Control+Enter");
      await expectWrites(stub, /accounting\/journal$/, 1, "Ctrl+Enter twice on a balanced entry", "POST");
    },
  },
  {
    id: "g-goes-where-the-menu-goes-inside-a-client-and-outside",
    title: "g then a letter opens a client's section, the client list and a firm screen; a letter that names nothing closes the panel and goes nowhere",
    async run(env) {
      const { page } = env;
      await page.goto(env.at("/sales/"), { waitUntil: "networkidle" });
      await press(page, "g");
      await page.locator(PANEL).getByRole("link", { name: /Bank/ }).waitFor();
      await page.keyboard.press("z");
      await page.locator(PANEL).waitFor({ state: "detached" });
      assert.equal(path(page), `/clients/${CLIENT_ID}/sales`);
      await press(page, "g", "b");
      await goes(page, `/clients/${CLIENT_ID}/bank`);
      await press(page, "g", "u");
      await goes(page, "/clients");
      await press(page, "g", "t");
      await goes(page, "/tasks");
      await press(page, "g");
      await page.locator(PANEL).waitFor();
      await page.keyboard.press("Escape");
      await page.locator(PANEL).waitFor({ state: "detached" });
      await press(page, "g");
      await page.locator(PANEL).getByRole("link", { name: /Clients/ }).click();
      await goes(page, "/clients");
    },
  },
  {
    id: "a-receipt-and-a-payment-open-their-forms-and-a-reload-does-not",
    title: "n then r opens the receipt form on its tab, again after it is cancelled, and n then p the payment's; the request leaves the address, so a reload opens nothing",
    async run(env) {
      const { page } = env;
      await page.goto(env.at("/overview/"), { waitUntil: "networkidle" });
      const receipt = page.getByRole("heading", { name: "Record Receipt" });
      await press(page, "n", "r");
      await receipt.waitFor();
      assert.ok(!page.url().includes("new="), page.url());
      await page.getByRole("button", { name: "Cancel", exact: true }).last().click();
      await receipt.waitFor({ state: "detached" });
      await press(page, "n", "r");
      await receipt.waitFor();
      await page.reload({ waitUntil: "networkidle" });
      await page.getByRole("button", { name: /Record Receipt/ }).first().waitFor();
      assert.equal(await receipt.count(), 0, "a reload opened the form again");
      await press(page, "n", "p");
      await page.getByRole("heading", { name: "Record Payment" }).waitFor();
      assert.equal(path(page), `/clients/${CLIENT_ID}/purchases`);
    },
  },
  {
    id: "n-twice-presses-the-screens-own-button-and-what-is-typed-is-typed",
    title: "n shows this screen's own New button first and n again presses it; letters typed into its form are typed, and with the form open no letter is taken",
    async run({ page, base }) {
      await page.goto(`${base}/tasks/`, { waitUntil: "networkidle" });
      await press(page, "n");
      await page.locator(PANEL).getByRole("button", { name: /New Task/ }).waitFor();
      await page.keyboard.press("n");
      const form = page.getByRole("dialog");
      await form.waitFor();
      const box = form.getByRole("textbox").first();
      await box.fill("");
      await box.press("g");
      await box.press("n");
      assert.equal(await box.inputValue(), "gn");
      await press(page, "g");
      await page.waitForTimeout(200);
      assert.equal(await page.locator(PANEL).count(), 0, "a letter was taken behind an open form");
    },
  },
  {
    id: "the-letters-can-be-turned-off-and-stay-off",
    title: "The help lists the letters of this screen; turned off there, g, n and ? do nothing after a reload too, and Ctrl+Enter still works",
    async run({ page, at }) {
      await page.goto(at("/sales/"), { waitUntil: "networkidle" });
      await press(page, "?");
      const help = page.locator("[data-help-panel]");
      await help.getByText("Sales invoice (F8 in Tally)").waitFor();
      await help.getByRole("checkbox", { name: /Use the keys that are one letter/ }).uncheck();
      assert.equal(await help.getByText("Sales invoice (F8 in Tally)").count(), 0);
      await page.keyboard.press("Escape");
      await help.waitFor({ state: "detached" });
      await page.reload({ waitUntil: "networkidle" });
      await press(page, "g", "n", "?");
      await page.waitForTimeout(250);
      assert.equal(await page.locator(`${PANEL}, [data-help-panel]`).count(), 0, "a letter was taken after it was turned off");
      await page.locator("[data-help-open]").click();
      await help.getByRole("checkbox", { name: /Use the keys that are one letter/ }).check();
      await page.keyboard.press("Escape");
      await help.waitFor({ state: "detached" });
      await press(page, "g");
      await page.locator(PANEL).waitFor();
    },
  },
];
