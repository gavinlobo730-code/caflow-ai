/**
 * THE ANNUAL RETURN'S DRAFT IS SAVED FROM THE YEAR'S WORKING, THEN VALIDATED AND APPROVED (POST-A-648's GSTR-9 step), driven in a
 * browser against a stubbed server. GST > GSTR-9:
 *
 *   1. with every month furnished, "Save as the year's draft" sends only the client and the year (the server builds the draft); the
 *      tab reads the draft back, and "Mark validated" then "Approve the annual return" move it through the return store's status
 *      door with the CA's confirmation, after which the walk-through is offered;
 *   2. a refusal of the save is shown in the server's own words;
 *   3. the figures the monthly returns do not carry (POST-A-630): the boxes open filled from the year's draft, a box that is not an
 *      amount is said and holds the button, the typed figures are sent to the server's working, and the save then sends them;
 *   4. a client with two registrations (POST-A-756): the tab offers the picker, opens on the main registration's draft, and the
 *      other registration, once chosen, is the one its draft is read for, its working built for and its save made under.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "annual-return-draft";

const ROW_4N = { code: "4N", label: "Supplies and advances on which tax is to be paid (H + M above)", txval_paise: 10000000,
  igst_paise: 600000, cgst_paise: 300000, sgst_paise: 300000, cess_paise: 0 };
const WORKING = (complete) => ({ financial_year: "2025-26", gstin: "27AAACA1234A1ZK", tables: { "4": [ROW_4N] }, hsn: [],
  months: [], gaps: [], is_complete: complete, ca_review_required: true, not_built: {}, source: "consolidated" });

function openTab(env, { draft, complete = true, working = WORKING(complete) }) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "compute", "approve", "write"], client: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /filing-demo\/capabilities/, reply: () => ok({ enabled: true, flows: ["gstr1", "gstr3b", "gstr9"], recordable: ["gstr9"] }) });
  stub.route({ method: "GET", re: /gst-workspace\/gstr9\/compute\?/, reply: () => ok(working) });
  stub.route({ method: "GET", re: /gst-workspace\/gstr9\?/, reply: () => ok(draft.current) });
  return page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" })
    .then(() => page.getByRole("button", { name: "GSTR-9", exact: true }).first().click());
}

export const scenarios = [
  {
    id: "gstr9-draft-saved-from-the-working-then-validated-and-approved",
    title: "GSTR-9: the draft is saved from the working with no figures sent, then marked validated and approved, and the walk-through is offered",
    async run(env) {
      const { page, stub } = env;
      const draft = { current: null };
      const saves = [];
      const moves = [];
      stub.route({ method: "POST", re: /gst-workspace\/gstr9\/save-working$/, reply: (_req, raw) => {
        saves.push(JSON.parse(raw));
        draft.current = { id: "g9-1", gstin: "27AAACA1234A1ZK", status: "draft", total_taxable_paise: 10000000, total_igst_paise: 600000,
          total_cgst_paise: 300000, total_sgst_paise: 300000, total_tax_paise: 1200000 };
        return ok(draft.current);
      } });
      stub.route({ method: "PATCH", re: /gst-workspace\/gstr1\/g9-1\/status$/, reply: (_req, raw) => {
        const body = JSON.parse(raw);
        moves.push(body);
        draft.current = { ...draft.current, status: body.status };
        return ok(draft.current);
      } });
      await openTab(env, { draft });
      await page.getByText("No GSTR-9 draft for FY").first().waitFor();
      await page.getByRole("button", { name: "Compute from filed returns" }).click();
      await page.getByRole("button", { name: "Save as the year's draft" }).click();
      await until(async () => saves.length === 1, "the save to reach the server");
      assert.deepEqual(Object.keys(saves[0]).sort(), ["client_id", "financial_year"], "figures were sent for the server to store");
      assert.equal(saves[0].client_id, CLIENT_ID);
      await page.getByRole("button", { name: "Mark validated" }).click();
      await page.getByRole("button", { name: "Approve the annual return" }).click();
      await until(async () => moves.length === 2, "both status moves");
      assert.deepEqual(moves, [{ status: "validated", ca_approved: true }, { status: "ca_approved", ca_approved: true }]);
      await page.getByRole("button", { name: "Walk through the portal (demo)" }).waitFor();
    },
  },
  {
    id: "gstr9-draft-a-refused-save-is-said-in-the-servers-words",
    title: "GSTR-9: a refused save shows the server's sentence",
    async run(env) {
      const { page, stub } = env;
      const sentence = "The GSTR-9 for 2025-26 cannot be saved yet: the portal opens it only once every month's GSTR-1 and GSTR-3B are furnished. GSTR-3B outstanding: 032026.";
      stub.route({ method: "POST", re: /gst-workspace\/gstr9\/save-working$/, ...refuse(sentence) });
      await openTab(env, { draft: { current: null } });
      await page.getByRole("button", { name: "Compute from filed returns" }).click();
      await page.getByRole("button", { name: "Save as the year's draft" }).click();
      await page.getByText(sentence).waitFor();
    },
  },
  {
    id: "gstr9-draft-the-cas-annual-figures-reach-the-working-and-the-draft",
    title: "GSTR-9: the annual figures open from the draft, a box that is not an amount is said, and the typed figures are worked and saved",
    async run(env) {
      const { page, stub } = env;
      const HEADS = (igst, cgst) => ({ igst_paise: igst, cgst_paise: cgst, sgst_paise: cgst, cess_paise: 0 });
      const ROWS = [{ key: "itc_inputs", code: "6B(1)", label: "Credit on inward supplies: inputs" },
        { key: "itc_availed_next_fy", code: "8C", label: "Credit on this year's inward supplies availed in the next year" },
        { key: "late_fee_paid", code: "19", label: "Late fee paid with this return", heads: ["cgst_paise", "sgst_paise"] }];
      const saved = { itc_inputs: HEADS(125000000, 0) };
      const worked = [];
      const saves = [];
      stub.route({ method: "POST", re: /gst-workspace\/gstr9\/working$/, reply: (_req, raw) => {
        const body = JSON.parse(raw);
        worked.push(body);
        return ok({ ...WORKING(true), figure_rows: ROWS, figures: body.figures, figures_from: "sent" });
      } });
      stub.route({ method: "POST", re: /gst-workspace\/gstr9\/save-working$/, reply: (_req, raw) => {
        saves.push(JSON.parse(raw));
        return ok({ id: "g9-1", gstin: "27AAACA1234A1ZK", status: "draft", total_taxable_paise: 10000000, total_tax_paise: 1200000 });
      } });
      await openTab(env, { draft: { current: null },
        working: { ...WORKING(true), figure_rows: ROWS, figures: saved, figures_from: "saved draft" } });
      await page.getByRole("button", { name: "Compute from filed returns" }).click();
      await page.getByText("Filled from the year's saved draft.").waitFor();
      assert.equal(await page.getByLabel("6B(1) IGST").inputValue(), "12,50,000.00", "the draft's figure did not fill its box");
      assert.equal(await page.getByLabel("8C CGST").inputValue(), "", "a row the draft does not state is not blank");
      const work = page.getByRole("button", { name: "Work the year with these figures" });
      await page.getByLabel("8C CGST").fill("1,25,000abc");
      await page.getByText("Not an amount: 8C CGST.", { exact: false }).waitFor();
      assert.equal(await work.isDisabled(), true, "the button works a box that is not an amount");
      await page.getByLabel("8C CGST").fill("1,25,000");
      // Section 47(2) charges the fee under two Acts, so its row has two boxes and no others (POST-B-110).
      assert.equal(await page.getByLabel("19 IGST").count() + await page.getByLabel("19 Cess").count(), 0, "a late fee was asked under integrated tax or cess");
      await page.getByLabel("19 CGST").fill("2,300");
      await page.getByLabel("19 SGST").fill("2,300");
      // Until the typed figures are worked, the save waits and says why (the review of 19-12-2026: a save beside unworked boxes kept
      // the draft's old figures while the boxes showed new ones).
      const save = page.getByRole("button", { name: "Save as the year's draft" });
      assert.equal(await save.isDisabled(), true, "the save is offered over figures not yet in the working");
      await page.getByText("The figures typed below are not yet in this working", { exact: false }).waitFor();
      await work.click();
      await until(async () => worked.length === 1, "the typed figures to reach the server's working");
      assert.equal(worked[0].client_id, CLIENT_ID);
      assert.deepEqual(worked[0].figures, { itc_inputs: saved.itc_inputs,
        itc_availed_next_fy: { igst_paise: 0, cgst_paise: 12500000, sgst_paise: 0, cess_paise: 0 },
        late_fee_paid: { igst_paise: 0, cgst_paise: 230000, sgst_paise: 230000, cess_paise: 0 } });
      await page.getByRole("button", { name: "Save as the year's draft" }).click();
      await until(async () => saves.length === 1, "the save to reach the server");
      assert.deepEqual(saves[0].figures, worked[0].figures, "the draft was not saved with the figures on screen");
      // Another year starts with no working at all (the review of 19-12-2026: the last year's working, its typed figures and its
      // save button stayed on screen, so they could be saved into the new year's draft).
      await page.getByLabel("Financial year of the GSTR-9").selectOption("2024-25");
      await until(async () => (await page.getByRole("button", { name: "Work the year with these figures" }).count()) === 0,
        "the last year's working to leave the screen when the year changed");
      assert.equal(await page.getByRole("button", { name: "Save as the year's draft" }).count(), 0, "a save is offered for a year not worked");
    },
  },
  {
    id: "gstr9-draft-each-registration-keeps-its-own-annual-return",
    title: "GSTR-9: a client with two registrations chooses one, and its draft, working and save are that registration's",
    async run(env) {
      const { page, stub } = env;
      const MAIN = "27AAACA1234A1ZK";
      const OTHER = "24AAACA1234A1ZQ";
      const REG = (gstin, primary, label) => ({ id: primary ? null : "reg-2", gstin, state_code: gstin.slice(0, 2), registration_type: "regular",
        filing_frequency: "monthly", is_primary: primary, trade_name: null, effective_from: null, effective_to: null, label,
        files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, composition_category: null,
        documents_not_split_caveat: "No invoice, bill or note records its registration yet." });
      stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([REG(MAIN, true, "Maharashtra"), REG(OTHER, false, "Gujarat")]) });
      const reads = [];
      const computes = [];
      const saves = [];
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "compute", "approve", "write"], client: ["read", "write"] } }) });
      stub.route({ method: "GET", re: /filing-demo\/capabilities/, reply: () => ok({ enabled: true, flows: ["gstr9"], recordable: ["gstr9"] }) });
      stub.route({ method: "GET", re: /gst-workspace\/gstr9\/compute\?/, reply: (_req, _body, url) => {
        computes.push(url.searchParams.get("gstin"));
        return ok(WORKING(true));
      } });
      stub.route({ method: "GET", re: /gst-workspace\/gstr9\?/, reply: (_req, _body, url) => {
        const gstin = url.searchParams.get("gstin");
        reads.push(gstin);
        return ok(gstin === MAIN ? { id: "g9-main", gstin: MAIN, status: "draft", total_taxable_paise: 10000000, total_tax_paise: 1200000 } : null);
      } });
      stub.route({ method: "POST", re: /gst-workspace\/gstr9\/save-working$/, reply: (_req, raw) => {
        saves.push(JSON.parse(raw));
        return ok({ id: "g9-other", gstin: OTHER, status: "draft" });
      } });
      await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "GSTR-9", exact: true }).first().click();
      await page.getByText(MAIN, { exact: true }).last().waitFor();
      assert.deepEqual(reads, [MAIN], "the tab read a draft before it knew the registration, or not the main one's");
      await page.getByLabel("Registration (GSTIN)").selectOption(OTHER);
      await page.getByText("No GSTR-9 draft for FY").first().waitFor();
      assert.equal(reads.at(-1), OTHER, "the draft read is not the chosen registration's");
      await page.getByRole("button", { name: "Compute from filed returns" }).click();
      await page.getByRole("button", { name: "Save as the year's draft" }).click();
      await until(async () => saves.length === 1, "the save to reach the server");
      assert.deepEqual(computes, [OTHER], "the working was not built for the chosen registration");
      assert.equal(saves[0].gstin, OTHER, "the draft was not saved under the chosen registration");
    },
  },
];
