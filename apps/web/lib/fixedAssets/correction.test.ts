import { test } from "node:test";
import assert from "node:assert/strict";
import { changedFields, formFor, REPOSTS_THE_ACQUISITION } from "./correction.ts";
import type { CorrectableAsset } from "./correction.ts";

const ASSET: CorrectableAsset = {
  asset_name: "Lathe",
  location: "Bay 1",
  notes: null,
  purchase_cost_paise: 15_00_000_00,
  salvage_value_paise: 0,
  wdv_rate_percent: 18.1,
  useful_life_years: 15,
};

test("an untouched form is not a correction", () => {
  const res = changedFields(ASSET, formFor(ASSET));
  assert.equal(res.ok, false);
});

test("a rename carries nothing that would re-post the acquisition journal", () => {
  // The whole reason this is a module. Sending the whole form back would put
  // purchase_cost_paise in every request, and a rename would reverse and
  // re-post a real journal on a real ledger.
  const res = changedFields(ASSET, { ...formFor(ASSET), asset_name: "Lathe — Bay 2" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(Object.keys(res.body), ["asset_name"]);
  for (const f of REPOSTS_THE_ACQUISITION) assert.ok(!(f in res.body), f);
});

test("clearing a field sends null rather than dropping it", () => {
  const res = changedFields(ASSET, { ...formFor(ASSET), location: "" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { location: null });
});

test("a corrected cost is the one field that re-posts", () => {
  const res = changedFields(ASSET, { ...formFor(ASSET), purchase_cost_rs: "150000" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { purchase_cost_paise: 1_50_000_00 });
});

test("an amount typed with Indian grouping is read as what it says, never as one rupee", () => {
  // parseFloat("1,50,000") is 1, and a cost field is exactly where an amount is typed that way. The canonical parser READS properly
  // grouped text since 27-11-2026 (POST-A-567), so the register records ₹1,50,000 and not ₹1.
  const res = changedFields(ASSET, { ...formFor(ASSET), purchase_cost_rs: "1,50,000" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { purchase_cost_paise: 1_50_000_00 });
});

test("an amount with a comma in the wrong place is refused rather than read as something else", () => {
  const res = changedFields(ASSET, { ...formFor(ASSET), purchase_cost_rs: "1,5,000" });
  assert.equal(res.ok, false);
  if (res.ok) return;
  assert.match(res.error, /amount/);
});

test("something that is not an amount is refused, never sent as null", () => {
  const res = changedFields(ASSET, { ...formFor(ASSET), purchase_cost_rs: "one lakh fifty" });
  assert.equal(res.ok, false);
  if (res.ok) return;
  assert.match(res.error, /amount/);
});

test("a cleared rate is sent as null, not as zero", () => {
  // 0.00 is a real answer (Land). "" means the CA removed the recorded rate and
  // wants the Schedule II basis back; a 0 would freeze the charge at nothing.
  const res = changedFields(ASSET, { ...formFor(ASSET), wdv_rate_percent: "" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { wdv_rate_percent: null });
});

test("the reason rides along only when one was given", () => {
  const withReason = changedFields(ASSET, { ...formFor(ASSET), asset_name: "X", reason: " typo " });
  assert.equal(withReason.ok, true);
  if (withReason.ok) assert.equal(withReason.body.reason, "typo");

  const without = changedFields(ASSET, { ...formFor(ASSET), asset_name: "X", reason: "   " });
  assert.equal(without.ok, true);
  if (without.ok) assert.ok(!("reason" in without.body));
});

// ── IT Act §32, which is a different system from Schedule II ────────────────
//
// `it_block_key` and `put_to_use_date` change no Companies Act figure and post
// nothing: §32 works per BLOCK, at the block's rate, on the block's written-down
// value, and it reads these itself. Both are Tier A on the server — a
// classification and a fact — so a correction to either must never look like a
// cost correction, which reverses and re-posts a real acquisition journal.

test("setting the §32 block sends only that, and reposts nothing", () => {
  const res = changedFields(ASSET, { ...formFor(ASSET), it_block_key: "Plant & Machinery 15%" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { it_block_key: "Plant & Machinery 15%" });
  for (const f of REPOSTS_THE_ACQUISITION) assert.ok(!(f in res.body), f);
});

test("a put-to-use date is its own field and never the purchase date", () => {
  // The second proviso to §32(1) turns on put-to-use. An asset bought in
  // February and put to use in June belongs to the NEXT previous year entirely,
  // so substituting one for the other would allow a full year on it.
  const res = changedFields(ASSET, { ...formFor(ASSET), put_to_use_date: "2025-06-01" });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { put_to_use_date: "2025-06-01" });
  assert.ok(!("purchase_date" in res.body));
});

test("clearing either is sent as null, so the §32 gap comes back", () => {
  const withBlock = { ...ASSET, it_block_key: "P&M 15%", put_to_use_date: "2025-06-01" };
  const res = changedFields(withBlock, {
    ...formFor(withBlock), it_block_key: "  ", put_to_use_date: "",
  });
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.deepEqual(res.body, { it_block_key: null, put_to_use_date: null });
});

test("an asset that already carries them shows them, rather than a blank", () => {
  // A blank reads as "not set", and a CA who sees one sets it again — which is
  // harmless for a name and wrong for a block, because the value they type may
  // not be the one already recorded.
  const withBlock = { ...ASSET, it_block_key: "Computers 40%", put_to_use_date: "2025-04-05" };
  const form = formFor(withBlock);
  assert.equal(form.it_block_key, "Computers 40%");
  assert.equal(form.put_to_use_date, "2025-04-05");
  assert.equal(changedFields(withBlock, form).ok, false, "unchanged means unchanged");
});

test("a keeper corrected is sent trimmed, a cleared one as null, and an unchanged one not at all (migration 591)", () => {
  const kept = { ...ASSET, custodian: "R. Iyer" };
  assert.equal(formFor(kept).custodian, "R. Iyer");
  const renamed = changedFields(kept, { ...formFor(kept), custodian: "  R. Iyengar " });
  assert.equal(renamed.ok, true);
  if (renamed.ok) assert.deepEqual(renamed.body, { custodian: "R. Iyengar" });
  const cleared = changedFields(kept, { ...formFor(kept), custodian: "   " });
  assert.equal(cleared.ok, true);
  if (cleared.ok) assert.deepEqual(cleared.body, { custodian: null });
  assert.equal(changedFields(kept, formFor(kept)).ok, false, "unchanged means unchanged");
  assert.equal(formFor(ASSET).custodian, "", "an asset nobody keeps opens with a blank box");
});

test("recording an asset as a part of another sends the link, making it whole again sends null, and an unchanged link nothing (POST-B-214)", () => {
  const linked = changedFields(ASSET, { ...formFor(ASSET), component_of: "plane-id" });
  assert.equal(linked.ok, true);
  if (linked.ok) assert.deepEqual(linked.body, { component_of: "plane-id" });
  const part = { ...ASSET, component_of: "plane-id" };
  assert.equal(formFor(part).component_of, "plane-id");
  const whole = changedFields(part, { ...formFor(part), component_of: "" });
  assert.equal(whole.ok, true);
  if (whole.ok) assert.deepEqual(whole.body, { component_of: null });
  assert.equal(changedFields(part, formFor(part)).ok, false, "unchanged means unchanged");
});

// ── the input credit of an asset brought over (POST-B-226) ───────────────────

const BROUGHT_OVER: CorrectableAsset = { ...ASSET, opening_position_date: "2026-03-31", igst_paise: 0, cgst_paise: 0, sgst_paise: 0, itc_eligible: null };

test("the credit on an asset brought over is sent as paise and an answer, and only what changed", () => {
  const res = changedFields(BROUGHT_OVER, { ...formFor(BROUGHT_OVER), cgst_rs: "1,35,000", sgst_rs: "135000", credit_taken: "yes" });
  assert.deepEqual(res, { ok: true, body: { cgst_paise: 13_500_000, sgst_paise: 13_500_000, itc_eligible: true } });
  assert.equal(changedFields(BROUGHT_OVER, formFor(BROUGHT_OVER)).ok, false, "an untouched form is still not a correction");
});

test("clearing the credit clears it: no tax is nil and no answer is not recorded", () => {
  const held: CorrectableAsset = { ...BROUGHT_OVER, igst_paise: 27_000_000, itc_eligible: false };
  assert.deepEqual([formFor(held).igst_rs, formFor(held).credit_taken], ["270000", "no"]);
  assert.deepEqual(changedFields(held, { ...formFor(held), igst_rs: "", credit_taken: "" }),
    { ok: true, body: { igst_paise: 0, itc_eligible: null } });
});

test("a tax that is not an amount is refused by its name", () => {
  const res = changedFields(BROUGHT_OVER, { ...formFor(BROUGHT_OVER), sgst_rs: "1,5,000" });
  assert.deepEqual(res, { ok: false, error: "Enter the SGST on the purchase as an amount." });
});

test("an asset bought here never carries its credit through a correction, because that would re-post its acquisition", () => {
  const res = changedFields(ASSET, { ...formFor(ASSET), asset_name: "Lathe 2", igst_rs: "18000", credit_taken: "yes" });
  assert.deepEqual(res, { ok: true, body: { asset_name: "Lathe 2" } });
});
