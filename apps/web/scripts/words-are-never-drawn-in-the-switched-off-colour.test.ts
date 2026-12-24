// A word somebody has to read is never drawn in the colour of a switched-off control, nor faded, nor in the hint colour on grey.
// Run with:
//   node --experimental-strip-types --test scripts/words-are-never-drawn-in-the-switched-off-colour.test.ts
//
// WHAT WAS WRONG (24-12-2026). The first walk of the product with real rows in it (scripts/smoke-walk.mjs --stack, POST-A-036) scanned screens the nightly walk had only
// ever seen empty, and three of them held words nobody with ordinary eyes could read: the change from the year before on the Trend report at 1.48 to 1, and the reason
// under each alert on a client's Overview at 4.34. WCAG 1.4.3 asks 4.5. The colour was `ps.disabled`, which the token file keeps pale ON PURPOSE for a control that is
// switched off, and 67 other places wore it on dates, figures, dashes and "Not set"; 16 live buttons wore it too, and a control's own mark needs 3 to 1 (1.4.11).
//
// THE RULES. (1) `text-ps-disabled` belongs to an icon that only decorates, or to a control that is switched off. (2) Fading (`opacity-50` to `opacity-95`) is for a
// control that is switched off or something waiting, never for words. (3) `ps.hint` on `ps.muted` is 4.34 to 1, which the token file says of itself: `ps.label` there.
import assert from "node:assert/strict";
import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const FILES = execSync("git ls-files -co --exclude-standard app components lib", { cwd: WEB, encoding: "utf8" })
  .split("\n").filter((f) => /\.tsx$/.test(f));

/** Each opening tag's name and everything in it, comments removed. */
function tags(source: string): { name: string; text: string; line: number }[] {
  const clean = source.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, " "));
  return [...clean.matchAll(/<([A-Za-z][\w.]*)\b((?:=>|\{(?:[^{}]|\{[^{}]*\})*\}|[^<>{}])*)>/g)]
    .map((m) => ({ name: m[1], text: m[2], line: clean.slice(0, m.index).split("\n").length }));
}

/** An icon or another component given a colour: it decorates, and is not words. Button and Link draw words. */
const decorates = (name: string) => /^[A-Z]/.test(name) && !/^(Button|Link)$/.test(name);
const SWITCHED_OFF = /cursor-not-allowed|pointer-events-none|isLocked|isEdit\b|disabled=|disabled \?/;

function offences(rule: (tag: { name: string; text: string }) => boolean): string[] {
  const out: string[] = [];
  for (const file of FILES) {
    for (const tag of tags(readFileSync(path.join(WEB, file), "utf8"))) if (rule(tag)) out.push(`${file}:${tag.line} <${tag.name}>`);
  }
  return out;
}

test("the switched-off colour is worn by a switched-off control or a decoration, never by words", () => {
  const found = offences((t) => !decorates(t.name) && !SWITCHED_OFF.test(t.text) && /(?<![\w:-])text-ps-disabled/.test(t.text));
  assert.deepEqual(found, [], "use text-ps-hint: ps.disabled is 1.48 to 1 on white");
});

test("words are not faded", () => {
  const found = offences((t) => !decorates(t.name) && !SWITCHED_OFF.test(t.text) && !/animate-|bg-black/.test(t.text)
    && /(?<![\w:-])(?:(?:sm|md|lg|xl):)?opacity-(?:5|6|7|8|9)[05](?!\d)/.test(t.text));
  assert.deepEqual(found, [], "choose the colour the words should be (ps.label, ps.hint) instead of fading the one they have");
});

test("the hint colour is not put on the grey it does not read on", () => {
  const found: string[] = [];
  for (const file of FILES) {
    const source = readFileSync(path.join(WEB, file), "utf8");
    for (const m of source.matchAll(/"[^"\n]*"|`[^`\n]*`/g)) {
      if (/(?<![\w:-])bg-ps-muted(?![\w/])/.test(m[0]) && /(?<![\w:-])text-ps-hint/.test(m[0])) found.push(`${file}:${source.slice(0, m.index).split("\n").length}`);
    }
  }
  assert.deepEqual(found, [], "use text-ps-label on bg-ps-muted: ps.hint is 4.34 to 1 there");
});

test("each rule can see what it refuses", () => {
  const wrong = `<p className="text-3xs opacity-80 leading-snug">x</p><span className="text-ps-disabled">—</span><Upload className="text-ps-disabled" />
    <label className={\`flex \${isLocked ? "opacity-50" : "cursor-pointer"}\`}>y</label>`;
  const seen = tags(wrong);
  assert.deepEqual(seen.map((t) => t.name), ["p", "span", "Upload", "label"]);
  assert.ok(FILES.length > 400, "the scan reads the product");
});
