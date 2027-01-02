/**
 * A SALE IS CHARGED TO ITS DAY, AND THE CA SAYS WHETHER THAT DAY COUNTS (POST-A-113, migration 866), driven in a browser.
 *
 * Against a stubbed server, in Chromium, on the Disposal tab with one machine chosen:
 *
 *   1. where counting the day of the sale changes the figure, both figures are shown as the server worked them out, the written-down value and the
 *      gain read "Not known yet" until one is chosen, Confirm says so and sends nothing, and the choice goes with the disposal, which says after
 *      what it charged;
 *   2. where depreciation was charged past the sale, what is taken back is said, and no choice is asked where both readings agree;
 *   3. a disposal the server would refuse says why before Confirm, in the server's words, and sends nothing;
 *   4. a preview that could not be read shows no figure and says so;
 *   5. a sale that bears GST asks where the buyer is, picks nothing, and sends the answer (POST-A-998).
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "disposal-to-the-sale";

const ASSET = {
  id: "fa-7", asset_code: "FA-0007", asset_name: "Lathe", asset_category: "Plant & Machinery", purchase_date: "2024-04-01",
  purchase_cost_paise: 120000000, salvage_value_paise: 6000000, depreciation_method: "SL", useful_life_years: 15, wdv_rate_percent: null,
  accumulated_depreciation_paise: 18366666, is_disposed: false,
};
const reading = (day_counted, days, depreciation_paise, wdv, gain, adjustment_paise = depreciation_paise) =>
  ({ day_counted, days, depreciation_paise, adjustment_paise, wdv_at_disposal: wdv, gain_loss_paise: gain });
const NOTE = "Schedule II, Part C, Note 2 charges a sold asset up to the date it was sold.";
const ASKED = {
  wdv_at_disposal: null, gain_loss_paise: null, tax_charged_paise: 0, depreciation_months_outstanding: [], blocked: null, section_18_6: null,
  month_of_sale: { month: "2026-10", days_in_month: 31, already_charged_paise: 0, choice_needed: true, note: NOTE,
    readings: [reading(true, 5, 102150, 101531184, -11531184), reading(false, 4, 81720, 101551614, -11551614)] },
};

async function atTheSale(env, preview) {
  const { page, stub } = env;
  const sent = [];
  stub.route({ method: "GET", re: /api\/fixed-assets\?client_id=/, reply: () => ok([ASSET]) });
  stub.route({ method: "GET", re: /fixed-assets\/fa-7\/disposal-preview/, ...(typeof preview === "function" ? { reply: preview } : preview) });
  stub.route({ method: "PATCH", re: /fixed-assets\/fa-7\/dispose$/, reply: (_q, body) => {
    sent.push(JSON.parse(body));
    return ok({ gain_loss_paise: -11551614, depreciation_to_the_sale: { days: 4, day_counted: false, depreciation_paise: 81720, adjustment_paise: 81720, journal_entry_id: "je-1" } });
  } });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Disposal", exact: true }).click();
  await page.getByRole("button", { name: "Dispose", exact: true }).first().click();
  await page.getByText("Dispose: Lathe").waitFor();
  await page.getByLabel("How it left").selectOption("Sale");
  await page.getByLabel("Disposal date").fill("05/10/2026");
  await page.locator("label:has-text('Sale Proceeds') input").fill("900000");
  return sent;
}
const figures = (page) => page.getByTestId("disposal-figures");
const confirm = (page) => page.getByRole("button", { name: "Confirm Disposal" }).click();

export const scenarios = [
  {
    id: "a-sale-with-gst-asks-where-the-buyer-is-and-picks-nothing",
    title: "a sale that bears GST: where the buyer is starts as not stated, the preview is asked without an answer, and what is chosen goes with the sale",
    async run(env) {
      const { page } = env;
      const asked = [];
      const KNOWN = { ...ASKED, wdv_at_disposal: 101531184, gain_loss_paise: -11531184, month_of_sale: { ...ASKED.month_of_sale, choice_needed: false } };
      const sent = await atTheSale(env, (_q, _b, url) => { asked.push(url.searchParams.get("is_interstate")); return ok(KNOWN); });
      const where = page.getByLabel("Where the buyer is");
      assert.equal(await where.isDisabled(), true, "a sale with no GST is asked where the buyer is");
      await page.locator("label:has-text('GST on the sale') select").selectOption("1800");
      assert.equal(await where.inputValue(), "", "where the buyer is was picked for the person");
      await until(async () => asked.length > 0, "the preview to be asked for");
      assert.deepEqual([...new Set(asked)], [null], "the preview was asked with an answer nobody gave");
      await where.selectOption("yes");
      await until(async () => asked.at(-1) === "true", "the preview to be asked again with the answer");
      await confirm(page);
      await until(async () => sent.length === 1, "the sale to be sent");
      assert.equal(sent[0].is_interstate, true);
    },
  },
  {
    id: "both-readings-are-shown-and-the-choice-goes-with-the-sale",
    title: "the day of the sale: both figures shown, nothing sent until one is chosen, and the choice sent",
    async run(env) {
      const { page } = env;
      const sent = await atTheSale(env, () => ok(ASKED));
      await figures(page).getByText("Is the day of the sale counted for depreciation?").waitFor();
      const before = await figures(page).innerText();
      assert.match(before, /Yes: 5 days of Oct(ober)? 2026, ₹1,021\.50/);
      assert.match(before, /No: 4 days of Oct(ober)? 2026, ₹817\.20/);
      assert.equal(before.match(/Not known yet/g)?.length, 2, "neither the written-down value nor the gain is known before the choice");
      await confirm(page);
      await page.getByRole("alert").getByText("Say whether the day of the sale is counted for depreciation.").waitFor();
      assert.deepEqual(sent, []);
      await figures(page).getByLabel(/^No: 4 days/).check();
      const after = await figures(page).innerText();
      assert.match(after, /₹10,15,516\.14/);
      assert.match(after, /Depreciation for 4 days to the sale\s+₹817\.20/);
      assert.doesNotMatch(after, /Not known yet/);
      assert.equal(await page.getByRole("alert").getByText("Say whether the day of the sale").count(), 0, "the refusal goes once the choice is made");
      await confirm(page);
      await page.getByText("₹817.20 of depreciation was charged for 4 days of the month up to the sale.").waitFor();
      assert.deepEqual([sent.length, sent[0].disposal_day_counted, sent[0].disposal_date], [1, false, "2026-10-05"]);
    },
  },
  {
    id: "what-was-charged-after-the-sale-is-taken-back",
    title: "depreciation charged past the sale: what is taken back is said, and no choice is asked where both readings agree",
    async run(env) {
      const { page } = env;
      const taken = [reading(true, 0, 0, 101633334, -11633334, -1266666), reading(false, 0, 0, 101633334, -11633334, -1266666)];
      await atTheSale(env, () => ok({ ...ASKED, wdv_at_disposal: 101633334, gain_loss_paise: -11633334,
        month_of_sale: { ...ASKED.month_of_sale, choice_needed: false, readings: taken } }));
      await figures(page).getByText("Depreciation charged after the sale, taken back").waitFor();
      const said = await figures(page).innerText();
      assert.match(said, /₹12,666\.66/);
      assert.doesNotMatch(said, /Is the day of the sale counted|Not known yet/);
    },
  },
  {
    id: "a-sale-the-server-would-refuse-says-why-and-sends-nothing",
    title: "a disposal the server would refuse says why, in its words, and sends nothing",
    async run(env) {
      const { page } = env;
      const why = "Depreciation is posted for April 2027, in the financial year after the sale. Reverse that month first.";
      const sent = await atTheSale(env, () => ok({ ...ASKED, blocked: why, month_of_sale: null }));
      await figures(page).getByText(why).waitFor();
      await confirm(page);
      await page.getByRole("alert").getByText(why).waitFor();
      assert.deepEqual(sent, []);
    },
  },
  {
    id: "a-preview-that-could-not-be-read-shows-no-figure",
    title: "a preview the server could not work out shows no figure and says so",
    async run(env) {
      const { page } = env;
      await atTheSale(env, refuse("The register could not be read.", 503));
      await figures(page).getByRole("alert").waitFor();
      assert.equal((await figures(page).innerText()).match(/Not known yet/g)?.length, 2);
    },
  },
];
