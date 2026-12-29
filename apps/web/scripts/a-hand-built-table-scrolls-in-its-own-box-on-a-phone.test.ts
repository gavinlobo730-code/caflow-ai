// A HAND-BUILT TABLE SCROLLS IN ITS OWN BOX ON A PHONE (POST-B-280, 10-12-2026).
//
// A `<table>` written by hand, rather than the shared list (which is one card per row on a phone), is as wide
// as its columns. Where nothing around it scrolls, a table wider than a phone pushes the WHOLE PAGE sideways:
// the menu bar, the heading and every other box move with it. The phone walks did not see it, because they
// photographed most screens with no rows in them; Risk Intelligence's loan table went 90 pixels past a
// 360-pixel phone the moment two loans were listed, and a scan then found 88 tables of the same shape.
//
// The rule, judged on the parsed screen and not on a spelling of it: every `<table>` in `app/` and
// `components/` is a card list on a phone (`ps-cards`), or sits straight inside a box that clips (the phone
// style sheet turns that box into a sideways scroll, `.overflow-hidden:has(> table)`), or has a box around it,
// in the same component, that scrolls sideways: `ps-table-scroll` (below 1024 pixels only, so a laptop draws
// what it drew), or a box that scrolls at every width (`overflow-x-auto`, `overflow-auto`, or `overflow-y-auto`,
// which scrolls the other way too). A class behind a responsive prefix (`md:overflow-x-auto`) does not count,
// because it does not scroll on the phone. A class held in a same-file `const` is read through the name.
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

const SCROLLS = /(?:^|[\s"'`{])(?:ps-table-scroll|overflow-(?:x-|y-)?(?:auto|scroll))(?=[\s"'`}]|$)/;
const CLIPS = /(?:^|[\s"'`{])overflow-hidden(?=[\s"'`}]|$)/;

function tagOf(n: ts.JsxElement | ts.JsxSelfClosingElement): string {
  return (ts.isJsxElement(n) ? n.openingElement.tagName : n.tagName).getText();
}

/** The className of an element as source text, reading a bare identifier through a same-file string `const`. */
function classOf(n: ts.JsxElement | ts.JsxSelfClosingElement, consts: Map<string, string>): string {
  const attrs = (ts.isJsxElement(n) ? n.openingElement : n).attributes.properties;
  let text = "";
  for (const a of attrs) {
    if (!ts.isJsxAttribute(a) || a.name.getText() !== "className" || !a.initializer) continue;
    const init = a.initializer;
    if (ts.isJsxExpression(init) && init.expression && ts.isIdentifier(init.expression)) {
      text += ` ${consts.get(init.expression.text) ?? ""}`;
    } else text += ` ${init.getText()}`;
  }
  return text;
}

type Found = { file: string; line: number; why: string | null };

function tablesIn(file: string, src = fs.readFileSync(path.join(WEB, file), "utf8")): Found[] {
  const sf = ts.createSourceFile(file, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const consts = new Map<string, string>();
  const found: Found[] = [];
  const collect = (n: ts.Node) => {
    if (ts.isVariableDeclaration(n) && ts.isIdentifier(n.name) && n.initializer
      && (ts.isStringLiteral(n.initializer) || ts.isNoSubstitutionTemplateLiteral(n.initializer))) {
      consts.set(n.name.text, `"${n.initializer.text}"`);
    }
    ts.forEachChild(n, collect);
  };
  collect(sf);
  const visit = (n: ts.Node) => {
    if ((ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n)) && tagOf(n) === "table") {
      let why: string | null = /\bps-cards\b/.test(classOf(n, consts)) ? "a card list on a phone" : null;
      let p: ts.Node | undefined = n.parent;
      let first = true;
      while (!why && p && !ts.isFunctionLike(p)) {
        if (ts.isJsxElement(p)) {
          const c = classOf(p, consts);
          if (SCROLLS.test(c)) why = "a box around it scrolls";
          else if (first && CLIPS.test(c)) why = "straight inside a box that clips";
          first = false;
        }
        p = p.parent;
      }
      found.push({ file, line: sf.getLineAndCharacterOfPosition(n.getStart()).line + 1, why });
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return found;
}

const FILES = [...walk("app"), ...walk("components")];
const TABLES = FILES.flatMap((f) => tablesIn(f));

test("the scan finds the product's tables, so the rule below judges something", () => {
  assert.ok(TABLES.length >= 300, `only ${TABLES.length} tables were found`);
});

test("every hand-built table is a card list, sits in a box that clips, or has a box around it that scrolls", () => {
  const bare = TABLES.filter((t) => !t.why).map((t) => `${t.file}:${t.line}`);
  assert.deepEqual(bare, [],
    "a table with nothing around it that scrolls pushes the whole page sideways on a phone. Wrap it in " +
    '<div className="ps-table-scroll"> (a plain block on a laptop) or make it a card list (ps-cards).');
});

test("the rule reads what it says it reads", () => {
  const judge = (body: string) => tablesIn("x.tsx", `const W = "rounded overflow-hidden";\nconst A = () => ${body};`)[0]?.why ?? null;
  assert.equal(judge('<div className="ps-table-scroll"><table></table></div>'), "a box around it scrolls");
  assert.equal(judge('<div className="p-4"><div className="overflow-x-auto"><p>x</p><table></table></div></div>'), "a box around it scrolls");
  assert.equal(judge('<div className="rounded overflow-hidden"><table></table></div>'), "straight inside a box that clips");
  assert.equal(judge("<div className={W}><table></table></div>"), "straight inside a box that clips");
  assert.equal(judge('<table className="w-full ps-cards"></table>'), "a card list on a phone");
  // A box that clips two levels up cuts the columns off; it does not scroll them.
  assert.equal(judge('<div className="overflow-hidden"><div><table></table></div></div>'), null);
  // A responsive prefix scrolls only above the phone.
  assert.equal(judge('<div className="md:overflow-x-auto"><table></table></div>'), null);
  assert.equal(judge('<div className="space-y-4"><table></table></div>'), null);
});

test("the box scrolls below 1024 pixels on a screen only, so a laptop and a printed page draw what they drew", () => {
  const css = fs.readFileSync(path.join(WEB, "app/globals.css"), "utf8");
  const at = css.indexOf(".ps-table-scroll {");
  assert.ok(at > 0, "the style sheet holds no .ps-table-scroll rule");
  const block = css.lastIndexOf("@media", at);
  assert.equal(css.slice(block, css.indexOf("{", block)).trim(), "@media screen and (max-width: 1023.98px)");
  assert.match(css.slice(at, css.indexOf("}", at) + 1), /^\.ps-table-scroll \{ overflow-x: auto; \}$/);
  assert.equal(css.split(".ps-table-scroll {").length, 2, "the rule is written once");
});

// A table in a box that scrolls still pushed the page sideways where a cell held words for a screen reader only: `sr-only` is absolute, and what is absolute is clipped by the box it is
// PLACED in, which was `<main>` (POST-B-102 found it on 29-12-2026: 464 pixels on a 390-pixel phone; 26 tables had the shape). The browser drive measures it in
// `gst-deducted/on-a-phone-the-month-is-as-wide-as-the-phone`.
test("words kept for a screen reader are placed in their own cell, with no weight over a sticky one", () => {
  const css = fs.readFileSync(path.join(WEB, "app/globals.css"), "utf8");
  const rule = ":where(th:has(.sr-only), td:has(.sr-only)) { position: relative; }";
  assert.equal(css.split(rule).length, 2, "the style sheet does not hold the rule, or holds it twice");
  assert.equal((css.slice(0, css.indexOf(rule)).match(/@media[^{]*\{/g) ?? []).length, 0, "the rule is inside a width: a wide table on a laptop needs it as much");
});
