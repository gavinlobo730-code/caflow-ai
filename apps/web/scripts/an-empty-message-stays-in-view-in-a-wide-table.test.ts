// AN EMPTY LIST'S MESSAGE STAYS IN VIEW IN A TABLE THAT SCROLLS (POST-B-280, 11-12-2026).
//
// A hand-built table wider than a phone scrolls in its own box (`a-hand-built-table-scrolls-in-its-own-box-on-a-phone.test.ts`).
// The row that says the list is empty spans every column, so its message was centred across the whole table and sat off to the
// right on a phone, out of view until somebody scrolled: the Recurring Journals tab showed it first, and every wide table with an
// empty message did the same.
//
// THE RULE, in two halves:
//   1. the phone style sheet makes the scrolling box a size container and keeps what is inside a lone spanning row (the body's only
//      row) as wide as the box's visible part, at its left edge;
//   2. that rule reaches an ELEMENT, so a row of one spanning cell carries its words in an element, never as bare text beside it: a
//      cell holding `No filed records.` as text is out of the rule's reach and stays where it was drawn.
// Rows of data, a total or a heading among other rows are not touched by the style rule; half 2 still asks them for an element,
// which costs nothing and keeps the rule one sentence.
//
//   node --experimental-strip-types --test scripts/an-empty-message-stays-in-view-in-a-wide-table.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

const WEB = path.resolve(import.meta.dirname, "..");

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) {
      if (e.name === "node_modules") continue;
      walk(rel, out);
    } else if (e.name.endsWith(".tsx") && !e.name.includes(".test.")) out.push(rel);
  }
  return out;
}

const tagOf = (n: ts.JsxElement | ts.JsxSelfClosingElement) =>
  (ts.isJsxElement(n) ? n.openingElement.tagName : n.tagName).getText();
const attrsOf = (n: ts.JsxElement | ts.JsxSelfClosingElement) =>
  (ts.isJsxElement(n) ? n.openingElement.attributes : n.attributes).properties;

/** The children that draw something: text that is not only white space, elements, and expressions that are not empty. */
function drawn(children: ts.NodeArray<ts.JsxChild>): ts.JsxChild[] {
  return children.filter((c) => {
    if (ts.isJsxText(c)) return c.getText().trim() !== "";
    if (ts.isJsxExpression(c)) return !!c.expression;
    return true;
  });
}

/** Whether an expression can only draw elements: a JSX element, or a condition, `&&` or bracketed expression whose drawn arms are. */
function drawsElements(e: ts.Expression): boolean {
  if (ts.isParenthesizedExpression(e)) return drawsElements(e.expression);
  if (ts.isJsxElement(e) || ts.isJsxSelfClosingElement(e) || ts.isJsxFragment(e)) return true;
  if (ts.isConditionalExpression(e)) return drawsElements(e.whenTrue) && drawsElements(e.whenFalse);
  if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) return drawsElements(e.right);
  if (e.kind === ts.SyntaxKind.NullKeyword) return true;
  return false;
}

/** Every `<tr>` whose one drawn child is a `<td>` with `colSpan`, and whose cell draws bare words: file:line and the cell's opening. */
function bareSpanningCells(): string[] {
  const found: string[] = [];
  for (const file of [...walk("app"), ...walk("components")]) {
    const src = fs.readFileSync(path.join(WEB, file), "utf8");
    if (!src.includes("colSpan")) continue;
    const sf = ts.createSourceFile(file, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const visit = (n: ts.Node) => {
      if (ts.isJsxElement(n) && tagOf(n) === "tr") {
        const kids = drawn(n.children);
        const cell = kids.length === 1 && ts.isJsxElement(kids[0]) && tagOf(kids[0]) === "td" ? kids[0] : null;
        if (cell && attrsOf(cell).some((a) => ts.isJsxAttribute(a) && a.name.getText() === "colSpan")) {
          const inner = drawn(cell.children);
          const ok = inner.length === 1 && (
            ts.isJsxElement(inner[0]) || ts.isJsxSelfClosingElement(inner[0]) || ts.isJsxFragment(inner[0])
            || (ts.isJsxExpression(inner[0]) && !!inner[0].expression && drawsElements(inner[0].expression)));
          if (inner.length > 0 && !ok) {
            const line = sf.getLineAndCharacterOfPosition(cell.getStart()).line + 1;
            found.push(`${file}:${line} ${cell.openingElement.getText().slice(0, 80)}`);
          }
        }
      }
      ts.forEachChild(n, visit);
    };
    visit(sf);
  }
  return found;
}

test("the phone style sheet keeps a lone spanning row's message in the visible part of a scrolling table", () => {
  const css = fs.readFileSync(path.join(WEB, "app/globals.css"), "utf8");
  const phone = css.slice(css.indexOf("@media screen and (max-width: 1023.98px)"));
  assert.ok(phone.length > 0, "the phone block of the style sheet is not found");
  assert.match(phone, /:is\(\.ps-table-scroll, \.overflow-hidden, \.overflow-x-auto\):has\(> table\) \{ container-type: inline-size; \}/,
    "the box a table scrolls in is not a size container, so nothing inside can be as wide as its visible part");
  assert.match(phone,
    /> table > tbody > tr:only-child > td\[colspan\]:only-child > \* \{\s*position: sticky; left: 0; max-width: calc\(100cqw - 2rem\);\s*\}/,
    "the lone spanning row's content is not kept at the box's left edge and within its visible width");
});

test("a row of one spanning cell carries its words in an element", () => {
  const bare = bareSpanningCells();
  assert.deepEqual(bare, [], "these rows span every column with bare words, which the phone rule cannot reach: put the words in a <div>");
});

test("the rule can fail", () => {
  // The scan is run over a cell written both ways, so a scan that has stopped seeing anything is caught.
  const probe = (jsx: string) => {
    const sf = ts.createSourceFile("p.tsx", `const x = <table><tbody>${jsx}</tbody></table>;`, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    let bad = false;
    const visit = (n: ts.Node) => {
      if (ts.isJsxElement(n) && tagOf(n) === "td") {
        const inner = drawn(n.children);
        bad = !(inner.length === 1 && (ts.isJsxElement(inner[0]) || (ts.isJsxExpression(inner[0]) && !!inner[0].expression && drawsElements(inner[0].expression))));
      }
      ts.forEachChild(n, visit);
    };
    visit(sf);
    return bad;
  };
  assert.equal(probe(`<tr><td colSpan={5}>No filed records.</td></tr>`), true);
  assert.equal(probe(`<tr><td colSpan={5}>No {category} filings.</td></tr>`), true);
  assert.equal(probe(`<tr><td colSpan={5}><div>No filed records.</div></td></tr>`), false);
  assert.equal(probe(`<tr><td colSpan={5}>{ok ? <span>Yes</span> : <span>No</span>}</td></tr>`), false);
});
