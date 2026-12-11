/**
 * A form puts one box a row on a phone (POST-B-280, the seventh slice).
 *
 * What was wrong: a sweep at 360 pixels opened every dialog, every form that opens in place and every row's own actions
 * menu, and measured each box's text against the box. A form laid out in two or three columns leaves a box about 116
 * pixels wide on a phone (38 in a three-column one), so:
 * - the customer, supplier, client and relationship forms showed eleven or twelve of a GSTIN's fifteen characters, and
 *   cut an email address and a mobile number short;
 * - the new income-tax filing showed "FY" of "FY 2025-26" and the treaty reading a select 41 pixels wide;
 * - the recurring journal's start date read "08/10/", the tax audit's form type "Form 3CB-3", a client's state "Maha";
 * - the MCA company form showed "CIN (e.g. U7" of the one hint that says what a CIN looks like.
 * Counted over the whole product, 151 grids that hold a box kept their columns on a phone.
 *
 * What holds it: a grid whose own column count (the one with no breakpoint, which is what a phone uses) is two or more,
 * and that holds a box (an input, a select, a text area, a date, a picker), carries `max-sm:grid-cols-1`, so below 640
 * pixels it is one box a row, and a tablet and a laptop keep their columns. A `md:grid-cols-4` beside a `grid-cols-2` does
 * not answer it: below 768 the two columns stand, which is how the TDS return's type read "26Q — N" in 95 pixels. A
 * child that spans columns carries `max-sm:col-span-1` beside its span, because a span of two in a one-column grid makes a
 * second column of its own. The one exception is the manual journal's header, which keeps the date and the type side by
 * side on a phone and puts the reference under them (both fit, as photographed when it was laid out).
 *
 * What it cannot see: a grid whose class is built in a template string, and a grid that is not a <div>. The sweep found
 * none that cut a box; a new one is the reader's to judge.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");

function tsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...tsxFiles(rel));
    else if (e.name.endsWith(".tsx") && !e.name.endsWith(".test.tsx")) out.push(rel);
  }
  return out;
}

const BOX = /<(input|select|textarea|DateInput|Combobox|StateLookup)\b/;
const GRID = /<div\b[^>]*className="([^"]*(?:^|\s)grid-cols-[2-9](?:\s|$)[^"]*)"/;
const ONE_A_ROW = /(^|\s)max-sm:grid-cols-1(\s|$)/;
/** The journal's header: date and type side by side on a phone, the reference under them. */
const EXCEPTIONS: Record<string, string> = { "components/journal/JournalEditor.tsx": "max-sm:grid-cols-2" };
const SPAN = /(?<![:\w-])col-span-[2-9]\b/;

/** The line that closes the <div> opened on line `i`: the first `</div>` at the same indent. */
function closeOf(lines: string[], i: number): number | null {
  const indent = lines[i].length - lines[i].trimStart().length;
  for (let j = i + 1; j < Math.min(i + 400, lines.length); j++) {
    const t = lines[j];
    if (t.trimStart().startsWith("</div>") && t.length - t.trimStart().length === indent) return j;
  }
  return null;
}

type Grid = { file: string; line: number; end: number; cls: string; lines: string[] };

function formGrids(): Grid[] {
  const out: Grid[] = [];
  for (const file of [...tsxFiles("app"), ...tsxFiles("components")]) {
    const lines = fs.readFileSync(path.join(WEB, file), "utf8").split("\n");
    lines.forEach((l, i) => {
      const m = GRID.exec(l);
      if (!m) return;
      const end = closeOf(lines, i);
      if (end === null || !BOX.test(lines.slice(i + 1, end).join("\n"))) return;
      out.push({ file, line: i + 1, end: end + 1, cls: m[1], lines });
    });
  }
  return out;
}

const GRIDS = formGrids();

test("a form grid is one box a row on a phone, across the whole product", () => {
  assert.ok(GRIDS.length >= 150, `the scan found ${GRIDS.length} form grids; it is not reading the files`);
  const bad = GRIDS.filter((g) => !ONE_A_ROW.test(g.cls) && !(EXCEPTIONS[g.file] && g.cls.includes(EXCEPTIONS[g.file])))
    .map((g) => `${g.file}:${g.line} "${g.cls}"`);
  assert.deepEqual(bad, [], "a grid of two or more columns that holds a box must carry max-sm:grid-cols-1");
});

test("a child that spans columns in a one-box-a-row grid spans one on a phone", () => {
  const bad: string[] = [];
  let spans = 0;
  for (const g of GRIDS) {
    if (!ONE_A_ROW.test(g.cls)) continue;
    const from = g.line, to = g.end - 1; // body lines, 0-based [from, to)
    for (let j = from; j < to; j++) {
      const t = g.lines[j];
      if (!SPAN.test(t)) continue;
      // A span inside a grid nested in this one answers to that grid.
      let nested = false;
      for (let k = from; k < j && !nested; k++) {
        if (!GRID.test(g.lines[k])) continue;
        const e = closeOf(g.lines, k);
        if (e !== null && e > j) nested = true;
      }
      if (nested) continue;
      spans++;
      if (!t.includes("max-sm:col-span-1")) bad.push(`${g.file}:${j + 1} ${t.trim().slice(0, 80)}`);
    }
  }
  assert.ok(spans >= 50, `the scan found ${spans} spans; it is not reading the grids`);
  assert.deepEqual(bad, [], "a col-span in a grid that is one column on a phone must carry max-sm:col-span-1");
});

test("the forms the sweep found cut short are among them", () => {
  const files = new Set(GRIDS.filter((g) => g.cls.includes("max-sm:grid-cols-1")).map((g) => g.file));
  for (const f of [
    "components/customers/CustomerFormModal.tsx",
    "components/purchases/PurchaseVendors.tsx",
    "components/ClientFormModal.tsx",
    "app/relationships/page.tsx",
    "app/clients/[id]/tax/filing/page.tsx",
    "app/settings/treaty-rates/page.tsx",
    "components/accounting/RecurringJournals.tsx",
    "components/tax/TaxAuditTracker.tsx",
    "app/clients/[id]/compliance/mca/page.tsx",
    "components/payroll/AddEmployeeModal.tsx",
    "app/tds/returns/page.tsx",
  ]) assert.ok(files.has(f), `${f} has no form grid that is one box a row on a phone`);
});

test("the memory tabs, the revenue links and the profitability period fit a 360-pixel phone", () => {
  // Found by the same sweep, at 360 pixels only: the third memory tab stood 21 pixels past the screen, the revenue page's
  // third link 7, and the profitability page's refresh button 29, behind the width of the longest period.
  const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
  const memory = read("app/memory/page.tsx");
  assert.match(memory, /rounded-xl p-1 w-fit mb-6 shadow-sm max-sm:w-full"/);
  assert.match(memory, /max-sm:flex-1 max-sm:justify-center max-sm:gap-1\.5 max-sm:px-2/);
  assert.match(read("app/practice/revenue/page.tsx"), /<div className="flex gap-3 max-sm:flex-wrap">\s*\{links\.map/);
  const profit = read("app/practice/profitability/page.tsx");
  assert.match(profit, /<div className="flex items-center gap-2 shrink-0 max-sm:w-full">\s*<select\s+aria-label="Period"/);
  assert.match(profit, /focus:border-brand max-sm:min-w-0 max-sm:flex-1"/);
});
