/**
 * THE TAX-AUDIT REPORT FOR A YEAR UNDER THE 2025 ACT IS FORM NO. 26, NOT FORM 3CD (POST-A-629). Income Tax > Tax Audit > Form 3CD: for
 * FY 2026-27 the register says so in the server's sentence, shows beside each clause the item of Form No. 26 its answer goes to ("Not
 * asked" where that form has none), and lists what that form asks that no clause here does. For FY 2025-26 none of it is drawn.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "tax-audit-report-form";

const SENTENCE = "For tax year 2026-27 the audit report is Form No. 26 under section 63 of the Income-tax Act 2025 (see rule 47 of the Income-tax "
  + "Rules 2026), not Forms 3CA, 3CB and 3CD.";
const CLAUSE = (code, heading, items) => ({ code, heading, derived: false, value: null, note: "The CA records this clause.", ca_completes: false,
  ca_answer: null, form_26_items: items });
const REGISTER = (fy) => {
  const later = fy === "2026-27";
  return { financial_year: fy, client_id: CLIENT_ID, derived_count: 0, manual_count: 2, checklist_status: "draft",
    form_26: later ? { form: "Form No. 26", sentence: SENTENCE, asked_only_here: [{ item: "47", asks: "Purchases and sales of unquoted shares" }] } : null,
    clauses: [CLAUSE("18", "Depreciation allowable", later ? ["36"] : null), CLAUSE("30C", "Impermissible avoidance arrangement", later ? [] : null)] };
};

async function open(env, fy) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "GET", re: /income-tax\/form-3cd\?/, reply: (_req, _body, url) => ok(REGISTER(url.searchParams.get("fy"))) });
  await page.goto(`${env.base}/income-tax/tax-audit/form-3cd/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
  await page.getByLabel("Financial year").selectOption(fy);
  await page.getByRole("cell", { name: "Depreciation allowable", exact: true }).waitFor();
}

export const scenarios = [
  {
    id: "a-year-under-the-2025-act-names-form-26-and-each-clauses-item",
    title: "Form 3CD register: FY 2026-27 says the report is Form No. 26 and shows each clause's item there",
    async run(env) {
      const { page } = env;
      await open(env, "2026-27");
      await page.getByText(SENTENCE, { exact: false }).waitFor();
      await page.getByRole("columnheader", { name: "Form No. 26 item", exact: true }).waitFor();
      await page.getByRole("cell", { name: "36", exact: true }).waitFor();
      await page.getByRole("cell", { name: "Not asked", exact: true }).waitFor();
      await page.getByText("What Form No. 26 asks that no clause here does", { exact: true }).click();
      await page.getByText("Item 47: Purchases and sales of unquoted shares", { exact: true }).waitFor();
    },
  },
  {
    id: "a-year-under-the-1961-act-is-form-3cd-alone",
    title: "Form 3CD register: FY 2025-26 shows no Form No. 26 column or notice",
    async run(env) {
      const { page } = env;
      await open(env, "2025-26");
      assert.equal(await page.getByText("Form No. 26", { exact: false }).count(), 0, "an earlier year names Form No. 26");
    },
  },
];
