// "Amounts are: including GST" for a whole sales invoice or purchase bill (POST-A-587, the owner's request of 29-11-2026).
//
// With the switch on, every line's price box takes the price including GST, and the server works each one back to the rate
// before GST, through the same route the per-line helper uses; the document stores that rate and the tax, separately, as it
// always did. These hold the shape of it:
//   * both editors offer the switch, on the helper's own terms (not locked, not foreign, and on a bill not reverse charge);
//   * the price box's figures come from the server's answer, and the hook writes the server's rate, never a figure of its own;
//   * a save is refused while any typed price has not been worked back, in words naming the line;
//   * the switch is not stored: nothing in either editor sends it to the server.
//
// Run with: node --experimental-strip-types --test scripts/a-document-can-be-typed-with-amounts-including-gst.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";
import { withoutTypes } from "./withoutTypes.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => stripComments(withoutTypes(fs.readFileSync(path.join(WEB, p), "utf8")));
const HOOK = read("components/invoices/useInclusivePrices.ts");
const CELL = read("components/invoices/AmountsAre.tsx");
const INVOICE = read("components/invoices/InvoiceEditor.tsx");
const BILL = read("components/purchases/PurchaseBillEditor.tsx");
//: The four notes take the switch too, sales notes through the invoice's route and purchase notes through the bill's.
const NOTES: Array<[string, "invoice" | "bill"]> = [
  ["components/sales/SalesCreditNoteEditor.tsx", "invoice"], ["components/sales/SalesDebitNoteEditor.tsx", "invoice"],
  ["components/purchases/DebitNoteEditor.tsx", "bill"], ["components/purchases/PurchaseCreditNoteEditor.tsx", "bill"],
];

test("both editors offer the switch on the per-line helper's own terms", () => {
  assert.match(INVOICE, /const inclusiveOffered = !isLocked && !isForeign;/);
  assert.match(BILL, /const inclusiveOffered = !isLocked && !isForeign && !isReverseCharge;/);
  for (const src of [INVOICE, BILL]) {
    assert.match(src, /\{inclusiveOffered && <AmountsAreSwitch /);
    assert.match(src, /inclusiveOn( && !unreadOn\(line, "gst_rate"\))? \? \(\s*<InclusivePriceCell /);
  }
  assert.match(BILL, /lines\.filter\(\(l\) => !unreadOn\(l, "gst_rate"\)\)/, "a line whose GST rate was not stated must not be asked about");
});

test("the rate written into a line is the server's answer, through the helper's own question and reader", () => {
  assert.match(HOOK, /inclusiveQuestion\(clientId, text, "unit", facts\)/);
  assert.match(HOOK, /api\.purchaseBills\.inclusiveRate\(/);
  assert.match(HOOK, /api\.salesInvoices\.inclusiveRate\(/);
  assert.match(HOOK, /writeRef\.current\(line\._k, rateBoxText\(got\)\)/);
  assert.doesNotMatch(HOOK, /\*\s*100|\/\s*100|Math\.(round|floor|ceil)/, "the hook works out no figure of its own");
  assert.doesNotMatch(CELL, /\*\s*100|Math\.(round|floor|ceil)/, "the cell works out no figure of its own");
  assert.match(CELL, /state\.answer\.rate_paise/);
  assert.match(CELL, /!state\.answer\.exact && <span className="block text-state-attention">\{state\.answer\.sentence\}/,
    "a worked-back rate that misses the typed price must say by how much, in the server's words");
});

test("the four notes offer the switch on the same terms and ask the route of their own kind", () => {
  for (const [file, kind] of NOTES) {
    const src = read(file);
    assert.match(src, kind === "bill" ? /const inclusiveOffered = !isLocked && !isReverseCharge && !currency\.foreign;/
      : /const inclusiveOffered = !isLocked && !currency\.foreign;/, `${file}: GST in the price is worked back in rupees, so a foreign note is not offered it`);
    assert.match(src, new RegExp(`documentKind: "${kind}"`), `${file} asks the wrong route`);
    assert.match(src, /\{inclusiveOffered && <AmountsAreSwitch /, file);
    assert.match(src, /inclusiveOn \? \(\s*<InclusivePriceCell /, file);
  }
});

test("a save is refused while a typed price has not been worked back", () => {
  for (const src of [INVOICE, BILL, ...NOTES.map(([f]) => read(f))]) {
    assert.match(src, /const waiting = inclusive\.unresolved\(\);\s*if \(waiting\.length\) \{\s*setError\(`The price including GST on line \$\{waiting\.join\(", "\)\}/);
  }
});

test("the switch is not stored: no editor sends it", () => {
  for (const src of [INVOICE, BILL, ...NOTES.map(([f]) => read(f))]) {
    assert.doesNotMatch(src, /amounts_are|amountsAre:/, "the document stores the rate before GST and nothing about how it was typed");
  }
});

// The imports (POST-A-587 (3)): a choice before the file is read, Before GST by default so every existing file reads as
// before, sent to the bulk route, whose notes (a line no rate reaches exactly) are shown after the import.
test("the invoice and bill imports ask whether the file's rates include GST, before GST by default, and show the notes", () => {
  for (const [file, route, kind] of [["app/clients/[id]/sales/page.tsx", "sales-invoices", "invoice"],
                                     ["app/clients/[id]/purchases/page.tsx", "purchase-bills", "bill"]] as const) {
    const src = read(file);
    assert.match(src, /const \[importRatesIncludeGst, setImportRatesIncludeGst\] = useState\(false\);/, `${file}: the default must be before GST`);
    assert.match(src, new RegExp(`apiCall\\("/api/${route}/bulk", "POST", \\{ [a-z]+(: [a-z]+)?, rates_include_gst: importRatesIncludeGst \\}`), file);
    assert.match(src, new RegExp(`uploadOptions=\\{<RatesIncludeGstChoice [^>]*kind="${kind}" />\\}`), file);
    assert.match(src, /for \(const n of data\.notes \?\? \[\]\) notes\.push\(n\.note\);/, `${file}: the server's notes are not shown`);
  }
  const modal = read("components/CsvImportModal.tsx");
  assert.match(modal, /\{uploadOptions\}/);
  assert.match(modal, /result\.notes && result\.notes\.length > 0/);
});

// POST-A-587 (2), the owner's approval of 12-12-2026 (IST): the cycle documents take the switch, and the four note imports
// take the file's choice. The sales cycle asks its own route (the permission that writes quotations, orders and challans);
// the purchase cycle asks the bill's, whose permission is its own.
const CYCLES: Array<[string, "sales-cycle" | "bill"]> = [
  ["components/sales/SalesCycleTab.tsx", "sales-cycle"], ["components/purchases/PurchaseCycleTab.tsx", "bill"],
];

test("the cycle documents offer the switch and ask the route of their own permission", () => {
  for (const [file, kind] of CYCLES) {
    const src = read(file);
    assert.match(src, new RegExp(`documentKind: "${kind}"`), `${file} asks the wrong route`);
    assert.match(src, /<AmountsAreSwitch id="[a-z-]+-amounts-are" value=\{amountsAre\} onChange=\{setAmountsAre\} \/>/, file);
    assert.match(src, /inclusiveOn && gstPercentOf\(l\.gst_rate_percent\) !== null \? \(\s*<InclusivePriceCell /, file);
    assert.match(src, /const waiting = inclusive\.unresolved\(\);\s*if \(waiting\.length\) \{\s*setMsg\(\{ type: "err", text: `The price including GST on line \$\{waiting\.join\(", "\)\}/, file);
    assert.match(src, /<div key=\{l\._k\} className="grid/, `${file}: a typed price must stay with its line`);
    assert.doesNotMatch(src, /amounts_are|amountsAre:|_k: l\._k, description/, `${file}: the switch and the key are never sent`);
  }
  assert.match(HOOK, /api\.salesCycle\.inclusiveRate\(/);
});

test("the four note imports ask whether the file's rates include GST, before GST by default, and show the notes", () => {
  for (const [file, route, kind] of [
    ["components/sales/SalesCreditNotes.tsx", "credit-notes", "sales-note"],
    ["components/sales/SalesDebitNotesTab.tsx", "sales-debit-notes", "sales-note"],
    ["components/purchases/PurchaseDebitNotesTab.tsx", "debit-notes", "purchase-note"],
    ["components/purchases/PurchaseCreditNotesTab.tsx", "purchase-credit-notes", "purchase-note"],
  ] as const) {
    const src = read(file);
    assert.match(src, /const \[importRatesIncludeGst, setImportRatesIncludeGst\] = useState\(false\);/, `${file}: the default must be before GST`);
    assert.match(src, new RegExp(`apiCall\\(noteCreatePath\\("/api/${route}/", importRatesIncludeGst\\), "POST", note, token\\)`), file);
    assert.match(src, /if \(result\.success\) workedBack\.push\(\.\.\.importNotesOf\(result\.data\)\);/, `${file}: the server's notes are not shown`);
    assert.match(src, /return \{ imported, errors, notes: workedBack \};/, file);
    assert.match(src, new RegExp(`uploadOptions=\\{<RatesIncludeGstChoice [^>]*kind="${kind}" />\\}`), file);
  }
  const helper = read("lib/imports/noteImport.ts");
  assert.match(helper, /\?rates_include_gst=true/);
  assert.doesNotMatch(helper, /\*\s*100|\/\s*100|Math\.(round|floor|ceil)/, "the import works out no figure of its own");
});
