// Batch 6 — Product & Service pure helpers (client-owned since migration
// 182). Run with:
//   node --experimental-strip-types --test lib/catalogue/service.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  serviceToLine, purchaseServiceToLine, formatServiceRate, formatServicePrice, formatServiceKind,
  serviceSecondaryLine, validateServiceForm, serviceFormToEdit, serviceFormToPayload, serviceToForm,
  type ServiceCatalogueItem, type ServiceFormInput,
} from "./service.ts";

const CLIENT_ID = "client-a-1";

const item = (over: Partial<ServiceCatalogueItem> = {}): ServiceCatalogueItem => ({
  id: "s1", client_id: CLIENT_ID, name: "Statutory Audit", description: "Statutory audit FY 2025-26",
  kind: "service", hsn_sac: "998221", gst_rate_bps: 1800, default_rate_paise: 5000000,
  purchase_price_paise: null, unit: "OTH", category: null, notes: null, is_active: true, ...over,
});

const form = (over: Partial<ServiceFormInput> = {}): ServiceFormInput => ({
  name: "Statutory Audit", description: "", kind: "service", hsn_sac: "998221",
  gstRate: 18, rate: "50000", purchasePrice: "", category: "", notes: "", incomeAccountId: "",
  unit: "", openingQty: "", openingCost: "", openingBalanceDate: "",
  alternateUnit: "", unitsPerAlternate: "", reorderLevel: "", ...over,
});

test("serviceToLine drops a fully pre-priced line (description never falls back to name)", () => {
  assert.deepEqual(serviceToLine(item()), {
    description: "Statutory audit FY 2025-26", hsn_sac: "998221", rate: "50000", gst_rate: 18, unit: "OTH",
  });
  assert.equal(serviceToLine(item({ description: "  " })).description, "");
  assert.equal(serviceToLine(item({ description: null })).description, "");
  assert.equal(serviceToLine(item({ default_rate_paise: 0 })).rate, "");
  assert.equal(serviceToLine(item({ gst_rate_bps: null })).gst_rate, null, "an item with no usual rate fills none: the line asks");
});

// sweep-client-purchases-07: shared by both purchase-side pickers
// (PurchaseBillEditor's New Purchase Bill line and RecurringBills' template
// line) so a catalogue pick prefills identically on either form.
test("purchaseServiceToLine reads purchase_price_paise, never default_rate_paise (the sell price)", () => {
  assert.deepEqual(purchaseServiceToLine(item({ purchase_price_paise: 3500000 })), {
    description: "Statutory audit FY 2025-26", hsn_sac: "998221", rate: "35000", gst_rate: 18, unit: "OTH",
  });
  // The fixture's default_rate_paise (₹50,000) must never leak into the rate
  // when purchase_price_paise is unset — that was the original PUR defect
  // this function exists to keep fixed.
  assert.equal(purchaseServiceToLine(item({ purchase_price_paise: null })).rate, "");
  assert.equal(purchaseServiceToLine(item({ description: "  " })).description, "");
  assert.equal(purchaseServiceToLine(item({ gst_rate_bps: null })).gst_rate, null);
  // An item with no unit gives the line none, as serviceToLine does: the bill
  // used to default it to NOS, which nobody had said (POST-B-208).
  assert.equal(purchaseServiceToLine(item({ unit: null })).unit, "");
});

test("formatServiceKind: good reads as Product, matching the modal's own naming", () => {
  assert.equal(formatServiceKind("good"), "Product");
  assert.equal(formatServiceKind("service"), "Service");
  assert.equal(formatServiceKind(null), "Service");
  assert.equal(formatServiceKind(undefined), "Service");
});

test("formatting helpers", () => {
  assert.equal(formatServiceRate(1800), "18% GST");
  assert.equal(formatServiceRate(null), "");
  assert.equal(formatServicePrice(5000000), "₹50,000.00"); // paise always shown (POST-A-689)
  assert.equal(formatServicePrice(900), "₹9.00");
  assert.equal(formatServicePrice(705200), "₹7,052.00");
  assert.equal(formatServicePrice(12345), "₹123.45"); // paise never truncated
  assert.equal(formatServicePrice(0), "");
  assert.equal(serviceSecondaryLine(item()), "SAC 998221 · 18% GST · ₹50,000.00");
  assert.equal(serviceSecondaryLine(item({ hsn_sac: null, gst_rate_bps: null })), "₹50,000.00");
});

test("validateServiceForm: name required, non-negative prices, gst range", () => {
  assert.equal(validateServiceForm(form()).ok, true);
  assert.equal(validateServiceForm(form({ name: "  " })).errors.name !== undefined, true);
  assert.equal(validateServiceForm(form({ rate: "-5" })).errors.rate !== undefined, true);
  assert.equal(validateServiceForm(form({ rate: "" })).ok, true); // price optional
  assert.equal(validateServiceForm(form({ purchasePrice: "-1" })).errors.purchasePrice !== undefined, true);
  assert.equal(validateServiceForm(form({ purchasePrice: "" })).ok, true); // optional
  assert.equal(validateServiceForm(form({ gstRate: 120 })).errors.gstRate !== undefined, true);
});

test("validateServiceForm: opening qty/cost only checked for goods, non-negative", () => {
  assert.equal(validateServiceForm(form({ kind: "good", openingQty: "10", openingCost: "500", openingBalanceDate: "2026-04-01" })).ok, true);
  assert.equal(validateServiceForm(form({ kind: "good", openingQty: "-1" })).errors.openingQty !== undefined, true);
  assert.equal(validateServiceForm(form({ kind: "good", openingCost: "-1" })).errors.openingCost !== undefined, true);
  assert.equal(validateServiceForm(form({ kind: "good" })).ok, true); // both optional
  // A service can never have an invalid opening qty/cost — the fields are ignored for it.
  assert.equal(validateServiceForm(form({ kind: "service", openingQty: "-1" })).ok, true);
});

test("validateServiceForm: opening stock with a value is asked what day it was on hand, and nothing fills it in (POST-A-998)", () => {
  const said = (over: Partial<Parameters<typeof form>[0]>) => validateServiceForm(form({ kind: "good", ...over })).errors.openingBalanceDate;
  assert.match(said({ openingQty: "10", openingCost: "500" }) ?? "", /what date this stock was on hand/);
  assert.match(said({ openingQty: "10", openingCost: "0" }) ?? "", /what date/, "stock that cost nothing is still on hand from a day");
  for (const nothingToPost of [{}, { openingQty: "10" }, { openingCost: "500" }, { openingQty: "0", openingCost: "500" }]) assert.equal(said(nothingToPost), undefined);
  assert.equal(validateServiceForm(form({ kind: "service", openingQty: "10", openingCost: "500" })).errors.openingBalanceDate, undefined);
});

test("serviceFormToPayload maps rupees → integer paise, blanks → undefined, carries client_id + kind", () => {
  const p = serviceFormToPayload(
    form({ rate: "50000.50", purchasePrice: "30000", description: " audit ", category: " Compliance " }), CLIENT_ID);
  assert.equal(p.client_id, CLIENT_ID);
  assert.equal(p.kind, "service");
  assert.equal(p.default_rate_paise, 5000050);
  assert.equal(p.purchase_price_paise, 3000000);
  assert.equal(p.gst_rate_bps, 1800);
  assert.equal(p.description, "audit");
  assert.equal(p.category, "Compliance");
  assert.equal(serviceFormToPayload(form({ rate: "" }), CLIENT_ID).default_rate_paise, 0);
  assert.equal(serviceFormToPayload(form({ purchasePrice: "" }), CLIENT_ID).purchase_price_paise, undefined);
});

test("serviceFormToPayload only sends unit/opening balance for goods, never services", () => {
  const goodPayload = serviceFormToPayload(
    form({ kind: "good", unit: "kgs", openingQty: "100", openingCost: "5000" }), CLIENT_ID);
  assert.equal(goodPayload.unit, "kgs");
  assert.equal(goodPayload.opening_qty_units, 100);
  assert.equal(goodPayload.opening_cost_paise, 500000);

  // Same field values, but kind=service — none of them may leak onto the payload.
  const servicePayload = serviceFormToPayload(
    form({ kind: "service", unit: "kgs", openingQty: "100", openingCost: "5000" }), CLIENT_ID);
  assert.equal(servicePayload.unit, undefined);
  assert.equal(servicePayload.opening_qty_units, undefined);
  assert.equal(servicePayload.opening_cost_paise, undefined);

  // Opening qty of 0 (nothing on hand yet) must not be sent as a truthy "seed this" signal.
  assert.equal(serviceFormToPayload(form({ kind: "good", openingQty: "0" }), CLIENT_ID).opening_qty_units, undefined);
});

test("serviceFormToPayload only sends opening_balance_date for goods, and only when set", () => {
  const dated = serviceFormToPayload(
    form({ kind: "good", openingQty: "10", openingCost: "500", openingBalanceDate: "2025-04-01" }), CLIENT_ID);
  assert.equal(dated.opening_balance_date, "2025-04-01");

  // Blank date -> undefined, so the backend's own FY-start default applies
  // instead of sending an empty string.
  const blank = serviceFormToPayload(form({ kind: "good", openingQty: "10", openingCost: "500" }), CLIENT_ID);
  assert.equal(blank.opening_balance_date, undefined);

  // A service can never carry an opening_balance_date, same as unit/opening qty/cost.
  const service = serviceFormToPayload(
    form({ kind: "service", openingBalanceDate: "2025-04-01" }), CLIENT_ID);
  assert.equal(service.opening_balance_date, undefined);
});

test("serviceToForm round-trips an item into editable strings", () => {
  const f = serviceToForm(item({ purchase_price_paise: 3000000, category: "Compliance" }));
  assert.equal(f.rate, "50000");
  assert.equal(f.purchasePrice, "30000");
  assert.equal(f.category, "Compliance");
  assert.equal(f.gstRate, 18);
  assert.equal(f.hsn_sac, "998221");
  assert.equal(f.kind, "service");
  assert.equal(serviceToForm(item({ gst_rate_bps: null })).gstRate, null, "an item saved with no rate used to reopen on 18%, and the next save recorded it");
  assert.equal(serviceToForm(item({ purchase_price_paise: null })).purchasePrice, "");
});

test("serviceToForm shows opening_balance_date only before stock has started moving", () => {
  const notStarted = serviceToForm(item({
    kind: "good", stock_qty_units: null, opening_qty_units: 10, opening_cost_paise: 50000,
    opening_balance_date: "2025-04-01T00:00:00Z",
  }));
  assert.equal(notStarted.openingBalanceDate, "2025-04-01");

  // Once real stock movements exist, re-showing the original opening date
  // would look editable when it no longer is — same rule as openingQty/openingCost.
  const started = serviceToForm(item({
    kind: "good", stock_qty_units: 7, opening_qty_units: 10, opening_cost_paise: 50000,
    opening_balance_date: "2025-04-01T00:00:00Z",
  }));
  assert.equal(started.openingBalanceDate, "");

  assert.equal(serviceToForm(item({ kind: "good", stock_qty_units: null, opening_balance_date: null })).openingBalanceDate, "");
});

// ── The second unit and the reorder level (INV-03 / INV-09, migration 409) ───
// KEYSTROKE FEEDBACK ONLY. The authority is
// domain/inventory/units.problem_with_pair, which the create door asks outright
// and the PATCH door asks against the MERGED row — a browser cannot settle the
// pair on a partial edit, because `unit` may be absent for being unchanged.

test("an alternate unit and its factor are sent together or not at all", () => {
  const both = serviceFormToPayload(
    form({ kind: "good", unit: "PCS", alternateUnit: "BOX", unitsPerAlternate: "12" }), CLIENT_ID);
  assert.equal(both.alternate_unit, "BOX");
  assert.equal(both.units_per_alternate, 12);

  // A unit with no factor cannot be converted, and a factor with no unit
  // converts to nothing. Either alone reads as a whole fact on a screen, so
  // neither is sent — and the database CHECKs the pair besides.
  const unitOnly = serviceFormToPayload(
    form({ kind: "good", unit: "PCS", alternateUnit: "BOX" }), CLIENT_ID);
  assert.equal(unitOnly.alternate_unit, undefined);
  assert.equal(unitOnly.units_per_alternate, undefined);

  const factorOnly = serviceFormToPayload(
    form({ kind: "good", unit: "PCS", unitsPerAlternate: "12" }), CLIENT_ID);
  assert.equal(factorOnly.alternate_unit, undefined);
  assert.equal(factorOnly.units_per_alternate, undefined);
});

test("a service never carries a second unit or a reorder level", () => {
  const p = serviceFormToPayload(
    form({ kind: "service", unit: "PCS", alternateUnit: "BOX",
           unitsPerAlternate: "12", reorderLevel: "50" }), CLIENT_ID);
  assert.equal(p.alternate_unit, undefined);
  assert.equal(p.units_per_alternate, undefined);
  assert.equal(p.reorder_level_units, undefined);
});

test("a reorder level of ZERO is sent, because it is a real answer", () => {
  // "Tell me when it runs out". A `> 0` test would discard it silently and the
  // item would sit in the comfortable bucket for ever.
  assert.equal(
    serviceFormToPayload(form({ kind: "good", reorderLevel: "0" }), CLIENT_ID).reorder_level_units,
    0);
  assert.equal(
    serviceFormToPayload(form({ kind: "good", reorderLevel: "" }), CLIENT_ID).reorder_level_units,
    undefined);
});

test("the pair is flagged while it is being typed", () => {
  assert.equal(validateServiceForm(
    form({ kind: "good", unit: "PCS", alternateUnit: "BOX" })).errors.unitsPerAlternate !== undefined, true);
  assert.equal(validateServiceForm(
    form({ kind: "good", unit: "PCS", unitsPerAlternate: "12" })).errors.unitsPerAlternate !== undefined, true);
  assert.equal(validateServiceForm(
    form({ kind: "good", unit: "PCS", alternateUnit: "PCS", unitsPerAlternate: "12" })).errors.unitsPerAlternate !== undefined, true);
  assert.equal(validateServiceForm(
    form({ kind: "good", reorderLevel: "-1" })).errors.reorderLevel !== undefined, true);
  assert.equal(validateServiceForm(
    form({ kind: "good", unit: "PCS", alternateUnit: "BOX", unitsPerAlternate: "12", reorderLevel: "0" })).ok,
    true);
});

test("a recorded reorder level of zero survives a round trip through the form", () => {
  // `== null` and not a falsy test: reopening the modal must not silently
  // clear a decision the CA made.
  assert.equal(serviceToForm(item({ kind: "good", reorder_level_units: 0 })).reorderLevel, "0");
  assert.equal(serviceToForm(item({ kind: "good" })).reorderLevel, "");
});

// ── an edit says "take this away" for a box the person emptied (POST-A-399) ─────────────────────────────────────────────

const goodOnFile = (over: Partial<ServiceCatalogueItem> = {}): ServiceCatalogueItem => item({
  kind: "good", description: "TMT bar 12mm", hsn_sac: "7214", unit: "KGS", category: "Raw Material", notes: "Buy in lots of 50",
  purchase_price_paise: 4200000, reorder_level_units: 25, alternate_unit: "BOX", units_per_alternate: 12, ...over,
});

const goodForm = (over: Partial<ServiceFormInput> = {}): ServiceFormInput => form({
  kind: "good", description: "TMT bar 12mm", hsn_sac: "7214", unit: "KGS", category: "Raw Material", notes: "Buy in lots of 50",
  purchasePrice: "42000", reorderLevel: "25", alternateUnit: "BOX", unitsPerAlternate: "12", ...over,
});

test("an edit sends null for each optional box the person emptied over a value on file", () => {
  const p = serviceFormToEdit(
    goodForm({ description: "  ", hsn_sac: "", unit: "", category: "", notes: "", purchasePrice: "", reorderLevel: "",
               alternateUnit: "", unitsPerAlternate: "" }), goodOnFile());
  assert.equal(p.description, null);
  assert.equal(p.hsn_sac, null);
  assert.equal(p.unit, null);
  assert.equal(p.category, null);
  assert.equal(p.notes, null);
  assert.equal(p.purchase_price_paise, null);
  assert.equal(p.reorder_level_units, null);
  assert.equal(p.alternate_unit, null);
  // The factor is not sent with a cleared unit: the server clears the pair together.
  assert.equal("units_per_alternate" in p && p.units_per_alternate !== undefined, false);
  // And each of them survives JSON, which is what dropped an `undefined` before.
  const wire = JSON.parse(JSON.stringify(p));
  for (const key of ["description", "hsn_sac", "unit", "category", "notes", "purchase_price_paise", "reorder_level_units", "alternate_unit"]) {
    assert.equal(wire[key], null, key);
  }
});

test("an edit sends nothing for an empty box that had nothing on file, and the value for a box that holds one", () => {
  const bare = goodOnFile({ description: null, hsn_sac: "", unit: null, category: null, notes: null, purchase_price_paise: null,
                            reorder_level_units: null, alternate_unit: null, units_per_alternate: null });
  const p = serviceFormToEdit(
    goodForm({ description: "", hsn_sac: "", unit: "", category: "", notes: "", purchasePrice: "", reorderLevel: "",
               alternateUnit: "", unitsPerAlternate: "" }), bare);
  for (const key of ["description", "hsn_sac", "unit", "category", "notes", "purchase_price_paise", "reorder_level_units", "alternate_unit"] as const) {
    assert.equal(p[key], undefined, key);
  }
  const kept = serviceFormToEdit(goodForm(), goodOnFile());
  assert.equal(kept.description, "TMT bar 12mm");
  assert.equal(kept.hsn_sac, "7214");
  assert.equal(kept.unit, "KGS");
  assert.equal(kept.purchase_price_paise, 4200000);
  assert.equal(kept.reorder_level_units, 25);
  assert.equal(kept.alternate_unit, "BOX");
  assert.equal(kept.units_per_alternate, 12);
});

test("a stored purchase price of zero is nothing to take away, a typed zero over a real price takes it away, and a reorder level of zero is a level", () => {
  assert.equal(serviceFormToEdit(goodForm({ purchasePrice: "" }), goodOnFile({ purchase_price_paise: 0 })).purchase_price_paise, undefined);
  assert.equal(serviceFormToEdit(goodForm({ purchasePrice: "0" }), goodOnFile()).purchase_price_paise, null);
  // Zero is "tell me when it runs out": typed, it is sent as 0; on file and emptied, it is taken away.
  assert.equal(serviceFormToEdit(goodForm({ reorderLevel: "0" }), goodOnFile()).reorder_level_units, 0);
  assert.equal(serviceFormToEdit(goodForm({ reorderLevel: "" }), goodOnFile({ reorder_level_units: 0 })).reorder_level_units, null);
});

test("a box the form does not draw is never sent as null: a service's unit, reorder level and alternate unit", () => {
  // A service on file with a legacy unit, a level and an alternate unit; the form draws none of those boxes for a service.
  const onFile = item({ kind: "service", unit: "OTH", reorder_level_units: 5, alternate_unit: "BOX", units_per_alternate: 2 });
  const p = serviceFormToEdit(form({ kind: "service", unit: "", reorderLevel: "", alternateUnit: "" }), onFile);
  assert.equal(p.unit, undefined);
  assert.equal(p.reorder_level_units, undefined);
  assert.equal(p.alternate_unit, undefined);
});

test("a create never sends null, whatever is empty", () => {
  const p = serviceFormToPayload(goodForm({ description: "", hsn_sac: "", unit: "", category: "", notes: "", purchasePrice: "",
                                            reorderLevel: "", alternateUnit: "", unitsPerAlternate: "" }), CLIENT_ID);
  assert.equal(Object.values(p).some((v) => v === null), false);
  assert.equal(Object.values(serviceFormToPayload(goodForm(), CLIENT_ID)).some((v) => v === null), false);
});

test("an edit sends neither the client nor the kind, and reads the boxes by the kind the item has", () => {
  const p = serviceFormToEdit(goodForm({ kind: "service" }), goodOnFile());
  assert.equal("kind" in p || "client_id" in p, false);
  assert.equal(p.unit, "KGS", "a product's own unit is kept, whatever the form's kind says");
  assert.equal(p.reorder_level_units, 25);
});

test("the product form sends an edit from the item it opened, and its kind cannot be chosen again", () => {
  const src = readFileSync(new URL("../../components/catalogue/ProductServiceFormModal.tsx", import.meta.url), "utf8");
  assert.match(src, /serviceCatalogue\.update\(existing\.id, serviceFormToEdit\(form, existing\)\)/);
  assert.match(src, /<Select value=\{form\.kind\}[^>]*disabled=\{!!existing\}/);
});

test("a capital good reads as one, sends its unit and none of a product's stock boxes (migration 816, POST-A-662)", () => {
  assert.equal(formatServiceKind("capital_good"), "Capital good");
  const p = serviceFormToPayload(form({ kind: "capital_good", unit: "NOS", openingQty: "1", openingCost: "950000",
                                        reorderLevel: "1", alternateUnit: "SET", unitsPerAlternate: "1",
                                        openingBalanceDate: "2025-10-01" }), CLIENT_ID);
  assert.equal(p.kind, "capital_good");
  assert.equal(p.unit, "NOS");
  for (const key of ["opening_qty_units", "opening_cost_paise", "opening_balance_date", "reorder_level_units",
                     "alternate_unit", "units_per_alternate"] as const) {
    assert.equal(p[key], undefined, `${key} was sent for a capital good`);
  }
});

// POST-B-177 — the sales ledger an item's sales post to.
test("an item's sales ledger is sent when chosen, taken away when emptied over one on file, and left alone when there was none", () => {
  assert.equal(serviceFormToPayload(form({ incomeAccountId: "a4" }), CLIENT_ID).income_account_id, "a4");
  assert.equal(serviceFormToPayload(form(), CLIENT_ID).income_account_id, undefined);
  assert.equal(serviceFormToEdit(form(), item({ income_account_id: "a4" })).income_account_id, null);
  assert.equal(serviceFormToEdit(form(), item()).income_account_id, undefined);
  assert.equal(serviceToForm(item({ income_account_id: "a4" })).incomeAccountId, "a4");
  assert.equal(serviceToForm(item()).incomeAccountId, "");
});
