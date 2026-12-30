/**
 * THE TWO SITES BUILD FROM TYPEFACE FILES OF THEIR OWN, AND NEVER ASK GOOGLE FOR ONE (POST-A-973).
 *
 * `next/font/google` fetches a typeface while the site is being built. On 30-12-2026 Google answered twice in 73 minutes in a
 * form that loader could not read, and the build stopped each time with "Cannot read properties of null (reading '1')".
 * The same build runs on Cloudflare, so the fault could hold back a release of either site.
 *
 * What is held here: no source file of either site reads a typeface from elsewhere; every file is a real WOFF2 beside its
 * licence, and one that nothing names is not kept; no letter is in two ranges of one typeface; and the other scripts are named
 * before the stand-in wherever a typeface is set, because the stand-in is the computer's own font and would draw the rupee sign.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

const APPS = path.resolve(import.meta.dirname, "../..");
const SITES = ["web", "marketing"] as const;
const SKIP = new Set(["node_modules", ".next", "out", "scripts", "public"]);

function walk(dir: string, keep: RegExp): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    if (SKIP.has(entry.name)) return [];
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full, keep) : keep.test(entry.name) ? [full] : [];
  });
}

const read = (file: string) => fs.readFileSync(file, "utf8");
const loaderOf = { web: "app/layout.tsx", marketing: "lib/fonts.ts" };
const sheetOf = (site: string) => path.join(APPS, site, "typefaces/typefaces.css");
const REMOTE = /next\/font\/google|fonts\.(googleapis|gstatic)\.com/;

/** Every code point a unicode-range names. */
function points(range: string): Set<number> {
  const out = new Set<number>();
  for (const part of range.split(",")) {
    const [, from, to] = /^U\+([0-9A-F]+)(?:-([0-9A-F]+))?$/.exec(part.trim()) ?? assert.fail(`unreadable range: ${part}`);
    for (let c = parseInt(from, 16); c <= parseInt(to ?? from, 16); c++) out.add(c);
  }
  return out;
}

/** The faces of one site: family (English or other), style and letters. */
function faces(site: (typeof SITES)[number]): { name: string; style: string; file: string; letters: Set<number> }[] {
  const loader = read(path.join(APPS, site, loaderOf[site]));
  const english = [...loader.matchAll(/localFont\(\{([\s\S]*?)\n\}\);/g)].flatMap(([, body]) => {
    const range = /prop: "unicode-range",\s*value: "([^"]+)"/.exec(body)?.[1] ?? assert.fail("a loader names no range");
    return [...body.matchAll(/"\.\.\/typefaces\/([\w-]+)\/([\w-]+\.woff2)"/g)].map(([, folder, file]) => ({
      name: folder, style: /italic/.test(file) ? "italic" : "normal", file: `${folder}/${file}`, letters: points(range),
    }));
  });
  const others = [...read(sheetOf(site)).matchAll(/@font-face \{([\s\S]*?)\}/g)].filter(([, body]) => !/src: local\(/.test(body)).map(([, body]) => {
    const [, folder, file] = /url\("\.\/([\w-]+)\/([\w-]+\.woff2)"\)/.exec(body) ?? assert.fail("a face names no file");
    return {
      name: folder, style: /font-style: (\w+);/.exec(body)![1], file: `${folder}/${file}`,
      letters: points(/unicode-range: ([^;]+);/.exec(body)![1]),
    };
  });
  return [...english, ...others];
}

for (const site of SITES) {
  test(`${site}: no source file reads a typeface from another host`, () => {
    const files = walk(path.join(APPS, site), /\.(tsx?|css|mjs)$/);
    assert.ok(files.length > 20, `only ${files.length} files were read`);
    // `next.config`, a comment and a sheet are all read whole: the words of the loader in a comment are the invitation to use it.
    assert.deepEqual(files.filter((f) => REMOTE.test(read(f))).map((f) => path.relative(APPS, f)), []);
  });

  test(`${site}: every typeface file is a WOFF2 somebody names, beside its licence`, () => {
    const root = path.join(APPS, site, "typefaces");
    const named = faces(site).map((f) => f.file).sort();
    const kept = walk(root, /\.woff2$/).map((f) => path.relative(root, f)).sort();
    assert.ok(kept.length >= 7);
    assert.deepEqual(named, kept);
    for (const file of kept) {
      assert.equal(fs.readFileSync(path.join(root, file)).subarray(0, 4).toString("latin1"), "wOF2", file);
      assert.match(read(path.join(root, path.dirname(file), "OFL.txt")), /SIL Open Font License, Version 1\.1/);
    }
  });

  test(`${site}: no letter is in two ranges of one typeface, and the rupee sign is in one`, () => {
    const all = faces(site);
    for (const [i, a] of all.entries()) {
      for (const b of all.slice(i + 1)) {
        if (a.name !== b.name || a.style !== b.style) continue;
        assert.deepEqual([...a.letters].filter((c) => b.letters.has(c)), [], `${a.file} and ${b.file}`);
      }
    }
    for (const key of new Set(all.map((f) => `${f.name} ${f.style}`))) {
      const mine = all.filter((f) => `${f.name} ${f.style}` === key);
      assert.ok(mine.some((f) => f.letters.has(0x20b9)), `${key} has no rupee sign`);
      assert.ok(mine.some((f) => f.letters.has(0x20)), `${key} has no space, so no line height of its own`);
    }
  });
}

test("the other scripts are named before the stand-in wherever a typeface is set", () => {
  assert.match(read(path.join(APPS, "web/app/globals.css")), /\nbody \{[^}]*font-family: var\(--font-inter\), "Inter Other Scripts", "Inter Stand-in";/);
  assert.match(read(path.join(APPS, "web/app/layout.tsx")), /<body className=\{inter\.variable\}>/);
  const tailwind = read(path.join(APPS, "marketing/tailwind.config.ts"));
  assert.match(tailwind, /display: \["var\(--font-instrument-serif\)", '"Instrument Serif Other Scripts"', '"Instrument Serif Stand-in"', "serif"\]/);
  assert.match(tailwind, /manrope: \["var\(--font-manrope\)", '"Manrope Other Scripts"', '"Manrope Stand-in"', "sans-serif"\]/);
  for (const [site, families] of [["web", ["Inter"]], ["marketing", ["Manrope", "Instrument Serif"]]] as const) {
    const set = new Set([...read(sheetOf(site)).matchAll(/font-family: "([^"]+)";/g)].map((m) => m[1]));
    assert.deepEqual([...set].sort(), families.flatMap((f) => [`${f} Other Scripts`, `${f} Stand-in`]).sort());
  }
});
