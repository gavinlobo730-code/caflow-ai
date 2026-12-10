import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { TAB_IN_VIEW_BELOW_PX, tabScrollLeft } from "./tabInView.ts";

const PHONE = { scrollLeft: 0, clientWidth: 390, scrollWidth: 1205 };

test("a tab already in view leaves the strip where it is", () => {
  assert.equal(tabScrollLeft({ left: 120, width: 80 }, PHONE), 0);
  assert.equal(tabScrollLeft({ left: 500, width: 80 }, { ...PHONE, scrollLeft: 300 }), 300);
});

test("a tab past the right edge brings the strip just far enough to show it and a little beyond", () => {
  // Trial Balance at 360..460 on a 390-pixel strip: its right edge plus the margin, less the strip's width.
  assert.equal(tabScrollLeft({ left: 360, width: 100 }, PHONE), 360 + 100 + 24 - 390);
});

test("a tab off to the left brings the strip back to it", () => {
  assert.equal(tabScrollLeft({ left: 100, width: 80 }, { ...PHONE, scrollLeft: 600 }), 100 - 24);
  assert.equal(tabScrollLeft({ left: 10, width: 80 }, { ...PHONE, scrollLeft: 600 }), 0, "never scrolled past the start");
});

test("the last tab never scrolls the strip past its end", () => {
  assert.equal(tabScrollLeft({ left: 1150, width: 55 }, PHONE), 1205 - 390);
});

test("the strip is moved only below laptop width, the same edge as the phone layout", () => {
  assert.equal(TAB_IN_VIEW_BELOW_PX, 1024);
  const text = fs.readFileSync(path.join(import.meta.dirname, "tabInView.ts"), "utf8");
  assert.match(text, /window\.innerWidth >= TAB_IN_VIEW_BELOW_PX\) return/, "the hook no longer leaves a laptop's strip alone");
  assert.doesNotMatch(text, /scrollIntoView/, "scrollIntoView can move the page as well as the strip; the hook sets the strip's own scrollLeft");
});

test("the client accounting screen keeps its open tab in view", () => {
  const page = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "app", "clients", "[id]", "accounting", "page.tsx"), "utf8");
  assert.match(page, /useTabInView\(tabStrip, tab\)/);
  assert.match(page, /data-active=\{tab === t\.id\}/);
});
