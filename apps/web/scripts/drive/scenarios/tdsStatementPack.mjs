/**
 * HOW A COMPUTED TDS STATEMENT IS FURNISHED (POST-A-476). A client's Compliance > TDS > Returns, a 26Q computed from the books for
 * Q3 of FY 2026-27: below the figures, the panel asks the server for the statement's upload pack for exactly that form, quarter and
 * year, and lays out what it is sent: the form and the due date (formatted by the one date module), the statute and the fee, the
 * numbered steps each with its source, who must furnish electronically, the correction route and what no source confirms. A pack
 * the server cannot give is said in words, never an empty panel.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "tds-statement-pack";

const STATEMENT = {
  form: "26Q", tan: "MUMA12345B", deductor_name: "Acme Traders Pvt Ltd", quarter_end_date: "2026-12-31",
  total_tds_deducted_paise: 1000000, total_tds_deposited_paise: 1000000, deductee_count: 1, deductees: [], challans: [], validation_errors: [], warnings: [], challan_gaps: [],
  reconciliation: { matched: true, account_found: true, books_paise: 1000000, ledger_paise: 1000000, difference_paise: 0 },
};

const PACK = {
  financial_year: "2026-27", quarter: "Q3", routing_key: "26Q", form: "140",
  statute: "section 397(3)(b) of the Income-tax Act 2025 and rule 219 of the Income-tax Rules 2026", due_date: "2027-01-31",
  fee: "Late: section 427 charges Rs 200 for every day the statement is late, not more than the tax deductible or collectible, and the fee is paid before the statement is delivered.",
  steps: [
    { text: "Prepare the statement in the Return Preparation Utility (RPU), or other software that writes the same file, from the figures on this screen. This product does not build the statement file itself.", source: "Protean's pages for the RPU and the FVU" },
    { text: "Validate it with the File Validation Utility (FVU). The FVU produces the file that is furnished and Form 27A.", source: "Protean's pages for the RPU and the FVU" },
    { text: "Record the statement here as filed, with the token or provisional receipt number and the date, when it is accepted.", source: "this product" },
  ],
  who_must_go_electronic: "A government office, a company, a deductor whose accounts were audited under section 44AB in the preceding year, or a statement with twenty or more deductee records must be furnished in one of the two electronic ways.",
  correction: "A statement already furnished is corrected by a correction statement within two years from the end of the tax year in which it was due.",
  not_confirmed: "Some guides describe uploading the statement under the TAN login on the e-filing portal and a CSI file from e-Pay Tax. No source read here confirms either, so they are not given as steps.",
  file_built: false, ca_review_required: true,
};

async function compute(env, packReply) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "GET", re: /api\/tds-workspace\/returns\?/, reply: () => ok({ returns: [], has_more: false, limit: 200, max_limit: 200 }) });
  stub.route({ method: "POST", re: /api\/tds\/26q\/from-books$/, reply: (_req, raw) => ok({ ...STATEMENT, financial_year: JSON.parse(raw).financial_year, quarter: JSON.parse(raw).quarter }) });
  const asked = [];
  stub.route({ method: "GET", re: /api\/tds-workspace\/statement-pack\?/, ...packReply(asked) });
  await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Returns", exact: true }).click();
  await page.getByRole("heading", { name: "TDS Returns", exact: true }).waitFor();
  await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();
  await page.getByLabel("Quarter", { exact: true }).last().selectOption("Q3");
  await page.getByLabel("Financial year (for example 2025-26)", { exact: true }).fill("2026-27");
  await page.getByLabel("TAN (10 characters)", { exact: true }).fill("MUMA12345B");
  await page.getByLabel("Deductor name", { exact: true }).fill("Acme Traders Pvt Ltd");
  await page.getByLabel("Deductor PAN", { exact: true }).fill("AAACA1234A");
  await page.getByRole("button", { name: "Compute", exact: true }).click();
  await page.getByRole("button", { name: "Save as Draft", exact: true }).waitFor({ timeout: 4000 });
  return asked;
}

export const scenarios = [
  {
    id: "tds-statement-pack-shows-the-servers-steps",
    title: "below a computed statement the pack for that form, quarter and year is shown as the server sends it",
    async run(env) {
      const asked = await compute(env, (asked) => ({ reply: (req) => { asked.push(req.url); return ok(PACK); } }));
      const panel = env.page.getByRole("region", { name: "How to furnish this statement" });
      await until(async () => (await panel.count()) === 1, "the pack panel");
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      assert.match(text, /How to furnish Form 140 for Q3 of FY 2026-27/);
      assert.match(text, /Due by 31 Jan 2027/);
      assert.match(text, /section 427 charges Rs 200 for every day/);
      assert.equal(await panel.locator("ol > li").count(), 3);
      assert.match(text, /\(Protean's pages for the RPU and the FVU\)/);
      assert.match(text, /No source read here confirms either/);
      assert.ok(asked.some((u) => /financial_year=2026-27/.test(u) && /quarter=Q3/.test(u) && /routing_key=26Q/.test(u)), asked.join(" "));
    },
  },
  {
    id: "tds-statement-pack-refused-is-said",
    title: "a pack the server refuses is said in words, never an empty panel",
    async run(env) {
      await compute(env, () => refuse("The statement pack is not served in this drive."));
      await until(async () => (await env.page.getByText("How to furnish this statement could not be read.").count()) === 1,
        "the sentence saying the pack could not be read");
      assert.equal(await env.page.getByRole("region", { name: "How to furnish this statement" }).count(), 0);
    },
  },
];
