/** The reverse-charge bills that need the client's own invoice are listed with the days left, and the document is dated the day it is issued (POST-B-109).
 *  Every word about the thirty days is the server's: a screen that counted them, or named the rule, would be a second place for it to be wrong. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
const code = (rel: string) => read(rel).replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "$1");

const LIST = "components/purchases/SelfInvoicesToIssue.tsx";
const PANEL = "components/purchases/RcmDocumentPanel.tsx";

test("neither screen counts the days or names the rule", () => {
  for (const rel of [LIST, PANEL]) {
    assert.doesNotMatch(code(rel), /47A|\b30\b|86400|getTime\(\)/, rel);
  }
  assert.match(code(LIST), /\{r\.says\}/);
  assert.match(code(PANEL), /preview\.clock\.says/);
});

test("the day standing in for the day of receipt is said on both", () => {
  assert.match(code(LIST), /r\.stands_in && /);
  assert.match(code(PANEL), /preview\.clock\.stands_in/);
});

test("a failed read of the list is said, because an empty one means none", () => {
  assert.match(code(LIST), /if \(failed\) \{\s*return <p role="alert"/);
});

test("the date of issue is asked and sent", () => {
  assert.match(code(PANEL), /document_date: issuedOn \|\| undefined/);
  assert.match(code(PANEL), /if \(dates\.first\) \{ dateRefusal\.refuse\(\); return; \}/);
});

test("the list is read again after a document is issued and a bill is received or cancelled", () => {
  const page = code("app/clients/[id]/purchases/page.tsx");
  assert.equal(page.match(/setSelfInvoiceRound\(\(n\) => n \+ 1\)/g)?.length, 3);
});

test("the monthly return shows the bills whose credit has no paper, on both of its screens", () => {
  for (const rel of ["app/gst/gstr3b/page.tsx", "components/gst/GstWorkspace.tsx"]) assert.match(code(rel), /papersBehindTheCredit=\{/, rel);
  assert.match(code("components/gst/Gstr3bFindings.tsx"), /<Gstr3bPapersBehindTheCredit papers=\{papersBehindTheCredit\} \/>/);
});
