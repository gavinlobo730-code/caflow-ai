/**
 * A GSTR-3B whose credit ledger nobody has recorded (POST-A-998): the balance is asked for before any figure after credit is shown, a blank box is not a nil,
 * an empty ledger is one button, and nothing is saved or approved until it is answered. The two answers are the server's own (gst-answers.json): the return before
 * the ledger is recorded, and the same books once it is.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { CLIENT_ROW } from "../fixtures.mjs";
import { pick, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "credit-ledger-opening";

const ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const NOT_RECORDED = ANSWERS.gstr3b_before_the_ledger_is_recorded;
const RECORDED = ANSWERS.gstr3b_from_books;
const GSTIN = "27AAACA1234A1ZK";
const ASKED = NOT_RECORDED.credit_ledger.opening.sentences[0];

/** The return as the books build it: with no figure after credit until a balance is recorded, and with one from then on. `state.recorded` is what was sent. */
function serve(stub) {
  const state = { recorded: null };
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: [], gstr3b: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
    registration_types: [{ value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, other_return_form: null }],
    composition_categories: [], filing_frequencies: ["monthly", "quarterly"] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
    { id: null, gstin: GSTIN, state_code: "27", registration_type: "regular", filing_frequency: "monthly", is_primary: true, trade_name: null,
      effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false }]) });
  stub.route({ method: "POST", re: /api\/(gst\/gstr3b\/from-books|gst-workspace\/gstr3b\/build)$/, reply: (_req, raw) => {
    const built = state.recorded ? { ...RECORDED, not_kept: null } : { ...NOT_RECORDED, saved: null, not_kept: ASKED };
    return ok({ ...built, period: JSON.parse(raw).period, gstin: GSTIN });
  } });
  stub.route({ method: "PUT", re: /api\/gst-workspace\/credit-ledger\/opening$/, reply: (_req, raw) => { state.recorded = JSON.parse(raw); return ok({}); } });
  return state;
}

async function openCompute(env) {
  const { page, stub } = env;
  const state = serve(stub);
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GSTR-3B", exact: true }).click();
  await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();
  await page.getByLabel("GSTR-3B return period to compute (MMYYYY)", { exact: true }).fill("092026");
  await page.getByRole("button", { name: "Compute", exact: true }).click();
  await page.getByText(ASKED, { exact: true }).waitFor({ timeout: 6000 });
  return state;
}

export const scenarios = [
  {
    id: "no-cash-figure-and-no-save-until-the-ledger-is-recorded",
    title: "A client's GST > GSTR-3B > Compute from Books: with no opening balance the tax after credit and the cash are not worked out, nothing can be saved, and the balance is asked for",
    async run(env) {
      const { page } = env;
      const state = await openCompute(env);
      assert.ok(await page.getByText("Not worked out", { exact: true }).count() >= 3, "the figures after credit are shown as if they were known");
      assert.equal(await page.getByRole("button", { name: "Save as Draft", exact: true }).count(), 0, "a return with no set-off can be saved");
      await page.getByText("This return can be saved once the opening balance of the credit ledger, at the top, is recorded.", { exact: true }).waitFor({ timeout: 3000 });
      await page.getByLabel("IGST (₹)", { exact: true }).fill("1,200");
      await page.getByRole("button", { name: "Save and compute again", exact: true }).click();
      await page.getByRole("alert").getByText("Type the CGST balance, or 0 where the portal shows none.").waitFor({ timeout: 3000 });
      assert.equal(state.recorded, null, "a blank box was sent as nil");
      for (const [label, typed] of [["CGST (₹)", "300"], ["SGST (₹)", "300.50"], ["Cess (₹)", "0"]]) await page.getByLabel(label, { exact: true }).fill(typed);
      await page.getByRole("button", { name: "Save and compute again", exact: true }).click();
      await page.getByRole("button", { name: "Save as Draft", exact: true }).waitFor({ timeout: 6000 });
      const { igst_paise, cgst_paise, sgst_paise, cess_paise, period } = state.recorded;
      assert.deepEqual({ igst_paise, cgst_paise, sgst_paise, cess_paise, period }, { igst_paise: 120000, cgst_paise: 30000, sgst_paise: 30050, cess_paise: 0, period: "092026" });
      assert.equal(await page.getByText("Not worked out", { exact: true }).count(), 0, "the figures are still withheld after the balance was recorded");
    },
  },
  {
    id: "an-empty-ledger-is-recorded-with-one-button",
    title: "A client's GST > GSTR-3B > Compute from Books: The ledger was empty sends four nils and the figures come",
    async run(env) {
      const { page } = env;
      const state = await openCompute(env);
      await page.getByRole("button", { name: "The ledger was empty", exact: true }).click();
      await page.getByRole("button", { name: "Save as Draft", exact: true }).waitFor({ timeout: 6000 });
      const { igst_paise, cgst_paise, sgst_paise, cess_paise } = state.recorded;
      assert.deepEqual({ igst_paise, cgst_paise, sgst_paise, cess_paise }, { igst_paise: 0, cgst_paise: 0, sgst_paise: 0, cess_paise: 0 });
    },
  },
  {
    id: "the-practice-wide-return-asks-first-and-offers-no-approval",
    title: "GST > GSTR-3B (practice-wide): a return that was not kept asks for the balance above its tables and shows neither a draft status nor CA Approve",
    async run(env) {
      const { page, stub } = env;
      const state = serve(stub);
      stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN }]);
      stub.setTable("gstr3b_returns", []);
      stub.route({ method: "GET", re: /gst-workspace\/itc\/rule/, ...refuse("The ITC workings are not worked in this drive.") });
      await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
      await pick(page, page.locator('button[aria-label="Client"]'), CLIENT_ROW.client_name);
      await page.getByRole("button", { name: "Compute GSTR-3B", exact: true }).click();
      await page.getByText(ASKED, { exact: true }).waitFor({ timeout: 6000 });
      assert.equal(await page.getByRole("button", { name: "CA Approve", exact: true }).count(), 0, "a return that was not kept can be approved");
      assert.ok(await page.getByText("Not worked out", { exact: true }).count() >= 3, "the figures after credit are shown as if they were known");
      assert.equal(await page.getByText("Draft", { exact: true }).count(), 0, "a return that was not kept is shown as a draft");
      await page.getByRole("button", { name: "The ledger was empty", exact: true }).click();
      await until(async () => (await page.getByText("Not worked out", { exact: true }).count()) === 0, "the figures once the ledger is recorded");
      assert.equal(state.recorded.igst_paise, 0);
    },
  },
];
