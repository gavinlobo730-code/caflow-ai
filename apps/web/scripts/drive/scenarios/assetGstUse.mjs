/**
 * A CAPITAL GOOD THAT CHANGES USE (POST-B-111, CGST Rule 43), driven in a browser on a client's fixed-asset register with one asset opened, and what comes out of the
 * exempt turnover, on the GSTR-3B screen. Against a stubbed server:
 *
 *   1. the panel says what the asset is used for now and lists its changes; a change into common use from exempt use asks whether the credit is claimed, and is sent once
 *      for a double click with the register's own "before";
 *   2. a day not yet come is said on the box and nothing is sent;
 *   3. the latest change is taken back only after a second click, and the panel shows what the server then holds;
 *   4. the exempt-turnover panel reads the kinds of the month when it is opened, and sends paise.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { pick, sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "asset-gst-use";

const ASSET = {
  id: "fa-1", asset_code: "FA-0001", asset_name: "Lathe", asset_category: "Plant & Machinery", location: "Factory", custodian: null,
  purchase_date: "2024-04-10", purchase_cost_paise: 10000000, salvage_value_paise: 0, depreciation_method: "WDV", wdv_rate_percent: 15,
  useful_life_years: null, accumulated_depreciation_paise: 0, is_disposed: false, notes: null, igst_paise: 0, cgst_paise: 900000, sgst_paise: 900000, itc_eligible: false,
};
const USES = /\/api\/fixed-assets\/fa-1\/gst-uses$/;
const CHANGE = { id: "u-1", changed_on: "2025-07-01", from_use: "exclusively_exempt", to_use: "common", credit_claimed: true, note: null, recorded_by: "Asha Rao" };

const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const GSTIN = "27AAACA1234A1ZK";
/** A period with no turnover, in which the lathe came into common use: Te is refused and Tie stands. */
const WORKING = {
  period: "072025", te_paise: { igst: 0, cgst: 0, sgst: 0 }, te_total_paise: 0, common_credit_paise: { igst: 0, cgst: 900000, sgst: 900000 },
  exempt_turnover_paise: null, total_turnover_paise: null, useful_life_months: 60,
  assets: [{ asset_id: "fa-1", asset_name: "Lathe", use: "common", period_index: 16, included: true, reason: "", credit_paise: { igst: 0, cgst: 900000, sgst: 900000 } }],
  gaps: [], caveats: [], refused: true, refusal: "Total turnover (F) for this period is nil or unknown.", turnover_source: "this period's posted outward supplies", turnover_breakdown: null,
  how_to_declare: "Rule 43.", ca_review_required: true, quarterly_filer: null, tie_paise: { igst: 0, cgst: 225000, sgst: 225000 }, tie_total_paise: 450000,
  came_into_common_use: [{ asset_id: "fa-1", asset_name: "Lathe", changed_on: "2025-07-01", quarters: 5, credit_paise: { igst: 0, cgst: 900000, sgst: 900000 }, tie_paise: { igst: 0, cgst: 225000, sgst: 225000 } }],
};
const KINDS = (interest) => ({ period: "092026", kinds: [
  { key: "duty_or_tax", label: "Excise duty and sales tax", from_total: true, amount_paise: null },
  { key: "interest_or_discount", label: "Interest or discount", from_total: false, amount_paise: interest }] });

async function atTheReturn(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "approve", "compute"], accounting: ["read", "write"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN }]);
  stub.route({ method: "POST", re: /api\/(gst\/gstr3b\/from-books|gst-workspace\/gstr3b\/build)$/, reply: (_req, raw) => ok({ ...GST_ANSWERS.gstr3b_from_books,
    period: JSON.parse(raw).period, gstin: GSTIN, payload: { ...GST_ANSWERS.gstr3b_from_books.payload, gstin: GSTIN, ret_period: JSON.parse(raw).period } }) });
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The other ITC workings are not worked in this drive.") });
  const reads = [];
  stub.route({ method: "GET", re: /gst-workspace\/itc\/rule-43\?/, reply: () => { reads.push(1); return ok(WORKING); } });
  await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  return reads;
}

async function atTheAsset(env, now) {
  const { page, stub } = env;
  stub.setTable("fixed_assets", [ASSET]);
  stub.route({ method: "GET", re: /\/api\/fixed-assets\/fa-1\/movements$/, reply: () => ok({ location: "Factory", custodian: null, movements: [] }) });
  stub.route({ method: "GET", re: USES, reply: () => ok(now) });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByText("Lathe", { exact: true }).first().click();
  const panel = page.getByTestId("asset-gst-use-fa-1");
  await panel.waitFor();
  return panel;
}

export const scenarios = [
  {
    id: "a-change-into-common-use-asks-about-the-credit-and-is-sent-once",
    title: "a machine used for exempt supplies comes into common use: the credit is asked, one request for a double click",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "POST", re: USES, delay: 300, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok({ use: "common", changes: [CHANGE] }); } });
      const panel = await atTheAsset(env, { use: "exclusively_exempt", changes: [] });
      await panel.getByText("Now: exempt or non-business supplies only.").waitFor();
      await panel.getByRole("button", { name: "Record a change of use" }).click();
      assert.equal(await panel.getByLabel("Is its credit claimed now?").count(), 0, "asked before it is common");
      await page.locator("#asset-gst-use-on-fa-1").fill("01/07/2025");
      await page.locator("#asset-gst-use-on-fa-1").press("Tab");
      await panel.getByLabel("Since then used for").selectOption("common");
      await panel.getByRole("button", { name: "Record the change of use" }).click();
      await panel.getByText("Say whether the credit on this asset is claimed.").waitFor();
      await panel.getByLabel("Is its credit claimed now?").selectOption("yes");
      await sameTickDouble(panel.getByRole("button", { name: "Record the change of use" }));
      await panel.getByText("Recorded. The Rule 43 working of that month's GSTR-3B now reads it.").waitFor();
      assert.deepEqual(sent, [{ changed_on: "2025-07-01", from_use: "exclusively_exempt", to_use: "common", credit_claimed: true, note: null }]);
      assert.match(await panel.locator("li").innerText(), /^01 Jul 2025 · exempt or non-business supplies only → both taxable and exempt supplies · its credit is claimed · recorded by Asha Rao/);
    },
  },
  {
    id: "a-day-not-yet-come-is-said-and-nothing-is-sent",
    title: "Changed on: a later day is refused on the box, and an asset with no recorded use asks what it was used for until then",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "POST", re: USES, reply: (_req, raw) => { sent.push(raw); return ok({ use: "common", changes: [] }); } });
      const panel = await atTheAsset(env, { use: null, changes: [] });
      await panel.getByText("Nobody has recorded what it is used for.").waitFor();
      await panel.getByRole("button", { name: "Record a change of use" }).click();
      await page.locator("#asset-gst-use-on-fa-1").fill("01/12/2026");
      await page.locator("#asset-gst-use-on-fa-1").press("Tab");
      await panel.getByLabel("Until then used for").selectOption("exclusively_taxable");
      await panel.getByLabel("Since then used for").selectOption("common");
      await panel.getByRole("button", { name: "Record the change of use" }).click();
      await panel.locator('[role="alert"]').first().waitFor();
      assert.equal(await page.locator("#asset-gst-use-on-fa-1").getAttribute("aria-invalid"), "true");
      assert.equal(sent.length, 0);
    },
  },
  {
    id: "the-latest-change-is-taken-back-after-a-second-click",
    title: "Take back: asked first, then the panel shows what the server holds",
    async run(env) {
      const { page, stub } = env;
      const gone = [];
      stub.route({ method: "DELETE", re: /\/api\/fixed-assets\/fa-1\/gst-uses\/u-1$/, reply: () => { gone.push(1); return ok({ use: "exclusively_exempt", changes: [] }); } });
      const panel = await atTheAsset(env, { use: "common", changes: [CHANGE] });
      await panel.getByRole("button", { name: "Take back" }).click();
      assert.equal(gone.length, 0);
      await panel.getByRole("button", { name: "Yes, take it back" }).click();
      await panel.getByText("Taken back. The register says what it said before.").waitFor();
      await panel.getByText("Now: exempt or non-business supplies only.").waitFor();
      assert.equal(gone.length, 1);
      assert.equal(await page.getByRole("button", { name: "Take back" }).count(), 0);
    },
  },
  {
    id: "what-leaves-the-exempt-turnover-is-sent-in-paise-and-the-working-is-read-again",
    title: "GSTR-3B: the exempt-turnover amounts are read when opened, sent in paise, and Rule 43 is worked again; Tie shows where Te is refused",
    async run(env) {
      const { page, stub } = env;
      const asked = [], sent = [];
      stub.route({ method: "GET", re: /itc\/exempt-turnover\?/, reply: () => { asked.push(1); return ok(KINDS(null)); } });
      stub.route({ method: "PUT", re: /itc\/exempt-turnover$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok(KINDS(12500050)); } });
      const reads = await atTheReturn(env);
      await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
      const tie = page.getByLabel("Capital goods that came into common use");
      await tie.waitFor();
      assert.match((await tie.innerText()).replace(/\s+/g, " "), /₹4,500\.00 to give back \(Tie\) Lathe, from 01 Jul 2025: claims ₹18,000\.00 of credit and gives back ₹4,500\.00, five percentage points for each of 5 quarters/);
      const panel = page.getByLabel("What comes out of the exempt turnover");
      assert.equal(asked.length, 0, "read before it was opened");
      await panel.getByRole("button", { name: /what comes out of the exempt turnover/ }).click();
      await panel.getByLabel("Interest or discount").fill("1,25,000.50");
      await panel.getByRole("button", { name: "Save these amounts" }).click();
      await panel.getByText("Saved. The Rule 42 and Rule 43 workings of this period now leave them out.").waitFor();
      assert.equal(sent.length, 1);
      assert.equal(sent[0].interest_or_discount, 12500050);
      assert.equal(sent[0].duty_or_tax, 0);
      await until(async () => reads.length === 2, "Rule 43 to be worked again");
    },
  },
];
