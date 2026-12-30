/**
 * WHAT EVERY LIST HAS, WHOEVER DRAWS ITS ROWS (POST-A-153). Run with: node --experimental-strip-types --test scripts/a-lists-headings-stay-in-view-and-it-can-be-taken-away.test.ts
 *
 * Some two hundred and forty screens draw their own table, because their cells hold pickers, buttons and lines of a document, and `DataTable` is for a list of plain
 * records. What was wrong with that was never who draws the rows: it was that a list drawn by hand lost its headings when it was scrolled, could not be taken away as a
 * file and forgot what had been searched for. The three are one mechanism each now, and this holds a screen to them.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, sep } from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = join(import.meta.dirname, "..");
const read = (file: string) => stripComments(readFileSync(join(WEB, file), "utf8"));
const css = readFileSync(join(WEB, "app/globals.css"), "utf8");
/** Every screen and component, without its comments. */
const screens = () => ["app", "components"].flatMap((top) => (readdirSync(join(WEB, top), { recursive: true }) as string[])
  .filter((name) => name.endsWith(".tsx")).map((name) => { const file = join(top, name).split(sep).join("/"); return { file, text: read(file) }; }));

test("the headings are kept in view in one place, for every table", () => {
  assert.equal(read("app/layout.tsx").split("<HeadingsStay />").length, 2);
  assert.match(css, /@media screen and \(min-width: 640px\) \{\s*\[data-headings-box\]\[data-headings-box\] \{ overflow: clip; \}\s*table\[data-headings-stay\] > thead \{ position: sticky;/);
});

test("no screen keeps its headings in view by hand, or lets the rows show through them", () => {
  const byHand: string[] = [], seenThrough: string[] = [];
  for (const { file, text } of screens()) {
    for (const [, head] of text.matchAll(/<thead\b([^>]*)>/g)) if (/\bsticky\b/.test(head)) byHand.push(file);
    for (const [head] of text.matchAll(/<thead\b[\s\S]*?<\/thead>/g)) if (/\bbg-[a-z-]+\/\d+/.test(head)) seenThrough.push(file);
  }
  assert.deepEqual(byHand, [], "lib/table/headingsStay.ts keeps every table's headings in view, a box held to a height included");
  assert.deepEqual(seenThrough, [], "rows pass under the headings, so what is behind them is a whole colour");
});

/** The lists with no Download beside their search, and why. */
const NO_FILE: Record<string, string> = {
  "app/accounting/receivables/page.tsx": "has an export of its own, with columns the screen does not draw",
  "app/practice/compliance/page.tsx": "has an export of its own, with columns the screen does not draw",
  "app/pipeline/page.tsx": "a board of cards, not a table",
  "components/accounting/RecurringJournals.tsx": "has an export of its own, with columns the screen does not draw",
  "components/gst/ImsWorksheetPanel.tsx": "the worksheet is a file the server makes, with what the portal asks for",
  "components/payroll/PayrollWorkspace.tsx": "has an export of its own, with columns the screen does not draw",
  "components/payroll/ReportsTab.tsx": "the salary register is a file the server makes, whole",
  "components/tax/Msme43bh.tsx": "the working is a file the server makes, with its totals and its notes",
};

test("a list that is searched can be taken away, and one that cannot says why", () => {
  const without = new Set<string>(), headless: string[] = [];
  let searched = 0;
  for (const { file, text } of screens()) {
    if (file === "components/ui/list-tools.tsx") continue;
    for (const [box, list] of text.matchAll(/<ListSearch\b[^>]*?list=\{([^}]+)\}[^>]*>/g)) {
      searched += 1;
      if (box.includes("file={false}")) without.add(file);
      else if (!new RegExp(`<SortTh\\b[^>]*list=\\{${list}\\}`).test(text)) headless.push(`${file} (${list})`);
    }
  }
  assert.ok(searched >= 78, `only ${searched} searched lists were found: the scan has gone blind`);
  assert.deepEqual([...without].sort(), Object.keys(NO_FILE).sort());
  assert.deepEqual(headless, [], "the file is read off the table a heading of the same list stands in, so a list needs one `SortTh` of its own");
});

test("no two lists a person can meet at one address are searched under one name", () => {
  // What was searched is kept under the page, the list's name and whose list it is (`of`, which the type asks of every list). A component is drawn on several pages and
  // beside others: two called "Search the bills" stood on a client's reports, and the second opened on what had been typed in the first.
  const where = new Map<string, string[]>();
  for (const { file, text } of screens()) {
    if (file === "components/ui/list-tools.tsx") continue;
    for (const [, name] of text.matchAll(/\blabel="(Search the [^"]+)"/g)) where.set(name, [...(where.get(name) ?? []), file]);
  }
  assert.ok(where.size >= 78, `only ${where.size} names were found: the scan has gone blind`);
  const shared = [...where].filter(([, files]) => new Set(files).size < files.length || (files.length > 1 && files.some((file) => file.startsWith("components/"))));
  assert.deepEqual(shared, []);
});
