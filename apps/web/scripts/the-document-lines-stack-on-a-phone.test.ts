// The lines of a sales or purchase document are one card per line on a phone or a tablet, and a laptop sees the table it always saw (POST-B-280). Run with:
//   node --experimental-strip-types --test scripts/the-document-lines-stack-on-a-phone.test.ts
//
// WHAT WAS WRONG. The line table of the sales invoice, the purchase bill and the four notes is 760 to 920 pixels wide at its narrowest, so
// on a phone (and on a tablet held upright) it was swiped sideways one box at a time, with the description squeezed to a sliver beside the
// product. The owner's rule of 29-11-2026 is that every screen works on a phone AND that a narrow width rearranges a screen and never
// alters the wide one.
//
// WHAT HOLDS IT. `table.ps-stack` in `app/globals.css` lays each row out as a card below 1024px, and a cell is shown under its own label,
// read from the cell's `data-label`. So the rules are about that pairing, from the side that can drift:
//   1. every cell of such a table carries a label, or says it is the remove button: a cell with no label on a phone is a box with no name
//      above it, which is worse than the table it replaced;
//   2. a label says what its column heading says, in the same order, so the card and the laptop's table name a box the same way;
//   3. the six document editors' line tables, and the manual journal's, are such tables;
//   4. every rule of `globals.css` that names `ps-stack`, and the touch-screen rule for the size of a typed box, is inside a
//      `screen and (max-width: …)` query, so at a laptop's width (or on paper) not one of them applies.
//
// WHAT IT DOES NOT PROVE. What the card looks like. That was checked in Chromium at 360, 390, 768 and 1440 pixels, with the laptop's picture
// unchanged pixel for pixel; a real phone is the owner's own look at the end.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");

const EDITORS = [
  "components/invoices/InvoiceEditor.tsx",
  "components/purchases/PurchaseBillEditor.tsx",
  "components/sales/SalesCreditNoteEditor.tsx",
  "components/sales/SalesDebitNoteEditor.tsx",
  "components/purchases/DebitNoteEditor.tsx",
  "components/purchases/PurchaseCreditNoteEditor.tsx",
  // A manual journal's lines (account, debit, credit, narration) are the same shape of problem: four boxes in a row that a phone cut off.
  "components/journal/JournalEditor.tsx",
];

/** The cells that run across the card: the line's own name and its words, which are what a narrow box cuts off first. */
const WIDE: Record<string, string[]> = {
  "components/journal/JournalEditor.tsx": ["Account", "Narration"],
  "components/invoices/InvoiceEditor.tsx": ["Product/Service *", "Description", "Sales ledger"],   // a ledger's name, as on a journal
};
const WIDE_DEFAULT = ["Product/Service *", "Description"];

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) { if (e.name !== "node_modules") walk(rel, out); }
    else if (/\.tsx$/.test(e.name)) out.push(rel);
  }
  return out;
}

/** Each `<table … ps-stack …>…</table>` in a source file, as text. */
function stackedTables(src: string): string[] {
  const out: string[] = [];
  const re = /<table className=(\{`[^`]*`\}|"[^"]*")>/g;
  for (let m = re.exec(src); m; m = re.exec(src)) {
    if (!/\bps-stack\b/.test(m[1])) continue;
    const end = src.indexOf("</table>", m.index);
    assert.ok(end > 0, "a ps-stack table that never closes");
    out.push(src.slice(m.index, end));
  }
  return out;
}

/** A heading's words: the text between `<th …>` and `</th>`, or null for a self-closing heading (the remove column). */
function headings(table: string): (string | null)[] {
  const head = table.slice(table.indexOf("<thead"), table.indexOf("</thead>"));
  const out: (string | null)[] = [];
  const re = /<th\b([^>]*?)(\/>|>([\s\S]*?)<\/th>)/g;
  for (let m = re.exec(head); m; m = re.exec(head)) out.push(m[2] === "/>" ? null : m[3].trim());
  return out;
}

/** A cell's label as written: a string literal, or a template literal read back as the JSX it stands for; "remove" for the remove cell. */
function cells(table: string): (string | "remove" | undefined)[] {
  // The lines only: a totals row in a `<tfoot>` (the journal's) is not a line and is not laid out as a card.
  const close = table.indexOf("</tbody>");
  const body = table.slice(table.indexOf("<tbody"), close > 0 ? close : undefined);
  const out: (string | "remove" | undefined)[] = [];
  const re = /<td\b([^>]*)>/g;
  for (let m = re.exec(body); m; m = re.exec(body)) {
    const attrs = m[1];
    if (/data-stack="remove"/.test(attrs)) { out.push("remove"); continue; }
    const literal = attrs.match(/data-label="([^"]*)"/);
    const template = attrs.match(/data-label=\{`([^`]*)`\}/);
    out.push(literal ? literal[1] : template ? template[1].replace(/\$\{/g, "{") : undefined);
  }
  return out;
}

const tables = walk("components").concat(walk("app")).flatMap((rel) => stackedTables(read(rel)).map((t) => ({ rel, t })));

test("there are stacked tables to judge, so a rename of the class cannot pass this by finding none", () => {
  assert.ok(tables.length >= EDITORS.length, `found ${tables.length} ps-stack tables`);
});

test("each of the six document editors, and the manual journal, lays its lines out as a stacked table", () => {
  for (const rel of EDITORS) assert.equal(stackedTables(read(rel)).length, 1, `${rel} has no ps-stack line table`);
});

test("every cell of a stacked table carries a label, or is the remove button", () => {
  for (const { rel, t } of tables) {
    const c = cells(t);
    assert.ok(c.length > 0, `${rel}: a ps-stack table with no cells`);
    c.forEach((label, i) => assert.ok(label !== undefined, `${rel}: cell ${i + 1} has no data-label, so on a phone it is a box with no name`));
  }
});

test("a cell's label says what its column heading says, in the same order", () => {
  for (const { rel, t } of tables) {
    const h = headings(t);
    const c = cells(t);
    assert.equal(c.length, h.length, `${rel}: ${c.length} cells under ${h.length} headings`);
    h.forEach((words, i) => {
      if (words === null) assert.equal(c[i], "remove", `${rel}: the heading-less column ${i + 1} is not the remove button`);
      else assert.equal(c[i], words, `${rel}: column ${i + 1} is headed "${words}" and its cell is labelled "${c[i]}"`);
    });
  }
});

test("the product and the description (a journal's account and narration), and a ledger's name, run across the card, and nothing else does", () => {
  for (const { rel, t } of tables) {
    const wide = [...t.matchAll(/<td\b[^>]*data-stack="wide"[^>]*>/g)].map((m) => m[0].match(/data-label="([^"]*)"/)?.[1]);
    assert.deepEqual(wide, WIDE[rel] ?? WIDE_DEFAULT, `${rel}: the cells across the card are ${JSON.stringify(wide)}`);
  }
});

/** The `@media` query each top-level rule of a stylesheet sits in ("" for none), with the rule's selector. */
function rulesWithQueries(css: string): { query: string; selector: string }[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const out: { query: string; selector: string }[] = [];
  const stack: string[] = [];
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "{") {
      const head = text.slice(start, i).trim();
      stack.push(head);
      if (!head.startsWith("@")) out.push({ query: stack.filter((s) => s.startsWith("@media")).join(" "), selector: head });
      start = i + 1;
    } else if (text[i] === "}") { stack.pop(); start = i + 1; }
    else if (text[i] === ";") start = i + 1;
  }
  return out;
}

test("every rule for a phone is inside a screen-only query with a maximum width, so a laptop and a printed page see none of them", () => {
  const rules = rulesWithQueries(read("app/globals.css"));
  const stacked = rules.filter((r) => r.selector.includes("ps-stack"));
  assert.ok(stacked.length >= 8, `found ${stacked.length} ps-stack rules`);
  for (const r of stacked) {
    assert.match(r.query, /@media screen and[^{]*\(max-width: 1023\.98px\)/, `"${r.selector}" is outside the narrow query: "${r.query}"`);
  }
  // The box-size rule, not the rule that lets a box shrink to its row (a-box-never-pokes-out-of-its-card), which names the
  // same boxes inside `:where(...)` and sets no size.
  const typed = rules.filter((r) => /\btextarea\b/.test(r.selector) && /\bselect\b/.test(r.selector) && !r.selector.trim().startsWith(":where("));
  assert.equal(typed.length, 1, "the rule for the size of a typed box on a touch screen");
  assert.match(typed[0].query, /@media screen and \(max-width: 1023\.98px\) and \(pointer: coarse\)/);
});
