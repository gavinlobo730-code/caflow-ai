// A section's list of headings, beside what is open, is ONE component, and Reports opens every report inside it (POST-A-681,
// the owner's choices of 11-12-2026, IST). Run with:
//   node --experimental-strip-types --test scripts/a-section-list-is-headings-that-open.test.ts
//
// WHAT THE OWNER CHOSE
//   A page whose items were one long column becomes a list of headings on the left and the chosen item on the right
//   ("layout B"). Each heading is a drop-down with its icon and how many items it holds; only the heading holding the open
//   item starts open, so the list says where the person is; a heading opens or closes with a click. On a phone the item
//   comes first, a box says where the person is, and the same headings rise from the bottom of the screen. And a report
//   opens in Reports only: "reports must open in report section only".
//
// WHAT THIS HOLDS
//   * the list is components/ui/grouped-index.tsx, and its headings and items are what a keyboard and a reader need
//     (a heading is a button that says whether it is open and which list it opens; an item is a link that says it is the
//     page the person is on, so a middle-click opens it in a new tab);
//   * only the open item's heading starts open, and moving to another item opens its heading without closing the others;
//   * the phone's list is the shared Drawer from the bottom, not a layer of its own;
//   * the Reports section is drawn inside the list: its layout is the frame, and the frame builds the list from the one
//     directory of reports.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));
const LIST = read("components/ui/grouped-index.tsx");

test("a heading is a button that says whether it is open and which list it opens", () => {
  assert.match(LIST, /<button type="button" onClick=\{onToggle\} aria-expanded=\{open\} aria-controls=\{listId\}/);
  assert.match(LIST, /\{open && \(\s*<ul id=\{listId\}/, "the list a heading opens carries the id the heading names");
  assert.match(LIST, /\{group\.entries\.length\}/, "a heading says how many items it holds");
});

test("an item is a link that says it is the page the person is on", () => {
  assert.match(LIST, /<Link href=\{e\.href\} onClick=\{onPick\} aria-current=\{here \? "page" : undefined\}/);
  assert.doesNotMatch(LIST, /router\.(push|replace)\(/, "an item that moves by a click handler is not a link");
});

test("only the open item's heading starts open, and moving to another item opens its heading too", () => {
  assert.match(LIST, /useState<Set<string>>\(\(\) => new Set\(activeGroup \? \[activeGroup\.id\] : \[\]\)\)/);
  assert.match(LIST, /setOpen\(\(prev\) => \(prev\.has\(activeGroupId\) \? prev : new Set\(prev\)\.add\(activeGroupId\)\)\)/);
});

test("on a phone the same headings rise from the bottom in the shared Drawer", () => {
  assert.match(LIST, /import \{ Drawer \} from "@\/components\/ui\/drawer";/);
  assert.match(LIST, /<Drawer open=\{sheet\} onClose=\{\(\) => setSheet\(false\)\} side="bottom"/);
  assert.doesNotMatch(LIST, /className="fixed inset-0/, "the phone's list keeps no layer of its own");
  const drawer = read("components/ui/drawer.tsx");
  assert.match(drawer, /side\?: "left" \| "right" \| "bottom";/);
  assert.match(drawer, /side === "bottom" \? "max-h-\[85dvh\] rounded-t-2xl" : "h-full"/);
});

test("the Reports section is drawn inside the list, built from the one directory of reports", () => {
  assert.match(read("app/clients/[id]/reports/layout.tsx"), /return <ReportsFrame>\{children\}<\/ReportsFrame>;/);
  const frame = read("components/reports/ReportsFrame.tsx");
  assert.match(frame, /groupsFor\(REPORT_GROUPS,/, "the list is not built from the directory");
  assert.match(frame, /<GroupedIndex\s+title="Reports"/);
  assert.match(frame, /activeId=\{active\}/);
  assert.match(frame, /const active = reportAt\(usePathname\(\) \?\? "", useSearchParams\(\)\);/);
  // The list reads the address's query inside Suspense; the report beside it is outside, so it is drawn once.
  assert.match(frame, /<Suspense fallback=\{null\}>\s*<ReportsIndex \/>\s*<\/Suspense>\s*<div className="min-w-0 flex-1">\{children\}<\/div>/);
});
