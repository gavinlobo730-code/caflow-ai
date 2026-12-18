/**
 * RULE 43 FOR A QUARTERLY FILER (POST-A-726 point 9). GST > GSTR-3B, computed for a client whose registration files quarterly: the
 * Rule 43 section shows the quarter's Te read two ways, each month on its own exempt fraction and each month on the quarter's, with
 * the server's sentence that no source settles which applies and neither is chosen. A month whose own Te is nil does not hide the
 * quarter's readings behind "No Rule 43 reversal due". The figures and the sentence are the server's.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { pick, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "quarterly-capital-goods";

const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const GSTIN = "27AAACA1234A1ZK";
const NOTE = "This registration files GSTR-3B quarterly. No source read settles it: both are shown, and neither is chosen.";

const working = {
  period: "052025", te_paise: { igst: 0, cgst: 0, sgst: 0 }, te_total_paise: 0, common_credit_paise: { igst: 0, cgst: 90000, sgst: 90000 },
  exempt_turnover_paise: 0, total_turnover_paise: 10000000, useful_life_months: 60,
  assets: [{ asset_id: "a1", asset_name: "Lathe", use: "common", period_index: 2, included: true, reason: "", credit_paise: { cgst: 90000, sgst: 90000 } }],
  gaps: [], caveats: [], refused: false, refusal: "", turnover_source: "this period's posted outward supplies", turnover_breakdown: null,
  how_to_declare: "Rule 43(1)(h) adds Te to the output tax liability.", ca_review_required: true,
  quarterly_filer: {
    quarter: "Q1 Apr-Jun 2025 (quarter)", months: ["042025", "052025", "062025"],
    month_by_month: { te_paise: { cgst: 1500, sgst: 1500 }, te_total_paise: 3000, refusal: null },
    quarter_fraction: { te_paise: { cgst: 2000, sgst: 2000 }, te_total_paise: 4000, refusal: null },
    note: NOTE,
  },
};

export const scenarios = [
  {
    id: "rule-43-quarterly-filer-is-shown-both-readings",
    title: "a quarterly filer's Rule 43 section shows the quarter both ways with neither chosen, though the month itself owes nil",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"] } }) });
      stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN }]);
      stub.route({ method: "POST", re: /api\/(gst\/gstr3b\/from-books|gst-workspace\/gstr3b\/build)$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr3b_from_books,
        period: JSON.parse(raw).period, gstin: GSTIN, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN, ret_period: JSON.parse(raw).period } }) });
      stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The other ITC workings are not worked in this drive.") });
      stub.route({ method: "GET", re: /gst-workspace\/itc\/rule-43\?/, reply: () => ok(working) });
      await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
      await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
      await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
      const block = page.getByLabel("Rule 43 for a quarterly filer");
      await until(async () => (await block.count()) === 1, "the quarterly readings");
      const text = (await block.innerText()).replace(/\s+/g, " ");
      assert.match(text, /Each month on its own exempt fraction ₹30\.00/);
      assert.match(text, /Each month on the quarter's exempt fraction ₹40\.00/);
      assert.ok(text.includes("neither is chosen"), text);
      assert.equal(await page.getByText("No Rule 43 reversal due.").count(), 0);
    },
  },
];
