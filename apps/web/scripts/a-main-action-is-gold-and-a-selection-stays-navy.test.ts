// A main action is gold with dark navy ink, and a selection stays navy (POST-A-679).
//
// Run with:
//   node --experimental-strip-types --test scripts/a-main-action-is-gold-and-a-selection-stays-navy.test.ts
//
// WHY
//     The owner chose design E1d on 10-12-2026 (IST): a navy frame, a light page, and GOLD for the main action and the open
//     item. Inside the screens the main button was navy with white text in about 425 places, written by hand in about 200 files
//     beside the shared button's own default, so changing the shared button alone would have left two colours of main button on
//     one screen. Every one of them now speaks the same three classes: `bg-gold text-brand-dark hover:bg-gold-hover`.
//
// THE RULE, NOT A LIST OF BUTTONS
//     A class string on a button, a link or the shared Button that fills it navy (`bg-brand`) and inks it white is a main action
//     written the old way, and is refused. A SELECTION is different and stays navy: the chosen tab, filter, month or list row is
//     written as one branch of a condition (`active ? "bg-brand text-white" : "…"`), and navy there says "this one is chosen",
//     which is not what gold says. So a string that is a branch of a condition is not a main action, and nothing is listed by
//     name. Navy fills that are not buttons at all (the bars, avatars, chat bubbles, step markers) are not this rule's business.
//
//     The second half is contrast: white on gold is 2.89 to 1 and fails, so no class string anywhere may put white text on a
//     gold fill, and the token file must carry the hover gold the buttons name.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = path.resolve(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");

function sourceFiles(): string[] {
  const out: string[] = [];
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
      const rel = path.join(dir, e.name);
      if (e.isDirectory()) { if (e.name !== "node_modules") walk(rel); continue; }
      if (/\.tsx$/.test(e.name) && !/\.test\./.test(e.name)) out.push(rel);
    }
  };
  for (const root of ["app", "components"]) walk(root);
  return out;
}

const NAVY_FILL = /(?<![-\w:])bg-brand(?![-\w/])/;
const WHITE_INK = /(?<![-\w:])text-white(?![-\w/])/;
const GOLD_FILL = /(?<![-\w:])bg-gold(?![-\w/])/;
const BUTTON_LIKE = new Set(["Button", "button", "Link", "a"]);

type Literal = { text: string; start: number; end: number };

/** Every class-like literal: a double- or single-quoted string, and the static text of a template literal (its `${…}` parts
 *  taken out, because a quoted string inside one is read as a literal of its own). */
function literals(src: string): Literal[] {
  const out: Literal[] = [];
  for (const re of [/"([^"\n]*)"/g, /'([^'\n]*)'/g]) {
    for (const m of src.matchAll(re)) out.push({ text: m[1], start: m.index!, end: m.index! + m[0].length });
  }
  for (const m of src.matchAll(/`([^`]*)`/g)) {
    out.push({ text: m[1].replace(/\$\{[^}]*\}/g, " "), start: m.index!, end: m.index! + m[0].length });
  }
  return out;
}

/** A literal that is one branch of a condition: after `?`, `&&` or `||`, before a ternary's `:`, or after a ternary's `:`
 *  (a colon that follows the end of another value rather than a property name). */
function isBranch(src: string, lit: Literal): boolean {
  const before = src.slice(Math.max(0, lit.start - 60), lit.start).replace(/\s+$/, "");
  const after = src.slice(lit.end, lit.end + 20).replace(/^\s+/, "");
  if (/(\?|&&|\|\|)$/.test(before)) return true;
  if (/["'`)\]]\s*:$/.test(before)) return true;
  if (after.startsWith(":")) return true;
  return false;
}

/** The element a literal is written on: the last JSX tag opened in the 800 characters before it. */
function elementOf(src: string, lit: Literal): string {
  const back = src.slice(Math.max(0, lit.start - 800), lit.start);
  const tags = [...back.matchAll(/<([A-Za-z][\w.]*)/g)];
  return tags.length ? tags[tags.length - 1][1] : "?";
}

function mainActionsWrittenNavy(): string[] {
  const offenders: string[] = [];
  for (const rel of sourceFiles()) {
    const src = stripComments(read(rel));
    for (const lit of literals(src)) {
      if (!NAVY_FILL.test(lit.text) || !WHITE_INK.test(lit.text)) continue;
      if (isBranch(src, lit)) continue;
      if (!BUTTON_LIKE.has(elementOf(src, lit))) continue;
      offenders.push(`${rel}:${src.slice(0, lit.start).split("\n").length}  ${lit.text.trim().slice(0, 90)}`);
    }
  }
  return offenders;
}

test("no button, link or shared Button is filled navy with white text unless it is a selection", () => {
  const offenders = mainActionsWrittenNavy();
  assert.deepEqual(
    offenders,
    [],
    `A main action is \`bg-gold text-brand-dark hover:bg-gold-hover\`; a navy fill on a button is only for a selection, written as a branch of its condition:\n  ${offenders.join("\n  ")}`,
  );
});

test("the rule still finds a navy main button, and still leaves a selection alone", () => {
  // A negative control on synthetic source, so a scanner that matches nothing cannot pass the test above by being blind.
  const main = `<button onClick={go} className="px-3 py-1.5 bg-brand text-white hover:bg-brand-dark">Save</button>`;
  const chosen = `<button className={cn("px-3", tab === id ? "bg-brand text-white" : "bg-ps-muted text-ps-body")}>Tab</button>`;
  const bar = `<header className="flex h-12 bg-brand text-white">x</header>`;
  const hits = (src: string) =>
    literals(src).filter((l) => NAVY_FILL.test(l.text) && WHITE_INK.test(l.text) && !isBranch(src, l) && BUTTON_LIKE.has(elementOf(src, l)));
  assert.equal(hits(main).length, 1, "a navy main button must be found");
  assert.equal(hits(chosen).length, 0, "a selection written as a branch must be left alone");
  assert.equal(hits(bar).length, 0, "a navy bar is not a button");
});

test("no class string puts white text on a gold fill", () => {
  const offenders: string[] = [];
  for (const rel of sourceFiles()) {
    const src = stripComments(read(rel));
    for (const lit of literals(src)) {
      if (GOLD_FILL.test(lit.text) && WHITE_INK.test(lit.text)) {
        offenders.push(`${rel}:${src.slice(0, lit.start).split("\n").length}  ${lit.text.trim().slice(0, 90)}`);
      }
    }
  }
  assert.deepEqual(offenders, [], `White on gold is 2.89 to 1; a gold fill takes \`text-brand-dark\`:\n  ${offenders.join("\n  ")}`);
});

test("the shared Button's default is the gold main action, and the token file carries the hover gold", () => {
  const button = stripComments(read("components/ui/button.tsx"));
  const def = button.match(/default:\s*`\$\{FRAME\}([^`]*)`/);
  assert.ok(def, "the default variant must be found");
  assert.match(def![1], /(?<![-\w:])bg-gold(?![-\w/])/);
  assert.match(def![1], /(?<![-\w:])text-brand-dark(?![-\w/])/);
  assert.match(def![1], /hover:bg-gold-hover/);
  assert.doesNotMatch(def![1], /bg-primary|text-white/);
  const tokens = read("tailwind.config.ts");
  assert.match(tokens, /gold:\s*\{[^}]*hover:\s*"#A6824F"/s);
});

test("the three style maps that name a primary action name the gold one", () => {
  // These maps key a style by a word ("primary") and are applied to a button elsewhere, so the element rule above cannot see
  // which element they land on. Each is read here by name.
  const maps: Array<[string, RegExp]> = [
    ["components/ui/empty-state-action.tsx", /primary:\s*"([^"]*)"/],
    ["app/clients/[id]/year-end/[engagementId]/review/_page.tsx", /primary:\s*"([^"]*)"/],
  ];
  for (const [rel, re] of maps) {
    const m = stripComments(read(rel)).match(re);
    assert.ok(m, `${rel}: the primary style must be found`);
    assert.match(m![1], /(?<![-\w:])bg-gold(?![-\w/])/, `${rel}: the primary action is gold`);
    assert.match(m![1], /text-brand-dark/, `${rel}: on gold the ink is dark navy`);
  }
  const confirm = stripComments(read("components/ui/confirm-dialog.tsx"));
  assert.equal((confirm.match(/: "bg-gold text-brand-dark hover:bg-gold-hover"/g) ?? []).length, 2, "both confirm buttons' non-danger branch is gold");
  assert.equal((confirm.match(/"bg-state-problem text-white hover:bg-state-problem\/90"/g) ?? []).length, 2, "the danger branch keeps its white ink");
});
