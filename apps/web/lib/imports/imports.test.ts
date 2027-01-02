// Bulk-import mapper tests. Run with:
//   node --experimental-strip-types --test lib/imports/imports.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import {
  buildCustomers,
  buildVendors,
  buildServices,
  buildPurchaseBills,
  PURCHASE_BILL_IMPORT_COLUMNS,
  buildReceipts,
  type NameRef,
  type PurchaseServiceRef,
} from "./mappers.ts";

const row = (o: Record<string, string>) => o;

// ── Customers ────────────────────────────────────────────────────────────────
test("customers: rupees → paise, GSTIN derives state code, and terms the file does not give are not recorded", () => {
  const { records, errors } = buildCustomers([
    row({ name: "Acme Pvt Ltd", gstin: "27AABCU9603R1ZN", opening_balance: "1500.50" }),
  ], "client-1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].opening_balance_paise, 150050);
  assert.equal(records[0].state_code, "27");
  assert.equal(records[0].credit_days, undefined, "left out of the request, and stored as not recorded");
  assert.equal(records[0].client_id, "client-1");
});

test("customers: invalid GSTIN and duplicate name reported", () => {
  const { records, errors } = buildCustomers([
    row({ name: "Bad Co", gstin: "NOTAGST" }),
    row({ name: "Dup" }),
    row({ name: "dup" }),
  ], "c1");
  assert.equal(records.length, 1); // only "Dup" survives
  // The message is `gstinProblem`'s, which names what is wrong rather than
  // saying "invalid GSTIN" — a row in a spreadsheet of two thousand needs to
  // say which character to look at. This asserted the old generic wording.
  assert.match(errors.join(" "), /A GSTIN is 15 characters; this one is 7/);
  assert.match(errors.join(" "), /duplicate name/i);
});

test("customers: a GSTIN whose check digit is wrong is refused", () => {
  // THE WHOLE POINT OF THE CHANGE. The shape regex that used to live in
  // lib/imports/mappers.ts accepts this: 27AAPFU0399F1ZV is 27AAPFU0939F1ZV
  // with two PAN characters transposed, which is the commonest wrong GSTIN and
  // exactly what a spreadsheet import introduces. Only the check digit tells
  // them apart, and §16(2)(aa) sends the recipient's credit to whoever the
  // GSTIN names.
  const good = buildCustomers([row({ name: "Right Co", gstin: "27AAPFU0939F1ZV" })], "c1");
  assert.equal(good.errors.length, 0);
  assert.equal(good.records.length, 1);

  const bad = buildCustomers([row({ name: "Wrong Co", gstin: "27AAPFU0399F1ZV" })], "c1");
  assert.equal(bad.records.length, 0);
  assert.match(bad.errors.join(" "), /check digit does not match/);
});

test("a customer's and a supplier's opening balance carry the day the file gives, and a day that cannot be read is said (POST-A-998)", () => {
  for (const build of [buildCustomers, buildVendors]) {
    const { records, errors } = build([
      row({ name: "Dated", opening_balance: "1500", opening_date: "2026-07-01" }),
      row({ name: "Undated", opening_balance: "1500" }),
      row({ name: "Unreadable", opening_balance: "1500", opening_date: "1/7/26" }),
    ], "c1");
    assert.deepEqual(records.map((r) => r.opening_balance_date), ["2026-07-01", undefined], "the server asks for the one nobody gave");
    assert.deepEqual(errors, ["Row 3: opening_date must be YYYY-MM-DD"]);
  }
});

test("customers: blank/absent opening_balance maps to 0, never NaN", () => {
  // toPaise("") is NaN, and JSON.stringify(NaN) becomes `null` on the wire —
  // the backend's opening_balance_paise: int = 0 (non-Optional) rejects a
  // literal null, so every row leaving this optional column blank used to
  // fail bulk import outright.
  const { records, errors } = buildCustomers([
    row({ name: "No Opening Balance Field" }),           // column absent entirely
    row({ name: "Blank Opening Balance", opening_balance: "" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].opening_balance_paise, 0);
  assert.equal(Number.isNaN(records[0].opening_balance_paise), false);
  assert.equal(records[1].opening_balance_paise, 0);
});

test("customers: garbage opening_balance is a clear per-row error, not a silent NaN", () => {
  const { records, errors } = buildCustomers([
    row({ name: "Garbage Balance", opening_balance: "not-a-number" }),
  ], "c1");
  assert.equal(records.length, 0);
  assert.match(errors[0], /opening_balance must be a valid number/i);
});

// ── Vendors ──────────────────────────────────────────────────────────────────
test("vendors: a TDS rate in the spreadsheet is ignored, not converted", () => {
  // This asserted tds_rate_bps === 200 from a "2" in the sheet. That column is
  // vendors.tds_rate_bps — the dead field PUR-06 removed from the vendor form,
  // which the engine has never read: it resolves the rate from the section,
  // the payee's PAN, the year's aggregate and §206AA. In production every rate
  // a CA had typed was 200 bps, the §194C COMPANY rate, sitting on individual
  // contractors whose statutory rate is 1% — so honouring the column would
  // have doubled their withholding.
  const { records, errors } = buildVendors([
    row({ name: "Supplier A", tds_applicable: "yes", tds_section: "194C", tds_rate: "2", residential_status: "yes" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].tds_applicable, true);
  assert.equal(records[0].tds_section, "194C");
  assert.equal(records[0].tds_rate_bps, 0,
    "whatever the sheet says, the rate is the engine's answer and not this one");
});

test("vendors: TDS applicable with no section at all is rejected here", () => {
  // Presence is the only thing this file can honestly check.
  const { records, errors } = buildVendors([
    row({ name: "Supplier B", tds_applicable: "yes", tds_section: "" }),
  ], "c1");
  assert.equal(records.length, 0);
  assert.match(errors[0], /tds_section/i);
});

test("vendors: TDS on and nobody saying whether the supplier is a resident is rejected, and a yes or a no goes as it was said", () => {
  // A resident and a non-resident bear different tax, and a blank was taken as a resident until POST-A-998.
  const sheet = (residential_status: string) => buildVendors([row({ name: "Supplier R", tds_applicable: "yes", tds_section: "194C", residential_status })], "c1");
  assert.match(sheet("").errors[0], /resident for income tax/);
  assert.match(sheet("maybe").errors[0], /must be yes or no/);
  assert.equal(sheet("Yes").records[0].residential_status, "resident");
  assert.equal(sheet("No").records[0].residential_status, "non_resident");
  const noTds = buildVendors([row({ name: "Supplier N", tds_applicable: "no" })], "c1");
  assert.deepEqual([noTds.errors.length, noTds.records[0].residential_status], [0, undefined], "one nobody withholds from is not asked");
});

test("vendors: WHICH section is valid is the server's question, not this file's", () => {
  // It used to hold ["194C","194I","194J","194H","194A"] and reject anything
  // else — which silently refused eight sections the engine DOES hold (193,
  // 194, 194B, 194D, 194G, 194K, 194LA, 194Q). A third list, narrower than the
  // screen's and narrower than the registry.
  //
  // The row now goes to the server, which refuses an unanswerable section with
  // a sentence naming it and listing what is available
  // (domain/tds/residency.deduction_section_refusal). Both directions are
  // asserted, because a client-side list can be wrong either way.
  const { records: good } = buildVendors([
    row({ name: "Interest Payee", tds_applicable: "yes", tds_section: "194A", residential_status: "yes" }),
    row({ name: "Securities Payee", tds_applicable: "yes", tds_section: "193", residential_status: "yes" }),
    row({ name: "Goods Payee", tds_applicable: "yes", tds_section: "194Q", residential_status: "yes" }),
  ], "c1");
  assert.equal(good.length, 3,
    "sections the engine holds must not be refused by the importer");

  const { records: passed, errors } = buildVendors([
    row({ name: "Property Payee", tds_applicable: "yes", tds_section: "194IA", residential_status: "yes" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(passed[0].tds_section, "194IA",
    "an unknown section is passed through for the server to refuse with a " +
    "sentence, rather than rejected here with a stale list");
});

test("vendors: blank/absent opening_balance maps to 0, never NaN", () => {
  const { records, errors } = buildVendors([
    row({ name: "No Opening Balance Field" }),           // column absent entirely
    row({ name: "Blank Opening Balance", opening_balance: "" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].opening_balance_paise, 0);
  assert.equal(Number.isNaN(records[0].opening_balance_paise), false);
  assert.equal(records[1].opening_balance_paise, 0);
});

test("vendors: garbage opening_balance is a clear per-row error, not a silent NaN", () => {
  const { records, errors } = buildVendors([
    row({ name: "Garbage Balance", opening_balance: "not-a-number" }),
  ], "c1");
  assert.equal(records.length, 0);
  assert.match(errors[0], /opening_balance must be a valid number/i);
});

// ── Products & Services ──────────────────────────────────────────────────────
test("services: a name and its kind are required, and nothing else is filled in", () => {
  assert.match(buildServices([row({ name: "Bare Minimum" })], "c1").errors[0], /say whether it is a "product" or a "service"/);
  const { records, errors } = buildServices([row({ name: "Bare Minimum", kind: "service" })], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].name, "Bare Minimum");
  assert.equal(records[0].kind, "service");
  assert.equal(records[0].gst_rate_bps, undefined, "a blank rate was recorded as 18%");
  assert.equal(records[0].default_rate_paise, 0);
  assert.equal(records[0].purchase_price_paise, undefined);
  assert.equal(records[0].hsn_sac, undefined);
  assert.equal(records[0].client_id, "c1");
  // Unit/opening stock are goods-only (CGST Rule 46(i): UQC applies to
  // goods, not services) — a service row never gets a value for either,
  // even if the CSV happened to have data in those columns.
  assert.equal(records[0].unit, undefined);
  assert.equal(records[0].opening_qty_units, undefined);
  assert.equal(records[0].opening_cost_paise, undefined);
});

test("services: rupees → paise, percent → bps, kind validated", () => {
  const { records, errors } = buildServices([
    row({ name: "Steel Rod", kind: "good", gst_rate: "18", selling_price: "1500.50", purchase_price: "1000" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].kind, "good");
  assert.equal(records[0].gst_rate_bps, 1800);
  assert.equal(records[0].default_rate_paise, 150050);
  assert.equal(records[0].purchase_price_paise, 100000);
});

test("services: \"product\" is accepted as an alias for the internal \"good\" value", () => {
  // The app shows "Product" everywhere (the Kind dropdown, the catalogue
  // list) — a CA typing what they see in the app must not be rejected, even
  // though "good" stays the internal/API value.
  const { records, errors } = buildServices([row({ name: "Steel Rod", kind: "Product" })], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].kind, "good");
});

test("services: invalid kind and duplicate name reported", () => {
  const { records, errors } = buildServices([
    row({ name: "Bad Kind", kind: "widget" }),
    row({ name: "Dup", kind: "service" }),
    row({ name: "dup", kind: "service" }),
  ], "c1");
  assert.equal(records.length, 1); // only "Dup" survives
  assert.match(errors.join(" "), /kind must be/i);
  assert.match(errors.join(" "), /duplicate name/i);
});

test("services: blank name is rejected", () => {
  const { records, errors } = buildServices([row({ name: "  " })], "c1");
  assert.equal(records.length, 0);
  assert.match(errors[0], /name is required/i);
});

test("services: unit and opening stock import for a goods row", () => {
  const { records, errors } = buildServices([
    row({ name: "Bottled Water", kind: "good", unit: "kgs", opening_qty: "100", opening_cost: "5000" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].unit, "KGS");
  assert.equal(records[0].opening_qty_units, 100);
  assert.equal(records[0].opening_cost_paise, 500000);
});

test("services: unit and opening stock are dropped for a service row even if present in the CSV", () => {
  const { records, errors } = buildServices([
    row({ name: "Consulting", kind: "service", unit: "hrs", opening_qty: "10", opening_cost: "500" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].unit, undefined);
  assert.equal(records[0].opening_qty_units, undefined);
  assert.equal(records[0].opening_cost_paise, undefined);
});

test("services: opening qty of exactly 0 is treated as unset, not a seed signal", () => {
  const { records, errors } = buildServices([
    row({ name: "Bottled Water", kind: "good", opening_qty: "0", opening_cost: "0" }),
  ], "c1");
  assert.equal(errors.length, 0);
  assert.equal(records[0].opening_qty_units, undefined);
  assert.equal(records[0].opening_cost_paise, 0);
});

test("services: negative opening qty/cost rejected", () => {
  const badQty = buildServices([row({ name: "A", kind: "good", opening_qty: "-1" })], "c1");
  assert.equal(badQty.records.length, 0);
  assert.match(badQty.errors[0], /opening qty/i);

  const badCost = buildServices([row({ name: "B", kind: "good", opening_cost: "-1" })], "c1");
  assert.equal(badCost.records.length, 0);
  assert.match(badCost.errors[0], /opening stock value/i);
});

// INV-09. `opening_qty_units` is NUMERIC(10,3) and the opening VALUE posted to
// the Inventory account is computed from what was typed, so a fourth decimal
// stored rounded stops Sigma value_delta_paise being Sigma(qty x unit cost).
// The importer read the cell with `parseFloat`, which takes 1.2345 happily and
// reads "1,000" as ONE.
test("services: an opening qty with four decimals is refused, not rounded", () => {
  const { records, errors } = buildServices([
    row({ name: "Fastener", kind: "good", opening_qty: "1.2345", opening_cost: "10000" }),
  ], "c1");
  assert.equal(records.length, 0);
  assert.match(errors[0], /opening qty/i);
});

test("services: three decimals are kept exactly, and a grouped number is not read as one", () => {
  const ok = buildServices([
    row({ name: "Fastener", kind: "good", opening_qty: "1.234", opening_cost: "10000" }),
  ], "c1");
  assert.equal(ok.errors.length, 0);
  assert.equal(ok.records[0].opening_qty_units, 1.234);

  // "1,000" is how a person and a Tally export both write a thousand.
  const grouped = buildServices([
    row({ name: "Bolt", kind: "good", opening_qty: "1,000", opening_cost: "10000" }),
  ], "c1");
  assert.equal(grouped.errors.length, 0);
  assert.equal(grouped.records[0].opening_qty_units, 1000);
});

// ── Purchase bills ─────────────────────────────────────────────────────────
const VENDORS: NameRef[] = [{ id: "v1", name: "Supplier A" }, { id: "v2", name: "Supplier B" }];

const PURCHASE_SERVICES: PurchaseServiceRef[] = [
  { id: "s1", name: "TMT Steel Rod 12mm", description: "Steel bar", hsn_sac: "7214", gst_rate_bps: 1800, purchase_price_paise: 5800, unit: "KGS" },
  // A catalogue item that carries nothing of its own. Every bill line names a
  // Product/Service (PurchaseBillLineIn refuses one without), so a test that is
  // about something else names this and gives the row every other field itself.
  { id: "s2", name: "General Purchase", description: null, hsn_sac: null, gst_rate_bps: null, purchase_price_paise: null, unit: null },
];

test("purchase bills: rows sharing bill_no group into one multi-line bill", () => {
  const { bills, errors } = buildPurchaseBills([
    row({ vendor: "Supplier A", input_credit: "yes", bill_no: "B-1", bill_date: "2026-04-10", product_service: "General Purchase", description: "L1", quantity: "1", rate: "100", gst_rate: "18" }),
    row({ vendor: "Supplier A", input_credit: "yes", bill_no: "B-1", bill_date: "2026-04-10", product_service: "General Purchase", description: "L2", quantity: "2", rate: "200.25", gst_rate: "18" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(errors.length, 0);
  assert.equal(bills.length, 1);
  assert.equal(bills[0].lines.length, 2);
  assert.equal(bills[0].vendor_id, "v1");
  assert.equal(bills[0].lines[1].rate_paise, 20025);
  assert.equal(bills[0].lines[1].gst_rate_percent, 18);
});

test("purchase bills: a bill that came late is booked on the day the file gives and keeps its supplier's date (POST-A-964)", () => {
  const line = { vendor: "Supplier A", input_credit: "yes", bill_no: "B-1", bill_date: "2026-06-28", product_service: "General Purchase", description: "L", quantity: "1", rate: "100", gst_rate: "18" };
  const { bills, errors } = buildPurchaseBills([row({ ...line, booked_on: "2026-07-25" }), row({ ...line, bill_no: "B-2" }), row({ ...line, bill_no: "B-3", booked_on: "25/07/2026" })],
    "c1", VENDORS, PURCHASE_SERVICES);
  assert.deepEqual(bills.map((b) => [b.bill_date, b.supplier_invoice_date]), [["2026-07-25", "2026-06-28"], ["2026-06-28", undefined]]);
  assert.match(errors[0], /Row 3: booked_on must be YYYY-MM-DD/);
});

test("purchase bills: the tax and the total printed on the bill are the whole bill's, taken from any one of its rows (POST-A-949)", () => {
  const line = { vendor: "Supplier A", input_credit: "yes", bill_no: "B-1", bill_date: "2026-04-10", product_service: "General Purchase", description: "L", quantity: "1", rate: "100", gst_rate: "18" };
  const good = buildPurchaseBills([row({ ...line }), row({ ...line, bill_cgst: "18.01", bill_total: "1,236.00" }), row({ ...line, bill_total: "1236" })], "c1", VENDORS, PURCHASE_SERVICES);
  assert.deepEqual(good.errors, []);
  assert.deepEqual(good.bills[0].printed, { cgst_paise: 1801, total_paise: 123600 });
  assert.equal(good.bills[0].lines.length, 3);

  const none = buildPurchaseBills([row({ ...line })], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(none.bills[0].printed, undefined, "a file without the columns sends none, and the bill is our own working");

  const bad = buildPurchaseBills([row({ ...line, bill_total: "236" }), row({ ...line, bill_total: "336" }), row({ ...line, bill_no: "B-2", bill_igst: "12abc" })], "c1", VENDORS, PURCHASE_SERVICES);
  assert.match(bad.errors[0], /Row 2: Total on the bill .* given twice for bill "B-1" with two different figures/);
  assert.match(bad.errors[1], /Row 3: bill_igst "12abc" is not an amount/);
  assert.deepEqual(bad.bills.map((b) => b.ref), ["B-1"]);
});

test("purchase bills: unknown vendor and bill_no reused across vendors reported", () => {
  const { bills, errors } = buildPurchaseBills([
    row({ vendor: "Ghost", input_credit: "yes", bill_date: "2026-04-10", product_service: "General Purchase", description: "X", quantity: "1", rate: "10", gst_rate: "5" }),
    row({ vendor: "Supplier A", input_credit: "yes", bill_no: "B-9", bill_date: "2026-04-10", product_service: "General Purchase", description: "A", quantity: "1", rate: "10", gst_rate: "5" }),
    row({ vendor: "Supplier B", input_credit: "yes", bill_no: "B-9", bill_date: "2026-04-10", product_service: "General Purchase", description: "B", quantity: "1", rate: "10", gst_rate: "5" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.match(errors.join(" "), /unknown vendor/i);
  assert.match(errors.join(" "), /different vendor/i);
  assert.equal(bills.length, 1); // only B-9 for Supplier A
});

test("purchase bills: product_service links the line (service_catalogue_id) so a received bill can restock inventory", () => {
  const { bills, errors } = buildPurchaseBills([
    row({ vendor: "Supplier A", input_credit: "yes", bill_date: "2026-04-10", product_service: "TMT Steel Rod 12mm", quantity: "100" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(errors.length, 0);
  assert.equal(bills[0].lines[0].service_catalogue_id, "s1");
  // Pre-filled from the matched product since the row gave none of its own.
  assert.equal(bills[0].lines[0].description, "Steel bar");
  assert.equal(bills[0].lines[0].hsn_sac, "7214");
  assert.equal(bills[0].lines[0].rate_paise, 5800);
  assert.equal(bills[0].lines[0].gst_rate_percent, 18);
  assert.equal(bills[0].lines[0].unit, "KGS");
});

test("purchase bills: row-level description/hsn_sac/rate/gst_rate override the matched product's own values", () => {
  const { bills, errors } = buildPurchaseBills([
    row({ vendor: "Supplier A", input_credit: "yes", bill_date: "2026-04-10", product_service: "TMT Steel Rod 12mm",
          description: "Bulk order", hsn_sac: "7215", quantity: "50", rate: "60", gst_rate: "12" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(errors.length, 0);
  assert.equal(bills[0].lines[0].service_catalogue_id, "s1"); // still linked
  assert.equal(bills[0].lines[0].description, "Bulk order");
  assert.equal(bills[0].lines[0].hsn_sac, "7215");
  assert.equal(bills[0].lines[0].rate_paise, 6000);
  assert.equal(bills[0].lines[0].gst_rate_percent, 12);
});

test("purchase bills: unknown product_service is reported, not silently ignored", () => {
  const { bills, errors } = buildPurchaseBills([
    row({ vendor: "Supplier A", input_credit: "yes", bill_date: "2026-04-10", product_service: "Nonexistent Widget", quantity: "1" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(bills.length, 0);
  assert.match(errors.join(" "), /unknown product\/service/i);
});

// PRE-A-011. This used to be "no product_service still requires description/rate/
// gst_rate (unlinked, free-text line)": a description-only row built an UNLINKED line,
// which PurchaseBillLineIn refuses ("Product/Service is required on every line
// item"), so it passed the preview and failed at POST in the final report. It is
// refused here now, before anything is uploaded.
test("purchase bills: a row with no product_service is refused, naming product_service, and nothing is built", () => {
  const free = { vendor: "Supplier A", input_credit: "yes", bill_date: "2026-04-10", description: "Freeform", quantity: "1", rate: "10", gst_rate: "18" };
  for (const blank of [undefined, "", "   "]) {
    const r = blank === undefined ? row(free) : row({ ...free, product_service: blank });
    const { bills, errors } = buildPurchaseBills([r], "c1", VENDORS, PURCHASE_SERVICES);
    assert.equal(bills.length, 0, `product_service ${JSON.stringify(blank)} must build nothing`);
    assert.equal(errors.length, 1);
    assert.match(errors[0], /^Row 1: product_service is required on every line/);
  }
});

test("purchase bills: a blank product_service on one row of a multi-row bill refuses only that row", () => {
  const head = { vendor: "Supplier A", input_credit: "yes", bill_no: "B-5", bill_date: "2026-04-10", quantity: "1", rate: "10", gst_rate: "18" };
  const { bills, errors } = buildPurchaseBills([
    row({ ...head, product_service: "General Purchase", description: "Line A" }),
    row({ ...head, description: "Line B" }),
    row({ ...head, product_service: "General Purchase", description: "Line C" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(errors.length, 1);
  assert.match(errors[0], /^Row 2: product_service is required/);
  assert.equal(bills.length, 1);
  assert.deepEqual(bills[0].lines.map((l) => l.description), ["Line A", "Line C"]);
});

test("purchase bills: every built line carries a non-empty service_catalogue_id", () => {
  const head = { vendor: "Supplier A", input_credit: "yes", bill_date: "2026-04-10", quantity: "1", rate: "10", gst_rate: "18" };
  const { bills } = buildPurchaseBills([
    row({ ...head, bill_no: "B-1", product_service: "TMT Steel Rod 12mm" }),
    row({ ...head, bill_no: "B-1", product_service: "General Purchase", description: "Extra" }),
    row({ ...head, bill_no: "B-2", product_service: "tmt steel rod 12mm" }),   // matched case-insensitively
    row({ ...head, bill_no: "B-3", description: "No product at all" }),         // refused, never built
  ], "c1", VENDORS, PURCHASE_SERVICES);
  const lines = bills.flatMap((b) => b.lines);
  assert.equal(lines.length, 3);
  for (const l of lines) assert.ok(typeof l.service_catalogue_id === "string" && l.service_catalogue_id.length > 0);
  assert.deepEqual(lines.map((l) => l.service_catalogue_id), ["s1", "s2", "s1"]);
});

test("purchase bills: the template marks product_service REQUIRED, and says why in its hint", () => {
  const col = PURCHASE_BILL_IMPORT_COLUMNS.find((c) => c.key === "product_service")!;
  assert.equal(col.required, true);
  assert.match(col.hint ?? "", /REQUIRED/);
});

// A product with nothing of its own leaves description, rate and GST to the row.
test("purchase bills: a product_service that carries nothing still requires description, rate and gst_rate on the row", () => {
  const { bills, errors } = buildPurchaseBills([
    row({ vendor: "Supplier A", input_credit: "yes", bill_date: "2026-04-10", product_service: "General Purchase", quantity: "1" }),
  ], "c1", VENDORS, PURCHASE_SERVICES);
  assert.equal(bills.length, 0);
  assert.match(errors.join(" "), /description is required/i);
});

// ── Receipts ─────────────────────────────────────────────────────────────────
const CUSTOMERS: NameRef[] = [{ id: "cu1", name: "Acme Pvt Ltd" }];

test("receipts: amount → paise, mode validated", () => {
  const { records, errors } = buildReceipts([
    row({ customer: "Acme Pvt Ltd", receipt_date: "2026-04-10", amount: "5000", payment_mode: "UPI", reference_no: "UTR1" }),
  ], "c1", CUSTOMERS);
  assert.equal(errors.length, 0);
  assert.equal(records[0].amount_paise, 500000);
  assert.equal(records[0].payment_mode, "upi");
});

test("receipts: bad mode and zero amount reported", () => {
  const { records, errors } = buildReceipts([
    row({ customer: "Acme Pvt Ltd", receipt_date: "2026-04-10", amount: "0", payment_mode: "bank" }),
    row({ customer: "Acme Pvt Ltd", receipt_date: "2026-04-10", amount: "100", payment_mode: "bitcoin" }),
  ], "c1", CUSTOMERS);
  assert.equal(records.length, 0);
  assert.match(errors[0], /amount/i);
  assert.match(errors[1], /payment_mode/i);
});

// A DEFECT WITH NO FINDING, found while wiring INV-09's opening-stock door.
// The amount gate read `Number.isFinite(num(r.amount))` — `parseFloat`, the
// very parser `toPaise`'s own docstring says is not a rupee parser — while the
// value stored came from `toPaise`. So "1200abc" passed the gate at 1200,
// `toPaise` returned NaN, `NaN <= 0` is FALSE, and the receipt was built with
// `amount_paise: NaN`, which `JSON.stringify` sends as null.
test("receipts: a cell that is not an amount is refused, never posted as null", () => {
  for (const amount of ["1200abc", "1e3", "abc", ""]) {
    const { records, errors } = buildReceipts([
      row({ customer: "Acme Pvt Ltd", receipt_date: "2026-04-10", amount, payment_mode: "upi" }),
    ], "c1", CUSTOMERS);
    assert.equal(records.length, 0, `"${amount}" was accepted`);
    assert.match(errors[0], /amount/i);
  }
});

test("receipts: a grouped amount is the number a person meant", () => {
  const { records, errors } = buildReceipts([
    row({ customer: "Acme Pvt Ltd", receipt_date: "2026-04-10", amount: "1,25,000", payment_mode: "upi" }),
  ], "c1", CUSTOMERS);
  assert.equal(errors.length, 0);
  assert.equal(records[0].amount_paise, 12_500_000);
});

// ── Employees ────────────────────────────────────────────────────────────────
//
// The four tests that were here — basic → paise, the boolean defaults, Aadhaar
// reduced to its last four digits, PAN's shape — moved with the code they
// tested. `buildEmployees` validated a payroll master in the BROWSER and the
// screen POSTed one employee per row; it accepted PART of a file and could not
// be re-run without duplicating everybody. It is now
// `apps/api/domain/payroll/employee_import.py`, and every one of those four
// assertions has a direct counterpart in
// `apps/api/tests/test_the_employee_master_and_its_import.py`.
//
// What is left here is the column LIST, which is presentation. Its parity with
// the server's COLUMNS is asserted on the Python side — the server is the
// authority, so that is where the check belongs.

// ── Whether the GST on a purchase is claimed (POST-A-998) ──
test("purchase bills: a row that bears GST says whether the credit is claimed, and a blocked one says why", () => {
  const line = { vendor: "Supplier A", bill_no: "B-1", bill_date: "2026-04-10", product_service: "General Purchase", description: "L", quantity: "1", rate: "100", gst_rate: "18" };
  const build = (more: Record<string, string>) => buildPurchaseBills([{ ...line, ...more }], "c1", [{ id: "v1", name: "Supplier A" }], [{ id: "s2", name: "General Purchase", description: null, hsn_sac: null, gst_rate_bps: null, purchase_price_paise: null, unit: null }]);
  const credit = (more: Record<string, string>) => { const { bills, errors } = build(more); assert.deepEqual(errors, []); const l = bills[0].lines[0]; return [l.itc_eligible, l.blocked_credit_reason]; };
  assert.deepEqual(credit({ input_credit: "yes" }), [true, undefined]);
  assert.deepEqual(credit({ input_credit: "No", blocked_credit_reason: "17(5)(a) motor car" }), [false, "17(5)(a) motor car"]);
  assert.match(build({}).errors.join(), /Row 1: say in Input Credit whether the GST on this line is claimed/, "a file that did not say was read as claimed on every line");
  assert.match(build({ input_credit: "no" }).errors.join(), /give the reason the credit is blocked/);
  assert.match(build({ input_credit: "maybe" }).errors.join(), /input_credit must be yes or no/);
  assert.deepEqual(credit({ gst_rate: "0" }), [true, undefined], "no GST, so no answer changes anything and none is asked");
});
