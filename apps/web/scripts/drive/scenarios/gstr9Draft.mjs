/**
 * THE ANNUAL RETURN'S DRAFT IS SAVED FROM THE YEAR'S WORKING, THEN VALIDATED AND APPROVED (POST-A-648's GSTR-9 step), driven in a
 * browser against a stubbed server. GST > GSTR-9:
 *
 *   1. with every month furnished, "Save as the year's draft" sends only the client and the year (the server builds the draft); the
 *      tab reads the draft back, and "Mark validated" then "Approve the annual return" move it through the return store's status
 *      door with the CA's confirmation, after which the walk-through is offered;
 *   2. a refusal of the save is shown in the server's own words.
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

function openTab(env, { draft, complete = true }) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "compute", "approve", "write"], client: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /filing-demo\/capabilities/, reply: () => ok({ enabled: true, flows: ["gstr1", "gstr3b", "gstr9"], recordable: ["gstr9"] }) });
  stub.route({ method: "GET", re: /gst-workspace\/gstr9\/compute\?/, reply: () => ok(WORKING(complete)) });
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
];
