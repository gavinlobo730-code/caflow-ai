// Regression tests for the Sales Invoice / Credit Note line payload mapping
// (Beta-readiness Part 4) — run with:
//   node --experimental-strip-types --test lib/invoices/lineItemPayload.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { cessPayload, toInvoiceLinePayload, toNoteLinePayload } from "./lineItemPayload.ts";
import { cessInputsFromStored, linesCarryCess } from "./gst.ts";

test("sends gst_rate_percent (the field InvoiceLineIn actually declares), never gst_rate_bps", () => {
  const payload = toInvoiceLinePayload({ description: "Consulting", hsn_sac: "9983", qty: "2", rate: "500", gst_rate: 5 });
  assert.equal(payload.gst_rate_percent, 5);
  assert.ok(!("gst_rate_bps" in payload), "payload must not carry a gst_rate_bps field the backend silently ignores");
});

test("a non-default GST rate (not 18%) round-trips exactly, not the backend's 18% default", () => {
  assert.equal(toInvoiceLinePayload({ description: "Goods", hsn_sac: "1006", qty: "1", rate: "1000", gst_rate: 0 }).gst_rate_percent, 0);
  assert.equal(toInvoiceLinePayload({ description: "Goods", hsn_sac: "1006", qty: "1", rate: "1000", gst_rate: 28 }).gst_rate_percent, 28);
  assert.equal(toInvoiceLinePayload({ description: "Goods", hsn_sac: "1006", qty: "1", rate: "1000", gst_rate: 0.1 }).gst_rate_percent, 0.1);
});

test("rupees convert to integer paise", () => {
  const payload = toInvoiceLinePayload({ description: "Item", hsn_sac: "", qty: "3", rate: "150.50", gst_rate: 12 });
  assert.equal(payload.rate_paise, 15050);
  assert.equal(payload.quantity, 3);
});

test("description and hsn_sac are trimmed; blank hsn_sac becomes undefined", () => {
  const payload = toInvoiceLinePayload({ description: "  Padded  ", hsn_sac: "   ", qty: "1", rate: "10", gst_rate: 18 });
  assert.equal(payload.description, "Padded");
  assert.equal(payload.hsn_sac, undefined);
});

test("unit is trimmed; blank/omitted unit becomes undefined (server defaults to NOS)", () => {
  const withUnit = toInvoiceLinePayload({ description: "Item", hsn_sac: "", qty: "1", rate: "10", gst_rate: 18, unit: "  KGS  " });
  assert.equal(withUnit.unit, "KGS");
  const noUnit = toInvoiceLinePayload({ description: "Item", hsn_sac: "", qty: "1", rate: "10", gst_rate: 18 });
  assert.equal(noUnit.unit, undefined);
  const blankUnit = toInvoiceLinePayload({ description: "Item", hsn_sac: "", qty: "1", rate: "10", gst_rate: 18, unit: "   " });
  assert.equal(blankUnit.unit, undefined);
});

test("serviceCatalogueId round-trips as service_catalogue_id; omitted becomes undefined", () => {
  const picked = toInvoiceLinePayload({ description: "Item", hsn_sac: "", qty: "1", rate: "10", gst_rate: 18, serviceCatalogueId: "svc-1" });
  assert.equal(picked.service_catalogue_id, "svc-1");
  const notPicked = toInvoiceLinePayload({ description: "Item", hsn_sac: "", qty: "1", rate: "10", gst_rate: 18 });
  assert.equal(notPicked.service_catalogue_id, undefined);
});

test("a stored note line's cess limbs reopen as the two boxes and go back out as they came in (migration 615)", () => {
  // A draft's save re-sends every line and the server derives the cess from what is sent, so a limb the editor did not rehydrate is a
  // cess silently taken off the note. PostgREST sends a bigint as a string.
  const boxes = cessInputsFromStored({ cess_rate_bps: "1250", cess_specific_paise_per_unit: 40 });
  assert.deepEqual(boxes, { cessPercent: "12.5", cessPerUnit: "0.4" });
  assert.deepEqual(cessPayload(boxes), { cess_rate_bps: 1250, cess_specific_paise_per_unit: 40 });
  assert.deepEqual(cessInputsFromStored({ cess_rate_bps: 0, cess_specific_paise_per_unit: null }), { cessPercent: undefined, cessPerUnit: undefined });
  assert.deepEqual(cessInputsFromStored({}), { cessPercent: undefined, cessPerUnit: undefined }, "a line saved before 615 carries no key");
  assert.deepEqual(cessPayload({}), {}, "nothing typed is nothing sent");
  assert.equal(linesCarryCess([{}, boxes]), true);
  assert.equal(linesCarryCess([{}, { cessPercent: "  " }]), false);
});

// POST-A-567 — a quantity or rate typed with properly grouped commas reaches the payload as the number typed. parseFloat("1,000") is 1, so the
// quantity here was read by the bare parseFloat while the validators upstream had started to accept the grouped text.
test("a grouped quantity and rate reach the payload as the figures typed, and the line gate agrees", async () => {
  const { isValidLine } = await import("./gst.ts");
  const line = {
    description: "Paper", hsn_sac: "", qty: "1,000", rate: "1,250", unit: "NOS", gst_rate: 18, serviceCatalogueId: "S1",
    discountPercent: "", cessPercent: "", cessPerUnit: "",
  } as unknown as Parameters<typeof toInvoiceLinePayload>[0];
  assert.equal(isValidLine(line as Parameters<typeof isValidLine>[0]), true);
  const sent = toInvoiceLinePayload(line);
  assert.equal(sent.quantity, 1000);
  assert.equal(sent.rate_paise, 125_000);
});

// POST-B-177 — a line's sales ledger is sent only when one was chosen: an empty box is the server's to settle (the item's own ledger, else Sales).
test("a line sends the sales ledger it names, and nothing where none was chosen", () => {
  const line = {
    description: "Paper", hsn_sac: "", qty: "1", rate: "100", unit: "NOS", gst_rate: 18, serviceCatalogueId: "S1",
    discountPercent: "", cessPercent: "", cessPerUnit: "",
  } as unknown as Parameters<typeof toInvoiceLinePayload>[0];
  assert.equal(toInvoiceLinePayload({ ...line, incomeAccountId: "a4" }).income_account_id, "a4");
  for (const none of [null, "", undefined]) assert.equal("income_account_id" in toInvoiceLinePayload({ ...line, incomeAccountId: none }), false);
});

test("a sales note's line leaves out what its route would ignore", () => {
  const line = { description: "Item", hsn_sac: "8471", qty: "2", rate: "10", gst_rate: 18, discountPercent: "5", salesOrderLineId: "L1", cessPercent: "1" };
  const { discount_percent_bps, sales_order_line_id, ...rest } = toInvoiceLinePayload(line);
  assert.deepEqual([discount_percent_bps, sales_order_line_id], [500, "L1"]);
  assert.deepEqual(toNoteLinePayload(line), rest);
});
