/** What is typed to revalue or impair an asset is read into what the server takes, or the box that is wrong is named (POST-B-222). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { chosenFor, EMPTY_ASSET, EMPTY_FORM, leavesSomeOut, offeredFor, readValueChange, VALUE_CHANGES, type AssetBoxes, type HeldAsset, type ValueChangeForm } from "./valueChange.ts";

const asset = (id: string, more: Partial<HeldAsset> = {}): HeldAsset => ({ id, asset_code: `FA-${id}`, asset_name: `Asset ${id}`, asset_category: "Buildings", is_disposed: false, ...more });
const SHOP = asset("1"), STORE = asset("2"), LATHE = asset("3", { asset_category: "Plant & Machinery", impairment_paise: 5 }), SOLD = asset("4", { is_disposed: true, revaluation_surplus_paise: 7 });
const HELD = [SHOP, STORE, LATHE, SOLD];
const form = (more: Partial<ValueChangeForm>, assets: Record<string, Partial<AssetBoxes>> = {}): ValueChangeForm =>
  ({ ...EMPTY_FORM, on: "2026-09-30", ...more, assets: Object.fromEntries(Object.entries(assets).map(([id, b]) => [id, { ...EMPTY_ASSET, ...b }])) });
const revalued = (more: Partial<ValueChangeForm> = {}, assets: Record<string, Partial<AssetBoxes>> = { "1": { fair: "1,20,000" } }) =>
  form({ category: "Buildings", valuer: " R. Iyer ", independent: "yes", registered: "no", market: "yes", method: "Sales nearby", ...more }, assets);
const impaired = (more: Partial<ValueChangeForm> = {}, assets: Record<string, Partial<AssetBoxes>> = { "1": { chosen: true, price: "40000", use: "50,000" } }) =>
  form({ kind: "impairment", reason: "A fire", ...more }, assets);
const said = (f: ValueChangeForm) => { const r = readValueChange("c1", f, HELD); return r.ok ? null : r.error; };
const sent = (f: ValueChangeForm) => { const r = readValueChange("c1", f, HELD); assert.ok(r.ok, r.ok ? "" : r.error); return r.body as Record<string, unknown> & { assets: Record<string, unknown>[] }; };

test("each kind is offered the assets it can be recorded on", () => {
  const ids = (f: Partial<ValueChangeForm>) => offeredFor({ kind: "revaluation", category: "", ...f }, HELD).map((a) => a.id);
  assert.deepEqual([ids({ category: "Buildings" }), ids({ kind: "impairment" }), ids({ kind: "impairment_reversal" }), ids({ kind: "surplus_transfer" })], [["1", "2"], ["1", "2", "3"], ["3"], ["4"]]);
  assert.deepEqual(VALUE_CHANGES.map((k) => k.kind), ["revaluation", "impairment", "impairment_reversal", "surplus_transfer"]);
});

test("a revaluation is of the assets given a fair value, and one left out asks for the day the rest is done by", () => {
  assert.deepEqual(chosenFor(revalued(), HELD).map((a) => a.id), ["1"]);
  assert.equal(leavesSomeOut(revalued(), HELD), true);
  assert.equal(leavesSomeOut(revalued({}, { "1": { fair: "1" }, "2": { fair: "2" } }), HELD), false);
  assert.equal(leavesSomeOut(revalued({}, {}), HELD), false);
  assert.equal(sent(revalued({ restBy: "2026-12-31" })).rest_by, "2026-12-31");
  assert.equal(sent(revalued({ restBy: "2026-12-31" }, { "1": { fair: "1" }, "2": { fair: "2" } })).rest_by, null, "a day left over from before the last asset was filled is not sent");
});

test("a revaluation says what the notes have to say of it", () => {
  const body = sent(revalued({ note: " Yearly " }, { "1": { fair: "1,20,000.50", life: "40", residual: "5000", rate: "4.87" } }));
  assert.deepEqual(body, { kind: "revaluation", client_id: "c1", valued_on: "2026-09-30", note: "Yearly", asset_category: "Buildings", treatment: "eliminate", valuer_name: "R. Iyer",
    independent_valuer: true, registered_valuer: false, from_market_prices: true, method: "Sales nearby", rest_by: null,
    assets: [{ asset_id: "1", fair_value_paise: 12000050, useful_life_years: 40, salvage_value_paise: 500000, wdv_rate_percent: "4.87" }] });
  assert.equal(said(revalued({ category: "" })), "Choose the class of assets that was revalued.");
  assert.equal(said(revalued({}, {})), "Give the assets of the class their fair value.");
  assert.equal(said(revalued({ valuer: " " })), "Say who valued the assets.");
  assert.match(said(revalued({ market: "" })) ?? "", /^Answer the three questions about the valuation\./);
  assert.equal(said(revalued({ method: "" })), "Say how the fair values were found.");
  assert.equal(said(revalued({ on: "" })), "Give the day this is as on.");
});

test("a figure that cannot be read is named and never sent as nothing", () => {
  assert.match(said(revalued({}, { "1": { fair: "1,2,0" } })) ?? "", /Fair value of FA-1, Asset 1/);
  assert.match(said(revalued({}, { "1": { fair: "1", residual: "12abc" } })) ?? "", /Residual value of FA-1, Asset 1/);
  assert.match(said(impaired({}, { "1": { chosen: true, price: "x" } })) ?? "", /Selling price of FA-1, Asset 1/);
  assert.match(said(impaired({ rate: "twelve" })) ?? "", /Discount rate/);
  for (const life of ["0", "7.5", "seven"]) assert.equal(said(revalued({}, { "1": { fair: "1", life } })), "Useful life of FA-1, Asset 1: whole years, counted from the day it was bought.");
});

test("a write-down sends what each asset can bring, one alone or a group that earns together", () => {
  const alone = sent(impaired({ rate: "12.5", earlierRate: "" }));
  assert.deepEqual([alone.kind, alone.together, alone.reason, alone.discount_rate_percent, alone.earlier_discount_rate_percent, alone.assets],
    ["impairment", false, "A fire", "12.5", null, [{ asset_id: "1", selling_price_paise: 4000000, value_in_use_paise: 5000000 }]]);
  assert.equal("unit_name" in alone, false, "one asset alone is of no group");
  const both = { "1": { chosen: true, goodwill: "no" as const }, "2": { chosen: true, goodwill: "yes" as const } };
  const group = sent(impaired({ together: true, unit: "The mill", price: "90,000", use: "" }, both));
  assert.deepEqual([group.unit_name, group.selling_price_paise, group.value_in_use_paise, group.assets.map((a) => a.goodwill)], ["The mill", 9000000, null, [false, true]]);
  assert.match(said(impaired({ together: true, unit: "The mill" })) ?? "", /^A group is two assets or more\./);
  assert.match(said(impaired({ together: true }, both)) ?? "", /^Say what the group of assets is/);
  assert.match(said(impaired({ reason: "" })) ?? "", /^Say what happened/);
  assert.equal(said(impaired({}, {})), "Tick the assets this is about.");
  assert.equal(sent(impaired({ estimated: true, rate: "12" })).discount_rate_percent, null, "an estimate that used no rate sends none");
});

test("a reversal says what changed and what it would have stood at, and a surplus moved is an amount for each asset", () => {
  const back = sent(form({ kind: "impairment_reversal", reason: "Orders are back", event: " " }, { "3": { chosen: true, price: "60000", unimpaired: "70000" } }));
  assert.deepEqual([back.kind, back.exceptional_event, back.assets], ["impairment_reversal", null, [{ asset_id: "3", selling_price_paise: 6000000, value_in_use_paise: null, unimpaired_paise: 7000000 }]]);
  assert.match(said(form({ kind: "impairment_reversal" }, { "3": { chosen: true } })) ?? "", /^Say what has changed/);
  const moved = sent(form({ kind: "surplus_transfer" }, { "4": { chosen: true, amount: "0.07" } }));
  assert.deepEqual([moved.kind, moved.assets], ["surplus_transfer", [{ asset_id: "4", amount_paise: 7 }]]);
});
