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
  assert.match(drawer, /side === "bottom" \? "max-h-\[min\(85dvh,100%\)\] rounded-t-2xl" : "h-full"/);
  // A phone's keyboard: the sheet sits in the part of the screen above it (lib/layout/keyboardRoom, 11-12-2026).
  assert.match(drawer, /style=\{side === "bottom" \? KEYBOARD_ROOM_STYLE : undefined\}/);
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

// ── The other long columns, one at a time (POST-A-681, the owner's choices of 11-12-2026, IST) ─────────────────────

test("Inventory shows one section at a time beside the list of its sections, and a production run's link still opens it", () => {
  const page = read("app/clients/[id]/inventory/page.tsx");
  assert.match(page, /<GroupedIndex title="Inventory"/);
  for (const id of ["register", "locations", "reorder", "ageing", "recipes", "production"]) {
    assert.match(page, new RegExp(`\\{ id: "${id}", label: "`), `the ${id} section is not listed`);
    assert.match(page, new RegExp(`section === "${id}"`), `the ${id} section is not drawn on its own`);
  }
  // The document in the address is the section's own: a run in Production, a movement in the register.
  assert.match(page, /setProductionDoc\(tab === "production" \? doc : null\)/);
  assert.match(page, /setAskedMovement\(tab === "register" \? doc : null\)/);
});

test("the Advance Tax tracker shows its instalments, its interest and its self-assessment tax one at a time", () => {
  const page = read("components/tax/AdvanceTaxTracker.tsx");
  for (const id of ["instalments", "interest", "self-assessment"]) assert.match(page, new RegExp(`part === "${id}" && \\(`), id);
  assert.match(page, /aria-pressed=\{part === t\.id\}/);
});

test("the Section 80 planner groups its sections under four headings and keeps the tax beside them", () => {
  const page = read("components/tax/DeductionsPlanner.tsx");
  for (const h of ["Investments and pension", "Health insurance", "Donations and interest", "Housing"]) {
    assert.match(page, new RegExp(`<SectionHeading icon=\\{\\w+\\}>${h}</SectionHeading>`), h);
  }
  assert.match(page, /lg:sticky lg:top-4/, "the summary does not stay in view on a laptop");
  // The phone's bar shows the two regimes' tax only once both are computed, never a figure not yet worked out.
  assert.match(page, /\{oldResult && newResult && !computing && \(\s*<div className="sticky bottom-0/);
});

test("a client's Income Tax lists every tool under a heading, its own pages beside the list and the firm tools marked", () => {
  assert.match(read("app/clients/[id]/tax/layout.tsx"), /return <TaxFrame>\{children\}<\/TaxFrame>;/);
  const frame = read("components/tax/TaxFrame.tsx");
  assert.match(frame, /<GroupedIndex title="Income Tax"/);
  // A firm tool the client's Tax does not yet draw says it opens elsewhere; one it draws (TOOLS_DRAWN_IN_CLIENT_TAX) opens beside the list.
  assert.match(frame, /elsewhere: inHere \? null : "Income Tax"/, "a firm tool does not say it opens elsewhere");
  const tools = read("lib/tax/clientTaxDirectory.ts");
  const ids = [...tools.matchAll(/id: "([a-z0-9-]+)"/g)].map((m) => m[1]);
  const listed = [...frame.slice(frame.indexOf("const HEADINGS"), frame.indexOf("];", frame.indexOf("const HEADINGS"))).matchAll(/"([a-z0-9-]+)"/g)].map((m) => m[1]);
  for (const id of ids) assert.equal(listed.filter((x) => x === id).length, 1, `${id} is under ${listed.filter((x) => x === id).length} headings`);
});

test("on a phone, Reports with nothing chosen is its headings, closed, under its name, not every report one under another", () => {
  // The owner's phone check, 11-12-2026 (IST): the Reports home listed every group's every report before one was chosen.
  assert.match(LIST, /homeOnPhone\?: \{ subtitle: string; note\?: ReactNode \};/);
  assert.match(LIST, /\{homeOnPhone && !activeEntry \? \(\s*<div className="[^"]*lg:hidden print:hidden">\s*<PageHeader title=\{title\} subtitle=\{homeOnPhone\.subtitle\}>/);
  // Nothing is open when nothing is chosen, so every heading starts closed.
  assert.match(LIST, /useState<Set<string>>\(\(\) => new Set\(activeGroup \? \[activeGroup\.id\] : \[\]\)\)/);
  const frame = read("components/reports/ReportsFrame.tsx");
  assert.match(frame, /homeOnPhone=\{\{ subtitle: REPORTS_HOME_SUBTITLE,/);
  const page = read("app/clients/[id]/reports/page.tsx");
  assert.match(page, /<div className="hidden p-4 sm:p-6 max-w-5xl space-y-6 lg:block">/, "the laptop's group cards still show on a phone");
  assert.match(page, /<PageHeader title="Reports" subtitle=\{REPORTS_HOME_SUBTITLE\}>/, "the two homes say different things");
});
