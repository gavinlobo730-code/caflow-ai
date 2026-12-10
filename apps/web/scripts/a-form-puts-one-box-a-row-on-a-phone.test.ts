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
 * Counted over the whole product, 141 grids that hold a box kept their columns on a phone.
 *
 * What holds it: a grid of two or more columns that holds a box (an input, a select, a text area, a date, a picker)
 * carries `max-sm:grid-cols-1`, or a breakpoint of its own (`sm:` or `md:`), so below 640 pixels it is one box a row,
 * and a tablet and a laptop keep their columns. A child that spans columns carries `max-sm:col-span-1` beside its span,
 * because a span of two in a one-column grid makes a second column of its own.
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
const GRID = /<div\b[^>]*className="([^"]*\bgrid-cols-[2-9]\b[^"]*)"/;
const OWN_BREAKPOINT = /(^|\s)(max-sm:|sm:|md:)grid-cols-/;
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
  assert.ok(GRIDS.length >= 140, `the scan found ${GRIDS.length} form grids; it is not reading the files`);
  const bad = GRIDS.filter((g) => !OWN_BREAKPOINT.test(g.cls)).map((g) => `${g.file}:${g.line} "${g.cls}"`);
  assert.deepEqual(bad, [], "a grid of two or more columns that holds a box must carry max-sm:grid-cols-1 (or a sm:/md: breakpoint)");
});

test("a child that spans columns in a one-box-a-row grid spans one on a phone", () => {
  const bad: string[] = [];
  let spans = 0;
  for (const g of GRIDS) {
    if (!/(^|\s)max-sm:grid-cols-1(\s|$)/.test(g.cls)) continue;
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
    "app/accounting/recurring/page.tsx",
    "app/income-tax/tax-audit/page.tsx",
    "app/clients/[id]/compliance/mca/page.tsx",
    "components/payroll/AddEmployeeModal.tsx",
  ]) assert.ok(files.has(f), `${f} has no form grid that is one box a row on a phone`);
});
