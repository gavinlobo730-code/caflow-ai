/**
 * THE TAX AUDIT ASKS THE PRESUMPTIVE LIMBS (POST-A-611). Income Tax > Tax Audit, Add Audit, a business with turnover below every
 * limit: naming a presumptive regime (§44AE here) shows its facts, and the question the screen sends carries the regime and each fact
 * stated, so the answer it shows is the server's §44AB(c). The "scheme left within five years" question is offered for §44AD only,
 * and a person who declares the deemed figure is not asked at all.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "tax-audit-presumptive";

const ANSWER = {
  financial_year: "2025-26", required: true, clause: "44AB(c)", threshold_applied_paise: 1_00_00_000_00, enhanced_limit_applied: false,
  basis: "§44AB(c): profits are claimed lower than the figure §44AE deems, so the accounts are required to be audited. (FY 2025-26)",
  caveats: [], limbs_not_tested: [], form_type: "3CB-3CD", report_due_date: "2026-09-30", return_due_date: "2026-10-31",
  due_dates_extension_note: null,
};

export const scenarios = [
  {
    id: "tax-audit-presumptive-limb-is-asked-and-answered",
    title: "naming a presumptive regime asks its facts, sends them, and shows the server's clause",
    async run(env) {
      const { page, stub } = env;
      const asked = [];
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
      stub.route({ method: "GET", re: /income-tax\/tax-audits\?/, reply: () => ok({ audits: [] }) });
      stub.route({ method: "GET", re: /income-tax\/tax-audits\/existing\?/, reply: () => ok({ audit: null }) });
      stub.route({ method: "GET", re: /income-tax\/tax-audit\/applicability\?/, reply: (req) => { asked.push(req.url); return ok(ANSWER); } });
      await page.goto(`${env.base}/income-tax/tax-audit/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /Add Audit/ }).first().click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Turnover / Gross Receipts (₹)", { exact: true }).fill("4000000");
      assert.equal(await dialog.locator("#tax-audit-opted-out").count(), 0, "no facts before a regime is named");
      await dialog.locator("#tax-audit-regime").selectOption("44AE");
      assert.equal(await dialog.locator("#tax-audit-opted-out").count(), 0, "the five-year question is §44AD's only");
      await dialog.locator("#tax-audit-claims-lower").selectOption("yes");
      await until(async () => asked.some((u) => /presumptive_regime=44AE/.test(u) && /claims_lower=true/.test(u)),
        "the question to carry the regime and the fact");
      await until(async () => (await dialog.getByText(/§44AB\(c\): profits are claimed lower/).count()) === 1, "the server's answer");
      await dialog.locator("#tax-audit-regime").selectOption("44AD");
      await dialog.locator("#tax-audit-opted-out").waitFor();
      await dialog.locator("#tax-audit-presumptive").selectOption("yes");
      await until(async () => (await dialog.locator("#tax-audit-regime").count()) === 0, "the regime question to go for a declarer");
    },
  },
];
