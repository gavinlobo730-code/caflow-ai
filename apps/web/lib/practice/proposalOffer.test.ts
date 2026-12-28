import { test } from "node:test";
import assert from "node:assert/strict";
import { feeWords, readOffer } from "./proposalOffer.ts";

const row = (over = {}) => ({ name: "", detail: "", fee: "5,000", howOften: "monthly", ...over });

test("one price is the proposal's fee and several are options", () => {
  assert.deepEqual(readOffer([row()]), { ok: true, body: { total_value_paise: 500000, how_often: "monthly" } });
  assert.deepEqual(readOffer([row({ name: " Returns " }), row({ name: "Books", detail: "All of it", fee: "8000", howOften: "annual" })]), { ok: true, body: { options: [
    { name: "Returns", detail: null, fee_paise: 500000, how_often: "monthly" }, { name: "Books", detail: "All of it", fee_paise: 800000, how_often: "annual" }] } });
});

test("what is not finished is said, and which option it is", () => {
  const said = (rows: Parameters<typeof readOffer>[0]) => { const r = readOffer(rows); return r.ok ? "" : r.sentence; };
  assert.equal(said([row({ fee: "five" })]), "Type the fee as an amount in rupees.");
  assert.equal(said([row({ fee: "0" })]), "Type the fee as an amount in rupees.");
  assert.equal(said([row({ howOften: "" })]), "Say how often the fee is charged.");
  assert.equal(said([row({ name: "A" }), row({ name: "B", howOften: "" })]), "Option 2: say how often the fee is charged.");
  assert.equal(said([row({ name: "A" }), row()]), "Option 2: give it a name.");
});

test("a fee is shown with how often it is charged", () => {
  assert.match(feeWords(500000, "quarterly"), /^₹5,000(\.00)? every quarter$/);
  assert.match(feeWords(500000, null), /^₹5,000(\.00)?$/);
});
