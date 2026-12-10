// A link is one colour, and the indigo that rivalled the navy is gone (POST-B-283, POST-B-285; the owner's decisions of
// 1-12-2026, built 10-12-2026).
//
// WHAT WAS WRONG. G0 made the navy the one primary and converted the indigo FILLS, but left two populations alone on purpose,
// each waiting on a question: 48 indigo tints, chips, panels and texts (and the violet of the loading screen), which read as a
// second brand colour beside the navy; and the links, written in four blues (`text-blue-500` to `-800`) with three hovers,
// because a link in the navy reads as body text. The owner answered both: fold the indigo into the navy and the product's
// tokens by role, and give links one named blue.
//
// THE RULE, stated as the rule and not as the files that broke it:
//   - no indigo step is written anywhere in the web app's source (violet, the purple of the relationship and pipeline chips,
//     is a colour of its own with roles of its own, and is the named-palette pass's, POST-A-143);
//   - a class list that is a link (on an `<a>` or a `<Link>`, or one that underlines) writes no `text-blue-*`: it reads
//     `text-link`, and its hover `text-link-hover`;
//   - the token is in the palette, and it is readable (4.5:1) on every surface the palette names.
// Blue that is not a link (a status chip, an information panel, an icon) is not held here: it is the named-palette pass's
// (POST-A-143), mapped by role.
//
// Run with: node --experimental-strip-types --test scripts/a-link-is-one-colour-and-the-indigo-is-gone.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) { if (e.name !== "node_modules") walk(rel, out); }
    else if (/\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name)) out.push(rel);
  }
  return out;
}
const stripComments = (src: string) => src.replace(/\/\*[\s\S]*?\*\//g, " ").replace(/(^|[^:"'`])\/\/.*$/gm, "$1");
const FILES = ["app", "components", "lib"].flatMap((d) => walk(d)).map((rel) => ({ rel, src: stripComments(fs.readFileSync(path.join(WEB, rel), "utf8")) }));

test("the walk sees the product", () => {
  assert.ok(FILES.length > 400, `only ${FILES.length} files walked`);
});

test("no indigo step is written in the web app", () => {
  const found = FILES.flatMap((f) => [...f.src.matchAll(/\b[a-z-]+-indigo-\d{2,3}\b/g)].map((m) => `${f.rel}: ${m[0]}`));
  assert.deepEqual(found, [], "fold it into the navy by role: bg-brand-surface, text-brand, border-brand-light, or a state token");
});

/** The class lists of a source: every double-quoted, single-quoted or template string that holds a utility class. */
function classLists(src: string): { text: string; before: string }[] {
  return [...src.matchAll(/"[^"\n]*"|'[^'\n]*'|`[^`]*`/g)].map((m) => ({ text: m[0], before: src.slice(Math.max(0, m.index! - 400), m.index!) }));
}

test("a link writes the link colour, never a blue step", () => {
  const offenders: string[] = [];
  for (const f of FILES) {
    for (const { text, before } of classLists(f.src)) {
      if (!/\btext-blue-\d+/.test(text)) continue;
      const tag = /<\s*([A-Za-z.]+)[^<]*$/.exec(before)?.[1];
      const isLink = /\bunderline\b/.test(text) || tag === "a" || tag === "Link";
      if (isLink) offenders.push(`${f.rel}: ${text.slice(0, 90)}`);
    }
  }
  assert.deepEqual(offenders, [], "a link is `text-link hover:text-link-hover` (or `hover:text-link` on a quiet base)");
});

test("the link colour is in the palette and readable on every surface it sits on", () => {
  const config = fs.readFileSync(path.join(WEB, "tailwind.config.ts"), "utf8");
  const block = /\blink: \{\s*DEFAULT:\s*"(#[0-9A-F]{6})",\s*hover:\s*"(#[0-9A-F]{6})",?\s*\}/i.exec(config);
  assert.ok(block, "tailwind.config.ts declares no `link` colour with a DEFAULT and a hover");
  const lum = (hex: string) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  // The surfaces a link is drawn on: the page, a card, a muted header, a row under the cursor, a tinted brand panel and the
  // five state surfaces. Read from the config, so a surface that moves is measured again.
  const surfaces = ["bg", "surface", "muted", "hover"].map((k) => new RegExp(`\\b${k}:\\s*"(#[0-9A-F]{6})"`, "i").exec(config.slice(config.indexOf("ps: {")))?.[1]);
  const states = ["ready-surface", "attention-surface", "problem-surface", "working-surface"].map((k) => new RegExp(`"${k}":\\s*"(#[0-9A-F]{6})"`, "i").exec(config)?.[1]);
  const brandSurface = /surface:\s*"(#EFF6FF)"/.exec(config)?.[1];
  const all = [...surfaces, ...states, brandSurface];
  assert.ok(all.every(Boolean), `a surface could not be read from the config: ${JSON.stringify(all)}`);
  for (const bg of all as string[]) {
    for (const fg of [block![1], block![2]]) {
      assert.ok(ratio(fg, bg) >= 4.5, `${fg} on ${bg} is ${ratio(fg, bg).toFixed(2)}:1, under 4.5:1`);
    }
  }
});
