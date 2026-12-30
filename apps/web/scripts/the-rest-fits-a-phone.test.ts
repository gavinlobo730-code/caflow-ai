/**
 * The rest of the screens, and both portals, on a phone (POST-B-280, the fourth slice).
 *
 * What was wrong: a phone-width sweep of every screen found fifteen that pushed the whole page sideways, top bar and
 * all, or cut something off at the right edge. Four causes accounted for them:
 * - A row of underlined tabs (the GST, TDS and MCA workspaces, Income Tax, Health, Team and the rest) kept every tab
 *   on one line. The pill tabs of client payroll and the employee portal did the same.
 * - A heading row (a title on the left, its buttons on the right) did not wrap.
 * - A hand-built table straight inside a rounded card with `overflow-hidden` lost its right-hand columns.
 * - The portals' tables were squeezed into a sideways-scrolling box.
 *
 * What holds it: a tab row carries `ps-tabs` and scrolls within itself below 1024 pixels. A clipping card around a
 * table scrolls sideways there instead of clipping. The client portal's table, the employee portal's payslips and
 * client payroll's employees are one card per row below 640 pixels. Each rule sits in a screen query, so a laptop
 * reads none of it. The heading rows wrap through `max-md:` classes, which this file does not list one by one; the
 * sweep found them. The shared heading's own button row is held by its component's test.
 *
 * What it does not prove: how a screen looks. That was checked by photographing every screen at 390, the changed
 * ones at 360, 390 and 768, and the laptop at 1024, 1280 and 1440 against the build before the change.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { cellMark } from "../lib/ui/cardMarks.ts";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
const CSS = "app/globals.css";

function tsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...tsxFiles(rel));
    else if (e.name.endsWith(".tsx")) out.push(rel);
  }
  return out;
}

/** The CSS with its comments removed, cut into its top-level blocks: [the text before the brace, the body]. */
function topLevelBlocks(css: string): [string, string][] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const out: [string, string][] = [];
  let depth = 0, start = 0, open = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "{") { if (depth === 0) open = i; depth++; }
    else if (text[i] === "}") { depth--; if (depth === 0) { out.push([text.slice(start, open).trim(), text.slice(open + 1, i)]); start = i + 1; } }
  }
  return out;
}

test("every underlined tab sits in a row that scrolls within itself", () => {
  // An underlined tab is a button or link whose class draws a two-pixel bottom border. Its row is the nearest element
  // above it that opens with a class, within the fifteen lines a tab row's opening and its .map take.
  let tabs = 0;
  const bad: string[] = [];
  for (const file of [...tsxFiles("app"), ...tsxFiles("components")]) {
    const lines = read(file).split("\n");
    lines.forEach((line, i) => {
      if (!line.includes("border-b-2")) return;
      let owner = -1;
      for (let j = i; j >= Math.max(0, i - 5); j--) if (/<(button|Link|a|TabsTrigger)\b/.test(lines[j])) { owner = j; break; }
      if (owner < 0) return; // a border under a block (a sticky banner), not a tab
      tabs++;
      let row: string | null = null;
      for (let j = owner - 1; j >= Math.max(0, owner - 15); j--) {
        const m = /<(div|nav)\b[^>]*className=["{`]+([^"`]*)/.exec(lines[j]);
        if (m) { row = m[2]; break; }
      }
      if (!row || !/\b(ps-tabs|overflow-x-auto)\b/.test(row)) bad.push(`${file}:${i + 1} (${row ?? "no row found"})`);
    });
  }
  assert.ok(tabs >= 25, `only ${tabs} underlined tabs were found, so this judged little`);
  assert.deepEqual(bad, [], "these tabs sit in a row that does not scroll on a phone");
});

test("the pill tab row of client payroll scrolls too, and the employee portal's tabs are its side menu", () => {
  assert.match(read("components/payroll/PayrollWorkspace.tsx"), /<div className="ps-tabs flex items-center gap-0\.5">\s*\{TABS\.map/);
  // The employee portal's six tabs became the portal's side menu, a drawer on a phone (POST-A-679), so there is no row
  // left to squeeze: the page hands its tabs to the shell and keeps no tab row of its own.
  const employee = read("app/portal/employee/page.tsx");
  assert.match(employee, /items: TABS\.map\(\(tab\) => \(\{ key: tab\.id, label: tab\.label, icon: tab\.icon \}\)\)/);
  assert.doesNotMatch(employee, /\{TABS\.map\(tab =>/);
});

test("the scrolling tabs and the clipped-table rule are below 1024 pixels only, so a laptop reads neither", () => {
  // A rule written outside any screen query names the class in its own selector, so the selector is read as well.
  const rule = /\.ps-tabs\b|\.overflow-hidden:has\(> table\)/;
  const held = topLevelBlocks(read(CSS)).filter(([head, body]) => rule.test(head) || rule.test(body));
  assert.ok(held.length >= 1, "no tab or clipped-table rule was found, so this judged nothing");
  // A laptop has one rule of its own for a row of tabs too long for the page, which goes on under itself (POST-A-153), and it never scrolls or clips.
  const [laptop, phone] = [held.filter(([head]) => head === "@media screen and (min-width: 1024px)"), held.filter(([head]) => head !== "@media screen and (min-width: 1024px)")];
  for (const [, b] of laptop) assert.match(b, /^\s*\.ps-tabs \{ flex-wrap: wrap; \}\s*\.ps-tabs > \* \{ white-space: nowrap; \}\s*$/);
  for (const [head] of phone) assert.equal(head, "@media screen and (max-width: 1023.98px)", `a rule sits under "${head}"`);
  const body = phone.map(([, b]) => b).join("\n");
  assert.match(body, /\.ps-tabs \{ flex-wrap: nowrap; overflow-x: auto;/);
  assert.match(body, /\.ps-tabs > \* \{ flex-shrink: 0; white-space: nowrap;/);
  assert.match(body, /\.overflow-hidden:has\(> table\) \{ overflow-x: auto; \}/);
});

test("a cell of a hand-built card is the title, a labelled field or the row's buttons, by its column", () => {
  const head = ["Invoice", "Date", "Total", ""];
  assert.deepEqual(cellMark(head, 0), { card: "title" });
  assert.deepEqual(cellMark(head, 1), { label: "Date" });
  assert.deepEqual(cellMark(head, 3), { card: "actions" });
  // A heading of spaces is no heading; a column past the list has none either.
  assert.deepEqual(cellMark(["A", "  "], 1), { card: "actions" });
  assert.deepEqual(cellMark(["A"], 4), { card: "actions" });
  // A cell spanning the row (an empty list's message) carries no mark: the card rules stretch it.
  assert.deepEqual(cellMark(head, 0, 7), {});
});

test("the portal table is a card on a phone, marked from its own headings", () => {
  const shell = read("components/portal/PortalShell.tsx");
  assert.match(shell, /<table ref=\{table\} className="w-full text-left text-sm ps-cards">/);
  assert.match(shell, /const \{ card, label \} = cellMark\(head, i, cell\.colSpan\);/);
  assert.match(shell, /useLayoutEffect\(\(\) => \{/);
});

test("every hand-built card writes only marks the card rules read, and a full-width row spans the card", () => {
  const cards = topLevelBlocks(read(CSS)).filter(([, body]) => body.includes("ps-cards")).map(([, b]) => b).join("\n");
  const read_ = new Set([...cards.matchAll(/data-card="(\w+)"/g)].map((m) => m[1]));
  assert.match(cards, /table\.ps-cards > tbody > tr > td\[colspan\] \{ grid-column: 1 \/ -1; \}/);
  const handBuilt = ["components/payroll/PayrollWorkspace.tsx", "app/portal/employee/page.tsx"];
  for (const file of handBuilt) {
    const src = read(file);
    assert.match(src, /<table className="w-full text-sm ps-cards">/, `${file} has no card table`);
    const written = [...src.matchAll(/data-card="(\w+)"/g)].map((m) => m[1]);
    assert.ok(written.includes("title"), `${file} titles no card`);
    for (const k of written) assert.ok(read_.has(k), `${file} writes data-card="${k}", which no card rule reads`);
  }
});
