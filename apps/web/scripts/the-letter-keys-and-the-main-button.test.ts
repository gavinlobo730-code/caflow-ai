/**
 * CTRL+ENTER PRESSES A BUTTON NOBODY IS POINTING AT, SO WHICH BUTTON THAT MAY BE IS A RULE (POST-A-139).
 *
 * `mainAction()` marks the main button of a form where an entry is typed: Save, Post, Record, Add, Create. A button that files a return, approves, sends, releases, finalises, reverses,
 * cancels or deletes is never one, because each of those is a decision this product asks for by itself (CLAUDE.md: never auto-submit, an explicit click for each return), and a hand
 * that finishes a line with Ctrl+Enter is not making one. The forms the "n" key opens are held to have a marked button, so the help's line about it is true of them.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { NEW_IN_CLIENT } from "../lib/keys/chords.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const files = (dir: string): string[] => readdirSync(dir).flatMap((n) => {
  const at = join(dir, n);
  return statSync(at).isDirectory() ? files(at) : at.endsWith(".tsx") ? [at] : [];
});

interface Marked { file: string; tag: string; words: string }

/** Every element that carries `{...mainAction()}`, with the words written in it (each branch of a choice too). */
function marked(path: string, src: string): Marked[] {
  const tree = ts.createSourceFile(path, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const out: Marked[] = [];
  const said = (n: ts.Node): string[] => ts.isJsxText(n) || ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)
    ? [n.text.trim()] : ts.isJsxOpeningElement(n) || ts.isJsxClosingElement(n) || ts.isJsxSelfClosingElement(n) ? [] : n.getChildren().flatMap(said);
  const walk = (n: ts.Node) => {
    if (ts.isJsxElement(n)) {
      const spread = n.openingElement.attributes.properties.some((p) => ts.isJsxSpreadAttribute(p) && p.expression.getText().includes("mainAction("));
      if (spread) out.push({ file: relative(WEB, path), tag: n.openingElement.tagName.getText(), words: n.children.flatMap(said).filter(Boolean).join(" | ") });
    }
    ts.forEachChild(n, walk);
  };
  walk(tree);
  return out;
}

const all = [...files(join(WEB, "app")), ...files(join(WEB, "components"))].flatMap((f) => { const src = readFileSync(f, "utf8"); return src.includes("mainAction(") ? marked(f, src) : []; });

const ENTRY = /\b(Save|Post|Record|Add|Create|Update)\b/;
const DECISION = /\b(Fil(e|ed|ing)|Approve|Submit|Send|Release|Finali[sz]e|Lock|Reverse|Cancel|Delete|Remove|Void|Pay|Disburse|Confirm|Sign)\b/i;

test("a marked button saves, posts or records an entry, and is never one that decides something", () => {
  assert.ok(all.length >= 25, `only ${all.length} marked buttons seen: the scan has stopped seeing them`);
  for (const b of all) {
    assert.match(b.tag, /^(Button|button)$/, `${b.file}: ${b.tag}`);
    assert.match(b.words, ENTRY, `${b.file}: "${b.words}"`);
    assert.doesNotMatch(b.words, DECISION, `${b.file}: "${b.words}" decides something: Ctrl+Enter may not press it`);
  }
});

test("the scan sees a marked button that files a return", () => {
  const found = marked("x.tsx", 'const a = <Button {...mainAction()} onClick={f}>{busy ? "Filing…" : "File GSTR-1"}</Button>;');
  assert.equal(found.length, 1);
  assert.match(found[0].words, DECISION);
});

test("each form the n key opens inside a client has a main button", () => {
  const FORM: Record<string, string> = {
    "Sales invoice": "components/invoices/InvoiceEditor.tsx", "Purchase bill": "components/purchases/PurchaseBillEditor.tsx", "Receipt from a customer": "components/sales/SalesReceipts.tsx",
    "Payment to a supplier": "components/purchases/PurchasePayments.tsx", "Journal entry": "components/journal/JournalEditor.tsx",
    "Credit note to a customer": "components/sales/SalesCreditNoteEditor.tsx", "Debit note to a supplier": "components/purchases/DebitNoteEditor.tsx",
  };
  assert.deepEqual(Object.keys(FORM).sort(), NEW_IN_CLIENT.map((p) => p.label).sort());
  for (const [label, file] of Object.entries(FORM)) assert.ok(all.some((b) => b.file === file), `${label}: ${file} has no marked button`);
});

test("the two forms with no address of their own are opened by the address the keys use", () => {
  for (const p of NEW_IN_CLIENT.filter((x) => x.path.includes("new=1"))) {
    const file = p.path.startsWith("sales") ? "components/sales/SalesReceipts.tsx" : "components/purchases/PurchasePayments.tsx";
    assert.match(readFileSync(join(WEB, file), "utf8"), /useAsksForNew\(/, `${p.label}: ${file} does not hear new=1`);
  }
});
