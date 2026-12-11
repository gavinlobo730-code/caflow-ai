// A box never pokes out of its card on a phone or a tablet (the owner's phone check, 11-12-2026 IST): Tax Computation's
// "Presumptive scheme" choice, in a row beside its label, ran past the right edge of its card on an iPhone. Two halves:
//   1. globals.css lets a box below a laptop's width shrink to its row and never be wider than its container, as the weakest
//      rule there is (`:where`), outside tables, and only below 1024px, so a laptop is unchanged;
//   2. the row that showed it wraps, so its choice drops under the label instead of shrinking to a few letters.
//
//   node --experimental-strip-types --test scripts/a-box-never-pokes-out-of-its-card.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const css = readFileSync(join(WEB, "app/globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

function blocksBelow(width: string): string[] {
  const out: string[] = [];
  const re = new RegExp(`@media screen and \\(max-width: ${width.replace(".", "\\.")}\\) \\{`, "g");
  for (const m of css.matchAll(re)) {
    let depth = 0;
    let i = m.index! + m[0].length - 1;
    const start = i;
    for (; i < css.length; i++) {
      if (css[i] === "{") depth++;
      else if (css[i] === "}" && --depth === 0) break;
    }
    out.push(css.slice(start, i + 1));
  }
  return out;
}

test("below a laptop's width a box may shrink to its row and is never wider than its container", () => {
  const rule = blocksBelow("1023.98px").find((b) => /min-width:\s*0/.test(b) && /max-width:\s*100%/.test(b));
  assert.ok(rule, "no narrow-screen rule lets a box shrink and caps it at its container");
  assert.match(rule!, /:where\(input[^)]*\)?[^{]*select, textarea\)/, "the rule does not reach every kind of box");
  assert.match(rule!, /:not\(:where\(table \*\)\)/, "a box in a table (a line grid) would be squeezed");
  assert.match(rule!, /^\{\s*:where\(/, "the rule is not the weakest there is, so a width set on purpose would lose");
});

test("a laptop sees none of it: no such rule outside the narrow-screen block", () => {
  const outside = css.replace(/@media screen and \(max-width: 1023\.98px\) \{[\s\S]*?\n\}/g, "");
  assert.doesNotMatch(outside, /:where\(input:not\(\[type="checkbox"\]\)[^{]*\{\s*min-width:\s*0/);
});

test("the row that showed it wraps, and its choice may shrink", () => {
  const page = readFileSync(join(WEB, "app/clients/[id]/tax/computation/page.tsx"), "utf8");
  const i = page.indexOf('aria-label="Presumptive scheme"');
  assert.ok(i > 0, "the Presumptive scheme choice moved; point this test at it");
  const row = page.slice(page.lastIndexOf("<div", page.lastIndexOf("<label", i)), i + 400);
  assert.match(row, /className="flex flex-wrap/, "the label and the choice do not wrap");
  assert.match(row, /min-w-0 max-w-full/, "the choice cannot shrink");
});
