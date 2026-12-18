/**
 * CMP-08 FROM 1 NOVEMBER 2026 HAS THREE OUTWARD ROWS (POST-A-748). GST > Registrations, a composition registration's CMP-08 panel
 * computed for a quarter from November 2026: under the statement, row 1 is split by value into goods (1) and services (1(a)), row
 * 1(b) (services through an e-commerce operator who pays the tax under s.9(5)) says "not read", a value that cannot be told goods or
 * services is shown apart, and the server's sentences are shown. A quarter before then shows no split. The figures are the server's.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";

export const group = "composition-outward-rows";

const line = (v, t) => ({ taxable_value_paise: v, igst_paise: 0, cgst_paise: t, sgst_paise: t, cess_paise: 0, tax_paise: 2 * t });

function statement(rows) {
  return { period: "102026", gstin: "29AABCU9603R1ZJ", registration_type: "composition", financial_year: "2026-27", quarter: "Q3",
    category: "manufacturer", rate_bps: 100, outward_supplies: line(870000, 4350), inward_rcm_supplies: line(0, 0), tax_paid: line(870000, 4350),
    interest_paise: 0, gaps: [], composition_rates_verified: false, composition_rates_note: "The central half is read off Rule 7.",
    outward_rows: rows };
}

async function openPanel(env, rows) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve", "compute"], client: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
    registration_types: [{ value: "composition", files_gstr1_and_3b: false, files_cmp08: true, files_gstr8: false, files_gstr4_annual: true, other_return_form: "CMP-08" }],
    composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "No aggregate turnover is recorded for this year.", years: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
    { id: "reg-2", gstin: "29AABCU9603R1ZJ", state_code: "29", registration_type: "composition", filing_frequency: "quarterly", is_primary: false,
      trade_name: "Bengaluru shop", effective_from: "2025-04-01", effective_to: null, label: "Karnataka", files_gstr1_and_3b: false,
      files_cmp08: true, files_gstr8: false, files_gstr4_annual: true, composition_category: "manufacturer" },
  ]) });
  stub.route({ method: "GET", re: /gst-workspace\/cmp08\/compute\?/, reply: () => ok(statement(rows)) });
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Registrations", exact: true }).click();
  await page.getByPlaceholder("MMYYYY").first().fill("102026");
  await page.getByRole("button", { name: "Compute", exact: true }).first().click();
}

export const scenarios = [
  {
    id: "composition-outward-rows-from-november-2026",
    title: "a CMP-08 from November 2026 splits row 1 into goods and services, says row 1(b) is not read, and shows what cannot be told apart",
    async run(env) {
      const { page } = env;
      await openPanel(env, { goods_paise: 500000, services_paise: 300000, services_through_an_operator_paise: null, unclassified_paise: 70000,
        notes: ["Row 1(b) is not read: nothing records which supplies those are.", "₹700.00 of outward supplies cannot be told goods or services."],
        form_from: "2026-11-01" });
      const block = page.getByLabel("Outward rows from 1 November 2026");
      await until(async () => (await block.count()) === 1, "the three rows");
      const text = (await block.innerText()).replace(/\s+/g, " ");
      assert.match(text, /goods \(incl\. exempt\) ₹5,000\.00/);
      assert.match(text, /not through an operator under s\.9\(5\) ₹3,000\.00/);
      assert.match(text, /s\.9\(5\) not read/);
      assert.match(text, /Not told goods or services ₹700\.00/);
      assert.ok(text.includes("Row 1(b) is not read"), text);
    },
  },
  {
    id: "composition-outward-rows-not-before-november-2026",
    title: "a CMP-08 for a quarter before November 2026 shows no split",
    async run(env) {
      const { page } = env;
      await openPanel(env, null);
      await page.getByText("1. Outward supplies (incl. exempt)").first().waitFor();
      assert.equal(await page.getByLabel("Outward rows from 1 November 2026").count(), 0);
    },
  },
];
