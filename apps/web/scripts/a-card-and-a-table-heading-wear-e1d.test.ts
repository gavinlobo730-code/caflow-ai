// A card and a table's heading wear design E1d (POST-A-679, the owner's choice of 10-12-2026, IST).
//
// Run with:
//   node --experimental-strip-types --test scripts/a-card-and-a-table-heading-wear-e1d.test.ts
//
// WHAT IS HELD
//   1. Every table's heading row sits on a band: the <thead> or its first <tr> names a background. About two hundred hand-made
//      tables had none, so their headings floated over the first row; E1d draws a light band (bg-ps-bg) under them.
//   2. No table heading is drawn in the hint grey. A heading names its column and is read on every row, so it takes the label
//      grey (#475569, 7.6:1 on the band) and not the hint (#64748B), which E1d keeps for hints.
//   3. A white card (a div or section with a rounded-xl border in the border grey on white) carries a shadow. E1d lifts a card
//      off the light page with a soft one; a menu, a sticky or fixed layer and a hover state are not cards and are left out.
//   4. The shared Card is rounded-xl, as every hand-made card already was.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = path.resolve(import.meta.dirname, "..");

function sources(): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  const walk = (d: string) => {
    for (const e of fs.readdirSync(path.join(WEB, d), { withFileTypes: true })) {
      const rel = path.join(d, e.name);
      if (e.isDirectory()) { if (e.name !== "node_modules" && !e.name.startsWith(".")) walk(rel); continue; }
      if (e.name.endsWith(".tsx") && !e.name.includes(".test.")) out.push([rel, stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"))]);
    }
  };
  walk("app"); walk("components");
  return out;
}
const SRC = sources();

/** Every `<thead … </thead>` block of a source. */
function theadBlocks(src: string): string[] {
  const out: string[] = [];
  for (const m of src.matchAll(/<thead\b/g)) {
    const end = src.indexOf("</thead>", m.index);
    if (end > 0) out.push(src.slice(m.index, end));
  }
  return out;
}
const BG = /(?<![-\w:])bg-[\w-]+/;

export function headingHasBand(block: string): boolean {
  const thead = block.slice(0, block.indexOf(">") + 1);
  const tr = block.match(/<tr\b[^>]*>/)?.[0] ?? "";
  return BG.test(thead) || BG.test(tr);
}

export function isCard(cls: string): boolean {
  const c = cls.split(/\s+/);
  return c.includes("rounded-xl") && c.includes("bg-white") && c.includes("border") && c.includes("border-ps-border")
    && !c.some((x) => /^(absolute|fixed|sticky|z-|hover:)/.test(x));
}

test("every table's heading row sits on a band", () => {
  const bare: string[] = [];
  let n = 0;
  for (const [rel, src] of SRC) for (const b of theadBlocks(src)) { n++; if (!headingHasBand(b)) bare.push(`${rel}: ${b.slice(0, 90).replace(/\s+/g, " ")}`); }
  assert.ok(n > 250, `the scan reads the product's table headings (${n})`);
  assert.deepEqual(bare, [], `A table heading takes the light band (bg-ps-bg) on its <thead> or first <tr>:\n  ${bare.join("\n  ")}`);
});

test("no table heading is drawn in the hint grey", () => {
  const hint: string[] = [];
  for (const [rel, src] of SRC) for (const b of theadBlocks(src)) if (/(?<![-\w:])text-ps-hint(?![-\w/])/.test(b)) hint.push(rel);
  assert.deepEqual([...new Set(hint)], [], "a heading names its column and takes text-ps-label");
});

test("a white card carries a soft shadow", () => {
  const flat: string[] = [];
  let n = 0;
  for (const [rel, src] of SRC) {
    for (const m of src.matchAll(/<(?:div|section)\b[^>]*?className="([^"]*)"/g)) {
      if (!isCard(m[1])) continue;
      n++;
      if (!m[1].split(/\s+/).some((x) => x.startsWith("shadow"))) flat.push(`${rel}: ${m[1]}`);
    }
  }
  assert.ok(n > 300, `the scan reads the product's white cards (${n})`);
  assert.deepEqual(flat, [], `A white card takes shadow-sm:\n  ${flat.join("\n  ")}`);
});

test("the rules tell a bare heading, a hint heading and a flat card apart (synthetic)", () => {
  assert.equal(headingHasBand(`<thead>\n<tr className="border-b text-ps-label">`), false);
  assert.equal(headingHasBand(`<thead>\n<tr className="border-b text-ps-label bg-ps-bg">`), true);
  assert.equal(headingHasBand(`<thead className="bg-ps-muted">\n<tr>`), true);
  assert.equal(isCard("rounded-xl border border-ps-border bg-white p-4"), true);
  assert.equal(isCard("absolute right-0 rounded-xl border border-ps-border bg-white shadow-lg"), false);
});

test("the shared Card is rounded-xl", () => {
  const card = fs.readFileSync(path.join(WEB, "components/ui/card.tsx"), "utf8");
  assert.match(card, /cn\("rounded-xl border bg-card text-card-foreground shadow-sm", className\)/);
});
