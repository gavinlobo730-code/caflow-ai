// The sales and purchase document editors (POST-A-682, the owner's decisions of 7-12-2026, IST): the summary below the
// lines, no jump in the invoice-number box, and a quiet place-of-supply hint until the CA tries to issue.
//
//   (1) The summary was a 320-pixel rail beside the editor on a laptop, which narrowed the line table. It is a full-width
//       row under the lines now, the totals card on the right (the way QuickBooks lays a document out), and the toolbar
//       stays sticky, so Save stays in view. One shared layout carries it for all six editors.
//   (2) The invoice-number box's notes keep their space and say "Getting the next number…" while the server answers.
//   (3) The Rule 46(n) note is a quiet hint while the draft is written and the warning once Issue or Send was pressed.
//
// Run with: node --experimental-strip-types --test scripts/the-document-editors-put-the-summary-below-the-lines.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => stripComments(fs.readFileSync(path.join(WEB, p), "utf8"));
const LAYOUT = read("components/invoices/InvoiceWorkspaceLayout.tsx");
const INVOICE = read("components/invoices/InvoiceEditor.tsx");
const EDITORS = [
  "components/invoices/InvoiceEditor.tsx", "components/purchases/PurchaseBillEditor.tsx",
  "components/sales/SalesCreditNoteEditor.tsx", "components/sales/SalesDebitNoteEditor.tsx",
  "components/purchases/DebitNoteEditor.tsx", "components/purchases/PurchaseCreditNoteEditor.tsx",
];

test("the layout draws the summary after the lines, with no rail beside them", () => {
  assert.doesNotMatch(LAYOUT, /lg:w-\[320px\]|<aside\b/, "the 320-pixel rail beside the editor is back");
  const lines = LAYOUT.indexOf("{children}");
  const summary = LAYOUT.indexOf("data-summary-below-the-lines");
  assert.ok(lines > 0 && summary > lines, "the summary is not drawn under the lines");
  assert.match(LAYOUT, /lg:\[&>\*:first-child\]:col-start-2/, "the totals card is not on the right on a laptop");
  assert.match(LAYOUT, /sticky top-0/, "the toolbar is no longer sticky, so Save leaves the view");
});

test("all six editors go through the one layout and hand it their summary", () => {
  for (const f of EDITORS) {
    const src = read(f);
    assert.match(src, /<InvoiceWorkspaceLayout\b/, `${f} does not use the shared editor layout`);
    assert.match(src, /summary=\{summary\}/, `${f} does not hand the layout its summary`);
  }
});

test("the invoice number's notes keep their space and say a number is being fetched", () => {
  assert.match(INVOICE, /<div className="min-h-\[2\.25rem\]">/);
  assert.match(INVOICE, /numberPending && !numberSeries && \(\s*<p className="mt-1 text-3xs text-ps-hint">Getting the next number…<\/p>/);
  assert.match(INVOICE, /finally \{\s*if \(!cancelled\) setNumberPending\(false\);/, "a failed request would leave it saying it is fetching");
});

test("the place-of-supply note is quiet until Issue or Send is pressed", () => {
  assert.match(INVOICE, /if \(action !== "draft"\) setIssueTried\(true\);/);
  assert.match(INVOICE, /\$\{issueTried \? "text-state-attention" : "text-ps-hint"\}/);
});
