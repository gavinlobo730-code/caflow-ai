/**
 * A COMPOSITION MANUFACTURER AND ANY OTHER SUPPLIER ARE TWO CATEGORIES (POST-A-742). GST > Registrations > Add a registration,
 * with the type set to composition: the rate list offers the four categories the server marks as offered, each by the server's
 * own label with its row of Rule 7, and not the old single manufacturer-or-trader value, which the server still lists for a
 * stored row but marks as not offered; choosing Any other supplier sends that value. The labels and the offer are the server's.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "composition-categories";

const CATEGORIES = [
  { value: "manufacturer", rate_bps: 100, label: "Manufacturer (Rule 7 row 1: on the whole turnover in the State)", offered: true },
  { value: "other_supplier", rate_bps: 100, label: "Any other supplier, such as a trader (row 3: on taxable supplies only)", offered: true },
  { value: "restaurant", rate_bps: 500, label: "Restaurant, Schedule II para 6(b) (row 2)", offered: true },
  { value: "other_services", rate_bps: 600, label: "Under section 10(2A) (row 4)", offered: true },
  { value: "manufacturer_trader", rate_bps: 100, label: "Manufacturer or trader (the old single category: choose one)", offered: false },
];

export const scenarios = [
  {
    id: "composition-categories-offers-the-two-rows-and-not-the-old-single-one",
    title: "GST > Registrations: a composition registration is offered a manufacturer and any other supplier, not the old single category",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve"], client: ["read", "write"] } }) });
      stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
        registration_types: [
          { value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, other_return_form: null },
          { value: "composition", files_gstr1_and_3b: false, files_cmp08: true, files_gstr8: false, files_gstr4_annual: true, other_return_form: "CMP-08" },
        ],
        composition_categories: CATEGORIES, filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false,
        composition_rates_note: "The central half of this rate is read off Rule 7." }) });
      stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "No aggregate turnover is recorded for this year.", years: [] }) });
      stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
        { id: null, gstin: "27AAACA1234A1ZK", state_code: "27", registration_type: "regular", filing_frequency: "monthly", is_primary: true, trade_name: null,
          effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false },
      ]) });
      stub.route({ method: "POST", re: /api\/client-gst-registrations$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok({ id: "reg-3" }); } });
      await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Registrations", exact: true }).click();
      await page.getByRole("button", { name: "Add a registration" }).click();
      await page.locator("#gst-reg-registered-from").waitFor();
      await page.getByPlaceholder("29AABCU9603R1ZJ").fill("29AABCU9603R1ZJ");
      await page.getByLabel("Registration type").selectOption("composition");
      const rate = page.getByLabel("Which s.10 rate applies");
      await rate.waitFor();
      const offered = (await rate.locator("option").allInnerTexts()).map((t) => t.replace(/\s+/g, " ").trim());
      assert.deepEqual(offered, [
        "Not recorded yet",
        "Manufacturer (Rule 7 row 1: on the whole turnover in the State) (1%)",
        "Any other supplier, such as a trader (row 3: on taxable supplies only) (1%)",
        "Restaurant, Schedule II para 6(b) (row 2) (5%)",
        "Under section 10(2A) (row 4) (6%)",
      ]);
      await rate.selectOption("other_supplier");
      await page.getByRole("button", { name: "Add", exact: true }).click();
      await page.waitForTimeout(400);
      assert.equal(sent.length, 1, "the registration was sent once");
      assert.equal(sent[0].composition_category, "other_supplier");
    },
  },
];
