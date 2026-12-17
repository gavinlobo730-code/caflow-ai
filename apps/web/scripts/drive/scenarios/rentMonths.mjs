/**
 * Group rent-months: a rent bill says which months it is for (POST-A-723).
 *
 * s.194-I tests the rent "for a month or part of a month" to the landlord against ₹50,000 (its proviso; s.393(1) Table Sl. No. 2(ii) of the
 * 2025 Act), so the purchase bill editor asks which months a rent bill covers, and asks only where the SERVER's TDS preview says the
 * supplier's section is tested month by month (`tds_aggregate_period: "month"`). The pure rules are unit-tested (lib/purchases/rentMonths);
 * this drives what a person sees and what reaches the server: the two boxes are drawn for a rent supplier and not for another, the count waits
 * for a month, and the months chosen go to the preview and to the save.
 */
import assert from "node:assert/strict";
import { pick, until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { VENDOR } from "../fixtures.mjs";

export const group = "rent-months";

/** What the server previews for a resident landlord whose section is rent, in its shape (`ServerTdsPreview`): within the month's limit, so
 *  nothing is withheld, and tested month by month. */
const RENT_PREVIEW = {
  taxable_amount_paise: 4000000, total_paise: 4000000, total_gst_paise: 0, tds_paise: 0, tds_rate_bps: 1000, tds_section: "194I(B)",
  tds_surcharge_paise: 0, tds_cess_paise: 0, tds_shortfall_paise: 0, net_payable_paise: 4000000, txn_currency: "INR", txn_total: 40000,
  txn_net_payable: 40000, tds_aggregate_period: "month", tds_by_month: { "2026-10": 0 },
};

async function openRentBill(env, period = "month") {
  const { page, stub } = env;
  stub.setTable("vendors", [{ ...VENDOR, name: "Gamma Supplies", tds_applicable: true, tds_section: "194I(B)", tds_rate_bps: 1000 }]);
  stub.route({ method: "POST", re: /purchase-bills\/tds-preview/, reply: () => ok({ ...RENT_PREVIEW, tds_aggregate_period: period }) });
  stub.route({ method: "POST", re: /purchase-bills\/$/, reply: () => ok({ id: "b-new" }) });
  await page.goto(env.at("/purchases/bills/new/edit/"), { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Vendor"]'), "Gamma Supplies");
  await page.fill('input[placeholder="INV-001"]', "RENT/2026/10");
  await pick(page, page.locator('button[aria-label="Line 1 product or service"]'), "Consulting");
  await page.getByLabel("Line 1 rate", { exact: true }).fill("40000");
}

const previewsSent = (stub) => stub.writesTo(/purchase-bills\/tds-preview/, "POST").map((w) => JSON.parse(w.body || "{}"));

export const scenarios = [
  {
    id: "a-rent-supplier-is-asked-which-months-the-bill-is-for-and-the-months-reach-the-server",
    title: "A bill to a landlord draws Rent for and Months, the count waits for a month, and the months chosen go to the preview and the save",
    async run(env) {
      const { page, stub } = env;
      await openRentBill(env);
      const from = page.locator("#pb-rent-from");
      const count = page.locator("#pb-rent-count");
      await from.waitFor({ timeout: 10000 });
      assert.equal(await from.inputValue(), "", "the bill's own month is the first choice");
      assert.ok(await count.isDisabled(), "the count is open before a month is chosen");
      await from.selectOption("2026-07-01");
      await until(async () => !(await count.isDisabled()), "the count to open once a month is chosen");
      await count.selectOption("3");
      await until(async () => previewsSent(stub).some((b) => b.rent_month_from === "2026-07-01" && b.rent_month_count === 3),
        "the preview to be asked with the months chosen");
      await page.getByRole("button", { name: /^save draft$/i }).first().click();
      await until(async () => stub.writesTo(/purchase-bills\/$/, "POST").length === 1, "the bill to be saved once");
      const saved = JSON.parse(stub.writesTo(/purchase-bills\/$/, "POST")[0].body);
      assert.equal(saved.rent_month_from, "2026-07-01");
      assert.equal(saved.rent_month_count, 3);
    },
  },
  {
    id: "a-supplier-whose-section-is-added-up-over-the-year-is-not-asked",
    title: "A bill to a supplier the server tests over the year draws no rent months and sends none",
    async run(env) {
      const { page, stub } = env;
      await openRentBill(env, "year");
      await until(async () => previewsSent(stub).length > 0, "the preview to be asked");
      await stub.quiet();
      assert.equal(await page.locator("#pb-rent-from").count(), 0, "the rent months are drawn for a supplier whose section is not rent");
      for (const body of previewsSent(stub)) assert.ok(!("rent_month_from" in body), "a preview sent rent months");
    },
  },
];
