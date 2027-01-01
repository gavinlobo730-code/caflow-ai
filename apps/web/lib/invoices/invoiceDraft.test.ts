// What a half-typed sales invoice keeps in the tab (POST-B-290). Run with:
//   node --experimental-strip-types --test lib/invoices/invoiceDraft.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import {
  MAX_DRAFT_INVOICE_LINES, applyInvoiceDraft, draftLinesOf, editorLinesOf, invoiceRestoreNote, linkInvoiceCatalogue, validateInvoiceDraft,
  type InvoiceDraftContext, type InvoiceDraftFields,
} from "./invoiceDraft.ts";

const GOOD: InvoiceDraftFields = {
  customerId: "c-1", typedNumber: "", invoiceDate: "2026-12-23", dueDate: "2027-01-22", referenceNo: "PO 44", creditDays: "30", termCustom: false,
  supplyStateCode: "27", isInterstate: false, supplyType: "taxable", invoiceType: "Regular", isReverseCharge: false,
  ecommerceSupply: "operator_pays_tax", ecommerceGstin: "27AABCU9603R1ZN", tcs: { kind: "scrap", part: "1,25,000", reason: "B", rate: "", certificateNo: "" }, deliveryAddress: "Jebel Ali Free Zone, Dubai", destinationCountry: "AE", shippingBillNo: "",
  shippingBillDate: "", portCode: "", roundOffEnabled: true, docDiscount: "2", docDiscountMode: "percent", notes: "", currency: "", exchangeRate: "",
  registrationChoice: "", kept: [{ name: "PO 44", document_id: "d-1" }, { name: "Work order", url: "https://drive.example/w" }],
  lines: [
    { description: "Steel rods", hsn_sac: "7214", qty: "10", rate: "1,25,000.00", gst_rate: 18, unit: "KGS", serviceCatalogueId: "p-1", cessPerUnit: "4" },
    { description: "", hsn_sac: "", qty: "1", rate: "2,500", gst_rate: 18, unit: "", chargeKind: "freight", goesWithPlace: 0 },
  ],
};
const ctx = (over: Partial<InvoiceDraftContext> = {}): InvoiceDraftContext => ({
  isEdit: false, current: { currency: "", exchangeRate: "" }, customerIds: new Set(["c-1"]), currencyCodes: new Set(["USD"]),
  registrationGstins: new Set(["27AABCU9603R1ZN"]), ...over,
});
const roundTrip = (d: unknown) => JSON.parse(JSON.stringify(d));

test("a well-formed draft is rebuilt field for field, amounts as typed", () => {
  assert.deepEqual(validateInvoiceDraft(roundTrip(GOOD)), GOOD);
});

test("a draft kept before the platform box existed is offered back as a direct sale", () => {
  const older = roundTrip(GOOD);
  delete older.ecommerceSupply;
  delete older.ecommerceGstin;
  delete older.tcs;
  delete older.deliveryAddress;
  delete older.destinationCountry;
  assert.deepEqual(validateInvoiceDraft(older), { ...GOOD, ecommerceSupply: "", ecommerceGstin: "", tcs: { kind: "", part: "", reason: "", rate: "", certificateNo: "" }, deliveryAddress: "", destinationCountry: "" });
  assert.equal(validateInvoiceDraft({ ...roundTrip(GOOD), ecommerceSupply: "somebody" }), null);
});

test("nothing derived is carried back", () => {
  const read = validateInvoiceDraft({ ...roundTrip(GOOD), total_paise: 1, lines: [{ ...GOOD.lines[0], product: { id: "p-1" }, amount: 5, _k: 9 }] });
  assert.ok(read && !("total_paise" in read));
  assert.deepEqual(read.lines, [GOOD.lines[0]]);
});

test("one line that cannot be read discards the whole draft, and so does a header field", () => {
  for (const bad of [{ rate: 12 }, { gst_rate: 101 }, { chargeKind: "tip" }, { goesWithPlace: 7 }, { goesWithPlace: -1 }, { incomeAccountId: 4 }]) {
    assert.equal(validateInvoiceDraft({ ...roundTrip(GOOD), lines: [GOOD.lines[0], { ...GOOD.lines[1], ...bad }] }), null, JSON.stringify(bad));
  }
  for (const bad of [{ supplyType: "free" }, { invoiceDate: "23/12/2026" }, { roundOffEnabled: "yes" }, { docDiscountMode: "" }, { kept: [{ name: "x" }] },
    { kept: [{ name: "x", url: "javascript:alert(1)" }] }, { lines: Array(MAX_DRAFT_INVOICE_LINES + 1).fill(GOOD.lines[0]) }]) {
    assert.equal(validateInvoiceDraft({ ...roundTrip(GOOD), ...bad }), null, JSON.stringify(bad).slice(0, 60));
  }
  for (const bad of [null, "x", [], 4]) assert.equal(validateInvoiceDraft(bad), null);
});

test("a charge keeps the line it goes with, whatever keys the restored rows get", () => {
  const rows = [
    { ...GOOD.lines[0], _k: 3 }, { ...GOOD.lines[0], hsn_sac: "7215", _k: 8 },
    { description: "", hsn_sac: "", qty: "1", rate: "50", gst_rate: 18, unit: "", chargeKind: "freight" as const, goesWith: 8, _k: 11 },
  ];
  const drafted = draftLinesOf(rows);
  assert.equal(drafted[2].goesWithPlace, 1);
  assert.ok(!drafted.some((l) => "_k" in l || "goesWith" in l || "product" in l));
  let k = 40;
  const back = editorLinesOf(drafted, () => k++);
  assert.equal(back[2].goesWith, back[1]._k);
  assert.equal(editorLinesOf([{ ...GOOD.lines[1], goesWithPlace: undefined }], () => 1)[0].goesWith, null);
});

test("what this client no longer has is emptied and named", () => {
  const gone = applyInvoiceDraft({ ...GOOD, registrationChoice: "29AABCU9603R1ZJ" }, ctx({ customerIds: new Set() }));
  assert.equal(gone.fields.customerId, "");
  assert.equal(gone.fields.registrationChoice, "");
  const said = invoiceRestoreNote(gone, { catalogueMissing: 1 }) ?? "";
  for (const words of ["customer in the draft", "GST registration in the draft", "1 line lost its product or service"]) assert.ok(said.includes(words), words);
  assert.equal(invoiceRestoreNote(applyInvoiceDraft(GOOD, ctx()), { catalogueMissing: 0 }), null, "nothing differs, nothing is said");
});

test("a currency that is not offered is dropped by name with the amounts as typed, and an edit keeps its own", () => {
  const yen = { ...GOOD, currency: "JPY", exchangeRate: "0.58", docDiscount: "500", docDiscountMode: "amount" as const };
  const back = applyInvoiceDraft(yen, ctx());
  assert.deepEqual([back.fields.currency, back.fields.exchangeRate, back.fields.docDiscount], ["", "", "500"]);
  assert.deepEqual(back.fields.lines, yen.lines);
  assert.match(invoiceRestoreNote(back, { catalogueMissing: 0 }) ?? "", /back in rupees with the amounts as you typed them/);
  const edit = applyInvoiceDraft(yen, ctx({ isEdit: true, current: { currency: "USD", exchangeRate: "83" } }));
  assert.deepEqual([edit.fields.currency, edit.fields.exchangeRate, edit.currencyDropped], ["USD", "83", false]);
  assert.equal(applyInvoiceDraft({ ...yen, currency: "USD" }, ctx()).fields.lines[0].rate, "1,25,000.00");
});

test("a line whose catalogue row is gone loses the link", () => {
  const rows = editorLinesOf([GOOD.lines[0], { ...GOOD.lines[0], serviceCatalogueId: "p-2" }], (() => { let k = 0; return () => k++; })());
  const linked = linkInvoiceCatalogue(rows, new Map([["p-1", { id: "p-1", name: "Rods" }]]));
  assert.equal(linked.missing, 1);
  assert.equal(linked.lines[0].product?.name, "Rods");
  assert.equal(linked.lines[1].serviceCatalogueId, null);
});
