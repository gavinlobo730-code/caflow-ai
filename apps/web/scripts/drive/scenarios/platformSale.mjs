/**
 * A SALE THROUGH AN E-COMMERCE PLATFORM IS SAID ON THE INVOICE, WITH WHOSE GSTIN AND WHAT IT MEANS (POST-B-094), pressed: choosing who pays the tax opens
 * the GSTIN box under its right name, asks the server with the invoice's date and shows its sentence, sends both on save, and taking the answer back
 * sends both as empty. An issued invoice shows them and lets neither be changed.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { invoiceDetail } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "platform-sale";

const SAID = "The operator pays the GST on this sale, so it carries none here.";
const PLATFORM = "27AABCU9603R1ZN";

async function open(env, status, over) {
  const { page, stub } = env;
  const detail = { ...invoiceDetail(status, "inv-9"), invoice_date: "2026-12-10", ...over };
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok(detail) });
  const asked = [];
  stub.route({ method: "GET", re: /classification-notice\?/, reply: (_req, _body, url) => {
    asked.push(String(url));
    return ok({ notice: null, operator_notice: /operator_pays_tax/.test(String(url)) ? SAID : null });
  } });
  const saved = [];
  stub.route({ method: "PATCH", re: /sales-invoices\/inv-9$/, reply: (_req, body) => { saved.push(typeof body === "string" ? JSON.parse(body) : body); return ok(detail); } });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.getByText("Line items").first().waitFor();
  return { asked, saved };
}

export const scenarios = [
  {
    id: "choosing-who-pays-asks-for-the-platforms-gstin-and-saves-both",
    title: "a sale on which the platform pays the tax takes the platform's GSTIN, shows the server's sentence and is saved with both",
    async run(env) {
      const { page } = env;
      const { asked, saved } = await open(env, "draft", {});
      const box = page.getByLabel("Sold through an e-commerce platform?");
      assert.equal(await box.inputValue(), "");
      assert.equal(await page.getByLabel("The platform's GSTIN").count(), 0, "a direct sale asks for a platform");
      assert.equal(asked.length, 0, "a direct sale asks the server about a platform");
      await box.selectOption("client_is_operator");
      await page.getByLabel("The supplier's GSTIN").waitFor();
      await box.selectOption("operator_pays_tax");
      await page.getByLabel("The platform's GSTIN").fill(PLATFORM.toLowerCase());
      const notice = page.locator("[data-operator-notice]");
      await until(async () => (await notice.count()) === 1, "the server's sentence");
      assert.ok((await notice.innerText()).includes(SAID));
      assert.match(asked[asked.length - 1], /ecommerce_supply=operator_pays_tax/);
      assert.match(asked[asked.length - 1], /invoice_date=2026-12-10/);
      await page.getByRole("button", { name: /^Save( Draft| Changes)?$/i }).first().click();
      await until(async () => saved.length === 1, "the save");
      assert.equal(saved[0].ecommerce_supply, "operator_pays_tax");
      assert.equal(saved[0].ecommerce_gstin, PLATFORM);
    },
  },
  {
    id: "taking-the-answer-back-clears-both",
    title: "a draft marked as a platform sale and set back to No is saved with neither",
    async run(env) {
      const { page } = env;
      const { saved } = await open(env, "draft", { ecommerce_supply: "operator_collects_tcs", ecommerce_gstin: PLATFORM });
      assert.equal(await page.getByLabel("The platform's GSTIN").inputValue(), PLATFORM);
      await page.getByLabel("Sold through an e-commerce platform?").selectOption("");
      assert.equal(await page.getByLabel("The platform's GSTIN").count(), 0);
      await page.getByRole("button", { name: /^Save( Draft| Changes)?$/i }).first().click();
      await until(async () => saved.length === 1, "the save");
      assert.equal(saved[0].ecommerce_supply, null);
      assert.equal(saved[0].ecommerce_gstin, null);
    },
  },
  {
    id: "an-issued-invoice-shows-it-and-changes-nothing",
    title: "an issued platform sale shows its answer and GSTIN, and neither box can be changed",
    async run(env) {
      const { page } = env;
      await open(env, "issued", { ecommerce_supply: "operator_pays_tax", ecommerce_gstin: PLATFORM });
      assert.equal(await page.getByLabel("Sold through an e-commerce platform?").isDisabled(), true);
      assert.equal(await page.getByLabel("The platform's GSTIN").isDisabled(), true);
    },
  },
];
