/**
 * The reports on a phone (POST-B-280, the second slice).
 *
 * What was wrong: the ageing, trend and ratio pages squeezed their title into a column a word wide beside a row of controls that would
 * not wrap (on the ageing page the date box sat over the "Reports" link), and the trend page's Excel button ran off the screen. The
 * trial balance's box hid what did not fit, so on a phone its Debit and Credit columns were cut off and could not be reached at all.
 * A wide report table scrolled sideways and took its row names with it, so a figure was read with no label beside it.
 *
 * What holds it: below 768 pixels a report's title sits above its controls and the controls wrap; a report table's first column is
 * pinned while the figures scroll, on a background of its own; the trial balance scrolls rather than cuts off, and on a phone its
 * one-period view moves the code and type under the account's name. Every one of these is a max-* class, so a laptop sees none.
 *
 * What it does not prove: how a screen looks. That was checked by photographing each report at 360, 390, 768, 1024, 1280 and 1440.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
const AGEING = "app/clients/[id]/reports/ageing/page.tsx";
const TREND = "app/clients/[id]/reports/trend/page.tsx";
const RATIOS = "app/clients/[id]/reports/ratios/page.tsx";
// The Trial Balance and the Cash Flow left the client Accounting page for components/accounting/books/ on 11-12-2026
// (IST), unchanged, when every report moved to Reports; this rule reads them there.
const ACCOUNTING_FILES = ["components/accounting/books/TrialBalance.tsx", "components/accounting/books/CashFlow.tsx"];
const CF_SECTION = "components/accounting/CashFlowSectionBlock.tsx";

test("each of the three report pages puts its title above its controls below 768 pixels, and the controls wrap", () => {
  for (const rel of [AGEING, TREND, RATIOS]) {
    const text = read(rel);
    assert.match(text, /className="flex items-start justify-between gap-4 max-md:flex-col max-md:gap-3"/, `${rel}: the header no longer stacks on a phone`);
    assert.match(text, /className="flex items-center gap-2 flex-shrink-0 max-md:flex-wrap"/, `${rel}: the controls no longer wrap on a phone`);
  }
});

/** Every element whose classes pin it on a phone, with its class list. */
function pinned(text: string): string[] {
  return [...text.matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)].map((m) => m[1] ?? m[2]).filter((c) => /(^|\s)max-lg:sticky(\s|$)/.test(c));
}

test("the ageing and trend tables pin their first column on a phone: three cells in each", () => {
  assert.equal(pinned(read(AGEING)).length, 3, "the ageing table's heading, row label and total label");
  assert.equal(pinned(read(TREND)).length, 3, "the trend's heading, amount label and ratio label");
});

test("a column pinned on a phone is pinned at the left on a background of its own, and only below laptop width", () => {
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      if (e.name === "node_modules" || e.name.startsWith(".")) continue;
      const p = path.join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (p.endsWith(".tsx")) files.push(p);
    }
  };
  walk(path.join(WEB, "app"));
  walk(path.join(WEB, "components"));
  let seen = 0;
  for (const file of files) {
    for (const classes of pinned(fs.readFileSync(file, "utf8"))) {
      seen += 1;
      const where = `${path.relative(WEB, file)}: "${classes}"`;
      assert.match(classes, /(^|\s)max-lg:left-0(\s|$)/, `${where} is sticky with nothing to stick to`);
      // Without a background the figures scrolling under the pinned cell show through it.
      assert.match(classes, /(^|\s)max-lg:bg-(white|ps-bg|ps-surface|ps-muted)(\s|$)/, `${where} has no background of its own`);
      assert.doesNotMatch(classes, /(^|\s)(sticky|left-0)(\s|$)/, `${where} is pinned at laptop width too`);
    }
  }
  assert.ok(seen >= 6, `only ${seen} pinned cells were found, so the rule above judged next to nothing`);
});

test("the trial balance scrolls rather than cutting off, and drops Code and Type only on a phone and only in the one-period view", () => {
  const text = ACCOUNTING_FILES.map(read).join("\n");
  assert.match(text, /className="bg-white rounded-xl border border-ps-border overflow-hidden max-lg:overflow-x-auto shadow-sm">\s*<table className="w-full text-xs">\s*<thead>\s*\{periodic &&/,
    "the trial balance's box hides its overflow on a phone again");
  const hidden = text.match(/\$\{periodic \? "" : " max-sm:hidden"\}/g) ?? [];
  assert.equal(hidden.length, 5, "the Code and Type headings, the Code and Type cells and the three-column Total, hidden on a phone in the one-period view");
  // The code and type reappear under the name, and the Total has a one-column twin, both on a phone only.
  assert.match(text, /\{!periodic && \(r\.account_code \|\| r\.account_type\) && \(\s*<span className="sm:hidden /);
  assert.match(text, /\{!periodic && <td className="sm:hidden px-2 py-3 text-ps-body text-sm">Total<\/td>\}/);
});

test("a cash flow figure keeps its minus sign on its own line on a phone", () => {
  const block = read(CF_SECTION);
  assert.equal((block.match(/max-lg:whitespace-nowrap/g) ?? []).length, 4, "the section total, each line's figure, the net cash and the figure inside it");
  // The accounting screen draws its three sections with this block and keeps no copy of its own.
  assert.equal((read(ACCOUNTING_FILES[1]).match(/font-mono[^`]*max-lg:whitespace-nowrap \$\{/g) ?? []).length, 2, "the reconciliation's lines and its total: a minus sign was left on a line of its own");
  const page = ACCOUNTING_FILES.map(read).join("\n");
  assert.equal((page.match(/<CashFlowSectionBlock title="[ABC]\. Cash from /g) ?? []).length, 3);
  assert.doesNotMatch(page, /function CFSectionBlock\(/);
});
