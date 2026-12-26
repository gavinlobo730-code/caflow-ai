/**
 * A TREATY ARTICLE WITH TWO RATES IS FILLED IN FROM WHAT ITS STORED TEXT SAYS, SAVED BY THE CA, AND A SUPPLIER SAYS WHICH IT MEETS (POST-C-119).
 * Settings > Treaty rates: typing SG and choosing Interest shows the article, "Fill the boxes from this" fills both rates and both conditions, and
 * nothing is sent until Save. On a supplier whose recorded reading has two rates the form asks which, says a bill is refused until it is chosen,
 * and sends the reading's own words. No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { VENDOR } from "../fixtures.mjs";

export const group = "treaty-two-rates";

const BANK = "Interest on a loan granted by a bank or a similar financial institution";
const OTHER = "Any other interest";
const ARTICLE = {
  country_code: "SG", country: "Singapore", nature: "interest", article: "Article 11(2)", rate_bps: 1000, rate_condition: BANK, second_rate_bps: 1500,
  second_rate_condition: OTHER, no_article: false, note: "The rate is the ceiling on tax in India.", read_on: "2026-12-26",
};
const ROW = { id: "tr-1", country_code: "SG", nature: "interest", rate_bps: 1000, no_article: false, article_ref: "Article 11(2)", notes: null,
  verified_on: "2026-12-26", rate_condition: BANK, second_rate_bps: 1500, second_rate_condition: OTHER };
const partner = (stub) => stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner",
  permissions: { tds: ["read", "write", "approve"], accounting: ["read", "write"], settings: ["read", "write"] } }) });

export const scenarios = [
  {
    id: "the-stored-article-fills-the-boxes-and-the-ca-saves-it",
    title: "Treaty rates: what the stored article says fills both rates and conditions, and only Save sends them",
    async run(env) {
      const { page, stub } = env;
      partner(stub);
      stub.route({ method: "GET", re: /tds\/treaty-rates$/, reply: () => ok({ rates: [], natures: ["dividend", "interest", "royalty"], articles_read: [ARTICLE] }) });
      stub.route({ method: "PUT", re: /tds\/treaty-rates$/, reply: () => ok(ROW) });
      await page.goto(`${env.base}/settings/treaty-rates/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Add reading", exact: true }).click();
      await page.locator("#tr-country").fill("sg");
      await page.locator("#tr-nature").selectOption("interest");
      await page.getByText("Singapore, Article 11(2)").waitFor();
      await page.getByRole("button", { name: "Fill the boxes from this", exact: true }).click();
      assert.equal(await page.locator("#tr-second-rate").inputValue(), "15");
      assert.equal(await page.locator("#tr-condition").inputValue(), BANK);
      assert.equal(stub.writesTo(/tds\/treaty-rates/, "PUT").length, 0, "filling the boxes saved the rate");
      await page.getByRole("button", { name: /^Save/ }).click();
      await page.waitForTimeout(400);
      const sent = stub.writesTo(/tds\/treaty-rates/, "PUT");
      assert.equal(sent.length, 1);
      const { country_code, nature, rate_bps, rate_condition, second_rate_bps, second_rate_condition } = JSON.parse(sent[0].body);
      assert.deepEqual({ country_code, nature, rate_bps, rate_condition, second_rate_bps, second_rate_condition },
        { country_code: "SG", nature: "interest", rate_bps: 1000, rate_condition: BANK, second_rate_bps: 1500, second_rate_condition: OTHER });
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.equal(wide, 0, "the page scrolls sideways");
    },
  },
  {
    id: "a-supplier-says-which-of-the-two-rates-it-meets",
    title: "Supplier: a recorded article with two rates asks which one the supplier meets, and sends the reading's own words",
    async run(env) {
      const { page, stub } = env;
      partner(stub);
      stub.route({ method: "GET", re: /tds\/treaty-rates$/, reply: () => ok({ rates: [ROW], natures: ["interest"], articles_read: [ARTICLE] }) });
      stub.route({ method: "PATCH", re: /api\/vendors\/v1$/, reply: () => ok({ id: "v1" }) });
      stub.setTable("vendors", [{ ...VENDOR, residential_status: "non_resident", country_of_residence: "SG", section_195_nature_of_income: "interest",
        trc_on_file: true, form_10f_on_file: true, treaty_rate_bps: null, treaty_rate_condition: null }]);
      await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
      const actions = page.getByRole("button", { name: "Actions for Gamma Supplies" });
      await actions.evaluate((el) => el.scrollIntoView({ block: "center" }));
      await actions.click({ timeout: 5000 });
      await page.getByRole("button", { name: "Edit", exact: true }).click({ timeout: 5000 });
      await page.locator("#treaty-condition").waitFor({ timeout: 10000 });
      await page.getByText("A bill for this supplier is refused until one is chosen.").waitFor();
      await page.locator("#treaty-condition").selectOption(OTHER);
      assert.equal(await page.getByText("A bill for this supplier is refused until one is chosen.").count(), 0);
      await page.getByRole("button", { name: /^(Save|Update)/ }).last().click();
      await page.waitForTimeout(400);
      const sent = stub.writesTo(/api\/vendors\/v1/, "PATCH");
      assert.equal(sent.length, 1);
      assert.equal(JSON.parse(sent[0].body).treaty_rate_condition, OTHER);
    },
  },
];
