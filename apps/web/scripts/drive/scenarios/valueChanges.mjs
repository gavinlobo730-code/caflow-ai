/**
 * FIXED ASSETS REVALUED AND IMPAIRED (POST-B-222), driven in a browser against a stubbed server.
 *
 *   1. a class is revalued: every asset of it is listed with what it stands at now, one left without a value asks by when it will be revalued, and what is sent is what was
 *      typed, in paise, to the preview first and then, the same body, to the record;
 *   2. changing anything after the answer puts the answer away, so nothing is recorded that was not shown;
 *   3. an impairment of a group asks what the group is, and the refusal the Standard gives is shown in the server's words with the form kept;
 *   4. an entry opens to what it did to each asset and the words of the year's note, and is taken back once asked, one request for two clicks;
 *   5. a person who may only read the books sees the entries and none of the ways to change one.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "value-changes";

const LIST = /\/api\/fixed-assets\/valuations\?client_id=/;
const SAVE = /\/api\/fixed-assets\/valuations$/;
const PREVIEW = /\/api\/fixed-assets\/valuations\/preview$/;
const ONE = /\/api\/fixed-assets\/valuations\/v-1$/;
const BACK = /\/api\/fixed-assets\/valuations\/v-1\/take-back$/;

const asset = (id, code, name, more = {}) => ({ id, asset_code: code, asset_name: name, asset_category: "Buildings", purchase_date: "2020-04-01", purchase_cost_paise: 100_000_00,
  salvage_value_paise: 0, depreciation_method: "SL", useful_life_years: 30, wdv_rate_percent: null, accumulated_depreciation_paise: 20_000_00, is_disposed: false, ...more });
const SHOP = asset("fa-1", "FA-0001", "Shop");
const STORE = asset("fa-2", "FA-0002", "Store");
const LATHE = asset("fa-3", "FA-0003", "Lathe", { asset_category: "Plant & Machinery", impairment_paise: 10_000_00 });

const move = (a, from, to, more = {}) => ({ asset_id: a.id, asset_code: a.asset_code, asset_name: a.asset_name, asset_category: a.asset_category, given_paise: to, stood_at_paise: from, stands_at_paise: to,
  gross_paise: to - from, accumulated_paise: 0, impairment_paise: 0, surplus_paise: Math.max(0, to - from), loss_paise: Math.max(0, from - to), gain_paise: 0, earnings_paise: 0, ...more });
const shownFor = (rows, more = {}) => ({ kind: "revaluation", title: "Revaluation", valued_on: "2026-09-30", charges_from: "2026-10-01", asset_category: "Buildings", treatment: "eliminate",
  assets: rows.map((r) => ({ ...r, notes: ["From October 2026 it is depreciated on Rs 1,20,000.00."], first_month: "2026-10", useful_life_years: 30, month_charge_before_paise: 277_77, month_charge_paise: 416_66 })),
  totals: { ...rows[0], assets: rows.length }, notes: ["The surplus is no part of the client's free reserves."],
  entry: [{ account_id: "l-1", account_name: "Buildings", debit_paise: 40_000_00, credit_paise: 0 }, { account_id: "l-2", account_name: "Revaluation Reserve", debit_paise: 0, credit_paise: 40_000_00 }], ...more });
const RECORDED = { id: "v-1", valuation_no: "FAV-0001", kind: "revaluation", title: "Revaluation", valued_on: "2026-09-30", charges_from: "2026-10-01", asset_category: "Buildings", treatment: "eliminate",
  journal_entry_id: "je-1", taken_back: false, totals: { assets: 1, stood_at_paise: 80_000_00, stands_at_paise: 120_000_00 } };

async function atTheTab(env, { entries = [], assets = [SHOP, STORE, LATHE] } = {}) {
  const { page, stub } = env;
  stub.setTable("fixed_assets", assets);
  const reads = [];
  stub.route({ method: "GET", re: LIST, reply: () => { reads.push(1); return ok({ entries: typeof entries === "function" ? entries(reads.length) : entries }); } });
  await page.goto(env.at("/fixed-assets/?tab=values"), { waitUntil: "networkidle" });
  return reads;
}

async function openTheForm(page) {
  await page.getByRole("button", { name: "Change a value" }).click();
  const form = page.getByRole("dialog", { name: "Change the value of fixed assets" });
  await form.waitFor();
  return form;
}

export const scenarios = [
  {
    id: "a-class-is-revalued-shown-first-and-recorded-as-it-was-shown",
    title: "revalue a class: one left out asks by when, the preview is what is recorded, and a change puts the answer away",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: PREVIEW, reply: () => ok(shownFor([move(SHOP, 80_000_00, 120_000_00)])) });
      stub.route({ method: "POST", re: SAVE, reply: () => ok({ id: "v-1", valuation_no: "FAV-0001" }) });
      await atTheTab(env, { entries: (n) => (n > 1 ? [RECORDED] : []) });
      await page.getByText("No value has been changed").waitFor();
      const form = await openTheForm(page);
      await form.getByRole("button", { name: "Show me first" }).click();
      await form.getByText("Choose the class of assets that was revalued.").waitFor();
      await form.getByLabel("Class of assets").selectOption("Buildings");
      assert.equal(await form.getByText("Lathe").count(), 0, "an asset of another class is offered");
      assert.match(await form.getByText("Now ₹80,000.00").first().innerText(), /80,000/);
      await form.getByLabel("Fair value of FA-0001, Shop").fill("1,20,000");
      await form.getByText("The rest of the class will have been revalued by").waitFor();
      await typeAndLeave(form.locator("#value-change-rest-by"), "31/12/2026");
      await typeAndLeave(form.locator("#value-change-on"), "30/09/2026");
      await form.getByLabel("Who valued the assets").fill("R. Iyer & Co.");
      await form.getByLabel("Are they independent of the client?").selectOption("yes");
      await form.getByLabel("Are they a registered valuer?").selectOption("no");
      await form.getByLabel("Were the values taken from market prices or recent sales?").selectOption("yes");
      await form.getByLabel("How the fair values were found").fill("Sales of shops on the same street");
      await form.getByRole("button", { name: "Show me first" }).click();
      await form.getByText("The entry it posts").waitFor();
      await form.getByText("₹277.77 → ₹416.66").waitFor();
      await form.getByText("The surplus is no part of the client's free reserves.").waitFor();
      // Changing anything puts the answer away.
      await form.getByLabel("Fair value of FA-0001, Shop").fill("1,20,000.50");
      assert.equal(await form.getByRole("button", { name: "Record it" }).count(), 0, "an answer to something else can be recorded");
      await form.getByLabel("Fair value of FA-0001, Shop").fill("1,20,000");
      await form.getByRole("button", { name: "Show me first" }).click();
      await sameTickDouble(form.getByRole("button", { name: "Record it" }));
      await page.getByText("FAV-0001 is recorded and its entry is posted.").waitFor();
      await expectWrites(stub, SAVE, 1, "the revaluation", "POST");
      const asked = stub.writesTo(PREVIEW, "POST").map((w) => JSON.parse(w.body));
      const sent = JSON.parse(stub.writesTo(SAVE, "POST")[0].body);
      assert.deepEqual(sent, asked[1], "what was recorded is not what was shown");
      assert.deepEqual(sent.assets, [{ asset_id: "fa-1", fair_value_paise: 120_000_00 }]);
      assert.deepEqual([sent.kind, sent.valued_on, sent.asset_category, sent.treatment, sent.rest_by, sent.independent_valuer, sent.registered_valuer, sent.from_market_prices],
        ["revaluation", "2026-09-30", "Buildings", "eliminate", "2026-12-31", true, false, true]);
    },
  },
  {
    id: "a-group-is-impaired-and-the-servers-refusal-is-shown-with-the-form-kept",
    title: "write down a group: what it is, what it can bring, and the server's own words where it is refused",
    async run(env) {
      const { page, stub } = env;
      const refusal = "What can be recovered (Rs 1,50,000.00) is not less than what the assets stand at, so there is nothing to write down.";
      stub.route({ method: "POST", re: PREVIEW, status: 422, reply: () => ({ detail: refusal }) });
      await atTheTab(env);
      const form = await openTheForm(page);
      await form.getByLabel("What happened", { exact: true }).selectOption("impairment");
      await form.getByLabel("FA-0001, Shop").check();
      await form.getByLabel("FA-0002, Store").check();
      await form.getByLabel(/These assets bring in their money together/).check();
      await typeAndLeave(form.locator("#value-change-on"), "31/03/2026");
      await form.getByRole("textbox", { name: "What happened" }).fill("The road was moved");
      await form.getByRole("button", { name: "Show me first" }).click();
      await form.getByText("Say what the group of assets is: a product line, a plant, a shop.").waitFor();
      await form.getByLabel("What the group is").fill("The two shops on the old road");
      await form.getByLabel("Using the group would bring (₹)").fill("1,50,000");
      await form.getByLabel("Discount rate %").fill("12.5");
      await form.getByRole("button", { name: "Show me first" }).click();
      await form.getByText(refusal).waitFor();
      assert.equal(await form.getByLabel("What the group is").inputValue(), "The two shops on the old road", "the form lost what was typed");
      const sent = JSON.parse(stub.writesTo(PREVIEW, "POST")[0].body);
      assert.deepEqual([sent.together, sent.unit_name, sent.value_in_use_paise, sent.selling_price_paise, sent.discount_rate_percent, sent.assets.map((a) => a.asset_id)],
        [true, "The two shops on the old road", 150_000_00, null, "12.5", ["fa-1", "fa-2"]]);
    },
  },
  {
    id: "an-entry-opens-to-what-it-did-and-is-taken-back-once",
    title: "an entry says what it did in the note's words, and taking it back asks first and sends one request",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: ONE, reply: () => ok({ ...RECORDED, assets: [{ ...move(SHOP, 80_000_00, 120_000_00), basis: null }], said: ["Buildings was revalued as on 30 Sep 2026."] }) });
      stub.route({ method: "POST", re: BACK, reply: () => ok({ id: "v-1", valuation_no: "FAV-0001" }) });
      await atTheTab(env, { entries: (n) => [{ ...RECORDED, taken_back: n > 1 }] });
      await page.getByRole("button", { name: "Open FAV-0001" }).click();
      await page.getByText("Buildings was revalued as on 30 Sep 2026.").waitFor();
      await page.getByText("+₹40,000.00").waitFor();
      await page.getByRole("button", { name: "Take back" }).click();
      const asks = page.getByRole("alertdialog");
      await asks.getByText("Take back FAV-0001?").waitFor();
      await sameTickDouble(asks.getByRole("button", { name: "Take it back" }));
      await page.getByText("FAV-0001 is taken back.").waitFor();
      await expectWrites(stub, BACK, 1, "the taking back", "POST");
      await until(async () => (await page.getByRole("button", { name: "Take back" }).count()) === 0, "the way to take it back to go");
      await page.getByText("taken back", { exact: true }).waitFor();
    },
  },
  {
    id: "somebody-who-may-only-read-the-books-changes-nothing",
    title: "with the books to read and not to write, the entries are there and the ways to change one are not",
    async run(env) {
      const { page, stub } = env;
      stub.signInAs("Executive", { block: ["accounting:write"] });
      await atTheTab(env, { entries: [RECORDED] });
      await page.getByText("FAV-0001").first().waitFor();
      assert.equal(await page.getByRole("button", { name: "Change a value" }).count(), 0);
      assert.equal(await page.getByRole("button", { name: "Take back" }).count(), 0);
    },
  },
];
