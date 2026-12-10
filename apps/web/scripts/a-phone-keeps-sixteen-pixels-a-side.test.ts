// A phone gives a page's side padding back to its content, and a screen's name is set in E1d's type (POST-A-679, POST-B-280).
//
// Run with:
//   node --experimental-strip-types --test scripts/a-phone-keeps-sixteen-pixels-a-side.test.ts
//
// WHAT IS HELD
//   1. No class string pads by 24 pixels (`p-6`, `px-6`) below 640 pixels. On a 360-pixel phone two 24-pixel margins took 48
//      of the 360, and a card inside a padded page took 48 more; design E1d keeps 16 a side on a phone. Every one is
//      `p-4 sm:p-6` or `px-4 sm:px-6`, so from 640 pixels up (a tablet and a laptop) nothing moved.
//   2. The page frame pads that way too, and a screen's name is 24 pixels in bold with its breadcrumb in the label grey.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = path.resolve(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");

/** A class string that pads by 24 pixels at every width, with no `sm:` padding of its own. */
export function padsTwentyFourOnAPhone(cls: string): boolean {
  const t = cls.split(/\s+/);
  if (t.some((x) => /^sm:px?-\d/.test(x))) return false;
  return t.includes("p-6") || t.includes("px-6");
}

test("no class string pads by 24 pixels on a phone", () => {
  const found: string[] = [];
  let n = 0;
  const walk = (d: string) => {
    for (const e of fs.readdirSync(path.join(WEB, d), { withFileTypes: true })) {
      const rel = path.join(d, e.name);
      if (e.isDirectory()) { if (e.name !== "node_modules" && !e.name.startsWith(".")) walk(rel); continue; }
      if (!e.name.endsWith(".tsx") || e.name.includes(".test.")) continue;
      for (const m of stripComments(read(rel)).matchAll(/className="([^"]*)"/g)) {
        if (/(^|\s)sm:px?-6(\s|$)/.test(m[1])) n++;
        if (padsTwentyFourOnAPhone(m[1])) found.push(`${rel}: ${m[1]}`);
      }
    }
  };
  walk("app"); walk("components");
  assert.ok(n > 200, `the scan reads the product's padded pages and cards (${n})`);
  assert.deepEqual(found, [], `Pad a phone by 16 pixels a side: p-4 sm:p-6, px-4 sm:px-6:\n  ${found.join("\n  ")}`);
});

test("the rule tells a phone-padded class from one that is not (synthetic)", () => {
  assert.equal(padsTwentyFourOnAPhone("p-6 max-w-3xl mx-auto"), true);
  assert.equal(padsTwentyFourOnAPhone("px-6 py-4"), true);
  assert.equal(padsTwentyFourOnAPhone("p-4 sm:p-6 max-w-3xl mx-auto"), false);
  assert.equal(padsTwentyFourOnAPhone("md:p-6 p-3"), false);
});

test("the page frame pads a phone by 16, and a screen's name is 24 pixels bold over a label-grey breadcrumb", () => {
  assert.match(read("components/ui/page-frame.tsx"), /cn\("mx-auto w-full p-4 sm:p-6", WIDTH\[width\], className\)/);
  const header = stripComments(read("components/ui/page-header.tsx"));
  assert.match(header, /const TITLE_CLASS = "text-xl font-bold tracking-tight text-ps-ink sm:text-2xl";/);
  assert.match(header, /aria-label="Breadcrumb" className="[^"]*\btext-ps-label\b/);
  assert.doesNotMatch(header, /text-ps-hint/, "the breadcrumb and the back link are read, so they take the label grey");
});
