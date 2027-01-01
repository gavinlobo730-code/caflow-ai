/**
 * A CAPITAL GAIN ASKS WHAT ITS TAX TURNS ON (POST-A-998). While the server's answer holds a question there is no gain, no rate and no tax on the
 * screen, only the question; answering it brings the figures. An improvement goes with the year it was made. A gain at the client's own slab rate has
 * no tax of its own. A sale already on the register with no gain says what it waits for.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { CG_RESULT, openCapitalGainsRegister, openCapitalGainsRegisterTab, typeAndLeave } from "../scenarios/dates.mjs";

export const group = "capital-gain-questions";

const COMPUTE = /api\/income-tax\/capital-gains\/compute$/;
const ASKED = "Is the seller a resident individual or a HUF? On land or a building acquired before 23-07-2024 one may pay the lower of two taxes.";
const WAITING = { ...Object.fromEntries(Object.keys(CG_RESULT).map(k => [k, null])), questions: [ASKED], holding_months: 120, gaps: [], caveats: [], grandfathering_working: [] };
const WORKED = { ...CG_RESULT, holding_months: 120, is_long_term: true, gain_type: "LTCG", gain_paise: 40_00_000_00, tax_rate_percent: 12.5, tax_liability_paise: 5_00_000_00,
  tax_without_indexation_paise: 5_00_000_00, section_ref: "Section 112 (no indexation)" };

const sentLast = (stub) => JSON.parse(stub.writesTo(COMPUTE, "POST").at(-1)?.body ?? `{"improvements":[]}`);

async function atTheCalculator(env) {
  const { page } = env;
  await page.goto(`${env.base}/income-tax/capital-gains/`, { waitUntil: "networkidle" });
  await page.getByLabel("Asset Type").selectOption("property");
  await typeAndLeave(page.locator("#cg-calc-purchase-date"), "01/06/2015");
  await typeAndLeave(page.locator("#cg-calc-sale-date"), "02/06/2025");
  await page.getByLabel("Purchase Price (₹)").fill("1000000");
  await page.getByLabel("Sale Price (₹)").fill("5200000");
}

export const scenarios = [
  {
    id: "capital-gain-shows-the-question-and-no-figure-until-it-is-answered",
    title: "Capital Gains > Calculator: a sale whose tax turns on who sold shows the question alone, and the figures once it is answered",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: COMPUTE, reply: (_req, raw) => ok(JSON.parse(raw).assessee_type === "unspecified" ? WAITING : WORKED) });
      await atTheCalculator(env);
      await page.getByText("Answer this first. The tax on this sale depends on it, so no figure is shown.").waitFor();
      await page.getByText(ASKED).waitFor();
      for (const figure of ["Tax on this gain", "Classification", "Tax Computation"]) assert.equal(await page.getByText(figure, { exact: true }).count(), 0, figure);
      await page.getByLabel("Assessee type").selectOption("other");
      await page.getByText("Tax on this gain", { exact: true }).waitFor();
      await page.getByText("₹5,00,000.00").waitFor();
      assert.equal(await page.getByText(ASKED).count(), 0);
    },
  },
  {
    id: "capital-gain-improvement-goes-with-its-year",
    title: "Capital Gains > Calculator: an improvement is sent with the year it was made, and a year not stated is sent as not stated",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: COMPUTE, reply: () => ok(WORKED) });
      await atTheCalculator(env);
      await page.getByRole("button", { name: "Add an improvement" }).click();
      await page.getByLabel("Cost of improvement 1 (₹)").fill("200000");
      await until(async () => sentLast(stub).improvements.length === 1, "the improvement in the request");
      assert.deepEqual(sentLast(stub).improvements, [{ cost_paise: 2_00_000_00, financial_year: null }]);
      const years = await page.getByLabel("Year of improvement 1").locator("option").allTextContents();
      assert.equal(years[1], "FY 2015-16");
      assert.equal(years.at(-1), "FY 2025-26");
      await page.getByLabel("Year of improvement 1").selectOption("2018-19");
      await until(async () => sentLast(stub).improvements[0].financial_year === "2018-19", "the year in the request");
      await page.getByRole("button", { name: "Remove improvement 1" }).click();
      await until(async () => sentLast(stub).improvements.length === 0, "the improvement gone from the request");
    },
  },
  {
    id: "capital-gain-at-the-slab-rate-has-no-tax-of-its-own",
    title: "Capital Gains > Calculator: a gain at the client's own slab rate shows the gain and says where its tax is worked out",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: COMPUTE, reply: () => ok({ ...WORKED, is_long_term: false, gain_type: "STCG", tax_rate_percent: null, tax_liability_paise: null,
        tax_without_indexation_paise: null, is_at_slab_rate: true }) });
      await atTheCalculator(env);
      await page.getByText("taxed at their own slab rate, so its tax is worked out in the computation of income").waitFor();
      await page.getByText("Slab rate", { exact: true }).waitFor();
      assert.equal(await page.getByText("30%").count(), 0);
      assert.equal(await page.getByText("null").count(), 0);
    },
  },
  {
    id: "capital-gain-register-asks-before-it-saves-and-says-what-a-row-waits-for",
    title: "Capital Gains > Register: the form shows the question in place of the preview, and a row with no gain says what it waits for",
    async run(env) {
      const { page, stub } = env;
      const row = { id: "cg-9", client_id: CLIENT_ID, asset_description: "Plot at Wagholi", asset_type: "property", purchase_date: "2015-06-01", sale_date: "2025-06-02",
        purchase_cost_paise: 10_00_000_00, improvement_cost_paise: 0, sale_value_paise: 52_00_000_00, indexed_cost_paise: null, gain_type: null, tax_rate_percent: null,
        gain_paise: null, questions: [ASKED], transferred_asset_nature: null, is_listed_security: null, fmv_31_01_2018_paise: null, created_at: "2026-10-31T00:00:00Z" };
      await openCapitalGainsRegister(env);
      stub.route({ method: "POST", re: COMPUTE, reply: () => ok(WAITING) });
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Asset Type").selectOption("property");
      await typeAndLeave(page.locator("#cg-reg-purchase-date"), "01/06/2015");
      await typeAndLeave(page.locator("#cg-reg-sale-date"), "02/06/2025");
      await dialog.getByText(ASKED).waitFor();
      assert.equal(await dialog.getByText("Holding Period").count(), 0);
      await dialog.getByRole("button", { name: "Cancel" }).click();
      stub.route({ method: "GET", re: /api\/income-tax\/capital-gains\?/, reply: () => ok([row]) });
      await openCapitalGainsRegisterTab(env);
      await page.getByText("These sales have no gain yet.").waitFor();
      await page.getByText(`Plot at Wagholi: ${ASKED}`).waitFor();
      await page.getByText("Needs an answer").waitFor();
    },
  },
];
