/**
 * THE DAYS AN ASSET WORKED EXTRA SHIFTS ARE RECORDED BEFORE THEIR MONTH IS CHARGED (POST-A-597, migration 866), driven in a browser.
 *
 * Against a stubbed server, in Chromium, on the Depreciation tab with one machine's row opened:
 *
 *   1. before a class is named nothing is asked about days; naming one saves it and only then offers the months still to be charged;
 *   2. the days go as whole numbers for the month chosen, the server's answer is what is listed, and the remaining life is read again;
 *   3. a number of days that is not one is refused here and sends nothing, and the server's refusal is shown in its words with the boxes kept;
 *   4. days that could not be read are said with Try again, never as none recorded, and an asset of another category is not asked at all.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "extra-shift";

const row = (over = {}) => ({
  asset_id: "fa-7", asset_name: "Lathe", asset_code: "FA-0007", asset_category: "Plant & Machinery", depreciation_method: "SL", useful_life_years: 15,
  wdv_rate_percent: null, current_wdv_paise: 101633334, annual_depreciation_paise: 7600000, monthly_depreciation_paise: 633333,
  depreciation_posted_through: "2026-09", statutory_gap: null, unfinished_reversal: null, ...over,
});
const LIFE = { starts_at: "2026-10", years: [], total_paise: 0, start_note: null, end_note: "The asset is charged until March 2039." };
const CLASSES = [
  { key: "general", item: "IV(i)(a)", label: "Plant and Machinery other than continuous process plant", useful_life_years: 15 },
  { key: "earth_moving", item: "IV(ii)(h)", label: "Earth-moving equipments", useful_life_years: 9 },
];
const SHIFT = {
  asset_id: "fa-7", category: "Plant & Machinery", bears_it: true, extra_shift_class: "general", note: "Double shift adds 50% and triple shift 100% for the days worked.",
  classes: CLASSES, months_open: ["2026-10"], recorded: [{ month: "2026-09", double_days: 0, triple_days: 2, charged: true, days_in_month: 30 }],
};
const DAYS = /\/api\/fixed-assets\/fa-7\/shift-days$/;

async function atTheRow(env, shift, over, status = 200) {
  const { page, stub } = env;
  const lives = [];
  stub.route({ method: "GET", re: /fixed-assets\/depreciation-schedule|fixed-assets\/schedule/, reply: () => ok([row(over)]) });
  stub.route({ method: "GET", re: /fixed-assets\/fa-7\/remaining-life$/, reply: () => { lives.push(1); return ok(LIFE); } });
  stub.route({ method: "GET", re: DAYS, status, reply: shift });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Depreciation", exact: true }).click();
  await page.getByRole("button", { name: /^Remaining life/ }).first().click();
  await page.getByText("The asset is charged until March 2039.").waitFor();
  return lives;
}
const panel = (page) => page.getByTestId("extra-shift-fa-7");

export const scenarios = [
  {
    id: "a-class-is-named-before-any-day-is-asked-for",
    title: "extra shift: no day is asked for until the class is named, and naming it offers the months still to be charged",
    async run(env) {
      const { page, stub } = env;
      const held = { ...SHIFT, extra_shift_class: null, recorded: [] };
      const sent = [];
      await atTheRow(env, () => ok(held));
      stub.route({ method: "PATCH", re: /\/api\/fixed-assets\/fa-7$/, reply: (_q, body) => { const b = JSON.parse(body); sent.push(b); held.extra_shift_class = b.extra_shift_class; return ok({ id: "fa-7" }); } });
      const box = panel(page).getByLabel("Class in Schedule II");
      await box.waitFor();
      assert.equal(await box.inputValue(), "");
      assert.equal(await panel(page).getByLabel("Days on double shift").count(), 0);
      await box.selectOption("earth_moving");
      await panel(page).getByRole("button", { name: "Save class" }).click();
      await panel(page).getByLabel("Days on double shift").waitFor();
      assert.deepEqual(sent, [{ extra_shift_class: "earth_moving" }]);
      await panel(page).getByRole("status").getByText("will bear the shift days you record").waitFor();
    },
  },
  {
    id: "the-days-are-sent-for-the-month-and-the-remaining-life-is-read-again",
    title: "extra shift: whole days are sent for the month, the server's list is shown and the remaining life is read again",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      const lives = await atTheRow(env, () => ok(SHIFT));
      stub.route({ method: "POST", re: DAYS, reply: (_q, body) => {
        const b = JSON.parse(body);
        sent.push(b);
        return ok({ ...SHIFT, recorded: [...SHIFT.recorded, { ...b, charged: false, days_in_month: 31 }] });
      } });
      await panel(page).getByLabel("Days on double shift").fill("8");
      await panel(page).getByRole("button", { name: "Save days" }).click();
      await panel(page).getByRole("status").getByText("Recorded 8 days on double shift for").waitFor();
      assert.deepEqual(sent, [{ month: "2026-10", double_days: 8, triple_days: 0 }]);
      const items = await panel(page).locator("li").allInnerTexts();
      assert.match(items[0], /Sep(tember)? 2026: 2 days on triple shift · charged$/);
      assert.match(items[1], /Oct(ober)? 2026: 8 days on double shift · will be charged with the month$/);
      // The table is wider than a phone; what is opened in it is not, so every box and button is on the screen without scrolling the table.
      const edge = await panel(page).evaluate((el) => Math.max(...[...el.querySelectorAll("select, input, button")].map((b) => b.getBoundingClientRect().right)));
      assert.ok(edge <= page.viewportSize().width, `a control ends at ${edge}px of ${page.viewportSize().width}px`);
      await until(async () => lives.length === 2, "the remaining life read again");
      assert.equal(await panel(page).getByLabel("Days on double shift").inputValue(), "");
    },
  },
  {
    id: "a-number-of-days-that-is-not-one-is-refused-and-a-refusal-keeps-what-was-typed",
    title: "extra shift: days that are not a whole number send nothing, and the server's refusal keeps the boxes",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      await atTheRow(env, () => ok(SHIFT));
      const why = "That is 32 days, and the asset was held for 31 in October 2026.";
      stub.route({ method: "POST", re: DAYS, status: 422, reply: (_q, body) => { sent.push(JSON.parse(body)); return { detail: why }; } });
      const save = panel(page).getByRole("button", { name: "Save days" });
      await panel(page).getByLabel("Days on triple shift").fill("1.5");
      await save.click();
      await panel(page).getByRole("alert").getByText("Enter the days as whole numbers, 31 at most.").waitFor();
      assert.deepEqual(sent, []);
      await panel(page).getByLabel("Days on triple shift").fill("20");
      await panel(page).getByLabel("Days on double shift").fill("12");
      await save.click();
      await panel(page).getByRole("alert").getByText(why).waitFor();
      assert.deepEqual(sent, [{ month: "2026-10", double_days: 12, triple_days: 20 }]);
      assert.equal(await panel(page).getByLabel("Days on triple shift").inputValue(), "20");
    },
  },
  {
    id: "days-that-could-not-be-read-are-said-and-another-category-is-not-asked",
    title: "extra shift: an unread answer is said with Try again, and furniture is not asked about shifts",
    async run(env) {
      const { page } = env;
      let read = 0;
      await atTheRow(env, () => (++read === 1 ? { detail: "The shift days could not be read." } : ok(SHIFT)), {}, () => (read === 1 ? 500 : 200));
      await panel(page).getByRole("alert").waitFor();
      assert.equal(await panel(page).locator("li").count(), 0);
      await panel(page).getByRole("button", { name: "Try again" }).click();
      await panel(page).locator("li").first().waitFor();
      await atTheRow(env, () => ok(SHIFT), { asset_category: "Furniture & Fixtures" });
      assert.equal(await panel(page).count(), 0);
      assert.equal(await page.getByRole("button", { name: "Remaining life", exact: true }).count(), 1);
    },
  },
];
