// A filled green button's label is readable (POST-A-143, 10-12-2026).
//
// `state.ready-solid` (#059669) was recorded as "a filled button", and eleven
// buttons used it that way with a white label: Finalise on a client's payroll,
// the filing confirmations on the client's GST, TDS and MCA compliance tabs,
// the bank's Pass buttons, the Team screen's Allow. White on #059669 is 3.77:1,
// under the 4.5:1 WCAG 1.4.3 asks of text this size, and the Reactivate link on
// the bank accounts list drew its WORDS in it on white, the same 3.77:1. They
// are `state.ready` (#047857, 5.48:1) now, and the solid step is left for a
// fill that carries no words (the Team screen's dot).
//
// The rule, not the eleven sites: no line puts white text with the solid
// green, and no text is drawn in it. Per LINE, for the reason the brand-button
// guard gives: a class string is written on one line in this codebase, and a
// conditional that picks the colour and the label in one template literal
// (the bank's Pass button) is one line too.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const WEB = path.resolve(import.meta.dirname, "..");
const ROOTS = ["app", "components", "lib"];

function allSourceFiles(): string[] {
  const out: string[] = [];
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name === "node_modules" || entry.name.startsWith(".")) continue;
        walk(full);
      } else if (/\.(tsx|ts)$/.test(entry.name) && !entry.name.endsWith(".test.ts")) {
        out.push(full);
      }
    }
  };
  for (const r of ROOTS) {
    const p = path.join(WEB, r);
    if (fs.existsSync(p)) walk(p);
  }
  return out;
}

const SOLID_FILL = /\bbg-state-ready-solid\b/;
const WHITE_TEXT = /\btext-white\b/;
const SOLID_TEXT = /\b(?:[a-z-]+:)*text-state-ready-solid\b/;

function offence(line: string): string | null {
  if (SOLID_TEXT.test(line)) return "draws words in the solid green";
  if (SOLID_FILL.test(line) && WHITE_TEXT.test(line)) return "puts a white label on the solid green";
  return null;
}

test("no white label sits on the solid green, and no words are drawn in it", () => {
  const found: string[] = [];
  for (const file of allSourceFiles()) {
    const lines = fs.readFileSync(file, "utf8").split("\n");
    lines.forEach((line, i) => {
      const why = offence(line);
      if (why) found.push(`${path.relative(WEB, file)}:${i + 1} ${why}`);
    });
  }
  assert.deepEqual(found, [], `Use bg-state-ready (5.48:1 with white) and hover:bg-state-ready/90:\n${found.join("\n")}`);
});

test("the rule is not vacuous: the shapes it replaced are caught, and the dot it keeps is not", () => {
  assert.ok(offence(`className="px-3 py-1 bg-state-ready-solid text-white rounded"`));
  assert.ok(offence(`text-white \${ready ? "bg-state-ready-solid hover:bg-state-ready" : "bg-brand"}`));
  assert.ok(offence(`className="ml-3 text-state-ready-solid hover:text-state-ready"`));
  assert.ok(offence(`className="hover:text-state-ready-solid"`));
  assert.equal(offence(`<span className="w-1.5 h-1.5 rounded-full bg-state-ready-solid shrink-0" />`), null);
  assert.equal(offence(`className="bg-state-ready hover:bg-state-ready/90 text-white"`), null);
});

// THE SHARED BUTTON'S OWN INK IS DARK (18-12-2026). Since the main action turned gold (POST-A-679, 10-12-2026) the default
// `<Button>` draws `text-brand-dark` on its gold fill. A default button that paints its OWN coloured fill and names no text colour
// keeps that dark ink: the Time screen's Start timer and Save buttons drew it on `bg-state-ready`, 3.23:1, and the nightly
// accessibility audit failed every night on it. So a default (or variant-less) `<Button>` whose class paints a coloured fill names
// `text-white`. Read per TAG, across lines and past an arrow function's `=>`, because a button tag spans lines in this codebase.
const COLOURED_FILL = /(?<![:\w/-])bg-(?:state-(?:ready|problem|attention|info)|brand|link)(?![\w-])/;

function buttonTags(source: string): { line: number; tag: string }[] {
  const out: { line: number; tag: string }[] = [];
  let i = 0;
  for (;;) {
    const j = source.indexOf("<Button", i);
    if (j < 0) return out;
    let k = j + 7;
    let depth = 0;
    for (; k < source.length; k++) {
      const c = source[k];
      if (c === "{") depth++;
      else if (c === "}") depth--;
      else if (c === ">" && depth === 0) break;
    }
    out.push({ line: source.slice(0, j).split("\n").length, tag: source.slice(j, k) });
    i = k;
  }
}

function darkInkOnAColouredFill(tag: string): boolean {
  const variant = /variant="(\w+)"/.exec(tag);
  if (variant && variant[1] !== "default") return false;
  const cls = /className=(?:"([^"]*)"|\{`([^`]*)`\})/.exec(tag);
  const classes = cls ? (cls[1] ?? cls[2] ?? "") : "";
  return COLOURED_FILL.test(classes) && !WHITE_TEXT.test(classes);
}

test("a default button that paints its own coloured fill gives its label white ink", () => {
  const found: string[] = [];
  for (const file of allSourceFiles().filter(f => f.endsWith(".tsx"))) {
    for (const { line, tag } of buttonTags(fs.readFileSync(file, "utf8"))) {
      if (darkInkOnAColouredFill(tag)) found.push(`${path.relative(WEB, file)}:${line}`);
    }
  }
  assert.deepEqual(found, [], `Add text-white: the default button's own ink is the dark brand colour:\n${found.join("\n")}`);
});

test("the button rule is not vacuous", () => {
  const [tag] = buttonTags(`<Button size="sm" onClick={() => go()} className="gap-1.5 bg-state-ready hover:bg-state-ready/90">`);
  assert.ok(darkInkOnAColouredFill(tag.tag));
  assert.equal(darkInkOnAColouredFill(`<Button className="bg-state-ready text-white hover:bg-state-ready/90">`), false);
  assert.equal(darkInkOnAColouredFill(`<Button variant="outline" className="border-state-ready text-state-ready">`), false);
  assert.equal(darkInkOnAColouredFill(`<Button className="gap-1.5">`), false);
  assert.ok(darkInkOnAColouredFill(`<Button variant="default" className="bg-brand">`));
});
