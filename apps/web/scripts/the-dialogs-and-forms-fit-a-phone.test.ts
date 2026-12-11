/**
 * The dialogs, the forms that open in place and the squeezed columns, on a phone (POST-B-280, the fifth slice).
 *
 * What was wrong: a sweep at 360 pixels opened every dialog a screen offers from its own buttons (61 of them) and every
 * form that opens in place (72), and a second sweep looked for long text in a box under 130 pixels wide.
 * - The statutory notification dialog put three amount boxes in one row, and the dialog scrolled sideways.
 * - The 80G donation row ran about 600 pixels past the edge, and the knowledge base's new-article form about 70.
 * - The AI copilot kept its conversation list beside the chat, leaving the chat about a hundred pixels wide.
 * - The Accounting hub's tiles, the audit log's title and four panel headings (recipes, production runs and the payroll
 *   monthly review) squeezed their words to two or three a line beside an icon or a button.
 * - A button that appears only when a mouse hovers (delete a conversation, close a notice, the budget's edit pencil)
 *   never appears on a touch screen.
 *
 * What holds it: each fix is a `max-*` class, so a laptop reads none of it, and a hover-only control also shows itself
 * on a coarse pointer. The rules below are the shapes the sweeps found; what they cannot see is how a dialog that only
 * real data opens looks, and the sweeps say only what sample data reached.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");

function tsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...tsxFiles(rel));
    else if (e.name.endsWith(".tsx")) out.push(rel);
  }
  return out;
}

const ALL = [...tsxFiles("app"), ...tsxFiles("components")];

/** Every class string in a file: the text between a pair of double quotes or backticks that holds a Tailwind class. */
function classStrings(src: string): string[] {
  return [...src.matchAll(/"([^"\n]*)"|`([^`]*)`/g)].map((m) => m[1] ?? m[2]);
}

test("a control that only a mouse hover reveals is also shown on a touch screen", () => {
  // A touch screen has no hover, so `opacity-0` lifted only by `hover:` or `group-hover:` is a control nobody can see.
  const hoverOnly = /(^|\s)(group-hover(\/[\w-]+)?|hover):opacity-100(\s|$)/;
  let found = 0;
  const bad: string[] = [];
  for (const file of ALL) {
    for (const cls of classStrings(read(file))) {
      if (!/(^|\s)opacity-0(\s|$)/.test(cls) || !hoverOnly.test(cls)) continue;
      found++;
      if (!cls.includes("[@media(pointer:coarse)]:opacity-100")) bad.push(`${file}: ${cls.slice(0, 90)}`);
    }
  }
  assert.ok(found >= 5, `the scan found ${found} hover-only controls; it is not reading the class strings`);
  assert.deepEqual(bad, [], "a control shown only on hover must carry [@media(pointer:coarse)]:opacity-100");
});

test("a panel heading that carries a control lets it wrap below the text on a phone", () => {
  // The panel heading shared by the inventory, payroll, GST and invoice panels: an icon, the title and its sentence,
  // then sometimes a button. Its block is read to its closing tag by counting divs.
  const HEAD = 'px-5 py-3 bg-ps-bg border-b border-ps-border flex items-center gap-2';
  let withControl = 0;
  const bad: string[] = [];
  for (const file of ALL) {
    const src = read(file);
    for (let at = src.indexOf(HEAD); at >= 0; at = src.indexOf(HEAD, at + 1)) {
      const open = src.lastIndexOf("<div", at);
      let depth = 0, end = open;
      for (const m of src.slice(open).matchAll(/<div\b[^>]*?(\/?)>|<\/div>/g)) {
        if (m[0].startsWith("</")) depth--;
        else if (m[1] !== "/") depth++;
        if (depth === 0) { end = open + (m.index ?? 0) + m[0].length; break; }
      }
      const block = src.slice(open, end);
      if (!/<(button|Button|label|select)\b|ml-auto/.test(block)) continue;
      withControl++;
      const tag = src.slice(open, src.indexOf(">", at));
      if (!tag.includes("max-sm:flex-wrap")) bad.push(`${file} at character ${at}`);
      else if (!/max-sm:basis-\[calc\(100%-1\.5rem\)\]/.test(block)) bad.push(`${file}: the text does not keep its line`);
    }
  }
  assert.ok(withControl >= 5, `found ${withControl} panel headings with a control; the scan is not reading them`);
  assert.deepEqual(bad, []);
});

test("the copilot's conversation list sits above the chat on a phone", () => {
  const src = read("app/copilot/page.tsx");
  assert.match(src, /className="flex flex-1 overflow-hidden max-sm:flex-col"/);
  assert.match(src, /className="w-64 [^"]*max-sm:w-full max-sm:max-h-40[^"]*"/);
});

test("the statutory notification's bands are two lines on a phone, and the 80G donation row wraps", () => {
  const statutory = read("app/settings/statutory-values/page.tsx");
  assert.match(statutory, /grid grid-cols-\[1fr_1fr_1fr_auto\] gap-1\.5 items-center max-sm:grid-cols-2/);
  const bands = statutory.slice(statutory.indexOf("{bands.map("), statutory.indexOf("<Trash2", statutory.indexOf("{bands.map(")));
  assert.equal((bands.match(/<input /g) ?? []).length, 3);
  assert.equal((bands.match(/max-sm:min-w-0/g) ?? []).length, 3, "each of the three amount boxes may shrink");
  assert.equal((bands.match(/\[@media\(pointer:coarse\)\]:min-w-0/g) ?? []).length, 3, "and on a touch tablet, whose larger type widens them");

  const deductions = read("components/tax/DeductionsPlanner.tsx");
  const g = deductions.slice(deductions.indexOf("{/* 80G */}"), deductions.indexOf("+ Add Donation"));
  assert.match(g, /className="flex gap-2 items-center max-lg:flex-wrap"/);
  assert.equal((g.match(/<select /g) ?? []).length, 3);
  assert.equal((g.match(/max-lg:max-w-full/g) ?? []).length, 3, "each of the three choices may shrink to the card");
});

test("the Accounting hub is one tile a row, and the audit log and new-article form wrap, on a phone", () => {
  const hub = read("app/accounting/page.tsx");
  assert.equal((hub.match(/grid grid-cols-2 md:grid-cols-3 gap-3 max-sm:grid-cols-1/g) ?? []).length, 2);
  assert.doesNotMatch(hub, /"grid grid-cols-2 md:grid-cols-3 gap-3"/);
  assert.match(read("app/settings/audit-log/page.tsx"), /className="flex items-center gap-3 max-md:flex-wrap"/);
  assert.match(read("app/knowledge/page.tsx"), /aria-label="Department \(optional\)"[^\n]*max-sm:min-w-0/);
});

test("a client's health score card puts the name under the score on a phone, and the journal's totals and buttons fit one", () => {
  const health = read("app/health/[client_id]/HealthDetailClient.tsx");
  assert.match(health, /className="flex items-center gap-6 max-sm:flex-wrap max-sm:gap-4"/);
  // The divider's colour is the palette's business (POST-A-143); what this holds is that it hides on a phone.
  assert.match(health, /<div className="w-px h-16 bg-[\w-]+ max-sm:hidden" \/>\s*<div className="max-sm:basis-full">\s*<h2[^>]*>\{health\.client_name\}/);

  const journal = read("components/journal/JournalEditor.tsx");
  const foot = journal.slice(journal.indexOf("<tfoot>"), journal.indexOf("</tfoot>"));
  // The headings are hidden below a laptop, so each total says whose it is there, and only there.
  assert.match(foot, /<span className="lg:hidden[^"]*">Debit <\/span>/);
  assert.match(foot, /<span className="lg:hidden[^"]*">Credit <\/span>/);
  const buttons = journal.slice(journal.indexOf('<div className="flex gap-3 justify-end pt-1'), journal.indexOf("</Button>", journal.indexOf('"Post Entry"')));
  assert.match(buttons, /justify-end pt-1 max-sm:gap-2"/);
  assert.equal((buttons.match(/max-sm:px-3/g) ?? []).length, 4, "Cancel, Save Correction, Save Draft and Post Entry each narrow on a phone");
});
