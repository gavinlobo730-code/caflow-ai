// The GSTR-2B screen asks for the portal file and nothing else. Run with:
//   node --experimental-strip-types --test scripts/the-2b-reconciliation-reads-the-books.test.ts
//
// WHY THIS EXISTS
//     The tab's own placeholder said "Paste GSTR-2B JSON here (include
//     book_invoices array for reconciliation)". The BOOKS side came out of the
//     same pasted JSON, and the endpoint looked for `data.docDetails[]` keyed
//     on `sgstin` — a shape the portal never produces. So a CA who pasted a
//     genuine download got "Matched 0, Mismatched 0, Missing 0": a clean
//     result from comparing nothing against nothing.
//
//     Asking a screen to supply the purchase register it is reconciling is
//     asking it to supply the answer.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { gstWorkspaceSource } from "./gstWorkspaceFiles.ts";

const ROOT = path.join(import.meta.dirname, "..");
const GST_TAB = "components/gst/GstWorkspace.tsx";
const BUCKETS = "lib/gst/recon2bBuckets.ts";
const PURCHASES = "app/clients/[id]/purchases/page.tsx";
const OLD_SCREEN = "app/gst/reconciliation/page.tsx";

function code(rel: string): string {
  // The GST screen is five files since POST-A-133; a rule about it reads all five.
  return (rel === "components/gst/GstWorkspace.tsx" ? gstWorkspaceSource(ROOT) : fs.readFileSync(path.join(ROOT, rel), "utf8"))
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

test("the screen no longer asks the CA to paste their own purchase register", () => {
  const src = code(GST_TAB);
  assert.doesNotMatch(src, /book_invoices/,
    "the books are read server-side from purchase_bills; a screen that supplies " +
    "them is a screen that supplies the answer");
  assert.match(src, /downloaded from the portal/,
    "and the placeholder must say what to paste");
});

test("the result that comes back is the real one, and it reloads", () => {
  const src = code(GST_TAB);
  assert.match(src, /gstr2b\/reconciliation\?client_id=/,
    "the persisted answer must be read back — the reconciliation this replaces " +
    "started from zero every time it was reopened");
  assert.match(src, /itc_at_risk_paise/,
    '"Matched 12" is not an answer to "how much credit may I take this month"');
  assert.match(src, /defaulters/,
    "and the CA needs the list of suppliers to chase");
});

test("a parse that failed is not shown as a clean reconciliation", () => {
  const src = code(GST_TAB);
  assert.match(src, /!result\.persisted/,
    "a result of zero from a file that would not read must say so");
  assert.match(src, /result\.problems/,
    "and name what was wrong with it");
});

test("the four buckets are four, and each says which party to chase", () => {
  // The buckets and their words live in one map (PRE-A-001), so the buttons and
  // the "last reconciled" line say the same thing; the rule is that the map holds
  // the four and the screen renders from it.
  const map = code(BUCKETS);
  for (const s of ["matched", "amount_mismatch", "missing_in_2b", "missing_in_books"]) {
    assert.match(map, new RegExp(s), `${s} must be its own bucket`);
  }
  assert.match(map, /Chase the SUPPLIER/);
  assert.match(map, /Chase the DOCUMENT/);
  const src = code(GST_TAB);
  assert.match(src, /from "@\/lib\/gst\/recon2bBuckets"/);
  assert.match(src, /RECON_2B_BUCKETS\.map\(/, "the buttons are drawn from the map");
});

test("the Purchases tab can say whether a bill's supplier filed it", () => {
  // PUR-11's other half: there was no way to see, from the Purchases tab, that
  // a specific bill was unmatched.
  const src = code(PURCHASES);
  assert.match(src, /from\("gstr2a_records"\)/,
    "the tab has to read the persisted reconciliation");
  assert.match(src, /key: "gstr2b", header: "GSTR-2B"/,
    "and show it as a column");
  assert.match(src, /function recon2BLabel/,
    "with one label function, so the column and the filter cannot disagree");
});

test('"not reconciled" and "supplier has not filed" are different words', () => {
  // A bill the supplier did not file has NO 2B document, so it has no row —
  // the absence IS the finding, but only once somebody reconciled the period.
  // Before that the same absence means nobody checked, and telling a CA a
  // supplier defaulted on that basis is a phone call that costs them their
  // credibility.
  const src = code(PURCHASES);
  assert.match(src, /reconciledPeriods/,
    "the tab must know WHICH periods were reconciled to tell the two apart");
  assert.match(src, /supplier has not filed/);
  assert.match(src, /not reconciled/);
});

test("the browser-side reconciliation is gone, and nothing links to it", () => {
  // Two screens doing one job drift, and this one saved NOTHING: it matched two
  // uploaded files in the browser and forgot the answer on refresh. It carried a
  // banner disowning itself, which is a warning label rather than a fix — a CA
  // could still lose an evening's reconciliation to a reload. Deleted on the
  // owner's decision of 11 September 2026.
  //
  // The real one is on the client's GST tab and writes gstr2a_records, which is
  // why it is per-client: the firm-level GST page cannot know whose books to
  // reconcile, so the link is removed rather than repointed.
  assert.equal(fs.existsSync(path.join(ROOT, OLD_SCREEN)), false,
    `${OLD_SCREEN} was deleted; a reappearance is a second implementation`);
  assert.doesNotMatch(code("app/gst/page.tsx"), /gst\/reconciliation/,
    "and no screen may link to a route that no longer exists");
});
