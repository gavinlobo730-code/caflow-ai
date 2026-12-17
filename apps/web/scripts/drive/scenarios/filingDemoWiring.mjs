/**
 * Group V: the filing walk-through is offered where the SERVER says it exists, on the returns it covers, and nowhere else, driven in a browser
 * (POST-A-003; the client's GSTR-1 list since POST-A-476).
 *
 * The walk-through is a SIMULATION that transmits and files nothing; the kill switch is the server's, and a screen asks the server before it
 * draws a control. Since 17-12-2026 there is a walk-through only for a return software could file (GSTR-1, 3B and 9 and the return of
 * income); the TDS, PF, ESI and MCA ones were retired (POST-A-476). The source guards read that each screen probes first and gates on the
 * flow and the return's own status; this proves what the page DOES, in Chromium, against the stub:
 *
 *   1. with the flow offered, "Walk through the portal (demo)" is drawn on an approved GSTR-1 only, on no draft and on no return already
 *      filed; pressing it starts the walk-through for THAT return and THAT client (the preview request carries the return's id);
 *   2. with the walk-through switched off on the server, no control is drawn at all;
 *   3. with the probe failing, no control is drawn either (a capability that cannot be confirmed is absent);
 *   4. the MCA tracker draws none, even from a server that still names an MCA flow: there is no MCA walk-through to offer;
 *   5. on an issued invoice whose IRN and e-way bill are prepared but not yet recorded, the IRN card offers the e-invoice walk-through
 *      and the e-way bill card the e-way one (POST-A-739), each asking the server for THAT record; with neither flow offered, neither
 *      is drawn.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { until } from "../kit.mjs";
import { CLIENT_ROW, FAKE_USERS_ROW } from "../fixtures.mjs";
import { openInvoiceDrawer } from "../flows.mjs";

export const group = "filing-demo";

const LABEL = "Walk through the portal (demo)";
const GSTIN = "27AAACA1111A1Z1";
const ret = (id, period, status, arn = null) => ({ id, gstin: GSTIN, period, status, arn, total_taxable_paise: 1000000 });
const ROWS = [ret("g1-appr", "082026", "ca_approved"), ret("g1-draft", "092026", "draft"), ret("g1-filed", "072026", "submitted", "AA270726000001A")];
const CAPABILITIES = /filing-demo\/capabilities$/;
const PREVIEW = /filing-demo\/gstr1\/preview$/;

/** A client's GST screen, on its GSTR-1 list, for a Partner. */
async function atTheGstr1List(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: ROWS, gstr3b: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
    registration_types: [{ value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, other_return_form: null }],
    composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
    { id: null, gstin: GSTIN, state_code: "27", registration_type: "regular", filing_frequency: "monthly", is_primary: true, trade_name: null,
      effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false }]) });
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GSTR-1", exact: true }).click();
  await page.locator("tr", { hasText: "082026" }).first().waitFor();
}
const rowOf = (page, period) => page.locator("tr", { hasText: period }).first();
const demoButtons = (page) => page.getByRole("button", { name: LABEL });

const mcaFiling = (id, form, status) => ({
  id, firm_id: FAKE_USERS_ROW.firm_id, client_id: CLIENT_ROW.id, client_name: "Acme Traders", company_cin: "U12345MH2020PTC123456",
  form_type: form, period: "FY 2024-25", due_date: "2025-10-30", filed_date: null, srn: null, status, notes: null,
});

export const scenarios = [
  {
    id: "the-walk-through-is-offered-on-an-approved-return-and-starts-for-that-return",
    title: "with the flow offered, the walk-through is on the approved GSTR-1 only, and pressing it asks the server to walk THAT return through",
    async run(env) {
      const { stub } = env;
      stub.route({ method: "GET", re: CAPABILITIES, reply: () => ok({ enabled: true, flows: ["gstr1", "gstr3b", "gstr9", "itr"] }) });
      stub.route({ method: "POST", re: PREVIEW, ...refuse("This specimen is not part of the drive.", 422) });
      await atTheGstr1List(env);
      await until(async () => (await demoButtons(env.page).count()) === 1, "exactly one walk-through control to be drawn");
      assert.ok((await rowOf(env.page, "082026").innerText()).includes(LABEL), "the control is not on the approved return");
      assert.ok(!(await rowOf(env.page, "092026").innerText()).includes(LABEL), "a draft was offered the walk-through");
      assert.ok(!(await rowOf(env.page, "072026").innerText()).includes(LABEL), "a return already filed was offered the walk-through");
      assert.equal(await env.page.getByRole("button", { name: "File (demo)" }).count(), 0, "the old label is still drawn");

      await demoButtons(env.page).click();
      await until(() => stub.writesTo(PREVIEW, "POST").length === 1, "the walk-through to ask the server for its script");
      const [asked] = stub.writesTo(PREVIEW, "POST").map((w) => JSON.parse(w.body));
      assert.deepStrictEqual(asked, { client_id: CLIENT_ROW.id, ref: { return_id: "g1-appr" } }, `the walk-through asked for ${JSON.stringify(asked)}`);
    },
  },
  {
    id: "with-the-walk-through-switched-off-on-the-server-no-control-is-drawn",
    title: "the server says the demos are off: no walk-through anywhere on the GSTR-1 list",
    async run(env) {
      env.stub.route({ method: "GET", re: CAPABILITIES, reply: () => ok({ enabled: false, flows: ["gstr1"] }) });
      await atTheGstr1List(env);
      await env.page.waitForTimeout(600);
      assert.strictEqual(await demoButtons(env.page).count(), 0, "a control was drawn for a walk-through the server has switched off");
    },
  },
  {
    id: "a-probe-that-fails-draws-no-control",
    title: "the capabilities probe fails: no control (a capability that cannot be confirmed is absent)",
    async run(env) {
      env.stub.route({ method: "GET", re: CAPABILITIES, ...refuse("down", 500) });
      await atTheGstr1List(env);
      await env.page.waitForTimeout(600);
      assert.strictEqual(await demoButtons(env.page).count(), 0, "a control was drawn although the probe failed");
    },
  },
  {
    id: "the-mca-tracker-draws-no-walk-through",
    title: "the MCA tracker offers no walk-through on an unfiled AOC-4, even from a server that still names an MCA flow",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: CAPABILITIES, reply: () => ok({ enabled: true, flows: ["mca"] }) });
      stub.setTable("mca_filings", [mcaFiling("m-aoc", "AOC-4", "not_started")]);
      await page.goto(`${env.base}/mca/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Filings", exact: true }).click();
      await page.locator("tr", { hasText: "Acme Traders" }).first().waitFor();
      await page.waitForTimeout(600);
      assert.strictEqual(await demoButtons(page).count(), 0, "the MCA tracker drew a walk-through");
      assert.strictEqual(await page.getByRole("button", { name: "File (demo)" }).count(), 0, "the MCA tracker drew the retired File (demo)");
    },
  },
  {
    id: "an-invoices-prepared-irn-and-e-way-bill-each-offer-their-walk-through",
    title: "an issued invoice with its IRN and e-way bill prepared: each card offers its walk-through and asks for THAT record; off, neither is drawn",
    async run(env) {
      const { stub } = env;
      const EINVOICE_PREVIEW = /filing-demo\/einvoice\/preview$/;
      const EWAY_PREVIEW = /filing-demo\/eway\/preview$/;
      stub.route({ method: "GET", re: CAPABILITIES, reply: () => ok({ enabled: true, flows: ["gstr1", "einvoice", "eway"] }) });
      stub.route({ method: "POST", re: EINVOICE_PREVIEW, ...refuse("This specimen is not part of the drive.", 422) });
      stub.route({ method: "POST", re: EWAY_PREVIEW, ...refuse("This specimen is not part of the drive.", 422) });
      const drawer = await atAnInvoiceWithPreparedRecords(env);
      await until(async () => (await drawer.getByRole("button", { name: LABEL }).count()) === 2, "a walk-through on each prepared record");
      await drawer.getByRole("button", { name: LABEL }).first().click();
      await until(() => stub.writesTo(EINVOICE_PREVIEW, "POST").length === 1, "the e-invoice walk-through to ask for its script");
      const [asked] = stub.writesTo(EINVOICE_PREVIEW, "POST").map((w) => JSON.parse(w.body));
      assert.deepStrictEqual(asked, { client_id: CLIENT_ROW.id, ref: { record_id: "ei-1" } }, `it asked for ${JSON.stringify(asked)}`);
      await env.page.keyboard.press("Escape");
      await until(async () => (await env.page.getByRole("dialog", { name: "Filing walk-through", exact: true }).count()) === 0,
        "the walk-through to close");
      await drawer.getByRole("button", { name: LABEL }).last().click();
      await until(() => stub.writesTo(EWAY_PREVIEW, "POST").length === 1, "the e-way bill walk-through to ask for its script");
      const [askedEway] = stub.writesTo(EWAY_PREVIEW, "POST").map((w) => JSON.parse(w.body));
      assert.deepStrictEqual(askedEway, { client_id: CLIENT_ROW.id, ref: { record_id: "ew-1" } }, `it asked for ${JSON.stringify(askedEway)}`);
    },
  },
  {
    id: "with-neither-flow-offered-the-invoice-draws-no-walk-through",
    title: "a server that offers only the returns' walk-throughs: the invoice's IRN and e-way bill cards draw none",
    async run(env) {
      env.stub.route({ method: "GET", re: CAPABILITIES, reply: () => ok({ enabled: true, flows: ["gstr1", "gstr3b", "gstr9", "itr"] }) });
      const drawer = await atAnInvoiceWithPreparedRecords(env);
      await drawer.getByRole("button", { name: "Record IRN", exact: true }).waitFor();
      await env.page.waitForTimeout(600);
      assert.strictEqual(await drawer.getByRole("button", { name: LABEL }).count(), 0, "a walk-through the server did not offer was drawn");
    },
  },
];

/** An issued invoice whose IRN and e-way bill records are prepared (draft), for a Partner, open in its drawer. */
async function atAnInvoiceWithPreparedRecords(env) {
  const { stub } = env;
  const windowOf = (rows) => ok({ records: rows, returned: rows.length, has_more: false, limit: 100, max_limit: 500 });
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /einvoice\/records\?/, reply: () => windowOf([
    { id: "ei-1", sales_invoice_id: "inv-9", status: "draft", irn: null, created_at: "2026-10-01T00:00:00Z" }]) });
  stub.route({ method: "GET", re: /eway-bill\/records\?/, reply: () => windowOf([
    { id: "ew-1", sales_invoice_id: "inv-9", status: "draft", ewb_number: null, created_at: "2026-10-01T00:00:00Z" }]) });
  stub.route({ method: "GET", re: /eway-bill\/records\/ew-1\/validity/,
    reply: () => ok({ valid_upto: null, days: null, slab_km: null, source: null, caveat: null, gap: null }) });
  return openInvoiceDrawer(env, "issued");
}
