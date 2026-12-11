/**
 * The long lists on a phone (POST-B-280, the third slice).
 *
 * What was wrong: the shared list table (sales invoices, bills, receipts, payments, notes, customers, vendors,
 * the journal, the chart of accounts, tasks, documents, the firm's compliance lists and the rest) was a table
 * cut off at a phone's right edge, so an invoice's amount, balance and status were a sideways swipe away, one
 * row at a time. The client screens' tab strips scrolled too, and the open tab could sit off the screen.
 *
 * What holds it: below 640 pixels each row is a card (`table.ps-cards` in globals.css). The title is the column
 * a list marks `cardTitle`, or else its first column, and every other column sits under its own heading. The tick
 * box is in the corner and the row's buttons are along the foot. The sortable headings become a "Sort by" row of
 * the same buttons. The rules are read off marks the table writes (`data-card`, `data-label`, `data-sortable`,
 * `data-bulk`), so this file holds the two sides to each other. Every rule sits in a `max-width: 639.98px`
 * screen query, so a tablet and a laptop keep the table.
 *
 * What it does not prove: how a list looks. That was checked by photographing the lists at 360, 390, 768, 1024,
 * 1280 and 1440.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { cardTitleKey } from "../lib/table/cardTitle.ts";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
const TABLE = "components/ui/data-table.tsx";
const CSS = "app/globals.css";

test("a card is titled by the column a list marks, or else by its first column shown", () => {
  assert.equal(cardTitleKey([{ key: "ref" }, { key: "bill_no", cardTitle: true }, { key: "vendor" }]), "bill_no");
  assert.equal(cardTitleKey([{ key: "invoice_no" }, { key: "date" }]), "invoice_no");
  // A marked column the person has hidden is not shown, so it cannot title a card: the first shown one does.
  assert.equal(cardTitleKey([{ key: "ref" }, { key: "vendor" }]), "ref");
  assert.equal(cardTitleKey([]), undefined);
});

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

test("every card rule is inside a phone-only screen query, so a tablet and a laptop keep the table", () => {
  // A rule written outside any screen query names the class in its own selector, so the selector is read as well.
  const blocks = topLevelBlocks(read(CSS)).filter(([head, body]) => head.includes("ps-cards") || body.includes("ps-cards"));
  assert.ok(blocks.length >= 1, "no card rules were found, so this judged nothing");
  for (const [head] of blocks) assert.equal(head, "@media screen and (max-width: 639.98px)", `a card rule sits under "${head}"`);
});

test("every mark the card rules read is one the shared table writes", () => {
  const css = topLevelBlocks(read(CSS)).filter(([, body]) => body.includes("ps-cards")).map(([, body]) => body).join("\n");
  const table = read(TABLE);
  assert.match(table, /<table className="w-full text-xs ps-cards"/);
  const kinds = new Set([...css.matchAll(/data-card="(\w+)"/g)].map((m) => m[1]));
  assert.deepEqual([...kinds].sort(), ["actions", "detail", "lead", "line", "more", "select", "title", "tools"]);
  // A column's place on the two-line card (the owner's phone check, 11-12-2026 IST) is written from lib/table/cardTitle's
  // cardRoles, so each of those marks is one that function can give; the others the table writes by name.
  const ROLES = ["lead", "line", "more", "tools"];
  assert.match(table, /data-card=\{title \? "title" : role\}/, "the table does not write a column's place on the card");
  const roleType = /export type CardRole = ([^;]+);/.exec(read("lib/table/cardTitle.ts"))?.[1] ?? "";
  for (const k of ROLES) assert.ok(roleType.includes(`"${k}"`), `cardRoles never gives "${k}"`);
  for (const k of kinds) {
    if (ROLES.includes(k)) continue;
    assert.match(table, new RegExp(`data-card=(\\{[^}]*)?"${k}"`), `the table never marks a cell "${k}"`);
  }
  assert.ok(css.includes("[data-compact]") && table.includes('data-compact=""'), "the two-line card is not the shared table's alone");
  for (const attr of ["data-bulk", "data-sortable", "data-label"]) {
    assert.ok(css.includes(`[${attr}]`), `the card rules no longer read ${attr}`);
    assert.ok(table.includes(`${attr}=`), `the table never writes ${attr}`);
  }
});

test("the title cell is the one column without a label, and every other column carries its heading", () => {
  const table = read(TABLE);
  assert.match(table, /const titleKey = cardTitleKey\(t\.visibleColumns\);/);
  assert.match(table, /const title = c\.key === titleKey;/);
  assert.match(table, /data-card=\{title \? "title" : role\}\s*data-label=\{title \? undefined : c\.header \|\| undefined\}/);
  // A sortable heading is a Sort by button on a phone; the resize handle has no use on a touch screen.
  assert.match(table, /data-sortable=\{c\.sortable \|\| undefined\}/);
  assert.match(table, /cursor-col-resize select-none\s+hover:bg-brand-light active:bg-brand touch-none max-sm:hidden"/);
  // The tick box that selects the page has words beside it on a phone, tied to it, and none on a wider screen.
  assert.match(table, /<label htmlFor=\{selectAllId\} className="sm:hidden /);
});

test("the two lists whose first column is often blank title their cards by another", () => {
  assert.match(read("app/clients/[id]/purchases/page.tsx"), /\{ key: "bill_no", header: "Vendor Invoice",[^\n]*cardTitle: true,/);
  assert.match(read("app/clients/[id]/accounting/page.tsx"), /\{ key: "account_name", header: "Account",[^\n]*cardTitle: true,/);
});

test("a client screen's tab strip that scrolls on a phone keeps its open tab in view", () => {
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
      const rel = path.join(dir, e.name);
      if (e.isDirectory()) walk(rel);
      else if (rel.endsWith(".tsx") && read(rel).includes('overflow-x-auto px-4 sm:px-6 pt-5 pb-0')) files.push(rel);
    }
  };
  walk("app");
  walk("components");
  assert.ok(files.length >= 5, `only ${files.length} tab strips were found, so this judged next to nothing`);
  for (const rel of files) {
    const text = read(rel);
    assert.match(text, /<div ref=\{tabStrip\} className="flex-shrink-0 overflow-x-auto px-4 sm:px-6 pt-5 pb-0/, `${rel}: the strip is not the box that is scrolled`);
    assert.match(text, /useTabInView\(tabStrip, tab\);/, `${rel}: nothing keeps the open tab in view`);
    assert.match(text, /data-active=\{tab === t\.id\}/, `${rel}: no tab says it is the open one`);
  }
});
