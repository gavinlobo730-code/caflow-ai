// A figure tile is design E1d's, and a tab strip's track shows against the page (POST-A-679).
//
// Run with:
//   node --experimental-strip-types --test components/ui/figure-tile.test.ts
//
// WHAT IS HELD
//   1. The shared tile draws a white card, the label in the label grey, the figure in the one dark ink, and a 4-pixel bar in
//      the colour of its tone, hidden from a screen reader because the label already says what the figure is; a tile with no
//      tone has no bar.
//   2. The sales and purchase screens' figure tiles are that tile: the sales SummaryCard renders it, the purchase strip names it
//      three times, and neither file still draws a tile's label at 10 pixels.
//   3. A segmented tab strip's track is `bg-ps-muted`. It used to be `bg-ps-bg`, the page's own colour, so on eight client
//      screens the track the design draws was invisible and the chosen tab floated on nothing.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import ts from "typescript";
import { renderToStaticMarkup } from "react-dom/server";
import React from "react";
import { stripComments } from "../../scripts/stripComments.ts";

const WEB = path.resolve(import.meta.dirname, "../..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
let dir = "";
let FigureTile: (p: Record<string, unknown>) => React.ReactElement;

before(async () => {
  dir = fs.mkdtempSync(path.join(WEB, ".figure-tile-test-"));
  const utils = JSON.stringify(pathToFileURL(path.join(WEB, "lib/utils.ts")).href);
  const js = ts.transpileModule(read("components/ui/figure-tile.tsx"), {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText.split(JSON.stringify("@/lib/utils")).join(utils);
  fs.writeFileSync(path.join(dir, "figure-tile.mjs"), js);
  ({ FigureTile } = await import(pathToFileURL(path.join(dir, "figure-tile.mjs")).href));
});

after(() => { if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const html = (props: Record<string, unknown>) => renderToStaticMarkup(React.createElement(FigureTile, props));

test("the tile is white, its figure is in the one ink, and its tone is a bar hidden from a screen reader", () => {
  const out = html({ label: "Outstanding", value: "₹3,15,800.00", tone: "attention" });
  const card = out.match(/^<div class="([^"]*)"/)?.[1] ?? "";
  for (const cls of ["bg-white", "rounded-xl", "border-ps-border"]) assert.ok(card.split(" ").includes(cls), `the card carries ${cls}`);
  assert.match(out, /<p class="text-xs text-ps-label">Outstanding<\/p>/);
  assert.match(out, /<p class="[^"]*\btext-ps-ink\b[^"]*">₹3,15,800.00<\/p>/);
  assert.match(out, /<span aria-hidden="true" data-tone="attention" class="[^"]*\bbg-state-attention\b[^"]*"><\/span>/);
  // The figure is never coloured by its tone: the colour is on the bar alone.
  assert.doesNotMatch(out, /text-state-attention/);
});

test("each tone names its own state colour, and a tile with no tone has no bar", () => {
  for (const [tone, cls] of [["working", "bg-state-working"], ["ready", "bg-state-ready"], ["problem", "bg-state-problem"]]) {
    assert.match(html({ label: "x", value: "1", tone }), new RegExp(`data-tone="${tone}" class="[^"]*\\b${cls}\\b`));
  }
  assert.doesNotMatch(html({ label: "Bills", value: 4 }), /<span/);
});

test("the sales and purchase screens draw their figure tiles with the shared tile", () => {
  const sales = stripComments(read("app/clients/[id]/sales/page.tsx"));
  const card = sales.slice(sales.indexOf("function SummaryCard("));
  assert.match(card.slice(0, 800), /return <FigureTile label=\{label\} value=\{value\} tone=\{tone\[color\]\} \/>;/);
  const purchases = stripComments(read("app/clients/[id]/purchases/page.tsx"));
  assert.equal((purchases.match(/<FigureTile\b/g) ?? []).length, 3);
  assert.match(purchases, /label="Outstanding Payable \(Selected Period\)"[^>]*tone="attention"/);
  for (const [rel, src] of [["sales", card.slice(0, 800)], ["purchases", purchases]] as const) {
    assert.doesNotMatch(src, /text-3xs text-ps-label mb-1/, `${rel}: a figure tile's label is no longer drawn at 10 pixels`);
  }
});

test("a segmented tab strip's track is the muted grey, never the page's own colour", () => {
  const offenders: string[] = [];
  const walk = (d: string) => {
    for (const e of fs.readdirSync(path.join(WEB, d), { withFileTypes: true })) {
      const rel = path.join(d, e.name);
      if (e.isDirectory()) { if (e.name !== "node_modules" && !e.name.startsWith(".")) walk(rel); continue; }
      if (!/\.tsx$/.test(e.name) || /\.test\./.test(e.name)) continue;
      const src = stripComments(read(rel));
      for (const m of src.matchAll(/className="([^"]*)"/g)) {
        const cls = m[1];
        if (/(?<![-\w:])bg-ps-bg(?![-\w/])/.test(cls) && /\brounded-(md|lg|xl)\b/.test(cls) && /(?<![-\w])p-1(?![-\w.])/.test(cls) && /\bgap-(0\.5|1)\b/.test(cls)) {
          offenders.push(`${rel}  ${cls}`);
        }
      }
    }
  };
  for (const root of ["app", "components"]) walk(root);
  assert.deepEqual(offenders, [], `A tab track takes bg-ps-muted; bg-ps-bg is the page and hides it:\n  ${offenders.join("\n  ")}`);
  const sales = read("app/clients/[id]/sales/page.tsx");
  assert.match(sales, /className="flex gap-0\.5 bg-ps-muted rounded-lg p-1 w-fit"/);
});
