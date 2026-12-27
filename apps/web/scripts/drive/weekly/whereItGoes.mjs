/**
 * WHERE AN INVOICE'S GOODS GO IS TYPED ON IT AND SAVED WITH IT (POST-A-920), pressed: an export is asked for its address of delivery and its country and sends both,
 * a sale at home is asked for an address only and sends no country, an emptied box is sent as empty, and an issued invoice shows them and lets neither be changed.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { invoiceDetail } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "where-it-goes";

const ABROAD = { supply_type: "zero_rated", invoice_type: "Regular", supply_state_code: "96" };
const PORT = "Jebel Ali Free Zone, Dubai";

async function open(env, status, over) {
  const { page, stub } = env;
  const detail = { ...invoiceDetail(status, "inv-9"), invoice_date: "2026-12-10", ...over };
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok(detail) });
  stub.route({ method: "GET", re: /classification-notice\?/, reply: () => ok({ notice: null, operator_notice: null }) });
  const saved = [];
  stub.route({ method: "PATCH", re: /sales-invoices\/inv-9$/, reply: (_req, body) => { saved.push(typeof body === "string" ? JSON.parse(body) : body); return ok(detail); } });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.getByText("Line items").first().waitFor();
  return saved;
}
const save = async (page, saved) => {
  await page.getByRole("button", { name: /^Save( Draft| Changes)?$/i }).first().click();
  await until(async () => saved.length === 1, "the save");
};

export const scenarios = [
  {
    id: "an-export-is-asked-for-both-and-sends-both",
    title: "an export invoice takes its address of delivery and its country of destination, and is saved with both",
    async run(env) {
      const { page } = env;
      const saved = await open(env, "draft", ABROAD);
      await page.getByLabel("Address of delivery").fill(`  ${PORT} `);
      await page.getByLabel("Country of destination").selectOption({ label: "United Arab Emirates" });
      await save(page, saved);
      assert.equal(saved[0].delivery_address, PORT);
      assert.equal(saved[0].destination_country, "AE");
    },
  },
  {
    id: "a-sale-at-home-is-asked-for-an-address-only-and-an-emptied-one-is-cleared",
    title: "a sale inside India is not asked for a country, and an address taken off its draft is sent as empty",
    async run(env) {
      const { page } = env;
      const saved = await open(env, "draft", { delivery_address: "Godown 4, Bhiwandi", destination_country: "AE" });
      assert.equal(await page.getByLabel("Country of destination").count(), 0, "a sale at home is asked for a country");
      assert.equal(await page.getByLabel("Address of delivery").inputValue(), "Godown 4, Bhiwandi");
      await page.getByLabel("Address of delivery").fill("");
      await save(page, saved);
      assert.equal(saved[0].delivery_address, null);
      assert.equal(saved[0].destination_country, null);
    },
  },
  {
    id: "an-issued-export-shows-both-and-changes-neither",
    title: "an issued export shows where it went, and neither box can be changed",
    async run(env) {
      const { page } = env;
      await open(env, "issued", { ...ABROAD, delivery_address: PORT, destination_country: "AE" });
      assert.equal(await page.getByLabel("Address of delivery").isDisabled(), true);
      assert.equal(await page.getByLabel("Country of destination").isDisabled(), true);
      assert.equal(await page.getByLabel("Country of destination").inputValue(), "AE");
    },
  },
];
