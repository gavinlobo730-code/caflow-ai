/**
 * RULE 37A INTEREST ONCE 30 NOVEMBER HAS PASSED (POST-A-726 (10)). GST > GSTR-3B, computed for a client, shows the Rule 37A panel:
 * the credit at risk by supplier, and, once the client's 30 November deadline has passed, a column with the section 50(1) interest
 * from 1 December the server worked out for each supplier, with its total. Before the deadline the column is not drawn at all, so a
 * reversal made in time is never shown an interest figure. The figures are the server's; the screen only formats them.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { pick, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "unreversed-credit-interest";

const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const GSTIN = "27AAACA1234A1ZK";

const report = (passed) => ({
  financial_year: "2025-26", as_of: "2026-12-31", rule: "CGST Rule 37A (Notification 26/2022-Central Tax, 26-12-2022)",
  supplier_deadline: "2026-09-30", recipient_deadline: "2026-11-30", supplier_deadline_passed: true, recipient_deadline_passed: passed,
  suppliers: [{ vendor_id: "V1", vendor_name: "Acme Tools", vendor_gstin: "27AAPFU0939F1ZV", bill_count: 2, igst_paise: 100000,
    cgst_paise: 5000, sgst_paise: 5000, cess_paise: 0, total_paise: 110000, supplier_filed_gstr3b: null,
    months: [{ return_period: "062025", bill_count: 2, total_paise: 110000, gstr3b_filed: null, checked_on: null }], at_risk_paise: 110000,
    to_reverse: { igst_paise: 0, cgst_paise: 0, sgst_paise: 0, cess_paise: 0, total_paise: 0 }, reversed_paise: 0,
    interest_if_unreversed_paise: passed ? 1682 : null }],
  totals: { igst_paise: 100000, cgst_paise: 5000, sgst_paise: 5000, cess_paise: 0, total_paise: 110000,
    at_risk_paise: 110000, to_reverse_paise: 0, not_checked_months: 1,
    interest_if_unreversed_paise: passed ? 1682 : null, supplier_count: 1, bill_count: 2 },
  gaps: [], caveats: ["The figure shown for each supplier once 30 November has passed is section 50(1) at 18% a year."],
  source: "books", ca_review_required: true,
});

async function openWith(env, passed) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN }]);
  stub.route({ method: "POST", re: /api\/(gst\/gstr3b\/from-books|gst-workspace\/gstr3b\/build)$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr3b_from_books,
    period: JSON.parse(raw).period, gstin: GSTIN, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN, ret_period: JSON.parse(raw).period } }) });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The other ITC workings are not worked in this drive.") });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule37a\?/, reply: () => ok(report(passed)) });
  await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
  const panel = page.locator("section").filter({ has: page.getByRole("heading", { name: /Rule 37A/ }) });
  await until(async () => (await panel.count()) === 1, "the Rule 37A panel");
  return panel;
}

export const scenarios = [
  {
    id: "rule-37a-interest-after-30-november",
    title: "after 30 November each supplier's row shows the interest the server worked out, and the total",
    async run(env) {
      const panel = await openWith(env, true);
      await until(async () => (await panel.getByRole("columnheader", { name: "Interest if not reversed" }).count()) === 1,
        "the interest column");
      const row = panel.getByRole("row").filter({ hasText: "Acme Tools" });
      assert.match(await row.innerText(), /₹1,100\.00\s+₹0\.00\s+₹16\.82/);
      assert.match(await panel.locator("tfoot").innerText(), /₹16\.82/);
    },
  },
  {
    id: "rule-37a-interest-not-drawn-before-the-deadline",
    title: "before the client's deadline passes no interest column is drawn",
    async run(env) {
      const panel = await openWith(env, false);
      await until(async () => (await panel.getByRole("row").filter({ hasText: "Acme Tools" }).count()) === 1, "the supplier row");
      assert.equal(await panel.getByRole("columnheader", { name: "Interest if not reversed" }).count(), 0);
    },
  },
];
