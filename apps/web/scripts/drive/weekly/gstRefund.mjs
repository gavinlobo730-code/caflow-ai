/**
 * A REFUND OF UNUSED CREDIT IS WORKED OUT ON THE GSTR-3B SCREEN (POST-C-039), driven in a browser against a stand-in server.
 *
 *   1. an export claim: what the CA typed is sent in paise and the months as the server reads them, four blank capital-goods boxes send nothing, the answer
 *      and what is left to check are shown, and the file asked for is the working on the screen;
 *   2. an amount that cannot be read is refused before anything is sent, and the server's refusal is shown in its own words;
 *   3. an inverted claim: nothing is worked out until a rate is ticked, and the tick asks again with that rate.
 */
import assert from "node:assert/strict";
import { pick, until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";

export const group = "gst-refund";

const GSTIN = "27AAPFU0939F1ZV";
const heads = (igst = 0, cgst = 0, sgst = 0, cess = 0) => ({ igst, cgst, sgst, cess });
const result = (over = {}) => ({
  claimed_goods_paise: 4_00_00_000, claimed_services_paise: 0, adjusted_total_paise: 10_00_00_000, credit_4c: heads(3_00_000), capital_goods: heads(), net_itc: heads(3_00_000),
  net_itc_total_paise: 3_00_000, refund_by_head: heads(1_20_000), before_tax_payable_paise: null, tax_payable_paise: null, refund_paise: 1_20_000, ...over,
});
const answer = (over = {}) => ({
  claim: "exports", period_words: "Nov 2026", rates: [], asks_for_rates: false, result: result(), goods: [{ id: "i-1" }], payments: [],
  apply_by: { day: "2028-11-06", why: "Two years from 6 November 2026." }, to_check: ["Exported goods count at the lower value."], ...over,
});

async function open(env, working, refused = null) {
  const { page, stub } = env;
  const asked = [], files = [];
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
    { gstin: GSTIN, state_code: "27", state_name: "Maharashtra", registration_type: "regular", registration_type_label: "Regular", filing_frequency: "monthly", is_primary: true,
      id: null, files_gstr1_and_3b: true, is_active: true }]) });
  stub.setTable("clients", [{ ...CLIENT_ROW, name: CLIENT_ROW.client_name, gstin: GSTIN }]);
  stub.route({ method: "GET", re: /gst-workspace\/refund\/working\?/, status: refused ? 422 : 200, reply: (r) => {
    const q = new URL(String(r.url), "http://stub").searchParams;
    asked.push(q);
    return working(q);
  } });
  stub.route({ method: "GET", re: /gst-workspace\/refund\/export\?/, status: 422, reply: (r) => {
    files.push(new URL(String(r.url), "http://stub").searchParams);
    return { detail: "The file is not made in this check." };
  } });
  await page.goto(`${env.base}/gst/gstr3b/`, { waitUntil: "networkidle" });
  await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders Pvt Ltd");
  const panel = page.getByRole("region", { name: "Refund of unused credit" });
  await panel.getByRole("button", { name: "Work out a refund" }).click();
  await panel.getByLabel("First month").fill("2026-11");
  await panel.getByLabel("Last month").fill("2026-12");
  return { panel, asked, files };
}

export const scenarios = [
  {
    id: "an-exporters-refund-is-worked-out",
    title: "GST > GSTR-3B > Refund of unused credit: an export claim, what is sent, what is shown and the file",
    async run(env) {
      const { panel, asked, files } = await open(env, () => ok(answer()));
      await panel.getByLabel(/^Take off the exported goods/).fill("1,25,000");
      await panel.getByRole("button", { name: "Work it out" }).click();
      await panel.getByText("The most that can be claimed").waitFor();
      assert.equal(asked.length, 1);
      const q = asked[0];
      assert.deepEqual([q.get("claim"), q.get("from_month"), q.get("to_month"), q.get("take_off_goods_paise"), q.get("gstin")], ["exports", "112026", "122026", "12500000", GSTIN]);
      assert.equal(q.has("capital_igst_paise"), false);
      await panel.getByText("Exported goods count at the lower value.").waitFor();
      await panel.getByText(/to be applied for by 6 Nov 2028|to be applied for by 06 Nov 2028/).waitFor();
      await panel.getByRole("button", { name: /Excel/ }).click();
      await until(() => files.length === 1, "the file was not asked for");
      assert.deepEqual([files[0].get("format"), files[0].get("take_off_goods_paise")], ["xlsx", "12500000"]);
      await panel.getByLabel("IGST on capital goods").fill("0");
      assert.equal(await panel.getByText("The most that can be claimed").count(), 0);
      await panel.getByRole("button", { name: "Work it out" }).click();
      await until(() => asked.length === 2, "the second working was not asked for");
      assert.equal(asked[1].get("capital_igst_paise"), "0");
    },
  },
  {
    id: "a-refund-that-cannot-be-worked-out-says-why",
    title: "GST > GSTR-3B > Refund of unused credit: a box that cannot be read, and the server's refusal",
    async run(env) {
      const { panel, asked } = await open(env, () => ({ detail: "The credit of the claim is Table 4(C) of each GSTR-3B, and none is saved here for Dec 2026." }), true);
      await panel.getByLabel(/^Take off the exported goods/).fill("12abc");
      await panel.getByRole("button", { name: "Work it out" }).click();
      await panel.getByRole("alert").getByText("The amount to take off is not an amount.").waitFor();
      assert.equal(asked.length, 0);
      await panel.getByLabel(/^Take off the exported goods/).fill("");
      await panel.getByRole("button", { name: "Work it out" }).click();
      await panel.getByRole("alert").getByText(/none is saved here for Dec 2026/).waitFor();
    },
  },
  {
    id: "an-inverted-refund-waits-for-its-rates",
    title: "GST > GSTR-3B > Refund of unused credit: an inverted claim waits for the CA to tick the lower rates",
    async run(env) {
      const rates = (inverted) => [{ rate_bps: 500, taxable_paise: 60_00_00_000, tax_paise: 3_00_00_000, inverted }, { rate_bps: 1800, taxable_paise: 40_00_00_000, tax_paise: 7_20_00_000, inverted: false }];
      const { panel, asked } = await open(env, (q) => ok(q.getAll("rate_bps").length
        ? answer({ claim: "inverted", rates: rates(true), goods: [], result: result({ before_tax_payable_paise: 5_40_00_000, tax_payable_paise: 3_00_00_000, refund_paise: 2_40_00_000 }) })
        : { claim: "inverted", period_words: "Nov 2026 to Dec 2026", rates: rates(false), asks_for_rates: true, result: null }));
      await panel.getByLabel("What the refund is for").selectOption("inverted");
      await panel.getByRole("button", { name: "Work it out" }).click();
      const five = panel.getByLabel(/^5%: sales of/);
      await five.waitFor();
      assert.equal(await panel.getByText("The most that can be claimed").count(), 0);
      await five.check();
      await panel.getByText("Less: tax payable on those sales").waitFor();
      assert.deepEqual(asked[1].getAll("rate_bps"), ["500"]);
      assert.equal(await panel.getByLabel(/^Take off the exported goods/).count(), 0);
    },
  },
];
