/**
 * The rate rows of a document in a GSTR-1 file (POST-A-803). Run with:
 *   node --experimental-strip-types --test lib/gst/gstr1Rows.test.ts
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { rateRows, returnDateLabel } from "./gstr1Rows.ts";

test("an invoice keeps each rate inside itm_det and an export keeps the row itself", () => {
  const nil = { iamt: 0, camt: 0, samt: 0, csamt: 0 };
  assert.deepEqual(rateRows({ itms: [{ num: 1801, itm_det: { rt: 18, txval: 1000, iamt: 180 } }] }), [{ rt: 18, txval: 1000, ...nil, iamt: 180 }]);
  assert.deepEqual(rateRows({ itms: [{ rt: 18, txval: 1000, iamt: 180, csamt: 5 }] }), [{ rt: 18, txval: 1000, ...nil, iamt: 180, csamt: 5 }]);
});

test("a document at two rates is two rows, and one with none is none", () => {
  const rows = rateRows({ itms: [{ itm_det: { rt: 5, txval: 100, camt: 2.5, samt: 2.5 } }, { itm_det: { rt: 18, txval: 200, camt: 18, samt: 18 } }] });
  assert.deepEqual(rows.map((r) => [r.rt, r.txval, r.iamt]), [[5, 100, 0], [18, 200, 0]]);
  assert.deepEqual(rateRows({}), []);
  assert.deepEqual(rateRows(null), []);
});

test("a return's own date is read, where the shared date reader answers a dash", () => {
  assert.equal(returnDateLabel("05-06-2026"), "05 Jun 2026");
  assert.equal(returnDateLabel("2026-06-05"), "05 Jun 2026");
  assert.equal(returnDateLabel(""), "—");
  const tab = readFileSync(new URL("../../components/gst/AmendmentsTab.tsx", import.meta.url), "utf8");
  assert.ok(!/formatDate\(d\.doc_date\)/.test(tab), "the Amendments tab showed a dash for every document's date");
});

test("the GSTR-1 screen reads a document's rows through this and nowhere takes the first row alone", () => {
  const page = readFileSync(new URL("../../app/gst/gstr1/page.tsx", import.meta.url), "utf8");
  assert.ok(!/itms[^\n]*\?\.\[0\]/.test(page), "a table took the first rate row of a document alone");
  assert.ok(!page.includes("itm_det"), "a table read one of the file's two shapes itself");
  assert.equal(page.match(/rateRows\(/g)?.length, 4, "B2B, B2CL, notes and exports");
});
