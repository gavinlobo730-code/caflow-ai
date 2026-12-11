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

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => stripComments(fs.readFileSync(path.join(WEB, p), "utf8"));
const HOOK = read("components/invoices/useInclusivePrices.ts");
const CELL = read("components/invoices/AmountsAre.tsx");
const INVOICE = read("components/invoices/InvoiceEditor.tsx");
const BILL = read("components/purchases/PurchaseBillEditor.tsx");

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

test("a save is refused while a typed price has not been worked back", () => {
  for (const src of [INVOICE, BILL]) {
    assert.match(src, /const waiting = inclusive\.unresolved\(\);\s*if \(waiting\.length\) \{\s*setError\(`The price including GST on line \$\{waiting\.join\(", "\)\}/);
  }
});

test("the switch is not stored: neither editor sends it", () => {
  for (const src of [INVOICE, BILL]) {
    assert.doesNotMatch(src, /amounts_are|amountsAre:/, "the document stores the rate before GST and nothing about how it was typed");
  }
});
