/**
 * A FINISHED PROJECT BECOMES AN ASSET (POST-A-977), driven in a browser on the Work in Progress tab. The register keeps a kind and a method for every asset, and the
 * dialog used to ask for neither, so the database refused every one of them. Against a stubbed server:
 *
 *   1. with no kind chosen nothing is sent and the dialog says so; a kind brings its Schedule II rate, another class brings its own, and two clicks send ONE request
 *      that carries the kind, the method and the rate;
 *   2. a kind Schedule II gives no life leaves the box empty, and the server's refusal is shown with what was typed still there;
 *   3. kinds that could not be read are said, and nothing can be sent until they are.
 */
import assert from "node:assert/strict";
import { sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { atCwip } from "./dates.mjs";

export const group = "capitalise-project";
const modalOf = (page) => page.getByRole("dialog").last();

const CATEGORIES = [
  { category: "Building", depreciable: true, residual_value_cap_percent: 5, classes: [
    { label: "RCC frame structure", useful_life_years: 60, wdv_rate_percent: 4.87 }, { label: "Factory buildings", useful_life_years: 30, wdv_rate_percent: 9.5 }] },
  { category: "Intangibles", depreciable: true, residual_value_cap_percent: 5, classes: [{ label: "Amortised under AS 26", useful_life_years: null, wdv_rate_percent: null }] },
];
const SEND = /api\/cwip\/p1\/capitalise$/;
const sent = (stub) => stub.writesTo(SEND, "POST").map((w) => JSON.parse(w.body));

async function atTheDialog(env, categories = { reply: () => ok(CATEGORIES) }) {
  env.stub.route({ method: "GET", re: /fixed-assets\/categories/, ...categories });
  await atCwip(env);
  await env.page.getByRole("button", { name: /Capitalise/ }).first().click();
  const box = modalOf(env.page);
  await box.getByRole("button", { name: "Capitalise", exact: true }).waitFor();
  return box;
}

export const scenarios = [
  {
    id: "a-finished-project-is-capitalised-with-its-kind-and-rate",
    title: "a project is capitalised with the kind, class and method chosen, once for a double click, and not without a kind",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: SEND, reply: () => ok({ id: "fa-5" }) });
      const box = await atTheDialog(env);
      await until(async () => (await box.getByLabel("Kind of asset").locator("option").count()) === 3, "the kinds to be offered");
      const go = box.getByRole("button", { name: "Capitalise", exact: true });
      await go.click();
      await box.getByText("Choose what kind of asset this is.").waitFor();
      assert.equal(sent(stub).length, 0, "nothing is sent without a kind");
      await box.getByLabel("Kind of asset").selectOption("Building");
      assert.equal(await box.getByLabel("Rate (% a year)").inputValue(), "4.87");
      await box.getByLabel("Schedule II class").selectOption("1");
      assert.equal(await box.getByLabel("Rate (% a year)").inputValue(), "9.5");
      await sameTickDouble(go);
      await until(() => sent(stub).length >= 1, "the project to be sent");
      await page.waitForTimeout(300);
      assert.equal(sent(stub).length, 1, "two clicks send one request");
      const [body] = sent(stub);
      assert.deepEqual([body.asset_category, body.depreciation_method, body.wdv_rate_percent, body.useful_life_years], ["Building", "WDV", 9.5, 30]);
      return "nothing without a kind, then one request with Building, WDV, 9.5";
    },
  },
  {
    id: "a-kind-with-no-prescribed-life-waits-for-the-ca",
    title: "a kind Schedule II gives no life leaves the box empty, and the server's refusal is shown",
    async run(env) {
      const { stub } = env;
      stub.route({ method: "POST", re: SEND, ...refuse("Schedule II prescribes no useful life for 'Intangibles', so record a useful life for this asset.", 422) });
      const box = await atTheDialog(env);
      await until(async () => (await box.getByLabel("Kind of asset").locator("option").count()) === 3, "the kinds to be offered");
      await box.getByLabel("Kind of asset").selectOption("Intangibles");
      await box.getByLabel("Depreciation method").selectOption("SL");
      assert.equal(await box.getByLabel("Useful life (years)").inputValue(), "");
      await box.getByRole("button", { name: "Capitalise", exact: true }).click();
      await box.getByText(/record a useful life for this asset/).waitFor();
      assert.equal(await box.getByLabel("Kind of asset").inputValue(), "Intangibles");
      assert.deepEqual([sent(stub)[0].wdv_rate_percent, sent(stub)[0].useful_life_years], [null, null]);
      return "an empty life is sent as none and the refusal is shown";
    },
  },
  {
    id: "kinds-that-could-not-be-read-are-said",
    title: "when the kinds of asset cannot be read the dialog says so and sends nothing",
    async run(env) {
      const { stub } = env;
      let asked = 0;
      const box = await atTheDialog(env, { reply: () => (asked++ ? ok(CATEGORIES) : ok([])) });
      await box.getByText(/kinds of asset could not be read/).waitFor();
      await box.getByRole("button", { name: "Capitalise", exact: true }).click();
      assert.equal(sent(stub).length, 0);
      await box.getByRole("button", { name: "Try again" }).click();
      await until(async () => (await box.getByLabel("Kind of asset").locator("option").count()) === 3, "the kinds to arrive");
      return "said, nothing sent, and read again on request";
    },
  },
];
