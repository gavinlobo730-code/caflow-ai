// POST-A-721 — FY 2024-25 charges capital gains at two rates, by the day of transfer. The screen sends how much of each
// gain arose before that day only when every gain entered has its box filled in; a blank box is never read as nil.
//
// Run with:
//   node --experimental-strip-types --test lib/tax/gainsSplitStated.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { splitIsStated } from "./gainsSplitStated.ts";
import { readScreen } from "../../scripts/screenParts.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..", "..");

test("no gain entered asks for no box", () => {
  assert.equal(splitIsStated([["", ""], ["0", ""], ["", ""]]), true);
});

test("a gain with a blank box is not stated", () => {
  assert.equal(splitIsStated([["2,00,000", ""], ["", ""], ["", ""]]), false);
  assert.equal(splitIsStated([["200000", "   "], ["", ""], ["", ""]]), false);
});

test("nil typed in the box is a statement", () => {
  assert.equal(splitIsStated([["200000", "0"], ["", ""], ["", ""]]), true);
});

test("every gain entered needs its own box", () => {
  assert.equal(splitIsStated([["200000", "50000"], ["3,00,000", ""], ["", ""]]), false);
  assert.equal(splitIsStated([["200000", "50000"], ["3,00,000", "1,00,000"], ["", ""]]), true);
});

test("the screen shows the boxes, checks them and sends them through the one helper", () => {
  const page = readScreen(join(WEB, "app/clients/[id]/tax/computation/page.tsx"));
  for (const use of ["...gainsSplit.boxes", "...gainsSplit.fields", "...gainsSplit.payload(toP)"]) {
    assert.ok(page.includes(use), `the computation screen no longer has ${use}`);
  }
  const helper = readFileSync(join(WEB, "lib/tax/gainsBeforeSplit.ts"), "utf8");
  // The boxes exist only for a year the server names a split day for, and the split is sent only when it is stated.
  assert.match(helper, /boxes: \(on \? \[/);
  assert.match(helper, /payload: \(toPaise: \(v: string\) => number\) => \(on && stated \? \{/);
  assert.match(helper, /capital_gains_split_on/);
});
